import json
import re
import time
from datetime import datetime, timezone

import pandas as pd
from pymongo.errors import BulkWriteError

from config import (
    LOGS_DIR,
    MONGO_COLLECTION,
    SAMPLES_DIR,
    SOURCE_CSV,
    SOURCE_DATASET_ID,
    get_db,
)
from schema import create_indexes, setup_collection

LOGS_DIR.mkdir(parents=True, exist_ok=True)
SAMPLES_DIR.mkdir(parents=True, exist_ok=True)

PII_PATTERNS = {
    "email": (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
    "phone": (re.compile(r"(?<!\d)(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{2,4}\)?[\s.-]?)\d{3,4}[\s.-]?\d{3,4}(?!\d)"), "[REDACTED_PHONE]"),
    "ipv4": (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "[REDACTED_IP]"),
}

TAG_COLS = [f"tag_{i}" for i in range(1, 9)]


def mask_pii(text: str | None) -> tuple[str | None, dict]:
    if text is None:
        return None, {"email": 0, "phone": 0, "ipv4": 0}
    counts = {}
    cleaned = text
    for pii_type, (pattern, replacement) in PII_PATTERNS.items():
        cleaned, n = pattern.subn(replacement, cleaned)
        counts[pii_type] = n
    return cleaned, counts


def clean_str(val) -> str | None:
    if pd.isna(val):
        return None
    s = str(val).strip()
    return s if s else None


def run_etl(drop_existing: bool = True, batch_size: int = 2000):
    start_time = time.perf_counter()
    print(f"[1/4] Membaca CSV: {SOURCE_CSV}")
    df = pd.read_csv(SOURCE_CSV, encoding="utf-8", low_memory=False)
    total_source_rows = len(df)

    db = get_db()
    collection = setup_collection(db, MONGO_COLLECTION, drop_existing=drop_existing)
    create_indexes(collection)

    import_ts = datetime.now(timezone.utc)
    docs_batch = []

    stats = {
        "source_dataset": SOURCE_DATASET_ID,
        "source_file": SOURCE_CSV.name,
        "imported_at": import_ts.isoformat(),
        "total_source_rows": total_source_rows,
        "inserted_count": 0,
        "duplicate_count": 0,
        "failed_count": 0,
        "pii_masked_rows": 0,
        "pii_replacements": {"email": 0, "phone": 0, "ipv4": 0},
        "error_samples": [],
    }

    print(f"[2/4] Transformasi, masking PII, & impor {total_source_rows:,} baris ke MongoDB...")
    for idx, row in df.iterrows():
        row_id = int(idx) + 1  # 1-based stable row ID

        raw_subject = clean_str(row.get("subject"))
        raw_body = clean_str(row.get("body"))
        raw_answer = clean_str(row.get("answer"))

        subject, c_subj = mask_pii(raw_subject)
        body, c_body = mask_pii(raw_body)
        answer, c_ans = mask_pii(raw_answer)

        row_pii_total = 0
        for k in ("email", "phone", "ipv4"):
            tot = c_subj[k] + c_body[k] + c_ans[k]
            stats["pii_replacements"][k] += tot
            row_pii_total += tot

        if row_pii_total > 0:
            stats["pii_masked_rows"] += 1

        # Gabungkan tag_1..tag_8 menjadi array unik tanpa nilai null
        tags = []
        for col in TAG_COLS:
            t = clean_str(row.get(col))
            if t and t not in tags:
                tags.append(t)

        doc = {
            "source_metadata": {
                "source_dataset": SOURCE_DATASET_ID,
                "source_file": SOURCE_CSV.name,
                "source_row_id": row_id,
                "imported_at": import_ts,
                "pii_masked": row_pii_total > 0,
            },
            "ticket_content": {
                "subject": subject,
                "body": body,
                "answer": answer,
            },
            "classification": {
                "type": clean_str(row.get("type")),
                "queue": clean_str(row.get("queue")),
                "priority": clean_str(row.get("priority")),
                "language": clean_str(row.get("language")),
            },
            "version": int(row["version"]) if pd.notna(row.get("version")) else None,
            "tags": tags,
        }
        docs_batch.append(doc)

        if len(docs_batch) >= batch_size:
            _flush_batch(collection, docs_batch, stats)
            docs_batch.clear()

    if docs_batch:
        _flush_batch(collection, docs_batch, stats)

    stats["duration_seconds"] = round(time.perf_counter() - start_time, 2)

    # Simpan log statistik impor
    log_path = LOGS_DIR / "import_summary.json"
    with open(log_path, "w", encoding="utf-8") as f:
        json.dump(stats, f, indent=2, ensure_ascii=False)

    print(f"[3/4] Log impor disimpan ke: {log_path}")
    print(
        f"      Total: {stats['total_source_rows']:,} | Berhasil: {stats['inserted_count']:,} | "
        f"Duplikat: {stats['duplicate_count']:,} | Gagal: {stats['failed_count']:,} | "
        f"Baris di-mask PII: {stats['pii_masked_rows']:,} ({stats['duration_seconds']} dtk)"
    )

    # Ekspor 5 sampel dokumen representatif untuk laporan (sudah disamarkan PII-nya)
    _export_samples(collection)


def _flush_batch(collection, batch, stats):
    try:
        res = collection.insert_many(batch, ordered=False)
        stats["inserted_count"] += len(res.inserted_ids)
    except BulkWriteError as bwe:
        details = bwe.details
        stats["inserted_count"] += details.get("nInserted", 0)
        for err in details.get("writeErrors", []):
            if err.get("code") == 11000:
                stats["duplicate_count"] += 1
            else:
                stats["failed_count"] += 1
                if len(stats["error_samples"]) < 10:
                    stats["error_samples"].append({
                        "code": err.get("code"),
                        "errmsg": err.get("errmsg", "")[:200],
                    })


def _export_samples(collection):
    samples = []
    # Ambil 5 dokumen beragam: 1 ber-PII masked, 1 subject null, 1 bahasa de, 1 bahasa en, 1 lagi
    queries = [
        {"source_metadata.pii_masked": True},
        {"ticket_content.subject": None},
        {"classification.language": "de", "classification.priority": "high"},
        {"classification.language": "en", "classification.type": "Incident"},
        {"classification.type": "Change"},
    ]
    seen_ids = set()
    for q in queries:
        doc = collection.find_one(q)
        if doc and doc["_id"] not in seen_ids:
            seen_ids.add(doc["_id"])
            doc["_id"] = str(doc["_id"])
            doc["source_metadata"]["imported_at"] = doc["source_metadata"]["imported_at"].isoformat()
            samples.append(doc)

    sample_path = SAMPLES_DIR / "sample_5_docs.json"
    with open(sample_path, "w", encoding="utf-8") as f:
        json.dump(samples, f, indent=2, ensure_ascii=False)
    print(f"[4/4] 5 sampel dokumen JSON diekspor ke: {sample_path}")


if __name__ == "__main__":
    run_etl(drop_existing=True)

import hashlib
import json
import re
from pathlib import Path

import chardet
import pandas as pd

RAW_DIR = Path("data/raw")
OUTPUT_DIR = Path("outputs/audit")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# Pola regex untuk deteksi potensi PII
PII_PATTERNS = {
    "email": re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    "phone": re.compile(r"(?<!\d)(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{2,4}\)?[\s.-]?)\d{3,4}[\s.-]?\d{3,4}(?!\d)"),
    "ipv4": re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"),
}


def detect_encoding(file_path: Path, sample_size: int = 100_000) -> dict:
    with open(file_path, "rb") as f:
        raw = f.read(sample_size)
    return chardet.detect(raw)


def hash_text(text: str) -> str:
    return hashlib.md5(text.strip().lower().encode("utf-8", errors="ignore")).hexdigest()


def audit_all_csv():
    csv_files = sorted(RAW_DIR.glob("*.csv"))
    if not csv_files:
        print(f"[ERROR] Tidak ada file CSV ditemukan di {RAW_DIR.resolve()}")
        return

    report = {"files": {}, "overlap_matrix": {}}
    file_hashes = {}

    print(f"Menemukan {len(csv_files)} file CSV di {RAW_DIR}\n" + "=" * 70)

    for csv_path in csv_files:
        fname = csv_path.name
        print(f"\n>>> Mengaudit: {fname}")

        enc_info = detect_encoding(csv_path)
        enc_name = enc_info.get("encoding") or "utf-8"

        try:
            df = pd.read_csv(csv_path, encoding="utf-8", low_memory=False)
            used_encoding = "utf-8"
        except UnicodeDecodeError:
            df = pd.read_csv(csv_path, encoding=enc_name, low_memory=False)
            used_encoding = enc_name

        n_rows, n_cols = df.shape
        exact_dups = int(df.duplicated().sum())

        # Hitung missing value per kolom
        null_summary = {}
        for col in df.columns:
            null_cnt = int(df[col].isna().sum())
            null_pct = round((null_cnt / n_rows) * 100, 2) if n_rows > 0 else 0.0
            null_summary[col] = {"null_count": null_cnt, "null_pct": null_pct, "dtype": str(df[col].dtype)}

        # Distribusi kolom kategorikal umum (jika ada)
        cat_candidates = ["type", "queue", "priority", "language"]
        cat_summary = {}
        for col in cat_candidates:
            if col in df.columns:
                vc = df[col].fillna("<NULL>").astype(str).value_counts().head(10).to_dict()
                cat_summary[col] = vc

        # Audit potensi PII pada kolom teks utama
        text_cols = [c for c in ["subject", "body", "answer"] if c in df.columns]
        pii_summary = {}
        for col in text_cols:
            series = df[col].dropna().astype(str)
            pii_summary[col] = {}
            for pii_type, pattern in PII_PATTERNS.items():
                matches = series.apply(lambda x: len(pattern.findall(x)))
                rows_with_pii = int((matches > 0).sum())
                total_matches = int(matches.sum())
                pii_summary[col][pii_type] = {
                    "rows_affected": rows_with_pii,
                    "total_matches": total_matches,
                }

        # Buat hash konten (subject + body) untuk cek overlap antar-file
        if "body" in df.columns:
            subj = df["subject"].fillna("").astype(str) if "subject" in df.columns else ""
            combined = subj + " || " + df["body"].fillna("").astype(str)
            file_hashes[fname] = set(combined.apply(hash_text))
        else:
            file_hashes[fname] = set()

        report["files"][fname] = {
            "size_mb": round(csv_path.stat().st_size / (1024 * 1024), 2),
            "detected_encoding": enc_info,
            "used_encoding": used_encoding,
            "rows": n_rows,
            "columns_count": n_cols,
            "columns": list(df.columns),
            "exact_duplicates": exact_dups,
            "null_summary": null_summary,
            "categorical_top10": cat_summary,
            "pii_scan": pii_summary,
        }

        print(f"  Baris: {n_rows:,} | Kolom: {n_cols} | Duplikat eksak: {exact_dups:,} | Encoding: {used_encoding}")
        print(f"  Kolom: {list(df.columns)}")

    # Hitung matriks overlap antar-file berdasarkan hash (subject + body)
    print("\n" + "=" * 70)
    print("MATRIKS OVERLAP ANTAR-FILE (berdasarkan hash subject + body):")
    fnames = list(file_hashes.keys())
    for f1 in fnames:
        report["overlap_matrix"][f1] = {}
        h1 = file_hashes[f1]
        for f2 in fnames:
            if f1 == f2:
                continue
            h2 = file_hashes[f2]
            inter = len(h1.intersection(h2))
            pct_of_f1 = round((inter / len(h1)) * 100, 2) if h1 else 0.0
            report["overlap_matrix"][f1][f2] = {
                "shared_unique_tickets": inter,
                "pct_of_source_file": pct_of_f1,
            }
            if inter > 0:
                print(f"  {f1} ∩ {f2} = {inter:,} tiket ({pct_of_f1}% dari {f1})")

    # Simpan hasil audit ke JSON
    out_json = OUTPUT_DIR / "audit_report.json"
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)

    print(f"\n[SELESAI] Laporan audit lengkap disimpan ke: {out_json}")


if __name__ == "__main__":
    audit_all_csv()

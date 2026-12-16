import csv
import json
import time

from pymongo.errors import WriteError

from config import BENCHMARKS_DIR, MONGO_COLLECTION, get_db
from queries import (
    agg_language_and_queue,
    agg_null_completeness_by_language,
    agg_top_tags,
    agg_type_and_priority,
)

BENCHMARKS_DIR.mkdir(parents=True, exist_ok=True)


def extract_stage(plan: dict) -> str:
    if "inputStage" in plan:
        return f"{plan.get('stage')} -> {extract_stage(plan['inputStage'])}"
    return plan.get("stage", "UNKNOWN")


def measure_find(collection, query: dict, runs: int = 5) -> dict:
    # Ambil executionStats dari explain()
    explain = collection.find(query).explain()
    stats = explain["executionStats"]
    stage = extract_stage(explain["queryPlanner"]["winningPlan"])

    # Rata-rata waktu eksekusi klien (ms) dari beberapa kali run
    times = []
    for _ in range(runs):
        t0 = time.perf_counter()
        _ = list(collection.find(query))
        times.append((time.perf_counter() - t0) * 1000)

    return {
        "nReturned": stats["nReturned"],
        "totalDocsExamined": stats["totalDocsExamined"],
        "totalKeysExamined": stats["totalKeysExamined"],
        "explainTimeMs": stats["executionTimeMillis"],
        "avgClientTimeMs": round(sum(times) / len(times), 2),
        "planStage": stage,
    }


def run_benchmarks():
    db = get_db()
    col_indexed = db[MONGO_COLLECTION]

    # --- 1. EKSPERIMEN INDEKS (NO INDEX vs INDEXED) ---
    print("[1/4] Menyiapkan klon koleksi tanpa indeks (tickets_no_index)...")
    col_no_idx_name = "tickets_no_index"
    db.drop_collection(col_no_idx_name)
    col_indexed.aggregate([{"$out": col_no_idx_name}])
    col_no_idx = db[col_no_idx_name]

    test_queries = {
        "Q1_Filter_Kombinasi_Klasifikasi": {
            "classification.language": "en",
            "classification.priority": "high",
            "classification.type": "Incident",
        },
        "Q2_Filter_Multikey_Tag": {
            "tags": "Security",
        },
        "Q3_Kombinasi_Klasifikasi_dan_Tag": {
            "classification.language": "de",
            "classification.priority": "high",
            "tags": "Technical",
        },
        "Q4_Filter_Nilai_Kosong_Subject": {
            "classification.language": "en",
            "ticket_content.subject": None,
        },
    }

    print("[2/4] Menjalankan benchmark No-Index vs Indexed...")
    index_results = []
    for qname, query in test_queries.items():
        res_no = measure_find(col_no_idx, query)
        res_idx = measure_find(col_indexed, query)
        index_results.append({
            "query_name": qname,
            "no_index": res_no,
            "with_index": res_idx,
        })
        print(
            f"  {qname}: No-Idx={res_no['explainTimeMs']}ms ({res_no['totalDocsExamined']} docs) "
            f"vs Idx={res_idx['explainTimeMs']}ms ({res_idx['totalDocsExamined']} docs)"
        )

    # --- 2. EKSPERIMEN DESAIN DOKUMEN (EMBEDDED vs REFERENCED TAGS) ---
    print("[3/4] Menjalankan benchmark Embedded Tags vs Referenced Tags ($lookup)...")
    col_ref_tickets = db["tickets_ref_bench"]
    col_ref_tags = db["tags_ref_bench"]
    db.drop_collection("tickets_ref_bench")
    db.drop_collection("tags_ref_bench")

    # Bangun koleksi referensi dari dataset yang sama
    all_tags = col_indexed.distinct("tags")
    tag_map = {t: i + 1 for i, t in enumerate(all_tags)}
    col_ref_tags.insert_many([{"_id": tid, "name": name} for name, tid in tag_map.items()])

    ref_docs = []
    for doc in col_indexed.find({}, {"source_metadata.source_row_id": 1, "classification": 1, "tags": 1}):
        ref_docs.append({
            "source_row_id": doc["source_metadata"]["source_row_id"],
            "classification": doc["classification"],
            "tag_ids": [tag_map[t] for t in doc["tags"]],
        })
    col_ref_tickets.insert_many(ref_docs)
    col_ref_tickets.create_index("tag_ids")

    # Ukur: Ambil 500 tiket dengan tag 'Security' beserta seluruh nama tag-nya
    target_tag = "Security"
    t0 = time.perf_counter()
    emb_res = list(col_indexed.find({"tags": target_tag}, {"tags": 1, "classification": 1}).limit(500))
    emb_ms = round((time.perf_counter() - t0) * 1000, 2)

    target_tid = tag_map.get(target_tag, 1)
    t0 = time.perf_counter()
    ref_res = list(col_ref_tickets.aggregate([
        {"$match": {"tag_ids": target_tid}},
        {"$limit": 500},
        {
            "$lookup": {
                "from": "tags_ref_bench",
                "localField": "tag_ids",
                "foreignField": "_id",
                "as": "resolved_tags",
            }
        },
    ]))
    ref_ms = round((time.perf_counter() - t0) * 1000, 2)

    design_comparison = {
        "scenario": f"Ambil 500 tiket dengan tag '{target_tag}' beserta seluruh daftar tag-nya",
        "embedded_array_ms": emb_ms,
        "embedded_returned": len(emb_res),
        "referenced_lookup_ms": ref_ms,
        "referenced_returned": len(ref_res),
    }
    print(f"  Embedded: {emb_ms}ms vs Referenced ($lookup): {ref_ms}ms")

    # --- 3. PENGUJIAN FUNGSIONAL (VALIDASI SKEMA & NILAI KOSONG) ---
    print("[4/4] Menjalankan pengujian fungsional & 4 kueri agregasi...")
    validation_tests = []
    invalid_cases = [
        (
            "Test_Body_Kosong",
            {
                "source_metadata": {"source_dataset": "test", "source_file": "test", "source_row_id": 999999, "imported_at": None},
                "ticket_content": {"subject": "Test", "body": "", "answer": None},
                "classification": {"type": "Incident", "queue": "IT Support", "priority": "high", "language": "en"},
                "version": 52,
                "tags": ["Test"],
            },
        ),
        (
            "Test_Priority_Tidak_Valid",
            {
                "source_metadata": {"source_dataset": "test", "source_file": "test", "source_row_id": 999998, "imported_at": None},
                "ticket_content": {"subject": "Test", "body": "Isi pesan valid", "answer": None},
                "classification": {"type": "Incident", "queue": "IT Support", "priority": "super_urgent", "language": "en"},
                "version": 52,
                "tags": ["Test"],
            },
        ),
    ]
    for tname, bad_doc in invalid_cases:
        try:
            col_indexed.insert_one(bad_doc)
            validation_tests.append({"test": tname, "rejected_by_mongodb": False, "error_code": None})
        except WriteError as e:
            validation_tests.append({"test": tname, "rejected_by_mongodb": True, "error_code": e.code})

    null_checks = {
        "subject_null_count": col_indexed.count_documents({"ticket_content.subject": None}),
        "answer_null_count": col_indexed.count_documents({"ticket_content.answer": None}),
    }

    # --- 4. EKSEKUSI 4 AGREGASI WAJIB ---
    aggregations = {
        "agg_1_type_and_priority": agg_type_and_priority(col_indexed),
        "agg_2_language_and_queue": agg_language_and_queue(col_indexed),
        "agg_3_top_15_tags": agg_top_tags(col_indexed, top_n=15),
        "agg_4_completeness_by_language": agg_null_completeness_by_language(col_indexed),
    }

    # Bersihkan koleksi sementara
    db.drop_collection(col_no_idx_name)
    db.drop_collection("tickets_ref_bench")
    db.drop_collection("tags_ref_bench")

    # Simpan seluruh output ke JSON & CSV
    full_report = {
        "index_benchmark": index_results,
        "design_benchmark_embedded_vs_referenced": design_comparison,
        "functional_tests": {
            "schema_validation_rejection": validation_tests,
            "null_handling_verification": null_checks,
        },
        "aggregations": aggregations,
    }

    out_json = BENCHMARKS_DIR / "benchmark_and_aggregations.json"
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(full_report, f, indent=2, ensure_ascii=False)

    out_csv = BENCHMARKS_DIR / "benchmark_index_table.csv"
    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "Query", "nReturned",
            "NoIdx_DocsExamined", "NoIdx_TimeMs", "NoIdx_Stage",
            "Idx_DocsExamined", "Idx_KeysExamined", "Idx_TimeMs", "Idx_Stage",
        ])
        for row in index_results:
            ni, wi = row["no_index"], row["with_index"]
            writer.writerow([
                row["query_name"], wi["nReturned"],
                ni["totalDocsExamined"], ni["explainTimeMs"], ni["planStage"],
                wi["totalDocsExamined"], wi["totalKeysExamined"], wi["explainTimeMs"], wi["planStage"],
            ])

    print(f"\n[SELESAI] Laporan benchmark & agregasi disimpan ke:\n  - {out_json}\n  - {out_csv}")


if __name__ == "__main__":
    run_benchmarks()

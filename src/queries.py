from datetime import datetime, timezone
from bson import ObjectId
from pymongo.collection import Collection


def build_filter_query(
    language: str | None = None,
    priority: str | None = None,
    ticket_type: str | None = None,
    queue: str | None = None,
    tag: str | None = None,
    keyword: str | None = None,
    subject_status: str = "Semua",
) -> dict:
    query = {}
    if language and language != "Semua":
        query["classification.language"] = language
    if priority and priority != "Semua":
        query["classification.priority"] = priority
    if ticket_type and ticket_type != "Semua":
        query["classification.type"] = ticket_type
    if queue and queue != "Semua":
        query["classification.queue"] = queue
    if tag and tag.strip():
        query["tags"] = tag.strip()
    if keyword and keyword.strip():
        query["$text"] = {"$search": keyword.strip()}
    if subject_status == "Kosong (null)":
        query["ticket_content.subject"] = None
    elif subject_status == "Terisi":
        query["ticket_content.subject"] = {"$ne": None}
    return query


def search_tickets(collection: Collection, query: dict, limit: int = 50, skip: int = 0) -> tuple[list, int]:
    total = collection.count_documents(query)
    cursor = collection.find(query).skip(skip).limit(limit)
    return list(cursor), total


def create_ticket(collection: Collection, payload: dict):
    # Ambil source_row_id tertinggi + 1 agar tetap stabil & unik
    last_doc = collection.find_one(sort=[("source_metadata.source_row_id", -1)])
    next_row_id = (last_doc["source_metadata"]["source_row_id"] + 1) if last_doc else 1

    doc = {
        "source_metadata": {
            "source_dataset": "manual_app_entry",
            "source_file": "app_ui",
            "source_row_id": next_row_id,
            "imported_at": datetime.now(timezone.utc),
            "pii_masked": False,
        },
        "ticket_content": {
            "subject": payload.get("subject") or None,
            "body": payload.get("body", ""),
            "answer": payload.get("answer") or None,
        },
        "classification": {
            "type": payload.get("type"),
            "queue": payload.get("queue"),
            "priority": payload.get("priority"),
            "language": payload.get("language"),
        },
        "version": int(payload.get("version", 52)),
        "tags": payload.get("tags", []),
    }
    return collection.insert_one(doc)


def update_ticket(collection: Collection, doc_id: str, updates: dict):
    return collection.update_one({"_id": ObjectId(doc_id)}, {"$set": updates})


def delete_ticket(collection: Collection, doc_id: str):
    return collection.delete_one({"_id": ObjectId(doc_id)})


# --- 4 KUERI AGREGASI WAJIB ---

def agg_type_and_priority(collection: Collection) -> list[dict]:
    """Agregasi 1: Distribusi jumlah tiket berdasarkan tipe dan prioritas."""
    pipeline = [
        {
            "$group": {
                "_id": {
                    "type": "$classification.type",
                    "priority": "$classification.priority",
                },
                "total_tickets": {"$sum": 1},
            }
        },
        {"$sort": {"_id.type": 1, "total_tickets": -1}},
        {
            "$project": {
                "_id": 0,
                "type": "$_id.type",
                "priority": "$_id.priority",
                "total_tickets": 1,
            }
        },
    ]
    return list(collection.aggregate(pipeline))


def agg_language_and_queue(collection: Collection) -> list[dict]:
    """Agregasi 2: Distribusi jumlah tiket berdasarkan bahasa dan antrean (queue)."""
    pipeline = [
        {
            "$group": {
                "_id": {
                    "language": "$classification.language",
                    "queue": "$classification.queue",
                },
                "total_tickets": {"$sum": 1},
            }
        },
        {"$sort": {"total_tickets": -1}},
        {
            "$project": {
                "_id": 0,
                "language": "$_id.language",
                "queue": "$_id.queue",
                "total_tickets": 1,
            }
        },
    ]
    return list(collection.aggregate(pipeline))


def agg_top_tags(collection: Collection, top_n: int = 15) -> list[dict]:
    """Agregasi 3: Distribusi tag terbanyak menggunakan $unwind."""
    pipeline = [
        {"$unwind": "$tags"},
        {"$group": {"_id": "$tags", "total_tickets": {"$sum": 1}}},
        {"$sort": {"total_tickets": -1}},
        {"$limit": top_n},
        {"$project": {"_id": 0, "tag": "$_id", "total_tickets": 1}},
    ]
    return list(collection.aggregate(pipeline))


def agg_null_completeness_by_language(collection: Collection) -> list[dict]:
    """Agregasi 4: Analisis kelengkapan field opsional (subject & answer kosong) per bahasa."""
    pipeline = [
        {
            "$group": {
                "_id": "$classification.language",
                "total_tickets": {"$sum": 1},
                "null_subject_count": {
                    "$sum": {"$cond": [{"$eq": ["$ticket_content.subject", None]}, 1, 0]}
                },
                "null_answer_count": {
                    "$sum": {"$cond": [{"$eq": ["$ticket_content.answer", None]}, 1, 0]}
                },
                "avg_tags_per_ticket": {"$avg": {"$size": "$tags"}},
            }
        },
        {
            "$project": {
                "_id": 0,
                "language": "$_id",
                "total_tickets": 1,
                "null_subject_count": 1,
                "null_subject_pct": {
                    "$round": [{"$multiply": [{"$divide": ["$null_subject_count", "$total_tickets"]}, 100]}, 2]
                },
                "null_answer_count": 1,
                "avg_tags_per_ticket": {"$round": ["$avg_tags_per_ticket", 2]},
            }
        },
        {"$sort": {"total_tickets": -1}},
    ]
    return list(collection.aggregate(pipeline))

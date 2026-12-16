from pymongo import ASCENDING, TEXT
from pymongo.database import Database

TICKET_JSON_SCHEMA = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": [
            "source_metadata",
            "ticket_content",
            "classification",
            "version",
            "tags",
        ],
        "properties": {
            "source_metadata": {
                "bsonType": "object",
                "required": ["source_dataset", "source_file", "source_row_id", "imported_at"],
                "properties": {
                    "source_dataset": {"bsonType": "string"},
                    "source_file": {"bsonType": "string"},
                    "source_row_id": {"bsonType": "int", "minimum": 1},
                    "imported_at": {"bsonType": "date"},
                    "pii_masked": {"bsonType": "bool"},
                },
            },
            "ticket_content": {
                "bsonType": "object",
                "required": ["body"],
                "properties": {
                    "subject": {"bsonType": ["string", "null"]},
                    "body": {"bsonType": "string", "minLength": 1},
                    "answer": {"bsonType": ["string", "null"]},
                },
            },
            "classification": {
                "bsonType": "object",
                "required": ["type", "queue", "priority", "language"],
                "properties": {
                    "type": {"enum": ["Incident", "Request", "Problem", "Change"]},
                    "queue": {"bsonType": "string", "minLength": 1},
                    "priority": {"enum": ["low", "medium", "high"]},
                    "language": {"enum": ["en", "de"]},
                },
            },
            "version": {"bsonType": "int"},
            "tags": {
                "bsonType": "array",
                "minItems": 1,
                "items": {"bsonType": "string", "minLength": 1},
            },
        },
    }
}


def setup_collection(db: Database, collection_name: str, drop_existing: bool = False):
    if drop_existing and collection_name in db.list_collection_names():
        db.drop_collection(collection_name)

    if collection_name not in db.list_collection_names():
        db.create_collection(
            collection_name,
            validator=TICKET_JSON_SCHEMA,
            validationLevel="strict",
            validationAction="error",
        )
    else:
        db.command({
            "collMod": collection_name,
            "validator": TICKET_JSON_SCHEMA,
            "validationLevel": "strict",
            "validationAction": "error",
        })
    return db[collection_name]


def create_indexes(collection):
    # 1. Unique index untuk mencegah duplikasi impor berdasarkan nomor baris sumber
    collection.create_index(
        [("source_metadata.source_row_id", ASCENDING)],
        unique=True,
        name="idx_unique_source_row_id",
    )
    # 2. Compound index untuk filter kombinasi yang paling sering dipakai petugas
    collection.create_index(
        [
            ("classification.language", ASCENDING),
            ("classification.priority", ASCENDING),
            ("classification.type", ASCENDING),
            ("classification.queue", ASCENDING),
        ],
        name="idx_compound_classification",
    )
    # 3. Multikey index untuk pencarian & agregasi berbasis tag
    collection.create_index([("tags", ASCENDING)], name="idx_multikey_tags")
    # 4. Text index untuk pencarian kata kunci pada subject dan body
    collection.create_index(
        [("ticket_content.subject", TEXT), ("ticket_content.body", TEXT)],
        default_language="none",
        name="idx_text_subject_body",
    )

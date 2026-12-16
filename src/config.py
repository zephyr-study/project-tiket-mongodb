import os
from pathlib import Path
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv()

MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017/")
MONGO_DB = os.getenv("MONGO_DB", "support_tickets_db")
MONGO_COLLECTION = os.getenv("MONGO_COLLECTION", "tickets")
SOURCE_CSV = Path(os.getenv("SOURCE_CSV", "data/raw/aa_dataset-tickets-multi-lang-5-2-50-version.csv"))

SOURCE_DATASET_ID = "tobiasbueck/multilingual-customer-support-tickets:v10"
SOURCE_DATASET_URL = "https://www.kaggle.com/datasets/tobiasbueck/multilingual-customer-support-tickets/versions/10"

LOGS_DIR = Path("outputs/logs")
SAMPLES_DIR = Path("data/samples")
BENCHMARKS_DIR = Path("outputs/benchmarks")


def get_db():
    client = MongoClient(MONGO_URI)
    return client[MONGO_DB]

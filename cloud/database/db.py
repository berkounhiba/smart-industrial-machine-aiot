import sqlite3
from pathlib import Path

BASE = Path(__file__).parent
DB_PATH = BASE / "cloud.db"
SCHEMA = BASE / "init.sql"


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    conn.commit()
    conn.close()
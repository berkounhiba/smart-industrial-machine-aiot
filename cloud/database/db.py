import sqlite3
from pathlib import Path, PureWindowsPath

DATABASE_DIR = Path(__file__).resolve().parent
CLOUD_DIR = DATABASE_DIR.parent
DB_PATH = CLOUD_DIR / "cloud.db"
MODELS_DIR = CLOUD_DIR / "models"
SCHEMA = DATABASE_DIR / "init.sql"

# Columns added after the first schema: name -> SQL type.
MODEL_VERSIONS_MIGRATIONS = {"threshold": "REAL", "pr_auc": "REAL"}
PREDICTIONS_MIGRATIONS = {"source": "TEXT"}


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _relative_model_path(stored):
    """Path of a model file relative to MODELS_DIR, from what the database holds.

    Older rows hold an absolute path from another machine, such as
    C:\\Users\\x\\...\\cloud\\models\\v1\\model_v1.joblib: keep the part after models/.
    """
    parts = PureWindowsPath(stored).parts
    if "models" in parts:
        parts = parts[len(parts) - parts[::-1].index("models"):]
    return Path(*parts).as_posix()


def migrate(conn):
    for table, migrations in (("model_versions", MODEL_VERSIONS_MIGRATIONS),
                              ("predictions", PREDICTIONS_MIGRATIONS)):
        columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        for name, sql_type in migrations.items():
            if name not in columns:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {sql_type}")

    for row in conn.execute("SELECT id, file_path FROM model_versions").fetchall():
        relative = _relative_model_path(row["file_path"])
        if relative != row["file_path"]:
            conn.execute("UPDATE model_versions SET file_path = ? WHERE id = ?", (relative, row["id"]))


def init_db():
    conn = get_db()
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    migrate(conn)
    conn.commit()
    conn.close()

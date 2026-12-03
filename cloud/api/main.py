import sqlite3
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from database.db import get_db, init_db

import shutil
from pathlib import Path
from fastapi import UploadFile, File, Form

DB_PATH = "cloud.db"
app = FastAPI(title="Cloud - Smart Industrial Maintenance")
MODELS_DIR = Path(__file__).resolve().parent.parent / "models"
MODELS_DIR.mkdir(exist_ok=True)


def get_db():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row   # lets us read rows like dictionaries
    return db


def init_db():
    db = get_db()
    db.executescript("""
    CREATE TABLE IF NOT EXISTS measurements (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        received_at TEXT DEFAULT CURRENT_TIMESTAMP,
        device_ts_ms INTEGER,
        air_temperature_K REAL,
        process_temperature_K REAL,
        rotational_speed_rpm REAL,
        torque_Nm REAL,
        tool_wear_min REAL,
        machine_running INTEGER
    );

    CREATE TABLE IF NOT EXISTS predictions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        measurement_id INTEGER REFERENCES measurements(id),
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        label INTEGER,            -- 0 = normal, 1 = anomaly / failure risk
        risk REAL,                -- probability between 0 and 1
        model_version TEXT
    );

    CREATE TABLE IF NOT EXISTS model_versions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        version TEXT UNIQUE,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        file_path TEXT,
        accuracy REAL,
        f1 REAL,
        is_active INTEGER DEFAULT 0
    );
    """)
    db.commit()
    db.close()


init_db()


class Measurement(BaseModel):
    timestamp_ms: int
    air_temperature_K: float
    process_temperature_K: float
    rotational_speed_rpm: float
    torque_Nm: float
    tool_wear_min: float
    machine_running: bool
    # added by the Fog after running its model (optional)
    prediction: Optional[int] = None
    risk: Optional[float] = None
    model_version: Optional[str] = None


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/api/mesures")
def receive_measurement(m: Measurement):
    db = get_db()
    cur = db.execute(
        """INSERT INTO measurements
           (device_ts_ms, air_temperature_K, process_temperature_K,
            rotational_speed_rpm, torque_Nm, tool_wear_min, machine_running)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (m.timestamp_ms, m.air_temperature_K, m.process_temperature_K,
         m.rotational_speed_rpm, m.torque_Nm, m.tool_wear_min,
         int(m.machine_running)),
    )
    measurement_id = cur.lastrowid
    if m.prediction is not None:
        db.execute(
            """INSERT INTO predictions (measurement_id, label, risk, model_version)
               VALUES (?, ?, ?, ?)""",
            (measurement_id, m.prediction, m.risk, m.model_version),
        )
    db.commit()
    db.close()
    return {"ok": True, "id": measurement_id}


@app.get("/api/mesures")
def list_measurements(limit: int = 100):
    db = get_db()
    rows = db.execute(
        "SELECT * FROM measurements ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    db.close()
    return [dict(r) for r in rows]


@app.get("/api/predictions")
def list_predictions(limit: int = 100):
    db = get_db()
    rows = db.execute(
        "SELECT * FROM predictions ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    db.close()
    return [dict(r) for r in rows]


@app.get("/api/modele/latest")
def latest_model():
    db = get_db()
    row = db.execute(
        "SELECT * FROM model_versions WHERE is_active = 1 ORDER BY id DESC LIMIT 1"
    ).fetchone()
    db.close()
    if row is None:
        raise HTTPException(status_code=404, detail="No active model yet")
    return FileResponse(row["file_path"], headers={"X-Model-Version": row["version"]})

@app.post("/api/modeles")
def register_model(
    version: str = Form(...),
    accuracy: float = Form(...),
    f1: float = Form(...),
    activate: bool = Form(False),
    file: UploadFile = File(...),
):
    """Register a new model version (called by the training step)."""
    folder = MODELS_DIR / version
    folder.mkdir(exist_ok=True)
    dest = folder / file.filename
    with open(dest, "wb") as out:
        shutil.copyfileobj(file.file, out)

    db = get_db()
    try:
        db.execute(
            "INSERT INTO model_versions (version, file_path, accuracy, f1, is_active) "
            "VALUES (?, ?, ?, ?, 0)",
            (version, str(dest), accuracy, f1),
        )
        if activate:
            db.execute("UPDATE model_versions SET is_active = 0")
            db.execute("UPDATE model_versions SET is_active = 1 WHERE version = ?", (version,))
        db.commit()
    except sqlite3.IntegrityError:
        db.close()
        raise HTTPException(status_code=409, detail=f"Version {version} already exists")
    db.close()
    return {"ok": True, "version": version, "active": activate}


@app.get("/api/modeles")
def list_models():
    """History of all model versions."""
    db = get_db()
    rows = db.execute("SELECT * FROM model_versions ORDER BY id DESC").fetchall()
    db.close()
    return [dict(r) for r in rows]


@app.post("/api/modeles/{version}/activate")
def activate_model(version: str):
    """Make a version the active one (also used for rollback)."""
    db = get_db()
    row = db.execute("SELECT id FROM model_versions WHERE version = ?", (version,)).fetchone()
    if row is None:
        db.close()
        raise HTTPException(status_code=404, detail="Unknown version")
    db.execute("UPDATE model_versions SET is_active = 0")
    db.execute("UPDATE model_versions SET is_active = 1 WHERE version = ?", (version,))
    db.commit()
    db.close()
    return {"ok": True, "active": version}

@app.get("/api/retrain/status")
def retrain_status(threshold: int = 500):
    """Tells whether enough new data has arrived since the last model."""
    db = get_db()
    last = db.execute(
        "SELECT created_at FROM model_versions ORDER BY id DESC LIMIT 1"
    ).fetchone()
    if last:
        n = db.execute(
            "SELECT COUNT(*) FROM measurements WHERE received_at > ?",
            (last["created_at"],),
        ).fetchone()[0]
    else:
        n = db.execute("SELECT COUNT(*) FROM measurements").fetchone()[0]
    db.close()
    return {"new_measurements": n, "threshold": threshold, "should_retrain": n >= threshold}
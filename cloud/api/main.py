import re
import shutil
import sqlite3
import sys
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

# Make cloud/ importable whatever folder uvicorn is started from.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from database.db import MODELS_DIR, get_db, init_db  # noqa: E402

VERSION_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,49}$")

app = FastAPI(title="Cloud - Smart Industrial Maintenance")
MODELS_DIR.mkdir(exist_ok=True)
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
    try:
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
    finally:
        db.close()
    return {"ok": True, "id": measurement_id}


@app.get("/api/mesures")
def list_measurements(limit: int = 100):
    db = get_db()
    try:
        rows = db.execute(
            "SELECT * FROM measurements ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    finally:
        db.close()
    return [dict(r) for r in rows]


@app.get("/api/predictions")
def list_predictions(limit: int = 100):
    db = get_db()
    try:
        rows = db.execute(
            "SELECT * FROM predictions ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    finally:
        db.close()
    return [dict(r) for r in rows]


@app.get("/api/modele/latest")
def latest_model():
    """File of the active model. Its decision threshold is in the X-Model-Threshold header."""
    db = get_db()
    try:
        row = db.execute(
            "SELECT * FROM model_versions WHERE is_active = 1 ORDER BY id DESC LIMIT 1"
        ).fetchone()
    finally:
        db.close()
    if row is None:
        raise HTTPException(status_code=404, detail="No active model yet")

    path = (MODELS_DIR / row["file_path"]).resolve()
    if MODELS_DIR.resolve() not in path.parents or not path.is_file():
        raise HTTPException(status_code=500, detail=f"Model file missing for {row['version']}")

    headers = {"X-Model-Version": row["version"]}
    if row["threshold"] is not None:
        headers["X-Model-Threshold"] = repr(row["threshold"])
    if row["pr_auc"] is not None:
        headers["X-Model-PR-AUC"] = repr(row["pr_auc"])
    return FileResponse(path, filename=path.name, headers=headers)


@app.post("/api/modeles")
def register_model(
    version: str = Form(...),
    accuracy: float = Form(...),
    f1: float = Form(...),
    threshold: Optional[float] = Form(None),
    pr_auc: Optional[float] = Form(None),
    activate: bool = Form(False),
    file: UploadFile = File(...),
):
    """Register a new model version (called by retrain.py)."""
    if not VERSION_PATTERN.match(version):
        raise HTTPException(status_code=422, detail="Invalid version name")
    if threshold is not None and not 0 <= threshold <= 1:
        raise HTTPException(status_code=422, detail="threshold must be between 0 and 1")

    db = get_db()
    try:
        # Check before writing, so an existing model file is never overwritten.
        if db.execute("SELECT 1 FROM model_versions WHERE version = ?", (version,)).fetchone():
            raise HTTPException(status_code=409, detail=f"Version {version} already exists")

        relative = f"{version}/model_{version}.joblib"
        dest = MODELS_DIR / relative
        dest.parent.mkdir(exist_ok=True)
        with open(dest, "wb") as out:
            shutil.copyfileobj(file.file, out)

        try:
            db.execute(
                "INSERT INTO model_versions (version, file_path, accuracy, f1, threshold, pr_auc, is_active) "
                "VALUES (?, ?, ?, ?, ?, ?, 0)",
                (version, relative, accuracy, f1, threshold, pr_auc),
            )
            if activate:
                db.execute("UPDATE model_versions SET is_active = 0")
                db.execute("UPDATE model_versions SET is_active = 1 WHERE version = ?", (version,))
            db.commit()
        except sqlite3.IntegrityError:
            dest.unlink(missing_ok=True)
            raise HTTPException(status_code=409, detail=f"Version {version} already exists")
    finally:
        db.close()
    return {"ok": True, "version": version, "active": activate}


@app.get("/api/modeles")
def list_models():
    """History of all model versions."""
    db = get_db()
    try:
        rows = db.execute("SELECT * FROM model_versions ORDER BY id DESC").fetchall()
    finally:
        db.close()
    return [dict(r) for r in rows]


@app.post("/api/modeles/{version}/activate")
def activate_model(version: str):
    """Make a version the active one (also used for rollback)."""
    db = get_db()
    try:
        row = db.execute("SELECT id FROM model_versions WHERE version = ?", (version,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Unknown version")
        db.execute("UPDATE model_versions SET is_active = 0")
        db.execute("UPDATE model_versions SET is_active = 1 WHERE version = ?", (version,))
        db.commit()
    finally:
        db.close()
    return {"ok": True, "active": version}


@app.get("/api/retrain/status")
def retrain_status(threshold: int = 500):
    """Tells whether enough new data has arrived since the last model."""
    db = get_db()
    try:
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
    finally:
        db.close()
    return {"new_measurements": n, "threshold": threshold, "should_retrain": n >= threshold}

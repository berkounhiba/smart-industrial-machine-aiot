import math
import re
import shutil
import sqlite3
import sys
import threading
import time
from pathlib import Path
from typing import Optional

import joblib
import pandas as pd
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

# Make cloud/ importable whatever folder uvicorn is started from.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from database.db import MODELS_DIR, get_db, init_db  # noqa: E402

VERSION_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,49}$")

app = FastAPI(title="Cloud - Smart Industrial Maintenance")
MODELS_DIR.mkdir(exist_ok=True)
init_db()


class Measurement(BaseModel):
    timestamp_ms: int = Field(ge=0, le=2**63 - 1)  # a larger value does not fit in SQLite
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


class ActiveModel:
    """The active model of model_versions, loaded once and reloaded when the active version changes.

    The file is an artifact written by retrain.py: a dict with the pipeline
    (StandardScaler + Random Forest), its decision threshold and the order of the inputs.
    """

    def __init__(self):
        self.lock = threading.Lock()
        self.version = None
        self.artifact = None

    def get(self):
        """(version, artifact) of the active model. Raises HTTPException if there is none."""
        db = get_db()
        try:
            row = db.execute(
                "SELECT version, file_path FROM model_versions WHERE is_active = 1 ORDER BY id DESC LIMIT 1"
            ).fetchone()
        finally:
            db.close()
        if row is None:
            raise HTTPException(status_code=503, detail="No active model yet")

        with self.lock:
            if row["version"] != self.version:
                path = (MODELS_DIR / row["file_path"]).resolve()
                if MODELS_DIR.resolve() not in path.parents or not path.is_file():
                    raise HTTPException(status_code=500, detail=f"Model file missing for {row['version']}")
                artifact = joblib.load(path)  # a pickle: only files registered through this API
                if not isinstance(artifact, dict) or not {"pipeline", "threshold", "features",
                                                          "measurement_fields"} <= set(artifact):
                    raise HTTPException(
                        status_code=500,
                        detail=f"Model {row['version']} has no threshold: retrain it with retrain.py")
                # One measurement at a time: a single thread is faster than n_jobs=-1
                if "model__n_jobs" in artifact["pipeline"].get_params():
                    artifact["pipeline"].set_params(model__n_jobs=1)
                self.version, self.artifact = row["version"], artifact
            return self.version, self.artifact


active_model = ActiveModel()
try:
    active_model.get()  # load it now, so the first /api/predict is not slowed by the loading
except Exception:
    pass  # no usable active model yet: /api/predict will give the reason


def store_measurement(db, m, label=None, risk=None, model_version=None, source=None):
    """Insert a measurement, and its prediction if there is one. Returns the measurement id."""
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
    if label is not None:
        db.execute(
            """INSERT INTO predictions (measurement_id, label, risk, model_version, source)
               VALUES (?, ?, ?, ?, ?)""",
            (measurement_id, label, risk, model_version, source),
        )
    return measurement_id


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/api/mesures")
def receive_measurement(m: Measurement):
    """Store a measurement and, if the Fog sent one, its prediction (scenario S2)."""
    db = get_db()
    try:
        source = "fog" if m.prediction is not None else None
        measurement_id = store_measurement(db, m, m.prediction, m.risk, m.model_version, source)
        db.commit()
    finally:
        db.close()
    return {"ok": True, "id": measurement_id}


@app.post("/api/predict")
def predict(m: Measurement, store: bool = True):
    """Run the active model on one measurement in the Cloud (scenario S1, all-Cloud).

    Same decision as the Fog: failure risk if predict_proba >= the model's threshold,
    and no prediction when the machine is stopped (0 rpm is outside the training data).
    With store=true (default), the measurement and the prediction are saved, with source "cloud".
    The prediction, risk and model_version fields of the request body are ignored.
    """
    received_ms = int(time.time() * 1000)
    values = [m.air_temperature_K, m.process_temperature_K, m.rotational_speed_rpm,
              m.torque_Nm, m.tool_wear_min]
    if not all(math.isfinite(v) for v in values):
        raise HTTPException(status_code=422, detail="Sensor values must be finite numbers")

    version = threshold = label = risk = inference_ms = None
    if m.machine_running:
        version, artifact = active_model.get()
        x = pd.DataFrame([[getattr(m, f) for f in artifact["measurement_fields"]]],
                         columns=artifact["features"])
        t0 = time.perf_counter()
        risk = float(artifact["pipeline"].predict_proba(x)[0, 1])
        inference_ms = round((time.perf_counter() - t0) * 1000, 2)
        threshold = float(artifact["threshold"])
        label = int(risk >= threshold)

    measurement_id = None
    if store:
        db = get_db()
        try:
            measurement_id = store_measurement(db, m, label, risk, version, "cloud")
            db.commit()
        finally:
            db.close()

    return {
        "id": measurement_id,
        "timestamp_ms": m.timestamp_ms,
        "prediction": label,
        "risk": None if risk is None else round(risk, 4),
        "threshold": threshold,
        "model_version": version,
        "cloud_received_ms": received_ms,
        "inference_ms": inference_ms,
    }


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

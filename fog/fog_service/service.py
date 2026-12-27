"""Fog inference service (Edge -> Fog -> Cloud).

1. Receives the Edge measurements from the local Mosquitto broker
   (Node-RED relays them there from HiveMQ).
2. Runs the active Cloud model on each one: StandardScaler + Random Forest,
   failure if predict_proba >= threshold (model v2: threshold 0.083).
3. Publishes the result on MQTT (topic MQTT_TOPIC_OUT).
4. Sends the measurement and its prediction to the Cloud REST API
   (POST /api/mesures). Measurements are first written to a SQLite buffer and
   only deleted once the Cloud has accepted them: a Cloud or network outage
   loses nothing, and they are sent in order when it comes back.

The model is downloaded from the Cloud (GET /api/modele/latest) and cached on
disk, so the service still works if the Cloud is down when it starts. Every
MODEL_CHECK_S seconds it asks the Cloud which model is active and downloads it
if it changed (new version after retraining, or rollback).

Configuration by environment variables (defaults: everything on this PC):
  MQTT_HOST, MQTT_PORT          broker (localhost, 1883)
  MQTT_USERNAME, MQTT_PASSWORD  optional, for a broker with authentication
  MQTT_TOPIC_IN                 m2i2a/equipe11/edge/capteurs
  MQTT_TOPIC_OUT                m2i2a/equipe11/fog/resultats
  CLOUD_URL                     http://127.0.0.1:8000
  DATA_DIR                      ./data (model cache and buffer)
  MODEL_CHECK_S                 300
  BUFFER_MAX                    100000 (beyond it, the oldest measurements are dropped)

Run: python service.py (or the "fog" service of docker-compose.yml).
"""
import io
import json
import logging
import math
import os
import signal
import sqlite3
import threading
import time
from pathlib import Path

import joblib
import pandas as pd
import paho.mqtt.client as mqtt
import requests
import sklearn

MQTT_HOST = os.environ.get("MQTT_HOST", "localhost")
MQTT_PORT = int(os.environ.get("MQTT_PORT", "1883"))
MQTT_USERNAME = os.environ.get("MQTT_USERNAME")
MQTT_PASSWORD = os.environ.get("MQTT_PASSWORD")
MQTT_TOPIC_IN = os.environ.get("MQTT_TOPIC_IN", "m2i2a/equipe11/edge/capteurs")
MQTT_TOPIC_OUT = os.environ.get("MQTT_TOPIC_OUT", "m2i2a/equipe11/fog/resultats")
CLOUD_URL = os.environ.get("CLOUD_URL", "http://127.0.0.1:8000").rstrip("/")
DATA_DIR = Path(os.environ.get("DATA_DIR", Path(__file__).resolve().parent / "data"))
MODEL_CHECK_S = float(os.environ.get("MODEL_CHECK_S", "300"))
BUFFER_MAX = int(os.environ.get("BUFFER_MAX", "100000"))

RETRY_S = 5            # wait before trying the Cloud again after a failure
HTTP_TIMEOUT_S = 5
MODEL_TIMEOUT_S = 60   # the model file is about 6 MB

# Fields of the Edge JSON, in the order of the model inputs
MEASUREMENT_FIELDS = ["air_temperature_K", "process_temperature_K",
                      "rotational_speed_rpm", "torque_Nm", "tool_wear_min"]

# Below this value, timestamp_ms is millis() since the ESP32 started (NTP not
# synchronized yet), not a date: the reception time is used instead, as Node-RED does.
EPOCH_MS_MIN = 1e12

log = logging.getLogger("fog")


def short_error(e):
    """Short text for a network error, for readable logs."""
    if isinstance(e, requests.Timeout):
        return "timeout"
    if isinstance(e, requests.ConnectionError):
        return "connection failed"
    return str(e)


# ================= MEASUREMENTS =================
def parse_measurement(raw, received_ms):
    """Edge JSON -> clean measurement dict. Raises ValueError if it is unusable."""
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("not a JSON object")
        measurement = {}
        for field in MEASUREMENT_FIELDS:
            value = float(data[field])
            if not math.isfinite(value):
                raise ValueError(f"{field} is not a finite number")
            measurement[field] = value
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise ValueError(f"invalid JSON ({e})") from None
    except KeyError as e:
        raise ValueError(f"missing field {e}") from None
    except TypeError as e:
        raise ValueError(str(e)) from None

    ts = data.get("timestamp_ms")
    valid_ts = isinstance(ts, (int, float)) and not isinstance(ts, bool) and ts > EPOCH_MS_MIN
    measurement["timestamp_ms"] = int(ts) if valid_ts else received_ms

    running = data.get("machine_running")
    measurement["machine_running"] = (bool(running) if isinstance(running, bool)
                                      else measurement["rotational_speed_rpm"] > 0)

    edge = data.get("edge_prediction")
    measurement["edge_prediction"] = edge if edge in (0, 1) and not isinstance(edge, bool) else None
    return measurement


# ================= MODEL =================
class ModelStore:
    """Active Cloud model, its local cache, and the prediction."""

    def __init__(self, data_dir):
        self.lock = threading.Lock()
        self.artifact = None
        self.version = None
        self.model_file = data_dir / "model.joblib"
        self.version_file = data_dir / "model_version.txt"

    @staticmethod
    def _check(artifact):
        needed = {"pipeline", "threshold", "features", "measurement_fields"}
        if not isinstance(artifact, dict) or not needed <= set(artifact):
            raise ValueError("unknown model format (dict with pipeline, threshold, features expected)")
        trained_with = artifact.get("versions", {}).get("scikit-learn")
        if trained_with and trained_with != sklearn.__version__:
            log.warning("Model trained with scikit-learn %s, this service runs %s",
                        trained_with, sklearn.__version__)
        # One measurement at a time: a single thread is faster than the default n_jobs=-1
        pipeline = artifact["pipeline"]
        if "model__n_jobs" in pipeline.get_params():
            pipeline.set_params(model__n_jobs=1)

    def _install(self, artifact, version):
        self._check(artifact)
        with self.lock:
            self.artifact, self.version = artifact, version
        log.info("Model %s loaded (threshold %.4f)", version, artifact["threshold"])

    def load_cache(self):
        if not self.model_file.is_file():
            return
        try:
            version = self.version_file.read_text(encoding="utf-8").strip()
            self._install(joblib.load(self.model_file), version)
        except Exception as e:
            log.warning("Cached model unusable (%s)", e)

    def refresh(self):
        """Download the Cloud's active model if it is not the one in use."""
        models = requests.get(f"{CLOUD_URL}/api/modeles", timeout=HTTP_TIMEOUT_S)
        models.raise_for_status()
        active = next((m["version"] for m in models.json() if m.get("is_active")), None)
        if active is None:
            log.warning("The Cloud has no active model")
            return
        if active == self.version:
            return

        r = requests.get(f"{CLOUD_URL}/api/modele/latest", timeout=MODEL_TIMEOUT_S)
        r.raise_for_status()
        # joblib files are pickles: only load models from your own Cloud
        artifact = joblib.load(io.BytesIO(r.content))
        version = r.headers.get("X-Model-Version") or str(artifact.get("version"))
        self._install(artifact, version)

        tmp = self.model_file.with_suffix(".tmp")
        tmp.write_bytes(r.content)
        os.replace(tmp, self.model_file)
        self.version_file.write_text(version, encoding="utf-8")

    def predict(self, measurement):
        """(label, risk, threshold, version, inference_ms), or None without a model."""
        with self.lock:
            artifact, version = self.artifact, self.version
        if artifact is None:
            return None
        x = pd.DataFrame([[measurement[f] for f in artifact["measurement_fields"]]],
                         columns=artifact["features"])
        t0 = time.perf_counter()
        risk = float(artifact["pipeline"].predict_proba(x)[0, 1])
        inference_ms = (time.perf_counter() - t0) * 1000
        threshold = float(artifact["threshold"])
        return int(risk >= threshold), risk, threshold, version, inference_ms


def refresh_model(models):
    try:
        models.refresh()
    except Exception as e:
        log.warning("Cannot get the model from the Cloud (%s); keeping %s",
                    short_error(e), models.version or "no model")


def model_loop(models, stop):
    """Keep the model in step with the Cloud's active one."""
    while not stop.wait(MODEL_CHECK_S):
        refresh_model(models)


# ================= BUFFER TOWARDS THE CLOUD =================
class Buffer:
    """SQLite queue: a measurement stays here until the Cloud has accepted it."""

    def __init__(self, path):
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS outbox "
                        "(id INTEGER PRIMARY KEY AUTOINCREMENT, body TEXT NOT NULL)")
        self.db.commit()

    def put(self, body):
        with self.lock:
            cur = self.db.execute("INSERT INTO outbox (body) VALUES (?)", (json.dumps(body),))
            dropped = self.db.execute("DELETE FROM outbox WHERE id <= ?",
                                      (cur.lastrowid - BUFFER_MAX,)).rowcount
            self.db.commit()
        if dropped:
            log.warning("Buffer full (%d): %d oldest measurements dropped", BUFFER_MAX, dropped)

    def oldest(self, n):
        with self.lock:
            rows = self.db.execute("SELECT id, body FROM outbox ORDER BY id LIMIT ?", (n,)).fetchall()
        return [(row_id, json.loads(body)) for row_id, body in rows]

    def delete(self, row_id):
        with self.lock:
            self.db.execute("DELETE FROM outbox WHERE id = ?", (row_id,))
            self.db.commit()

    def count(self):
        with self.lock:
            return self.db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]


def sender_loop(buffer, wake, stop):
    """Send the buffered measurements to the Cloud, oldest first."""
    outage = False
    while not stop.is_set():
        rows = buffer.oldest(50)
        if not rows:
            wake.wait(timeout=RETRY_S)
            wake.clear()
            continue

        for row_id, body in rows:
            try:
                r = requests.post(f"{CLOUD_URL}/api/mesures", json=body, timeout=HTTP_TIMEOUT_S)
            except requests.RequestException as e:
                r, error = None, short_error(e)
            else:
                error = None if r.ok or 400 <= r.status_code < 500 else f"HTTP {r.status_code}"

            if error is not None:
                if not outage:
                    log.warning("Cloud unreachable (%s): measurements kept in the buffer", error)
                    outage = True
                stop.wait(RETRY_S)
                break

            if not r.ok:
                # Rejected by the API (4xx): sending it again would fail again
                log.error("Cloud rejected a measurement (HTTP %d, %s): dropped",
                          r.status_code, r.text[:200])
            buffer.delete(row_id)
            if outage:
                log.info("Cloud reachable again: sending the buffered measurements")
                outage = False


# ================= MQTT =================
def make_client(models, buffer, wake, stop):
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                         client_id=f"fog-equipe11-{os.getpid()}")
    if MQTT_USERNAME:
        client.username_pw_set(MQTT_USERNAME, MQTT_PASSWORD)
    client.reconnect_delay_set(min_delay=1, max_delay=30)

    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.error("MQTT connection refused: %s", reason_code)
            return
        # Subscribing here also subscribes again after each reconnection
        client.subscribe(MQTT_TOPIC_IN, qos=1)
        log.info("Connected to MQTT %s:%d, listening on %s", MQTT_HOST, MQTT_PORT, MQTT_TOPIC_IN)

    def on_disconnect(client, userdata, flags, reason_code, properties):
        if not stop.is_set():
            log.warning("MQTT disconnected (%s), reconnecting", reason_code)

    def on_message(client, userdata, msg):
        # An exception here would stop the MQTT loop: log it and go on
        try:
            handle_message(client, msg, models, buffer, wake)
        except Exception:
            log.exception("Error while handling a message")

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    return client


def handle_message(client, msg, models, buffer, wake):
    received_ms = int(time.time() * 1000)
    try:
        m = parse_measurement(msg.payload, received_ms)
    except ValueError as e:
        log.warning("Message ignored on %s: %s", msg.topic, e)
        return

    # Same rule as the Edge: no prediction for a stopped machine (outside the training data)
    prediction = models.predict(m) if m["machine_running"] else None
    if prediction is None:
        label = risk = threshold = version = inference_ms = None
    else:
        label, risk, threshold, version, inference_ms = prediction

    result = {
        "timestamp_ms": m["timestamp_ms"],
        "prediction": label,
        "risk": None if risk is None else round(risk, 4),
        "threshold": threshold,
        "model_version": version,
        "edge_prediction": m["edge_prediction"],
        "fog_received_ms": received_ms,
        "inference_ms": None if inference_ms is None else round(inference_ms, 2),
    }
    client.publish(MQTT_TOPIC_OUT, json.dumps(result), qos=1)

    # Fields of the Cloud API's Measurement (edge_prediction is ignored there for now)
    body = {key: m[key] for key in ("timestamp_ms", *MEASUREMENT_FIELDS,
                                    "machine_running", "edge_prediction")}
    body.update(prediction=label, risk=risk, model_version=version)
    buffer.put(body)
    wake.set()

    if label is None:
        reason = "machine stopped" if not m["machine_running"] else "no model yet"
        log.info("Measurement %d: no prediction (%s)", m["timestamp_ms"], reason)
    else:
        log.info("Measurement %d: risk %.3f -> %s (%s, %.1f ms) | edge %s",
                 m["timestamp_ms"], risk, "FAILURE RISK" if label else "normal",
                 version, inference_ms, m["edge_prediction"])


# ================= MAIN =================
def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    models = ModelStore(DATA_DIR)
    models.load_cache()
    refresh_model(models)  # before the first message, if the Cloud answers
    buffer = Buffer(DATA_DIR / "buffer.db")
    if buffer.count():
        log.info("%d measurements left in the buffer from the last run", buffer.count())

    stop, wake = threading.Event(), threading.Event()
    threads = [threading.Thread(target=model_loop, args=(models, stop), daemon=True),
               threading.Thread(target=sender_loop, args=(buffer, wake, stop), daemon=True)]
    for t in threads:
        t.start()

    client = make_client(models, buffer, wake, stop)

    def shutdown(*_):
        log.info("Stopping")
        stop.set()
        client.disconnect()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    log.info("Fog service: MQTT %s:%d, Cloud %s", MQTT_HOST, MQTT_PORT, CLOUD_URL)
    client.connect_async(MQTT_HOST, MQTT_PORT, keepalive=30)
    client.loop_forever(retry_first_connection=True)
    stop.set()
    wake.set()
    for t in threads:
        t.join(timeout=HTTP_TIMEOUT_S)


if __name__ == "__main__":
    main()

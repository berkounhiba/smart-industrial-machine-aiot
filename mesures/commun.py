"""Shared by the measurement scripts: configuration, replayed data, MQTT clients, statistics."""
import json
import os
import re
import statistics
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

import paho.mqtt.client as mqtt

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / "fog" / ".env"
TEST_DATA = ROOT / "edge" / "tinyml" / "test_data.h"
RESULTS = Path(__file__).resolve().parent / "resultats"

TOPIC_IN = "m2i2a/equipe11/edge/capteurs"
TOPIC_OUT = "m2i2a/equipe11/fog/resultats"
FIELDS = ["air_temperature_K", "process_temperature_K",
          "rotational_speed_rpm", "torque_Nm", "tool_wear_min"]


def password(account):
    """Password of an account of the local broker: environment variable, otherwise fog/.env."""
    name = f"MQTT_{account.upper()}_PASSWORD"
    value = os.environ.get(name)
    if not value and ENV_FILE.is_file():
        for line in ENV_FILE.read_text(encoding="utf-8-sig").splitlines():
            key, _, text = line.partition("=")
            if key.strip() == name:
                value = text.strip()
    if not value:
        sys.exit(f"{name} introuvable : copier fog/.env.example en fog/.env et le remplir")
    return value


def load_rows():
    """AI4I test set: list of (values in the order of FIELDS, decision of the Edge model)."""
    text = TEST_DATA.read_text(encoding="utf-8")

    def block(name):
        return re.search(name + r"\[.*?=\s*\{(.*?)\};", text, re.S).group(1)

    values = [[float(v.rstrip("f")) for v in row.split(", ")]
              for row in re.findall(r"\{([^{}]+)\}", block("X_TEST"))]
    decisions = [int(v) for v in re.findall(r"\d+", block("Y_PC"))]
    if not values or len(values) != len(decisions):
        sys.exit(f"{TEST_DATA} illisible")
    return list(zip(values, decisions))


_last_ts = 0


def edge_message(values, decision):
    """Same JSON as the ESP32. timestamp_ms is unique: it also identifies the answer."""
    global _last_ts
    _last_ts = max(int(time.time() * 1000), _last_ts + 1)
    return {"timestamp_ms": _last_ts, **dict(zip(FIELDS, values)), "machine_running": True,
            "edge_prediction": decision, "edge_status": "ANORMAL" if decision else "NORMAL"}


def to_json(message):
    return json.dumps(message, separators=(",", ":"))  # compact, like ArduinoJson


def connect(host, port, account=None, topic=None, on_message=None):
    """Connected MQTT client, subscribed to topic. Stops the script if the broker refuses."""
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"mesures-{uuid.uuid4().hex[:12]}")
    if account:
        client.username_pw_set(account, password(account))
    state = {}
    client.on_connect = lambda c, u, f, reason, p: state.update(
        {"refused" if reason.is_failure else "connected": reason})
    client.on_subscribe = lambda c, u, mid, reasons, p: state.update(subscribed=True)
    client.on_message = on_message
    try:
        client.connect(host, port, keepalive=30)
    except OSError as e:
        sys.exit(f"Broker MQTT {host}:{port} injoignable ({e})")
    client.loop_start()

    def wait(key):
        deadline = time.time() + 10
        while key not in state:
            if "refused" in state or time.time() > deadline:
                sys.exit(f"Broker MQTT {host}:{port} : {state.get('refused', 'pas de réponse')}")
            time.sleep(0.01)

    wait("connected")
    if topic:
        client.subscribe(topic, qos=1)
        wait("subscribed")
    return client


def close(*clients):
    for client in clients:
        client.disconnect()
        client.loop_stop()


def stats(values):
    """Mean, sample standard deviation, median, 95th percentile, extremes."""
    return {"n": len(values),
            "moyenne": statistics.fmean(values),
            "ecart_type": statistics.stdev(values),
            "mediane": statistics.median(values),
            "p95": statistics.quantiles(values, n=20, method="inclusive")[-1],
            "min": min(values), "max": max(values)}


def save(folder, name, result):
    folder.mkdir(parents=True, exist_ok=True)
    result = {"date": datetime.now().astimezone().isoformat(timespec="seconds"), **result}
    path = folder / f"{name}.json"
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Enregistré : {path}")

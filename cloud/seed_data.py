import random
import requests

API = "http://127.0.0.1:8000/api/mesures"
wear = 0.0

for i in range(60):
    wear += random.uniform(0.5, 2)
    torque = random.gauss(40, 8)
    risk = min(1, max(0, wear / 200 + random.uniform(0, 0.2) + (0.3 if torque > 55 else 0)))
    body = {
        "timestamp_ms": i * 2000,
        "air_temperature_K": round(random.gauss(300, 2), 2),
        "process_temperature_K": round(random.gauss(310, 1.5), 2),
        "rotational_speed_rpm": round(random.gauss(1500, 150), 1),
        "torque_Nm": round(torque, 2),
        "tool_wear_min": round(wear, 2),
        "machine_running": True,
        "prediction": int(risk > 0.5),
        "risk": round(risk, 2),
        "model_version": "v1",
    }
    requests.post(API, json=body, timeout=5)

print("60 test measurements sent")
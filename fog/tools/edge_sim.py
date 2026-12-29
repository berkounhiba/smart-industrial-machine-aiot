import json, os, sys, time, random
from pathlib import Path
import paho.mqtt.client as mqtt

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"
HOST = os.environ.get("MQTT_HOST", "localhost")
PORT = int(os.environ.get("MQTT_PORT", "1883"))


def edge_password():
    """Password of the "edge" account: environment variable, otherwise fog/.env."""
    password = os.environ.get("MQTT_EDGE_PASSWORD")
    if not password and ENV_FILE.is_file():
        for line in ENV_FILE.read_text(encoding="utf-8-sig").splitlines():
            name, _, value = line.partition("=")
            if name.strip() == "MQTT_EDGE_PASSWORD":
                password = value.strip()
    if not password:
        sys.exit("MQTT_EDGE_PASSWORD not found: copy fog/.env.example to fog/.env and fill it in")
    return password


# إعداد العميل
c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)

# بيانات الدخول
c.username_pw_set("edge", edge_password())

# الاتصال بالـ Broker
refused = []
c.on_connect = lambda client, userdata, flags, reason, props: (
    refused.append(reason) if reason.is_failure else None)
print("Connecting to Mosquitto...")
c.connect(HOST, PORT)
c.loop_start()

deadline = time.time() + 10
while not c.is_connected() and not refused and time.time() < deadline:
    time.sleep(0.05)
if not c.is_connected():
    sys.exit(f"MQTT connection refused: {refused[0] if refused else 'no answer'}")

print("Connected! Sending motor data every second...")
try:
    while True:
        # توليد بيانات المحرك (الحقول السبعة الجديدة)
        d = {
            "timestamp_ms": int(time.time() * 1000), # الوقت بالمللي ثانية
            "air_temperature_K": round(random.uniform(295.0, 305.0), 2), # حرارة الهواء
            "process_temperature_K": round(random.uniform(305.0, 315.0), 2), # حرارة العملية
            "rotational_speed_rpm": random.randint(1200, 1800), # سرعة الدوران
            "torque_Nm": round(random.uniform(30.0, 60.0), 2), # عزم الدوران
            "tool_wear_min": round(random.uniform(0.0, 200.0), 2), # تآكل الأداة
            "machine_running": True # حالة الآلة
        }
        
        # تحويل إلى JSON وإرسال
        payload = json.dumps(d)
        c.publish("m2i2a/equipe11/edge/capteurs", payload, qos=1)
        
        print(f"Sent: {payload}")
        time.sleep(1) # الانتظار ثانية واحدة
except KeyboardInterrupt:
    print("\nStopping...")
    c.loop_stop()
    c.disconnect()
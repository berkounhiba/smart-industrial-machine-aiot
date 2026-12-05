import json, time, random
import paho.mqtt.client as mqtt

# إعداد العميل
c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)

# بيانات الدخول (edge07 و 12345)
c.username_pw_set("edge07", "12345")

# الاتصال بالـ Broker
print("Connecting to Mosquitto...")
c.connect("localhost", 1883)
c.loop_start() 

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
        c.publish("m2i2a/equipe07/edge/capteurs", payload, qos=1)
        
        print(f"Sent: {payload}")
        time.sleep(1) # الانتظار ثانية واحدة
except KeyboardInterrupt:
    print("\nStopping...")
    c.loop_stop()
    c.disconnect()
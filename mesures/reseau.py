"""Network volume (bytes per minute) in the three scenarios.

The bytes are counted by a small TCP relay placed in front of the Cloud API and of Mosquitto:
HTTP and MQTT headers are included, in both directions, but not the TCP/IP headers.
Per minute = bytes per message x messages per minute (the ESP32 sends one every 2 s).

  S1  every measurement goes from the Edge to the Cloud        POST /api/predict
  S2  every measurement goes to the Fog, which forwards it     MQTT, then POST /api/mesures
  S3  the Edge decides and only sends its alerts to the Fog    same messages, alerts only

S3 uses the share of alerts of the Edge model on the AI4I test set.
S2 and S3 write measurements in the Cloud database: work on a copy of cloud.db (see README).
"""
import argparse
import socket
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import requests

import commun as c

PING_BYTES = 8  # MQTT PINGREQ + PINGRESP (4 bytes) every 30 s: PubSubClient keepalive


class Relay:
    """TCP relay on a free local port that counts the bytes in both directions."""

    def __init__(self, host, port):
        self.target, self.up, self.down, self.lock = (host, port), 0, 0, threading.Lock()
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            client, _ = self.server.accept()
            try:
                target = socket.create_connection(self.target, timeout=10)
            except OSError:
                client.close()
                continue
            target.settimeout(None)
            for a, b, way in ((client, target, "up"), (target, client, "down")):
                threading.Thread(target=self._copy, args=(a, b, way), daemon=True).start()

    def _copy(self, source, target, way):
        try:
            while data := source.recv(65536):
                with self.lock:
                    setattr(self, way, getattr(self, way) + len(data))
                target.sendall(data)
            target.shutdown(socket.SHUT_WR)
        except OSError:
            pass

    def total(self):
        """Bytes so far, once the traffic has stopped."""
        before = None
        while before != (now := (self.up, self.down)):
            before = now
            time.sleep(0.5)
        return now


def per_message(before, after, n):
    return {"montant": (after[0] - before[0]) / n, "descendant": (after[1] - before[1]) / n}


def http_link(cloud, path, bodies, new_connections=False):
    """Mean bytes per POST."""
    url = urlparse(cloud)
    relay = Relay(url.hostname, url.port or 80)
    session = requests.Session()
    for body in bodies:
        post = requests.post if new_connections else session.post
        r = post(f"http://127.0.0.1:{relay.port}{path}", json=body, timeout=10)
        r.raise_for_status()
    return per_message((0, 0), relay.total(), len(bodies))


def mqtt_link(args, messages):
    """Publish as the Edge. Mean bytes per message, and the Fog answers by timestamp."""
    answers = {}

    def on_message(client, userdata, msg):
        answer = c.json.loads(msg.payload)
        answers[answer["timestamp_ms"]] = answer

    receiver = c.connect(args.mqtt_host, args.mqtt_port, "observateur", c.TOPIC_OUT, on_message)
    relay = Relay(args.mqtt_host, args.mqtt_port)
    sender = c.connect("127.0.0.1", relay.port, "edge")
    before = relay.total()  # connection not counted: made once
    for message in messages:
        sender.publish(c.TOPIC_IN, c.to_json(message), qos=0)
        time.sleep(0.02)
    link = per_message(before, relay.total(), len(messages))
    expected, deadline = {m["timestamp_ms"] for m in messages}, time.time() + 60 + len(messages) * 0.3
    while not expected <= set(answers) and time.time() < deadline:
        time.sleep(0.1)
    c.close(sender, receiver)
    missing = len(expected - set(answers))
    if missing:
        sys.exit(f"{missing} messages sur {len(messages)} sans réponse du Fog : service lancé ?")
    return link, answers


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-n", type=int, default=200, help="messages envoyés par scénario")
    p.add_argument("--periode", type=float, default=2.0, help="secondes entre deux mesures de l'Edge")
    p.add_argument("--cloud", default="http://127.0.0.1:8000", help="adresse http de l'API Cloud")
    p.add_argument("--mqtt-host", default="127.0.0.1")
    p.add_argument("--mqtt-port", type=int, default=1883)
    p.add_argument("--sortie", type=Path, default=c.RESULTS)
    args = p.parse_args()
    if urlparse(args.cloud).scheme != "http":
        sys.exit("--cloud : adresse en http:// seulement (le relais ne déchiffre pas HTTPS)")

    rows = c.load_rows()
    rate = 60 / args.periode
    alerts = [r for r in rows if r[1] == 1]
    alert_share = len(alerts) / len(rows)

    try:
        s1 = http_link(args.cloud, "/api/predict?store=false",
                       [c.edge_message(*r) for r in rows[:args.n]])
        messages = [c.edge_message(*r) for r in rows[:args.n]]
        s2_edge, answers = mqtt_link(args, messages)
        # Same body and same call as sender_loop() of the Fog service
        bodies = []
        for m in messages:
            a = answers[m["timestamp_ms"]]
            body = {k: m[k] for k in ("timestamp_ms", *c.FIELDS, "machine_running", "edge_prediction")}
            bodies.append({**body, "prediction": a["prediction"], "risk": a["risk"],
                           "model_version": a["model_version"]})
        fog_cloud = http_link(args.cloud, "/api/mesures", bodies, new_connections=True)
        s3_edge, _ = mqtt_link(args, [c.edge_message(*r) for r in alerts[:args.n]])
    except requests.RequestException as e:
        sys.exit(f"API Cloud {args.cloud} : {e}")

    def line(edge, cloud, messages_per_min, ping):
        size = lambda link: link["montant"] + link["descendant"]
        return {"messages_par_min": messages_per_min,
                "octets_par_message_edge": edge, "octets_par_message_cloud": cloud,
                "edge_octets_par_min": size(edge) * messages_per_min + ping,
                "cloud_octets_par_min": size(cloud) * messages_per_min}

    result = {"S1": line(s1, s1, rate, 0),
              "S2": line(s2_edge, fog_cloud, rate, PING_BYTES),
              "S3": line(s3_edge, fog_cloud, rate * alert_share, PING_BYTES)}
    print(f"{'':4}{'messages/min':>14}{'sortie Edge (o/min)':>22}{'vers le Cloud (o/min)':>24}")
    for name, r in result.items():
        print(f"{name:4}{r['messages_par_min']:>14.2f}{r['edge_octets_par_min']:>22.0f}"
              f"{r['cloud_octets_par_min']:>24.0f}")
    c.save(args.sortie, "reseau", {
        "etiquette": "[M]", "messages_mesures": {"S1": args.n, "S2": args.n, "S3": min(args.n, len(alerts))},
        "periode_s": args.periode, "part_alertes_edge": alert_share, "scenarios": result})


if __name__ == "__main__":
    main()

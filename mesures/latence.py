"""End-to-end latency, from the measurement to the decision, in the three scenarios.

  python latence.py s1                    all-Cloud: HTTP request -> decision of the Cloud
  python latence.py s2                    Fog: MQTT publication -> decision of the Fog
  python latence.py s2 --hivemq           same, entering through public HiveMQ and Node-RED
  python latence.py s3 --moyenne-us .. --ecart-type-us ..
                                          Edge: values read in Wokwi (edge/tinyml)

For S1 and S2 this PC plays the Edge. The start and the end are read on its clock only,
as the project brief asks (F.7). Each request waits for the previous answer.
"""
import argparse
import csv
import queue
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

import requests

import commun as c

TIMEOUT_S = 10
LOCAL = {"127.0.0.1", "localhost", "::1"}


def measure(send, n, warmup, interval):
    """Call send(message) n times. It returns (latency_ms, inference_ms, version) or None if lost."""
    rows, results, lost = c.load_rows(), [], 0
    for i in range(-warmup, n):
        values, decision = rows[i % len(rows)]
        answer = send(c.edge_message(values, decision))
        if i >= 0:  # the first ones (connections, caches) are not counted
            if answer is None:
                lost += 1
            else:
                results.append(answer)
        time.sleep(interval)
    return results, lost


def scenario_s1(args):
    session = requests.Session()  # one connection kept open, as MQTT does in S2
    url = f"{args.cloud}/api/predict"
    params = {"store": str(args.enregistrer).lower()}

    def send(message):
        body = c.to_json(message)
        t0 = time.perf_counter()
        try:
            r = session.post(url, params=params, data=body, timeout=TIMEOUT_S,
                             headers={"Content-Type": "application/json"})
        except requests.Timeout:
            return None
        latency = (time.perf_counter() - t0) * 1000
        r.raise_for_status()
        answer = r.json()
        return latency, answer["inference_ms"], answer["model_version"]

    try:
        return measure(send, args.n, args.echauffement, args.intervalle)
    except requests.RequestException as e:
        sys.exit(f"API Cloud {args.cloud} : {e}")


def scenario_s2(args):
    answers = queue.Queue()

    def on_message(client, userdata, msg):
        answers.put((time.perf_counter(), msg.payload))

    receiver = c.connect(args.mqtt_host, args.mqtt_port, "observateur", c.TOPIC_OUT, on_message)
    if args.hivemq:
        sender = c.connect("broker.hivemq.com", 1883)
    else:
        sender = c.connect(args.mqtt_host, args.mqtt_port, "edge")

    def send(message):
        body = c.to_json(message)
        t0 = time.perf_counter()
        sender.publish(c.TOPIC_IN, body, qos=0)  # QoS 0, like PubSubClient on the ESP32
        while True:
            try:
                t1, payload = answers.get(timeout=max(0.0, t0 + TIMEOUT_S - time.perf_counter()))
            except queue.Empty:
                return None
            answer = c.json.loads(payload)
            if answer.get("timestamp_ms") == message["timestamp_ms"]:  # not another sender's
                if answer["prediction"] is None:
                    sys.exit("Le Fog répond sans prédiction : il n'a pas encore de modèle")
                return (t1 - t0) * 1000, answer["inference_ms"], answer["model_version"]

    try:
        return measure(send, args.n, args.echauffement, args.intervalle)
    finally:
        c.close(sender, receiver)


def scenario_s3(args):
    if args.moyenne_us is None or args.ecart_type_us is None:
        sys.exit("S3 se mesure dans Wokwi (edge/tinyml) : donner --moyenne-us et --ecart-type-us")
    c.save(args.sortie, args.nom or "latence_s3", {
        "scenario": "S3", "etiquette": "[I]",
        "conditions": "Wokwi, micros() autour de clf.predict, décision sans réseau",
        "latence_ms": {"n": args.n_wokwi, "moyenne": args.moyenne_us / 1000,
                       "ecart_type": args.ecart_type_us / 1000}})


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("scenario", choices=["s1", "s2", "s3"])
    p.add_argument("-n", type=int, default=200, help="répétitions comptées (100 au minimum)")
    p.add_argument("--echauffement", type=int, default=10, help="premiers envois non comptés")
    p.add_argument("--intervalle", type=float, default=0.1, help="pause entre deux envois (s)")
    p.add_argument("--cloud", default="http://127.0.0.1:8000", help="adresse de l'API Cloud")
    p.add_argument("--enregistrer", action="store_true", help="S1 : écrire aussi dans la base")
    p.add_argument("--mqtt-host", default="127.0.0.1")
    p.add_argument("--mqtt-port", type=int, default=1883)
    p.add_argument("--hivemq", action="store_true", help="S2 : passer par HiveMQ public et Node-RED")
    p.add_argument("--moyenne-us", type=float)
    p.add_argument("--ecart-type-us", type=float)
    p.add_argument("--n-wokwi", type=int, default=1500)
    p.add_argument("--nom", help="nom du fichier de résultat")
    p.add_argument("--sortie", type=Path, default=c.RESULTS)
    args = p.parse_args()
    args.cloud = args.cloud.rstrip("/")
    if args.scenario == "s3":
        return scenario_s3(args)
    if args.n < 100:
        sys.exit("Le cahier des charges demande au moins 100 répétitions (F.7)")

    results, lost = (scenario_s1 if args.scenario == "s1" else scenario_s2)(args)
    if len(results) < 2:
        sys.exit(f"{lost} envois sans réponse : le service est-il lancé ?")
    latency = c.stats([r[0] for r in results])
    inference = c.stats([r[1] for r in results])

    if args.scenario == "s1":
        local = urlparse(args.cloud).hostname in LOCAL
        conditions = ("Cloud sur le même PC : réseau Internet non compté" if local
                      else "Cloud distant") + (", avec écriture en base" if args.enregistrer else "")
    else:
        conditions = "par HiveMQ public et Node-RED" if args.hivemq else "Mosquitto local"
    name = args.nom or f"latence_{args.scenario}" + ("_hivemq" if args.hivemq else "")

    args.sortie.mkdir(parents=True, exist_ok=True)
    with open(args.sortie / f"{name}.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["latence_ms", "inference_ms"])
        w.writerows([f"{r[0]:.3f}", r[1]] for r in results)
    print(f"{args.scenario.upper()} ({conditions}), {latency['n']} mesures, {lost} sans réponse")
    print(f"  latence   : {latency['moyenne']:.1f} ms, écart-type {latency['ecart_type']:.1f}, "
          f"médiane {latency['mediane']:.1f}, p95 {latency['p95']:.1f}")
    print(f"  inférence : {inference['moyenne']:.1f} ms, soit "
          f"{latency['moyenne'] - inference['moyenne']:.1f} ms de transport et de traitement")
    c.save(args.sortie, name, {
        "scenario": args.scenario.upper(), "etiquette": "[M]", "conditions": conditions,
        "modeles": sorted({r[2] for r in results}), "sans_reponse": lost,
        "latence_ms": latency, "inference_ms": inference})


if __name__ == "__main__":
    main()

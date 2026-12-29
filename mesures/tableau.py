"""Comparison table of the scenarios, from the files of resultats/. Writes tableau.md."""
import argparse
import json
import sys
from pathlib import Path

import commun as c


def number(x, digits=1):
    return f"{x:,.{digits}f}".replace(",", " ").replace(".", ",")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--sortie", type=Path, default=c.RESULTS)
    folder = p.parse_args().sortie
    if not folder.is_dir():
        sys.exit(f"{folder} absent : lancer d'abord latence.py et reseau.py")
    read = lambda path: json.loads(path.read_text(encoding="utf-8"))

    lines = ["## Latence, de la mesure à la décision", "",
             "| Scénario | Conditions | N | Moyenne (ms) | Écart-type (ms) | Médiane (ms) | p95 (ms) "
             "| dont inférence (ms) | Sans réponse | Étiquette |", "|" + "---|" * 10]
    found = sorted((read(f) for f in folder.glob("latence_*.json")), key=lambda r: r["scenario"])
    for r in found:
        digits = 3 if r["scenario"] == "S3" else 1
        cell = lambda d, k: number(d[k], digits) if d and k in d else "–"
        lat, inf = r["latence_ms"], r.get("inference_ms")
        lines.append(f"| {r['scenario']} | {r['conditions']} | {lat['n']} | {cell(lat, 'moyenne')} "
                     f"| {cell(lat, 'ecart_type')} | {cell(lat, 'mediane')} | {cell(lat, 'p95')} "
                     f"| {cell(inf, 'moyenne')} | {r.get('sans_reponse', '–')} | {r['etiquette']} |")
    for s in {"S1", "S2", "S3"} - {r["scenario"] for r in found}:
        lines.append(f"| {s} | **à mesurer** |" + " |" * 8)

    lines += ["", "## Réseau", ""]
    if (folder / "reseau.json").is_file():
        r = read(folder / "reseau.json")
        lines += ["| Scénario | Messages/min | Sortie de l'Edge (octets/min) | Vers le Cloud (octets/min) "
                  "| Étiquette |", "|" + "---|" * 5]
        for s, v in r["scenarios"].items():
            lines.append(f"| {s} | {number(v['messages_par_min'], 2)} | {number(v['edge_octets_par_min'], 0)} "
                         f"| {number(v['cloud_octets_par_min'], 0)} | {r['etiquette']} |")
        lines += ["", f"Une mesure toutes les {number(r['periode_s'], 0)} s. S3 : alertes seulement, "
                      f"{number(100 * r['part_alertes_edge'])} % des mesures du jeu de test. "
                      "En-têtes HTTP et MQTT compris, TCP/IP non compris, deux sens additionnés."]
    else:
        lines.append("**à mesurer** (reseau.py)")
    text = "\n".join(lines) + "\n"
    (folder / "tableau.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()

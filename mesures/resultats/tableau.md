## Latence, de la mesure à la décision

| Scénario | Conditions | N | Moyenne (ms) | Écart-type (ms) | Médiane (ms) | p95 (ms) | dont inférence (ms) | Sans réponse | Étiquette |
|---|---|---|---|---|---|---|---|---|---|
| S1 | Cloud sur le même PC : réseau Internet non compté | 200 | 56,1 | 29,9 | 44,8 | 120,6 | 49,4 | 0 | [M] |
| S2 | Mosquitto local | 200 | 123,0 | 91,0 | 86,1 | 317,7 | 91,5 | 0 | [M] |
| S3 | Wokwi, micros() autour de clf.predict, décision sans réseau | 1500 | 0,071 | 0,027 | – | – | – | – | [I] |

## Réseau

| Scénario | Messages/min | Sortie de l'Edge (octets/min) | Vers le Cloud (octets/min) | Étiquette |
|---|---|---|---|---|
| S1 | 30,00 | 22 845 | 22 845 | [M] |
| S2 | 30,00 | 7 617 | 18 673 | [M] |
| S3 | 1,88 | 487 | 1 170 | [M] |

Une mesure toutes les 2 s. S3 : alertes seulement, 6,3 % des mesures du jeu de test. En-têtes HTTP et MQTT compris, TCP/IP non compris, deux sens additionnés.

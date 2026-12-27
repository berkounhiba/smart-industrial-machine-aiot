# Edge : ESP32 simulé sous Wokwi

Projet Wokwi : https://wokwi.com/projects/482686373309283329

Le projet Wokwi contient `sketch.ino`, `diagram.json`, `libraries.txt` et `model.h`. Ce dossier doit en garder la même version : après une modification d'un côté, recopier les fichiers de l'autre (menu « Download project ZIP » de Wokwi).

| Fichier | Rôle |
|---|---|
| `sketch.ino` | Acquisition, filtrage, conversions, prédiction TinyML, surveillance et envoi MQTT (FreeRTOS) |
| `diagram.json` | Câblage de l'ESP32 et des capteurs simulés |
| `libraries.txt` | Bibliothèques Arduino chargées par Wokwi |
| `model.h` | Modèle TinyML, copie de `tinyml/model.h`. Les deux sont écrits par `cloud/notebooks/05_TinyML_Distillation.ipynb` : ne pas le modifier à la main |
| `tinyml/` | Projet Wokwi séparé de rejeu du jeu de test, qui mesure la qualité du modèle embarqué, voir `tinyml/README.md` |

## Capteurs simulés

| Grandeur | Composant Wokwi | Broche | Conversion |
|---|---|---|---|
| Température de l'air | DHT22 (pull-up interne) | GPIO 4 | °C + 273,15 → K |
| Température du procédé | DS18B20 (pull-up 4,7 kΩ) | GPIO 15 | °C + 273,15 → K |
| Couple | Potentiomètre | GPIO 34 (ADC) | 0 à 4095 → 3,8 à 76,6 N·m |
| Vitesse de rotation | Générateur d'horloge 25 Hz | GPIO 27 (interruption) | impulsions × 60 000 / durée (ms) → tr/min |
| Usure de l'outil | calculée | | temps de fonctionnement × 60 (1 s → 1 min d'usure), remise à 0 à 250 min |

Le DHT22 est lu directement par `readDHT22()`, sans bibliothèque : DHTesp renvoyait toujours `TIMEOUT` dans cette simulation. Le début de la réponse peut être manqué pendant le changement de sens de la broche : `readDHT22()` aligne donc les 40 bits sur la fin de la trame, puis vérifie la somme de contrôle et la plage du capteur.

Moyenne glissante sur 5 mesures pour les températures, le couple et la vitesse.

**Capteur en panne :** une lecture ratée du DHT22 affiche `SENSOR ERROR` avec sa cause. Tant qu'une température n'a jamais été lue, il n'y a ni prédiction ni envoi MQTT. Ensuite, si un capteur de température tombe en panne, la dernière valeur filtrée est conservée.

**Usure accélérée :** en temps réel, l'usure resterait proche de 0 pendant une démonstration, alors qu'elle va de 0 à 253 min dans AI4I 2020. `WEAR_TIME_FACTOR = 60` fait passer d'une usure neuve à 250 min en un peu plus de 4 min de fonctionnement. À `TOOL_LIFE_MAX_MIN = 250` min, l'outil est considéré comme remplacé : l'usure revient à 0 et le moniteur série affiche `TOOL REPLACED`. Cette borne garde l'usure dans le domaine d'AI4I (pannes d'usure entre 198 et 253 min) et dans l'échelle de la jauge du Fog (0 à 250 min).

## Tâches FreeRTOS

| Tâche | Rôle |
|---|---|
| `acquisitionTask` | Lit les capteurs toutes les 2 s et envoie un `RawData` dans `rawQueue` |
| `processingTask` | Filtre, convertit en unités AI4I, cumule l'usure, appelle le modèle TinyML, envoie un `MachineData` dans `processedQueue` |
| `serialTask` | Affiche les mesures en JSON puis le bilan (capteurs, prédiction, état final), et publie le message en MQTT (reconnexion Wi-Fi et MQTT) |
| `monitorTask` | Réveillée toutes les 5 s par un timer logiciel, vérifie que les données arrivent, sont récentes et valides. N'affiche un message `MONITOR: WARNING` qu'en cas de problème |

## Prédiction TinyML

`processingTask` donne au modèle les valeurs filtrées et converties, dans l'ordre air (K), procédé (K), vitesse (tr/min), couple (N·m), usure (min). Le modèle répond par vote majoritaire de ses 15 arbres : 0 = normal, 1 = risque de panne. Il ne donne pas de probabilité.

La prédiction n'est pas calculée tant qu'une température manque ou que la machine est arrêtée (0 tr/min, valeur absente des données d'entraînement). Le JSON porte alors `"edge_prediction": null` et `"edge_status": null`.

`edge_status` donne la même décision en texte : `NORMAL` pour 0, `ANORMAL` pour 1. Il vient uniquement du modèle, alors que `FINAL MACHINE STATUS` (affiché par `serialTask`) tient aussi compte des seuils des capteurs.

Affichage dans le moniteur série, sous le JSON des mesures (le JSON affiché ne contient pas la prédiction, le message MQTT si) :

```
------------- SENSORS --------------
Air Temperature     :   300.95 K    -> NORMAL
Process Temperature :   311.84 K    -> NORMAL
Rotational Speed    :  1491.65 rpm  -> NORMAL
Torque              :     3.80 Nm   -> NORMAL
-------- TINYML PREDICTION ---------
Prediction: 1 -> ANORMAL (failure risk)
------------------------------------
FINAL MACHINE STATUS: ANORMAL
------------------------------------
```

Un capteur est `NORMAL` si sa valeur est dans ses seuils : air 270 à 310 K, procédé 270 à 330 K, vitesse 0 à 3 000 tr/min, couple 0 à 60 N·m. Le modèle peut donc prédire un risque alors que chaque capteur est normal.

Pour la démonstration, avec les valeurs par défaut du diagramme (air 300,95 K, procédé 311,85 K, 1 500 tr/min) et une usure de 0 à 100 min, le modèle répond :

| Position du potentiomètre | Couple | Prédiction |
|---|---|---|
| Au minimum | 11 N·m ou moins | 1, risque |
| Au milieu (position de départ, `"value": "512"`) | de 15 à 62 N·m | 0, normal |
| Vers le maximum | 66 N·m ou plus | 1, risque |

Ces valeurs viennent de `cloud/experiments/05_tinyml_edge/student.joblib` (le même modèle en Python), testé avec un pas de 3,6 N·m. La simulation démarre donc avec le potentiomètre au milieu (environ 40 N·m). Le risque au couple minimal sort du domaine d'AI4I (couple autour de 40 ± 10 N·m) : ce n'est pas un résultat fiable.

Avec l'usure accélérée, l'usure intervient aussi (mêmes températures et vitesse, couple testé de 5 en 5 N·m, usure de 2 en 2 min) :

| Couple | Usure qui déclenche le risque |
|---|---|
| 20 N·m | 226 min ou plus |
| 25 à 45 N·m | aucune (toujours normal jusqu'à 250 min) |
| 50 et 55 N·m | 206 min ou plus |
| 60 N·m | 204 min ou plus |

Scénario de démonstration : régler le potentiomètre vers 55 N·m (environ 70 % de sa course). Après environ 3 min 30 s de fonctionnement (usure 206 min), le risque apparaît. Le remplacement de l'outil à 250 min le fait disparaître.

## Envoi MQTT

- Broker : `broker.hivemq.com:1883` (public, sans authentification), Wi-Fi `Wokwi-GUEST`
- Topic : `m2i2a/equipe11/edge/capteurs`
- Message :

```json
{
  "timestamp_ms": 1798365600000,
  "air_temperature_K": 300.95,
  "process_temperature_K": 311.85,
  "rotational_speed_rpm": 1500,
  "torque_Nm": 3.8,
  "tool_wear_min": 0.5,
  "machine_running": true,
  "edge_prediction": 1,
  "edge_status": "ANORMAL"
}
```

`timestamp_ms` est l'heure de la mesure, en millisecondes depuis le 1er janvier 1970 UTC (ici le 27/12/2026 à 10 h 00 UTC). L'ESP32 règle son horloge par NTP (`pool.ntp.org`, puis `time.google.com`) au démarrage, en attendant au plus 10 s la première réponse. Tant que NTP n'a pas répondu, `timestamp_ms` vaut `millis()`, le temps écoulé depuis le démarrage : le Fog le remplace alors par son heure de réception (toute valeur sous 10¹² ms). La vérification de l'âge des données dans `monitorTask` utilise toujours `millis()`.

Les sept premiers champs sont ceux du schéma `Measurement` de l'API Cloud (`cloud/api/main.py`). `edge_status` est ignoré par le Fog. `edge_prediction` est en plus : le service d'inférence du Fog le reprend dans son résultat (`m2i2a/equipe11/fog/resultats`), à côté de sa propre prédiction ; l'API Cloud l'ignore pour l'instant.

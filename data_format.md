# Format des données

## 1. Mesure de l'Edge (MQTT)

Topic `m2i2a/equipe11/edge/capteurs`, JSON.

| Champ | Type | Unité | Sens |
|---|---|---|---|
| `timestamp_ms` | entier | ms UTC depuis 1970 | Heure NTP. Avant la synchronisation : `millis()` |
| `air_temperature_K` | nombre | K | Température de l'air |
| `process_temperature_K` | nombre | K | Température du procédé |
| `rotational_speed_rpm` | nombre | tr/min | Vitesse de rotation |
| `torque_Nm` | nombre | N·m | Couple |
| `tool_wear_min` | nombre | min | Usure de l'outil (accélérée en simulation) |
| `machine_running` | booléen | | Machine en marche |
| `edge_prediction` | 0, 1 ou null | | Décision TinyML (null si non calculée) |
| `edge_status` | "NORMAL", "ANORMAL" ou null | | Même décision en texte |

Le service Fog ignore un message dont l'une des cinq mesures manque ou n'est pas un nombre fini. Si `timestamp_ms` n'est pas une date valide (≤ 10^12), il utilise l'heure de réception. Si `machine_running` manque, il vaut vrai quand la vitesse est positive.

## 2. Résultat du Fog (MQTT)

Topic `m2i2a/equipe11/fog/resultats`, JSON.

| Champ | Sens |
|---|---|
| `timestamp_ms` | Date de la mesure |
| `prediction` | 0 normal, 1 risque de panne, null sans prédiction |
| `risk` | Probabilité de panne (0 à 1) |
| `threshold` | Seuil du modèle |
| `model_version` | Version du modèle |
| `edge_prediction` | Décision reçue de l'Edge |
| `fog_received_ms` | Heure de réception par le Fog |
| `inference_ms` | Durée de l'inférence |

Il n'y a pas de prédiction quand la machine est arrêtée ou qu'aucun modèle n'est chargé.

## 3. Envoi au Cloud (HTTP)

Voir [api_contract.md](api_contract.md).

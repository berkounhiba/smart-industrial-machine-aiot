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
| Température de l'air | DHT22 | GPIO 4 | °C + 273,15 → K |
| Température du procédé | DS18B20 (pull-up 4,7 kΩ) | GPIO 15 | °C + 273,15 → K |
| Couple | Potentiomètre | GPIO 34 (ADC) | 0 à 4095 → 3,8 à 76,6 N·m |
| Vitesse de rotation | Générateur d'horloge 25 Hz | GPIO 27 (interruption) | impulsions × 60 000 / durée (ms) → tr/min |
| Usure de l'outil | calculée | | minutes cumulées tant que la machine tourne |

Moyenne glissante sur 5 mesures pour les températures, le couple et la vitesse.

## Tâches FreeRTOS

| Tâche | Rôle |
|---|---|
| `acquisitionTask` | Lit les capteurs toutes les 2 s et envoie un `RawData` dans `rawQueue` |
| `processingTask` | Filtre, convertit en unités AI4I, cumule l'usure, appelle le modèle TinyML, envoie un `MachineData` dans `processedQueue` |
| `serialTask` | Construit le JSON, l'affiche et le publie en MQTT (reconnexion Wi-Fi et MQTT) |
| `monitorTask` | Réveillée toutes les 5 s par un timer logiciel, vérifie les seuils et la prédiction TinyML, affiche l'état NORMAL / ANORMAL |

## Prédiction TinyML

`processingTask` donne au modèle les valeurs filtrées et converties, dans l'ordre air (K), procédé (K), vitesse (tr/min), couple (N·m), usure (min). Le modèle répond par vote majoritaire de ses 15 arbres : 0 = normal, 1 = risque de panne. Il ne donne pas de probabilité.

La prédiction n'est pas calculée tant qu'une température manque ou que la machine est arrêtée (0 tr/min, valeur absente des données d'entraînement). Le JSON porte alors `"edge_prediction": null`.

Pour la démonstration, avec les valeurs par défaut du diagramme (air 300,95 K, procédé 311,85 K, 1 500 tr/min) et une usure de 0 à 100 min, le modèle répond :

| Position du potentiomètre | Couple | Prédiction |
|---|---|---|
| Au minimum (position de départ) | 11 N·m ou moins | 1, risque |
| Au milieu | de 15 à 62 N·m | 0, normal |
| Vers le maximum | 66 N·m ou plus | 1, risque |

Ces valeurs viennent de `cloud/experiments/05_tinyml_edge/student.joblib` (le même modèle en Python), testé avec un pas de 3,6 N·m. Il faut donc tourner le potentiomètre vers le milieu au lancement de la simulation. Le risque au couple minimal sort du domaine d'AI4I (couple autour de 40 ± 10 N·m) : ce n'est pas un résultat fiable.

## Envoi MQTT

- Broker : `broker.hivemq.com:1883` (public, sans authentification), Wi-Fi `Wokwi-GUEST`
- Topic : `m2i2a/equipe11/edge/capteurs`
- Message :

```json
{
  "timestamp_ms": 123456,
  "air_temperature_K": 300.95,
  "process_temperature_K": 311.85,
  "rotational_speed_rpm": 1500,
  "torque_Nm": 3.8,
  "tool_wear_min": 0.5,
  "machine_running": true,
  "edge_prediction": 1
}
```

Les sept premiers champs sont ceux du schéma `Measurement` de l'API Cloud (`cloud/api/main.py`). `edge_prediction` est en plus : pour l'instant, le Fog (Node-RED) et l'API Cloud l'ignorent.

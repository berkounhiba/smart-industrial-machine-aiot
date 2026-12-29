# Contrat de l'API REST du Cloud

API FastAPI, `cloud/api/main.py`. Lancement depuis `cloud/` :

```
uvicorn api.main:app --host 0.0.0.0 --port 8000
```

Documentation interactive (Swagger) : http://localhost:8000/docs. Un corps de requête invalide est refusé avec une erreur 422.

## Endpoints

| Méthode | Endpoint | Rôle | Appelé par |
|---|---|---|---|
| GET | `/health` | Vérifier que le service répond | tous |
| POST | `/api/mesures` | Enregistrer une mesure et, si elle en porte une, la prédiction du Fog (`source = "fog"`) | service Fog (S2) |
| POST | `/api/predict` | Calculer la prédiction dans le Cloud avec le modèle actif, et l'enregistrer (`source = "cloud"`) | scénario S1 tout-Cloud, scripts de mesure |
| GET | `/api/mesures?limit=100` | Dernières mesures | dashboard Streamlit |
| GET | `/api/predictions?limit=100` | Dernières prédictions, avec leur `source` | dashboard Streamlit |
| GET | `/api/modele/latest` | Fichier du modèle actif ; en-têtes `X-Model-Version`, `X-Model-Threshold`, `X-Model-PR-AUC` | service Fog |
| POST | `/api/modeles` | Enregistrer une nouvelle version de modèle | `retrain.py` |
| GET | `/api/modeles` | Historique des versions | service Fog, dashboard |
| POST | `/api/modeles/{version}/activate` | Activer une version (aussi pour le retour arrière) | équipe |
| GET | `/api/retrain/status?threshold=500` | Dire si assez de nouvelles mesures justifient un ré-entraînement | dashboard |

## Corps d'une mesure (`Measurement`)

Utilisé par `POST /api/mesures` et `POST /api/predict`. Les sept premiers champs sont ceux du JSON MQTT de l'Edge.

| Champ | Type | Unité | Obligatoire |
|---|---|---|---|
| `timestamp_ms` | entier | ms depuis le 1er janvier 1970 UTC | oui |
| `air_temperature_K` | nombre | K | oui |
| `process_temperature_K` | nombre | K | oui |
| `rotational_speed_rpm` | nombre | tr/min | oui |
| `torque_Nm` | nombre | N·m | oui |
| `tool_wear_min` | nombre | min | oui |
| `machine_running` | booléen | | oui |
| `prediction` | 0 ou 1 | | non, envoyé par le Fog |
| `risk` | nombre entre 0 et 1 | | non, envoyé par le Fog |
| `model_version` | texte | | non, envoyé par le Fog |

Les champs inconnus (par exemple `edge_prediction`) sont ignorés.

## `POST /api/predict` (scénario S1)

Applique le modèle actif (v2 : StandardScaler + Random Forest) : risque de panne si `predict_proba >= threshold`, le seuil étant celui enregistré avec le modèle (0,083 pour v2). C'est la même règle que le service Fog. Quand `machine_running` vaut `false`, il n'y a pas de prédiction (0 tr/min est hors des données d'entraînement) : les champs de la prédiction valent `null`.

Le modèle est chargé au démarrage de l'API, puis rechargé dès qu'une autre version est activée. Les champs `prediction`, `risk` et `model_version` du corps sont ignorés.

Paramètre : `store` (défaut `true`). Avec `store=false`, rien n'est enregistré et `id` vaut `null`. Utile pour mesurer la latence sans remplir la base.

Réponse :

```json
{
  "id": 61,
  "timestamp_ms": 1798365600000,
  "prediction": 0,
  "risk": 0.0,
  "threshold": 0.08333333333333333,
  "model_version": "v2",
  "cloud_received_ms": 1798552954254,
  "inference_ms": 12.01
}
```

| Champ | Sens |
|---|---|
| `id` | identifiant de la mesure enregistrée, ou `null` avec `store=false` |
| `prediction` | 0 = normal, 1 = risque de panne, `null` si la machine est arrêtée |
| `risk` | probabilité de panne donnée par le modèle |
| `threshold`, `model_version` | seuil et version du modèle utilisé |
| `cloud_received_ms` | heure de réception par le Cloud (ms depuis 1970), pour les mesures de latence |
| `inference_ms` | durée du seul calcul du modèle |

Erreurs : 422 si le corps est invalide, 503 s'il n'y a aucun modèle actif, 500 si le fichier du modèle actif manque ou n'a pas de seuil.

## Table `predictions`

La colonne `source` indique où la prédiction a été calculée : `fog` (S2, envoyée par `POST /api/mesures`) ou `cloud` (S1, calculée par `POST /api/predict`). Elle est ajoutée automatiquement à une base existante au démarrage de l'API ; les prédictions plus anciennes ont `source = null`.

# Cloud : API, base, tableau de bord et entraînement

Installation et lancement : voir le [README principal](../README.md). Les commandes ci-dessous se lancent depuis `cloud/`, avec `conda activate pr`.

| Élément | Rôle |
|---|---|
| `api/main.py` | API FastAPI : reçoit les mesures, prédit (S1), distribue le modèle au Fog |
| `database/` | Schéma SQLite. La base est `cloud.db`, créée ou mise à jour au démarrage de l'API |
| `dashboard/app.py` | Tableau de bord Streamlit |
| `retrain.py` | Ré-entraîne le modèle et l'enregistre dans l'API |
| `models/` | Modèles servis par l'API (v2 : StandardScaler + Random Forest) |
| `notebooks/`, `experiments/` | Exploration, entraînements et leurs résultats, dans l'ordre 01 à 05 |

## Lancer

```powershell
uvicorn api.main:app --host 0.0.0.0 --port 8000
streamlit run dashboard/app.py
```

Dans deux terminaux. Si l'API est sur une autre machine, avant `streamlit` : `$env:CLOUD_API_URL = "http://adresse:8000"`.

Toutes les routes sont dans [shared/api_contract.md](../shared/api_contract.md) et s'essaient sur http://localhost:8000/docs.

## Tester

1. **Prédiction :** dans `/docs`, `POST /api/predict`, **Try it out**, `store` à `false`. Avec 1300 tr/min, 68 N·m et 220 min d'usure (températures 298,1 et 308,6 K), le risque est de 0,92.
2. **Refus d'une mesure incomplète :** retirer un champ, la réponse est une erreur 422.
3. **Origine des prédictions :** dans Streamlit, la colonne `source` vaut `fog` (S2) ou `cloud` (S1).
4. **Ré-entraînement :** API lancée, `python retrain.py`. Une nouvelle version est enregistrée ; elle devient active si son recall atteint 0,85 et si sa PR-AUC n'est pas inférieure à celle du modèle actif. Le Fog la reprend en moins de 5 min.
5. **Retour arrière :** `POST /api/modeles/v2/activate` dans `/docs`.

Le test 4 ajoute un modèle dans `models/` et une ligne dans `cloud.db` : ne pas les commiter par erreur.

## Limites

- L'API n'a pas d'authentification.
- `Dockerfile` est vide : le Cloud se lance sans conteneur.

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

### L'API dans Docker (au choix)

Remplace la commande `uvicorn` ci-dessus. Arrêter d'abord l'API si elle tourne déjà : les deux utilisent le port 8000.

```powershell
docker build -t cloud-api .
docker run -d --name cloud_api -p 8000:8000 cloud-api
docker logs -f cloud_api
```

- L'adresse ne change pas : le Fog, Streamlit et `retrain.py` fonctionnent sans modification. Streamlit reste hors du conteneur.
- L'image contient une copie de `cloud.db` et de `models/` au moment du `docker build`. Ensuite, le conteneur écrit dans sa propre copie : le `cloud.db` du dossier ne change plus.
- `docker stop cloud_api` puis `docker start cloud_api` gardent les mesures. **`docker rm` les efface.** Pour les sauvegarder avant : `docker cp cloud_api:/app/cloud.db cloud_docker.db`.
- Après une modification du code : `docker rm -f cloud_api`, puis refaire `docker build` et `docker run`.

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
- Le conteneur Docker de l'API n'a pas encore été testé.
- Dans Docker sur le même PC que le Fog, le Cloud n'ajoute presque pas de délai réseau : la latence de S1 reste sous-estimée.

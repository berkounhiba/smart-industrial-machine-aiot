# Machine industrielle intelligente (AIoT Edge – Fog – Cloud), équipe 11

Le système prédit le risque de panne d'une machine à partir de cinq mesures : température de l'air, température du procédé, vitesse, couple et usure de l'outil. L'inférence existe sur les trois couches, pour comparer trois scénarios : **S1** tout-Cloud, **S2** Fog, **S3** Edge.

```
ESP32 (Wokwi) → HiveMQ public → Node-RED → Mosquitto → service Fog → API Cloud → Streamlit
    Edge                        └────────── Fog (Docker) ──────────┘   └──── Cloud ────┘
```

| Dossier | Contenu | Détails |
|---|---|---|
| `edge/` | Sketch ESP32 (FreeRTOS), modèle TinyML | [edge/README.md](edge/README.md), [edge/tinyml/README.md](edge/tinyml/README.md) |
| `fog/` | Mosquitto, Node-RED, service d'inférence | [fog/README.md](fog/README.md) |
| `cloud/` | API, base, tableau de bord, entraînement | [cloud/README.md](cloud/README.md) |
| `mesures/` | Latence et réseau des trois scénarios | [mesures/README.md](mesures/README.md) |
| `shared/` | Contrat de l'API | [shared/api_contract.md](shared/api_contract.md) |

## 1. Installer (une seule fois)

Il faut Git, Python 3.11 (Miniconda convient) et Docker Desktop. Docker ne sert qu'au Fog. Les commandes sont pour PowerShell, **depuis la racine du projet** sauf indication contraire.

```powershell
git clone https://github.com/berkounhiba/smart-industrial-machine-aiot.git
cd smart-industrial-machine-aiot
conda create -n pr python=3.11 -y
conda activate pr
pip install -r cloud/requirements.txt "scikit-learn==1.9.1"
```

La version de scikit-learn est celle qui a entraîné le modèle.

Créer les mots de passe MQTT dans `fog/.env`. Chacun a les siens, git ignore ce fichier. **Cette commande remplace un `.env` existant.**

```powershell
'EDGE','NODERED','FOG','OBSERVATEUR' | ForEach-Object { "MQTT_${_}_PASSWORD=$([guid]::NewGuid().ToString('N'))" } | Set-Content -Encoding ascii fog\.env
```

## 2. Lancer

Dans cet ordre, un terminal par programme, avec `conda activate pr` dans chacun.

**Terminal 1, API Cloud**

```powershell
cd cloud
uvicorn api.main:app --host 0.0.0.0 --port 8000
```

**Terminal 2, Fog** (Docker Desktop ouvert)

```powershell
cd fog
docker compose up -d --build
docker compose logs -f fog
```

Attendre « Model v2 loaded » et « Connected to MQTT ». `Ctrl+C` quitte le journal sans arrêter le Fog.

La première fois, installer aussi les modules de Node-RED :

```powershell
docker exec -w /data nodered_dashboard npm install '@flowfuse/node-red-dashboard' node-red-dashboard node-red-node-sqlite
docker compose restart nodered
```

Puis ouvrir http://localhost:1880, menu **Import**, choisir `fog/nodered/flows_fog.json`, et cliquer sur **Deploy** (« Confirm deploy » si un avertissement s'affiche). Refaire cet import, en remplaçant l'ancien flux, quand le fichier change dans git.

**Terminal 3, tableau de bord du Cloud**

```powershell
cd cloud
streamlit run dashboard/app.py
```

**Edge, au choix**

- Wokwi : ouvrir https://wokwi.com/projects/482686373309283329 et lancer la simulation.
- Sans Wokwi, le simulateur : `python fog/tools/edge_sim.py` (il envoie directement à Mosquitto, sans passer par HiveMQ).

**Un seul membre à la fois lance Wokwi :** le topic HiveMQ est commun, les mesures arriveraient chez tout le monde.

| Page | Adresse |
|---|---|
| API, essai des requêtes | http://localhost:8000/docs |
| Tableau de bord du Cloud | http://localhost:8501 |
| Tableau de bord du Fog | http://localhost:1880/dashboard |
| Éditeur Node-RED | http://localhost:1880 |

**Arrêter :** `Ctrl+C` dans les terminaux 1 et 3, `docker compose down` dans `fog/` (les données sont gardées).

## 3. Tester

Chaque couche se teste seule. Cocher et garder une capture de chaque résultat pour le rapport.

### Cloud (sans Docker ni Wokwi)

| ☐ | Faire | Résultat attendu |
|---|---|---|
| ☐ | Ouvrir http://localhost:8000/health | `{"status":"ok"}` |
| ☐ | Lancer la commande ci-dessous | `prediction : 1`, `risk : 0,92`, `model_version : v2` |
| ☐ | Ouvrir http://localhost:8501 | Les mesures, ou « No measurements yet. » si la base est vide |

```powershell
$mesure = '{"timestamp_ms":1798365600000,"air_temperature_K":298.1,"process_temperature_K":308.6,"rotational_speed_rpm":1300,"torque_Nm":68,"tool_wear_min":220,"machine_running":true}'
Invoke-RestMethod "http://localhost:8000/api/predict?store=false" -Method Post -ContentType "application/json" -Body $mesure
```

### Fog (API lancée)

| ☐ | Faire | Résultat attendu |
|---|---|---|
| ☐ | `docker ps` | `mqtt_broker`, `nodered_dashboard` et `fog_inference` en marche |
| ☐ | `docker exec mqtt_broker mosquitto_sub -t test -C 1` | Connexion anonyme refusée : `not authorised` |
| ☐ | Lancer la commande ci-dessous, puis `python fog/tools/edge_sim.py` dans un autre terminal | Pour chaque mesure, un message sur `edge/capteurs` et un sur `fog/resultats` |
| ☐ | Regarder http://localhost:1880/dashboard | Les jauges bougent, le bloc « Prédiction du Fog » change |
| ☐ | Regarder http://localhost:8501, bouton Refresh | Nouvelles lignes avec `source = fog` |
| ☐ | Arrêter l'API 30 s, simulateur en marche, puis la relancer | Le Fog continue de prédire, puis envoie les mesures en attente |

```powershell
docker exec mqtt_broker sh -c 'mosquitto_sub -u observateur -P $MQTT_OBSERVATEUR_PASSWORD -v -t m2i2a/equipe11/#'
```

### Edge (Wokwi seul)

| ☐ | Faire | Résultat attendu |
|---|---|---|
| ☐ | Lancer le projet principal | « MQTT: Data Published Successfully! » toutes les 2 s |
| ☐ | Potentiomètre vers 55 N·m, attendre environ 3 min 30 s | La prédiction passe à 1 vers 206 min d'usure |
| ☐ | Lancer le rejeu `edge/tinyml` | `1500 / 1500 identiques`, recall 0,784 |

### Chaîne complète

Tout lancer avec Wokwi, sans le simulateur : la même mesure doit apparaître dans le moniteur série de Wokwi, dans Node-RED, puis dans Streamlit.

Pour la latence et le réseau, suivre [mesures/README.md](mesures/README.md).

## 4. En cas de problème

| Symptôme | Cause et solution |
|---|---|
| `{"detail":"Not Found"}` sur http://localhost:8000 | Normal, il n'y a pas de page d'accueil : ouvrir `/docs` |
| `No module named ...` ou `uvicorn` introuvable | `conda activate pr` oublié |
| `MQTT_..._PASSWORD` : `copy .env.example to .env` | `fog/.env` absent ou incomplet, voir partie 1 |
| Le journal du Fog affiche « Cloud unreachable » | API arrêtée, lancée sans `--host 0.0.0.0`, ou bloquée par le pare-feu Windows (l'autoriser) |
| Node-RED : broker « mosquitto » déconnecté | Ancien flux sans identifiants : réimporter `flows_fog.json` |
| Node-RED : « missing node types » | Modules non installés, voir partie 2 |
| Rien n'arrive de Wokwi | Attendre « MQTT Connected! » dans le moniteur série ; HiveMQ public est parfois indisponible |
| Port 1883, 1880 ou 8000 déjà utilisé | Un autre programme l'occupe (Mosquitto installé sur Windows, par exemple) : l'arrêter |

## 5. Avant un commit

- Ne jamais ajouter `fog/.env`.
- `cloud/cloud.db` est suivi par git et change à chaque mesure reçue. Pour ne pas l'envoyer, arrêter l'API puis faire `git restore cloud/cloud.db`. **Cela efface les mesures locales** : copier le fichier avant si elles servent au rapport.

## Ce qui a déjà été vérifié

Installation depuis un clone neuf, API, Streamlit, sécurité MQTT, flux Node-RED, service Fog et scripts de mesure : testés sous Windows, sans Docker. **Restent à essayer :** les conteneurs Docker et la chaîne complète avec Wokwi. Corriger ce README si une étape diffère chez vous.

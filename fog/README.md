\## Fog – Binôme 3 (Khadidja)



\### Lancer

Première installation (mots de passe, modules et flux Node-RED) et tests pas à pas : voir le [README principal](../README.md).

Ensuite, depuis `fog/` : `docker compose up -d`

\- Mosquitto : port 1883

\- Node-RED : http://localhost:1880 — dashboard : http://localhost:1880/dashboard



\### Flux de données

ESP32 (simulé sous Wokwi) → broker public HiveMQ (`m2i2a/equipe11/edge/capteurs`)

→ Node-RED (relais mqtt in / mqtt out) → Mosquitto local → Node-RED (SQLite + dashboard)



\### Format JSON

`timestamp\_ms, air\_temperature\_K, process\_temperature\_K, rotational\_speed\_rpm, torque\_Nm, tool\_wear\_min, machine\_running`



\### État et limites

\- Les données viennent d'une simulation Wokwi, pas de mesures réelles.

\- Mosquitto local : mot de passe obligatoire et droits par topic (ACL), voir « Sécurité MQTT ». Pas de TLS : les échanges ne sont pas chiffrés.

\- HiveMQ public : sans authentification, donc non sécurisé.

\- Le pont Mosquitto → HiveMQ a été abandonné, remplacé par le relais Node-RED.


## Sécurité MQTT

Le Mosquitto local refuse les connexions anonymes. Chaque client a son compte, limité à ses topics (`mosquitto/config/acl`) ; le reste est refusé.

| Compte | Peut publier sur | Peut lire |
|---|---|---|
| `edge` | `m2i2a/equipe11/edge/capteurs` | rien |
| `nodered` | `m2i2a/equipe11/edge/capteurs` (relais HiveMQ) | `m2i2a/equipe11/edge/#` et `m2i2a/equipe11/fog/#` |
| `fog` | `m2i2a/equipe11/fog/resultats` | `m2i2a/equipe11/edge/capteurs` |
| `observateur` | rien | `m2i2a/equipe11/#` |

**Mots de passe :** copier `.env.example` en `.env` et y choisir quatre mots de passe (lettres et chiffres). `.env` est ignoré par git. Au démarrage, le conteneur en tire un fichier haché. Après un changement : `docker compose up -d`.

**Clients :**

- Service Fog et Node-RED : `docker-compose.yml` leur donne leur compte (`MQTT_USERNAME`, `MQTT_PASSWORD`) à partir de `.env`.
- Node-RED : dans `nodered/flows_fog.json`, le broker « mosquitto » a pour identifiants `${MQTT_USERNAME}` et `${MQTT_PASSWORD}`, jamais le mot de passe lui-même. Première installation : menu Import, choisir ce fichier, puis Deploy. Si le flux est déjà dans votre Node-RED : ouvrir le broker « mosquitto », onglet Security, y saisir ces deux textes, puis Deploy.
- Simulateur : `python tools/edge_sim.py` se connecte avec le compte `edge` et lit son mot de passe dans `.env`. `MQTT_HOST` et `MQTT_PORT` changent l'adresse du broker.
- ESP32 (Wokwi) : inchangé, il publie sur HiveMQ public, sans compte.

**Limites :** sans TLS, mots de passe et mesures circulent en clair sur le réseau local. Le trajet Wokwi → HiveMQ public reste sans authentification : n'importe qui peut publier sur le topic, et Node-RED relaie ces messages.

**Tests effectués :** hors Docker, avec Mosquitto 2.0.15 et 2.1.4 pour Windows. Connexion anonyme, mauvais mot de passe et compte inconnu refusés ; chaque compte limité aux droits du tableau ; service Fog connecté avec son compte, prédiction reçue par le Cloud. Flux Node-RED 5.0.12 connecté avec le compte `nodered`, relais vers le Fog puis le Cloud (un second Mosquitto local remplaçait HiveMQ) ; simulateur accepté avec le bon mot de passe, arrêté avec un message clair sinon. Le démarrage des conteneurs n'a pas été testé.

## Base locale et tableau de bord Node-RED

Node-RED enregistre chaque mesure valide dans la table `mesures` de `/data/mesures.db` (volume `nodered_data`) : `id`, `ts` (ms), `air_temp_k`, `process_temp_k`, `rpm`, `torque_nm`, `tool_wear_min`, `running`. Le nœud « Créer la table (au démarrage) » la crée si elle n'existe pas ; une base existante est conservée.

Le tableau de bord affiche cinq jauges : températures, vitesse, couple et usure. Le groupe « Prédiction du Fog » affiche le dernier résultat du service Fog : `NORMAL` (vert), `RISQUE DE PANNE` (rouge) ou `PAS DE PRÉDICTION` (gris, machine arrêtée ou modèle absent), avec le risque, le seuil et l'heure. Si cette heure n'avance plus, le service Fog ne répond plus.

## Service d'inférence du Fog (`fog_service/`)

`fog_service/service.py` (conteneur `fog_inference`) complète la chaîne Edge → Fog → Cloud :

1. il s'abonne à `m2i2a/equipe11/edge/capteurs` sur le Mosquitto local (QoS 1), où Node-RED relaie les messages de HiveMQ ;
2. il applique le modèle actif du Cloud (v2 : StandardScaler + Random Forest, risque de panne si `predict_proba >= 0,083`). Pas de prédiction quand la machine est arrêtée, comme sur l'Edge ;
3. il publie le résultat sur `m2i2a/equipe11/fog/resultats` (QoS 1) ;
4. il envoie la mesure et sa prédiction au Cloud (`POST /api/mesures`).

Message publié :

```json
{"timestamp_ms": 1798365602000, "prediction": 1, "risk": 0.46, "threshold": 0.0833,
 "model_version": "v2", "edge_prediction": 1, "fog_received_ms": 1798374888459, "inference_ms": 43.6}
```

`prediction`, `risk` et `model_version` valent `null` quand la machine est arrêtée. `edge_prediction` reprend la décision TinyML de l'ESP32. `fog_received_ms` et `inference_ms` servent aux mesures de latence du scénario S2.

**Modèle :** téléchargé depuis le Cloud (`GET /api/modele/latest`) et gardé en cache dans le volume `fog_data`. Toutes les 5 min, le service demande au Cloud quel modèle est actif et le recharge s'il a changé (nouvelle version après ré-entraînement, ou retour arrière). Si le Cloud ne répond pas au démarrage, il utilise le modèle en cache.

**Tampon :** chaque mesure est écrite dans une base SQLite (`/data/buffer.db`) et n'en sort qu'une fois acceptée par le Cloud. Si le Cloud ou le réseau est coupé, le Fog continue de prédire et de publier, et les mesures en attente partent dans l'ordre au retour du Cloud. Au-delà de 100 000 mesures en attente, les plus anciennes sont supprimées.

### Lancer

1. Cloud sur le même PC, joignable depuis Docker : depuis `cloud/`, `uvicorn api.main:app --host 0.0.0.0 --port 8000`.
2. Depuis `fog/`, une fois `.env` créé (voir « Sécurité MQTT ») : `docker compose up -d --build`.
3. Suivre le service : `docker compose logs -f fog`.

Si le Cloud tourne sur une autre machine, remplacer `CLOUD_URL` dans `docker-compose.yml` par son adresse.

Sans Docker : `pip install -r fog_service/requirements.txt`, puis `python fog_service/service.py`.

Variables d'environnement (valeur par défaut hors Docker) : `MQTT_HOST` (localhost), `MQTT_PORT` (1883), `MQTT_USERNAME` et `MQTT_PASSWORD` (vides ; à renseigner avec le compte `fog`, car le broker refuse l'anonyme), `MQTT_TOPIC_IN`, `MQTT_TOPIC_OUT`, `CLOUD_URL` (http://127.0.0.1:8000), `DATA_DIR` (`fog_service/data`), `MODEL_CHECK_S` (300), `BUFFER_MAX` (100000).

### Vérifier

- `docker exec mqtt_broker sh -c 'mosquitto_sub -u observateur -P $MQTT_OBSERVATEUR_PASSWORD -v -t m2i2a/equipe11/fog/#'` : un résultat par mesure reçue.
- `curl http://localhost:8000/api/predictions` : les prédictions arrivées dans le Cloud.

### Tests effectués

Hors Docker, avec un broker MQTT Python de test et une copie de l'API Cloud :

- mesure normale (40 N·m, 50 min) : risque 0,00, normal ; mesure à risque (55 N·m, 206 min) : risque 0,46, panne ; machine arrêtée : pas de prédiction ; `timestamp_ms` égal à `millis()` : remplacé par l'heure de réception ; JSON invalide ou champ manquant : message ignoré avec un avertissement ;
- Cloud arrêté : prédictions et publications continuent, 3 mesures gardées en tampon puis envoyées dans l'ordre au redémarrage du Cloud ;
- nouvelle version activée dans le Cloud (v3), puis retour à v2 : rechargées en moins de 10 s (`MODEL_CHECK_S=10` pour le test) ;
- démarrage avec le Cloud arrêté : modèle repris du cache ;
- temps d'inférence : 40 à 105 ms par mesure sur le PC de test [I].

L'image Docker n'a pas été testée (pas de Docker sur le PC de test).

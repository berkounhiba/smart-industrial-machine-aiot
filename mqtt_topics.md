# Topics MQTT

Préfixe : `m2i2a/equipe11/<couche>/<donnée>`.

| Topic | Publie | S'abonne |
|---|---|---|
| `m2i2a/equipe11/edge/capteurs` | ESP32 (sur HiveMQ), Node-RED ou simulateur (sur Mosquitto) | Node-RED, service Fog |
| `m2i2a/equipe11/fog/resultats` | service Fog | Node-RED |

## Brokers

| Broker | Usage | Sécurité |
|---|---|---|
| `broker.hivemq.com:1883` (public) | ESP32 Wokwi → Node-RED | Ni mot de passe, ni TLS |
| Mosquitto local, port 1883 | Fog | Mot de passe et ACL, pas de TLS |

## Droits sur Mosquitto (`fog/mosquitto/config/acl`)

| Compte | Écriture | Lecture |
|---|---|---|
| `edge` | `edge/capteurs` | aucune |
| `nodered` | `edge/capteurs` | `edge/#`, `fog/#` |
| `fog` | `fog/resultats` | `edge/capteurs` |
| `observateur` | aucune | tout `m2i2a/equipe11/#` |

## QoS

- L'ESP32 publie en QoS 0 (la bibliothèque PubSubClient ne publie qu'en QoS 0).
- Le service Fog s'abonne et publie en QoS 1.
- Le QoS effectif d'une mesure est limité par le publieur : la chaîne n'est donc pas garantie de bout en bout.

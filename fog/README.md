\## Fog – Binôme 3 (Khadidja)



\### Lancer

Depuis `fog/` : `docker compose up -d`

\- Mosquitto : port 1883

\- Node-RED : http://localhost:1880 — dashboard : http://localhost:1880/dashboard



\### Flux de données

ESP32 (simulé sous Wokwi) → broker public HiveMQ (`m2i2a/equipe11/edge/capteurs`)

→ Node-RED (relais mqtt in / mqtt out) → Mosquitto local → Node-RED (SQLite + dashboard)



\### Format JSON

`timestamp\_ms, air\_temperature\_K, process\_temperature\_K, rotational\_speed\_rpm, torque\_Nm, tool\_wear\_min, machine\_running`



\### État et limites

\- Les données viennent d'une simulation Wokwi, pas de mesures réelles.

\- Mosquitto en mode anonyme (test) ; authentification + ACL : à faire.

\- HiveMQ public : sans authentification, donc non sécurisé.

\- Le pont Mosquitto → HiveMQ a été abandonné, remplacé par le relais Node-RED.


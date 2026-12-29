# Mesures des trois scénarios (cahier des charges, 4.2 et F.7)

| Script | Mesure | Étiquette |
|---|---|---|
| `latence.py s1` | requête à l'API Cloud → décision du Cloud | [M] |
| `latence.py s2` | publication MQTT → décision du Fog | [M] |
| `latence.py s3` | enregistre le temps d'inférence relevé dans Wokwi | [I] |
| `reseau.py` | octets par minute, à la sortie de l'Edge et vers le Cloud | [M] |
| `tableau.py` | rassemble les résultats dans `resultats/tableau.md` | |

Les trois scénarios rejouent les mêmes données : le jeu de test AI4I de `edge/tinyml/test_data.h`. Pour S1 et S2, le PC joue le rôle de l'Edge et mesure le départ et l'arrivée avec sa seule horloge.

## Préparer

1. `pip install paho-mqtt requests`
2. Copier `cloud/cloud.db` ailleurs : S2 et `reseau.py` écrivent des mesures dans la base. Remettre la copie à la fin, API arrêtée.
3. Lancer l'API Cloud (`cloud/`), puis le Fog (`fog/`, avec son `.env`). Attendre « Connected to MQTT » et « Model v2 loaded » dans `docker compose logs fog`.
4. Arrêter Wokwi et `edge_sim.py`. Fermer les programmes lourds et brancher le PC : ils faussent les temps.

## Mesurer

Depuis `mesures/` :

```
python latence.py s1
python latence.py s2
python latence.py s2 --hivemq
python reseau.py
```

Chaque latence compte 200 répétitions (`-n` pour changer, 100 au minimum), après 10 envois d'échauffement non comptés.

`--hivemq` suit le trajet complet : HiveMQ public, Node-RED, Mosquitto, Fog. Node-RED doit être lancé et le flux importé.

**S3 :** lancer `edge/tinyml` dans Wokwi, puis recopier la moyenne et l'écart-type affichés par le moniteur série :

```
python latence.py s3 --moyenne-us <moyenne> --ecart-type-us <écart-type>
```

Enfin, `python tableau.py`. Garder aussi les fichiers `.csv` (toutes les valeurs de latence) comme preuves.

**Cloud distant :** `--cloud http://adresse:8000` pour `latence.py s1` et `reseau.py`.

## Ce qui est compté

- **Latence :** de l'envoi à la réception de la décision, inférence comprise. S1 n'écrit pas dans la base, sauf avec `--enregistrer`. Le Fog publie sa décision avant d'écrire dans son tampon.
- **Réseau :** contenu, en-têtes HTTP et MQTT, dans les deux sens, comptés par un relais TCP. Les en-têtes TCP/IP et l'ouverture de la connexion MQTT ne sont pas comptés. Une mesure toutes les 2 s, comme l'ESP32.
- **S3 :** l'Edge n'envoie que ses alertes. C'est une hypothèse : le sketch actuel publie toutes ses mesures.

## Limites à écrire dans le rapport

- Avec le Cloud sur le même PC, S1 n'a presque pas de délai réseau : sa latence est sous-estimée. Mesurer si possible avec le Cloud sur une autre machine ou une VM distante.
- Le Cloud et le Fog tournent sur le même processeur. Un vrai Fog (Raspberry Pi, par exemple) serait plus lent.
- La latence S3 vient du simulateur : elle est indicative [I].
- La part d'alertes de S3 est celle du jeu de test AI4I ; elle dépend de la machine réelle.
- Le PC envoie des en-têtes HTTP et des nombres un peu différents de ceux de l'ESP32.

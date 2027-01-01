# Décisions techniques

| Décision | Raison | Limite |
|---|---|---|
| Trois scénarios : S1 Cloud, S2 Fog, S3 Edge | Comparer latence, réseau et qualité | Fog et Cloud peuvent tourner sur le même PC |
| MQTT entre Edge et Fog | Messages légers, publication/abonnement | Pas de TLS |
| HiveMQ public puis relais Node-RED | Wokwi n'accède pas directement au broker local | N'importe qui peut publier sur le topic |
| HTTP REST entre Fog et Cloud | Contrat simple, documenté par FastAPI | API sans authentification |
| Tampon SQLite dans le service Fog | Conserver les mesures pendant une panne du Cloud | Limité à 100 000 mesures, puis les plus anciennes sont supprimées |
| Modèle distribué par le Cloud, avec cache au Fog | Le Fog démarre et prédit même sans Cloud | Vérification du modèle toutes les 300 s |
| Random Forest v2, seuil 0,083 | Test : recall 0,882, précision 0,36 | Beaucoup de fausses alertes (80 sur le test) |
| Élève distillé 15 arbres, profondeur 5, sur l'ESP32 | Modèle assez petit pour l'Edge | Recall 0,784 contre 0,882 pour le professeur |

## Points à décider par l'équipe

- [ ] S3 : envoyer seulement les alertes, ou toutes les mesures ?
- [ ] Cloud : même PC, autre PC ou VM ?
- [ ] TLS : l'ajouter ou le garder comme limite (à confirmer avec l'enseignant) ?
- [ ] Agrégation des mesures au Fog : à ajouter.
- [ ] Seuils de couple affichés : 60 N·m sur l'Edge, 55 N·m au Fog.

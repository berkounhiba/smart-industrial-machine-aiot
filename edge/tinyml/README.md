# TinyML sur l'Edge : Random Forest du Cloud distillé pour l'ESP32

Ce dossier contient le modèle embarqué de l'Edge et de quoi le vérifier dans Wokwi (cahier des charges, 4.3 et annexe F.6, voie 1).

| Fichier | Rôle |
|---|---|
| `model.h` | Modèle de l'Edge en C, généré par `micromlgen` |
| `test_data.h` | Jeu de test (1 500 lignes, valeurs brutes), vraies étiquettes `Y_TEST` et prédictions du PC `Y_PC` |
| `sketch.ino`, `diagram.json` | Projet Wokwi de rejeu du jeu de test (ESP32 seul, moniteur série) |

`model.h` et `test_data.h` sont générés par `cloud/notebooks/05_TinyML_Distillation.ipynb` : ne pas les modifier à la main, relancer le notebook.

## Méthode : distillation

- **Professeur :** modèle v2 du Cloud (`cloud/models/v2/model_v2.joblib`), `StandardScaler` + Random Forest de 300 arbres, décision `predict_proba >= 0,083`, 6,3 Mo.
- **Élève :** Random Forest de 15 arbres, profondeur maximale 5, entraîné sur les décisions du professeur (calculées hors-pli sur le train). Il prend les 5 valeurs brutes, sans normalisation, et décide par vote majoritaire des arbres.
- Taille choisie sur la validation (vraies étiquettes) parmi 5 à 15 arbres et une profondeur de 4 à 8 : recall >= 0,85, puis meilleur F1, puis le moins de nœuds. Le test n'a servi qu'à l'évaluation finale.

Ordre des entrées (identique pour `model.h` et `test_data.h`) :

```
x[0] Air temperature [K]   x[1] Process temperature [K]   x[2] Rotational speed [rpm]
x[3] Torque [Nm]           x[4] Tool wear [min]
```

## Résultats sur le test (1 500 lignes, 51 pannes)

| Modèle | Pannes détectées | Ratées | Fausses alertes | Recall | Précision | F1 | Taille |
|---|---|---|---|---|---|---|---|
| Professeur v2 (Cloud/Fog) | 45 | 6 | 80 | 0,882 | 0,360 | 0,511 | 6 461 Ko (joblib) |
| Élève distillé 15×5 (Edge) | 40 | 11 | 54 | 0,784 | 0,426 | 0,552 | 757 nœuds, `model.h` 89,7 Ko (source) |
| Témoin 15×5 sans distillation | 45 | 6 | 139 | 0,882 | 0,245 | 0,383 | même taille |

- **Perte due à la compression :** -0,098 de recall (5 pannes de plus ratées), mais +0,066 de précision et +0,04 de F1 (26 fausses alertes de moins).
- **Fidélité :** l'élève prend la même décision que le professeur dans 96,2 % des cas du test.
- **Témoin :** un petit arbre entraîné seul, avec `class_weight="balanced"`, garde le recall mais fait 139 fausses alertes : la distillation rend le petit modèle bien plus précis.
- En validation, l'élève atteignait 0,882 de recall. Avec 51 pannes par ensemble, 5 pannes de différence suffisent à faire passer le recall sous l'objectif de 0,85. Le choix n'a pas été modifié après avoir vu le test, pour ne pas en faire un jeu de réglage.

**Contrôle de cohérence (F.6) :** le code C de `model.h`, compilé avec g++ sur PC et alimenté par `test_data.h`, donne **1 500 / 1 500** sorties identiques à Python. Le même contrôle est à refaire dans Wokwi (voir ci-dessous).

## Rejouer le test dans Wokwi

1. Créer un nouveau projet ESP32 sur wokwi.com.
2. Remplacer `sketch.ino` et `diagram.json` par ceux de ce dossier, puis ajouter `model.h` et `test_data.h` (bouton « + » de l'éditeur, puis « Upload file »).
3. Lancer la simulation. Le moniteur série affiche la cohérence PC / ESP32 (attendu : `1500 / 1500 identiques`), TP, FN, FP, recall, précision, F1 et le temps d'inférence moyen.

Mesures à reporter dans le tableau du rapport (étiquettes de l'annexe F.7) :

| Mesure | Source | Étiquette |
|---|---|---|
| Recall, précision, F1 sur l'Edge | moniteur série du rejeu | [M] |
| Flash utilisée | sortie de compilation Wokwi (« Sketch uses … bytes ») ; compiler aussi sans `clf.predict` pour isoler la part du modèle | [M] |
| RAM statique | sortie de compilation Wokwi (« Global variables use … bytes ») | [M] |
| Temps d'inférence | `micros()` dans le simulateur | [I] indicatif |

## Intégrer le modèle dans le sketch FreeRTOS de l'Edge

Ajouter `model.h` au projet Wokwi principal, puis, dans `ProcessingTask`, après le filtrage et les conversions :

```cpp
#include "model.h"
Eloquent::ML::Port::RandomForest edgeModel;

// Valeurs déjà converties (K, tr/min, N·m, min), dans l'ordre du modèle
float x[5] = { airTempK, processTempK, rpm, torqueNm, toolWearMin };
int edgePrediction = edgeModel.predict(x);   // 0 = normal, 1 = risque de panne
```

Puis ajouter `edgePrediction` au message envoyé dans `ProcessedQueue` et au JSON MQTT, par exemple `"edge_prediction": 1`. L'API Cloud ignore ce champ supplémentaire tant qu'il n'est pas ajouté au schéma `Measurement`.

**Attention aux plages de valeurs :** le modèle a appris sur AI4I 2020 (couple autour de 40 ± 10 N·m, usure de 0 à 250 min). Avec le potentiomètre actuel (3,8 N·m) et une usure de quelques fractions de minute, ses décisions n'ont pas de sens. C'est pour cela que la qualité de l'Edge se mesure par le rejeu de `test_data.h`. Pour la démonstration en direct, il faut ramener le potentiomètre à environ 3 à 77 N·m et accélérer l'usure.

## Limites

- L'élève n'est entraîné que sur AI4I 2020, comme le professeur.
- Le vote majoritaire ne donne pas de probabilité : l'Edge envoie seulement 0 ou 1, et le risque chiffré reste calculé par le Fog ou le Cloud.
- La taille de 89,7 Ko est celle du fichier source `model.h`, pas celle du code compilé : la Flash réelle se lit dans la sortie de compilation.

import requests
import joblib
import pandas as pd
from pathlib import Path
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score, recall_score, accuracy_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

API = "http://127.0.0.1:8000"
HERE = Path(__file__).resolve().parent
DATA = HERE / "data" / "ai4i2020.csv"

FEATURES = ["Air temperature [K]", "Process temperature [K]",
            "Rotational speed [rpm]", "Torque [Nm]", "Tool wear [min]"]
TARGET = "Machine failure"

# 1. Data, with a separate test set
df = pd.read_csv(DATA)
X, y = df[FEATURES].values, df[TARGET].values
X_tr, X_te, y_tr, y_te = train_test_split(
    X, y, test_size=0.2, stratify=y, random_state=42)

# 2. Baseline and advanced model
baseline = make_pipeline(
    StandardScaler(), LogisticRegression(max_iter=1000, class_weight="balanced")
).fit(X_tr, y_tr)
model = RandomForestClassifier(
    n_estimators=100, max_depth=8, class_weight="balanced", random_state=42
).fit(X_tr, y_tr)

for name, m in [("baseline (LogReg)", baseline), ("RandomForest", model)]:
    p = m.predict(X_te)
    print(f"{name}: acc={accuracy_score(y_te, p):.3f} "
          f"recall={recall_score(y_te, p):.3f} f1={f1_score(y_te, p):.3f}")

pred = model.predict(X_te)
new_f1 = f1_score(y_te, pred)
new_acc = accuracy_score(y_te, pred)

# 3. Choose the new version number and compare with the active model
models = requests.get(f"{API}/api/modeles").json()
version = f"v{len(models) + 1}"
active = next((m for m in models if m["is_active"]), None)
activate = active is None or new_f1 >= active["f1"]

# 4. Save and register
path = HERE / f"model_{version}.joblib"
joblib.dump(model, path)
with open(path, "rb") as f:
    r = requests.post(
        f"{API}/api/modeles",
        data={"version": version, "accuracy": new_acc, "f1": new_f1,
              "activate": str(activate).lower()},
        files={"file": (path.name, f)},
    )
print(r.status_code, r.json())
print("Activated" if activate else "Registered but NOT activated (worse than the active model)")
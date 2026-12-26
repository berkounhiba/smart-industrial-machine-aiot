"""Retrain the failure model with the protocol of notebook 04 and register it with the API.

Protocol (same as notebooks 02 and 04):
- 5 sensor variables, target "Machine failure";
- stratified 70/15/15 train/validation/test split, random_state=42;
- Pipeline(StandardScaler, RandomForest), no resampling or class weighting
  (the strategy notebook 04 selected), imbalance handled by the decision threshold;
- threshold = highest one reaching TARGET_RECALL on out-of-fold train predictions;
- validation printed as a check, test used once, for the new and the active model.

Activation rule: recall >= TARGET_RECALL and PR-AUC >= the active model's PR-AUC,
both on the same test set. With no active model, the recall rule is enough.

Usage: start the API (cd cloud; uvicorn api.main:app), then: python retrain.py
"""
import hashlib
import io
import json
import platform
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import requests
import sklearn
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import (accuracy_score, average_precision_score, confusion_matrix,
                             f1_score, precision_recall_curve, precision_score, recall_score)
from sklearn.model_selection import StratifiedKFold, cross_val_predict, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

API = "http://127.0.0.1:8000"
HERE = Path(__file__).resolve().parent
DATA = HERE / "data" / "ai4i2020.csv"
SPLIT_CONFIG = HERE / "data" / "preprocessed" / "split_config.json"

FEATURES = ["Air temperature [K]", "Process temperature [K]",
            "Rotational speed [rpm]", "Torque [Nm]", "Tool wear [min]"]
# Same variables, as the API's Measurement fields (same order).
MEASUREMENT_FIELDS = ["air_temperature_K", "process_temperature_K",
                      "rotational_speed_rpm", "torque_Nm", "tool_wear_min"]
TARGET = "Machine failure"

RANDOM_STATE = 42
VALIDATION_SIZE, TEST_SIZE = 0.15, 0.15
TARGET_RECALL = 0.85
CV_SPLITS = 5
RF_PARAMS = {"n_estimators": 300, "random_state": RANDOM_STATE, "n_jobs": -1}


def split(df):
    X, y = df[FEATURES], df[TARGET]
    X_train, X_temp, y_train, y_temp = train_test_split(
        X, y, test_size=VALIDATION_SIZE + TEST_SIZE, random_state=RANDOM_STATE, stratify=y)
    X_val, X_test, y_val, y_test = train_test_split(
        X_temp, y_temp, test_size=TEST_SIZE / (VALIDATION_SIZE + TEST_SIZE),
        random_state=RANDOM_STATE, stratify=y_temp)
    return X_train, y_train, X_val, y_val, X_test, y_test


def check_same_data_as_notebooks(df, y_train, y_val, y_test):
    """Stop if the data or the split differ from notebook 02's."""
    if not SPLIT_CONFIG.exists():
        print("split_config.json absent: data not checked against notebook 02.")
        return
    config = json.loads(SPLIT_CONFIG.read_text(encoding="utf-8"))
    sha = hashlib.sha256(pd.util.hash_pandas_object(df, index=True).values.tobytes()).hexdigest()
    assert sha == config["data_sha256"], "ai4i2020.csv differs from the data used by notebook 02"
    got = {"train": (len(y_train), int(y_train.sum())), "validation": (len(y_val), int(y_val.sum())),
           "test": (len(y_test), int(y_test.sum()))}
    for name, (rows, failures) in got.items():
        assert (rows, failures) == (config["rows"][name], config["failures"][name]), f"{name} split differs"


def threshold_for_recall(y_true, proba, target_recall):
    """Highest threshold whose recall reaches target_recall (fewest false alarms)."""
    _, recall, thresholds = precision_recall_curve(y_true, proba)
    return float(thresholds[recall[:-1] >= target_recall].max())


def evaluate(y_true, proba, threshold):
    predictions = (proba >= threshold).astype(int)
    tn, fp, fn, tp = confusion_matrix(y_true, predictions).ravel()
    return {
        "threshold": threshold,
        "recall": recall_score(y_true, predictions, zero_division=0),
        "precision": precision_score(y_true, predictions, zero_division=0),
        "f1": f1_score(y_true, predictions, zero_division=0),
        "accuracy": accuracy_score(y_true, predictions),
        "pr_auc": average_precision_score(y_true, proba),
        "failures_detected": int(tp), "failures_missed": int(fn), "false_alarms": int(fp),
    }


def active_model_proba(X):
    """(version, probabilities on X) of the API's active model, or (None, None) if there is none."""
    r = requests.get(f"{API}/api/modele/latest", timeout=30)
    if r.status_code == 404:
        return None, None
    r.raise_for_status()
    artifact = joblib.load(io.BytesIO(r.content))
    version = r.headers.get("X-Model-Version")
    if isinstance(artifact, dict):  # current format
        return version, artifact["pipeline"].predict_proba(X[artifact["features"]])[:, 1]
    # Older format (v1): a bare estimator trained on raw values without column names.
    return version, artifact.predict_proba(X[FEATURES].to_numpy())[:, 1]


def next_version(models):
    numbers = [int(m["version"][1:]) for m in models if m["version"][1:].isdigit()]
    return f"v{max(numbers, default=0) + 1}"


def show(title, metrics):
    print(f"{title}: recall={metrics['recall']:.4f} precision={metrics['precision']:.4f} "
          f"f1={metrics['f1']:.4f} pr_auc={metrics['pr_auc']:.4f} "
          f"detected={metrics['failures_detected']} missed={metrics['failures_missed']} "
          f"false_alarms={metrics['false_alarms']}")


def main():
    # 1. Data and split
    df = pd.read_csv(DATA)
    X_train, y_train, X_val, y_val, X_test, y_test = split(df)
    check_same_data_as_notebooks(df, y_train, y_val, y_test)
    print(f"train/validation/test: {len(y_train)}/{len(y_val)}/{len(y_test)} rows, "
          f"{int(y_train.sum())}/{int(y_val.sum())}/{int(y_test.sum())} failures")

    # 2. Threshold on out-of-fold train predictions, then the final fit on the whole train set
    pipeline = Pipeline([("scaler", StandardScaler()), ("model", RandomForestClassifier(**RF_PARAMS))])
    oof = cross_val_predict(
        pipeline, X_train, y_train, method="predict_proba",
        cv=StratifiedKFold(n_splits=CV_SPLITS, shuffle=True, random_state=RANDOM_STATE))[:, 1]
    threshold = threshold_for_recall(y_train, oof, TARGET_RECALL)
    pipeline.fit(X_train, y_train)
    print(f"threshold (out-of-fold, recall >= {TARGET_RECALL}): {threshold:.4f}")

    # 3. Validation check, then the test set, once, for the new and the active model
    show("validation, new model", evaluate(y_val, pipeline.predict_proba(X_val)[:, 1], threshold))
    test_metrics = evaluate(y_test, pipeline.predict_proba(X_test)[:, 1], threshold)
    show("test, new model      ", test_metrics)

    active_version, active_proba = active_model_proba(X_test)
    active_pr_auc = None if active_proba is None else average_precision_score(y_test, active_proba)

    # 4. Activation rule
    recall_ok = test_metrics["recall"] >= TARGET_RECALL
    pr_auc_ok = active_pr_auc is None or test_metrics["pr_auc"] >= active_pr_auc
    activate = recall_ok and pr_auc_ok
    if active_version is None:
        print("no active model: the recall rule alone decides")
    else:
        print(f"active model {active_version}: pr_auc on the same test = {active_pr_auc:.4f}")
    print(f"recall {test_metrics['recall']:.4f} >= {TARGET_RECALL}: {recall_ok} | "
          f"pr_auc {test_metrics['pr_auc']:.4f} >= active: {pr_auc_ok}")

    # 5. One artifact, registered with the API
    models = requests.get(f"{API}/api/modeles", timeout=10).json()
    version = next_version(models)
    artifact = {
        "pipeline": pipeline,
        "threshold": threshold,
        "features": FEATURES,
        "measurement_fields": MEASUREMENT_FIELDS,
        "target": TARGET,
        "version": version,
        "decision_rule": "failure if pipeline.predict_proba(X[features])[:, 1] >= threshold",
        "metrics": {"test": test_metrics, "target_recall": TARGET_RECALL},
        "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "versions": {"python": platform.python_version(), "scikit-learn": sklearn.__version__,
                     "pandas": pd.__version__, "numpy": np.__version__},
    }
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"model_{version}.joblib"
        joblib.dump(artifact, path)
        with open(path, "rb") as f:
            r = requests.post(
                f"{API}/api/modeles",
                data={"version": version, "accuracy": test_metrics["accuracy"], "f1": test_metrics["f1"],
                      "threshold": threshold, "pr_auc": test_metrics["pr_auc"],
                      "activate": str(activate).lower()},
                files={"file": (path.name, f)},
                timeout=60,
            )
    print(r.status_code, r.json())
    r.raise_for_status()
    print(f"{version} activated" if activate else f"{version} registered but NOT activated")


if __name__ == "__main__":
    main()

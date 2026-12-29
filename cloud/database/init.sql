CREATE TABLE IF NOT EXISTS measurements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    received_at TEXT DEFAULT CURRENT_TIMESTAMP,
    device_ts_ms INTEGER,
    air_temperature_K REAL,
    process_temperature_K REAL,
    rotational_speed_rpm REAL,
    torque_Nm REAL,
    tool_wear_min REAL,
    machine_running INTEGER
);

CREATE TABLE IF NOT EXISTS predictions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    measurement_id INTEGER REFERENCES measurements(id),
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    label INTEGER,            -- 0 = normal, 1 = failure risk
    risk REAL,                -- probability between 0 and 1
    model_version TEXT,
    source TEXT               -- where the prediction was made: fog (S2) or cloud (S1)
);

CREATE TABLE IF NOT EXISTS model_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    version TEXT UNIQUE,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    file_path TEXT,           -- relative to cloud/models/
    accuracy REAL,
    f1 REAL,
    threshold REAL,           -- failure if predict_proba >= threshold
    pr_auc REAL,              -- on the 70/15/15 test set
    is_active INTEGER DEFAULT 0
);

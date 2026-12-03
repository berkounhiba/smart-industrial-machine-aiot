import pandas as pd
import requests
import streamlit as st

API = "http://127.0.0.1:8000"
st.set_page_config(page_title="Smart Industrial Maintenance", layout="wide")
st.title("Smart Industrial Maintenance - Cloud dashboard")

limit = st.sidebar.slider("Number of measurements", 20, 1000, 200)
if st.sidebar.button("Refresh"):
    st.rerun()


def get(path, **params):
    r = requests.get(f"{API}{path}", params=params, timeout=5)
    r.raise_for_status()
    return r.json()


try:
    meas = pd.DataFrame(get("/api/mesures", limit=limit))
    preds = pd.DataFrame(get("/api/predictions", limit=limit))
    models = pd.DataFrame(get("/api/modeles"))
    status = get("/api/retrain/status")
except requests.exceptions.RequestException:
    st.error("Cannot reach the API. Is uvicorn running on port 8000?")
    st.stop()

if meas.empty:
    st.info("No measurements yet.")
    st.stop()

meas = meas.sort_values("id")
if not preds.empty:
    data = meas.merge(
        preds[["measurement_id", "label", "risk", "model_version"]],
        left_on="id", right_on="measurement_id", how="left",
    )
else:
    data = meas.assign(label=None, risk=None, model_version=None)

active = models[models["is_active"] == 1]["version"].tolist() if not models.empty else []

# KPIs
c1, c2, c3, c4 = st.columns(4)
c1.metric("Measurements loaded", len(data))
c2.metric("Anomalies predicted", int((data["label"] == 1).sum()))
c3.metric("Active model", active[0] if active else "none")
c4.metric("New since last model", f'{status["new_measurements"]} / {status["threshold"]}')
if status["should_retrain"]:
    st.warning("Enough new data has arrived: retraining is recommended.")

# Charts
left, right = st.columns(2)
with left:
    st.subheader("Temperatures (K)")
    st.line_chart(data.set_index("id")[["air_temperature_K", "process_temperature_K"]])
    st.subheader("Torque (Nm)")
    st.line_chart(data.set_index("id")["torque_Nm"])
with right:
    st.subheader("Rotational speed (rpm)")
    st.line_chart(data.set_index("id")["rotational_speed_rpm"])
    st.subheader("Failure risk")
    st.line_chart(data.set_index("id")["risk"])

st.subheader("Tool wear (min)")
st.line_chart(data.set_index("id")["tool_wear_min"])

# History
st.subheader("Latest measurements and predictions")
st.dataframe(data.sort_values("id", ascending=False).head(50), use_container_width=True)

st.subheader("Model versions")
st.dataframe(models, use_container_width=True)

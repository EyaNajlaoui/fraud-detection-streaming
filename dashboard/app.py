"""Phase 3 - Klyrisk, the live fraud alerts dashboard (Streamlit frontend).

Run: docker compose up -d dashboard   ->   http://localhost:8501

Planned pages (same as the design prototype):
    1. Real-time: KPIs (transactions / minute, alerts last hour, detected fraud rate, scoring
       latency), transactions-per-minute chart, latest alerts.
    2. Alerts: table of fraud_alerts with filters (risk level, category, minimum amount), SHAP
       explanation of the selected alert, "Confirm fraud" / "False positive" buttons
       (update fraud_alerts.status, used by the retraining in phase 4).
    3. Model & SHAP: PR-AUC, recall, precision, F1, confusion matrix, global SHAP importance
       (reports/metrics.json and reports/shap_importance.csv).
    4. Test a transaction: form (category, amount, hour, distance...) scored with scoring.py.
    5. MLOps: model versions and runs from MLflow, last Airflow retraining.

TODO (phase 3): replace the placeholders with real queries on fraud_alerts and stream_metrics.
"""
import os

import streamlit as st

POSTGRES_URL = os.getenv("POSTGRES_URL", "postgresql://fraud:fraud@localhost:5432/fraud")
REFRESH_SECONDS = 5

st.set_page_config(page_title="Klyrisk", layout="wide")
st.title("Klyrisk")
st.caption("See risk clearly — card transactions scored in real time by Spark + XGBoost, explained with SHAP.")

col1, col2, col3, col4 = st.columns(4)
col1.metric("Transactions / minute", "—")
col2.metric("Alerts (last hour)", "—")
col3.metric("Detected fraud rate", "—")
col4.metric("Scoring latency", "—")

st.subheader("Latest alerts")
st.info("Phase 3: this table will read the latest rows of fraud_alerts in PostgreSQL.")

st.subheader("Last 30 minutes")
st.info("Phase 3: this chart will read stream_metrics.")

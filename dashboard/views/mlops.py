"""Page MLOps: deployment, model registry, comparison, drift, pipeline history and analyst feedback."""
import hashlib
from datetime import datetime
from zoneinfo import ZoneInfo

import altair as alt
import pandas as pd
import psycopg2
import streamlit as st

import queries
import results
import style
from src import config
from src.features import MODEL_FEATURES


def deployed_model() -> str:
    try:
        metrics = results.load_metrics()
        saved = datetime.fromtimestamp(config.MODEL_PATH.stat().st_mtime, ZoneInfo(queries.TIMEZONE))
    except (FileNotFoundError, OSError):
        return '<div class="card panel"><div class="h2">Deployed model</div><p class="note">No model file.</p></div>'
    facts = [
        ("Model file", f"{config.MODEL_PATH.name}, saved {saved:%d %b %Y %H:%M}"),
        ("Features", str(len(MODEL_FEATURES))),
        ("Alert threshold", f"{metrics['thresholds_chosen_on_validation']['xgboost_tuned']:.2f}"),
        ("PR-AUC on the test period", f"{metrics['test']['xgboost_tuned']['pr_auc']:.3f}"),
    ]
    rows = "".join(f"<tr><td>{label}</td><td>{value}</td></tr>" for label, value in facts)
    return f'<div class="card panel"><div class="h2">Deployed model</div><table class="context">{rows}</table></div>'


def performance_chart(months: list) -> alt.Chart:
    names = {"pr_auc": "PR-AUC", "recall": "Recall", "precision": "Precision"}
    data = pd.DataFrame([{"month": item["month"], "metric": label, "value": item[key]}
                         for item in months for key, label in names.items() if item[key] is not None])
    return alt.Chart(data).mark_line(point=True, strokeWidth=2.5).encode(
        x=alt.X("month:O", title=None, axis=alt.Axis(labelAngle=0)),
        y=alt.Y("value:Q", title=None, scale=alt.Scale(zero=False), axis=alt.Axis(format="%")),
        color=alt.Color("metric:N", title=None, legend=alt.Legend(orient="top"),
                        scale=alt.Scale(domain=list(names.values()), range=["#4361EE", "#F08A4B", "#7B93F5"])),
        tooltip=["month", "metric", alt.Tooltip("value:Q", format=".1%")],
    ).properties(height=260, background="#FFFFFF")


def drift_panels() -> None:
    """Performance over time, model drift and data drift, from reports/drift.json."""
    drift = results.load_drift()
    if drift is None:
        st.info("Drift not computed yet. Run: docker compose exec spark python -m src.drift")
        return
    if config.MODEL_PATH.exists() and drift["model_sha256"] != tracking_hash():
        st.warning("The drift report was computed with another model. Run python -m src.drift again.")
    panel, = st.columns(1)   # a bordered frame inside a column has the white background of the cards
    with panel, st.container(border=True):
        st.markdown('<div class="h2">Model performance over time</div>', unsafe_allow_html=True)
        st.altair_chart(performance_chart(drift["months"]), use_container_width=True)
    months, features = drift["months"], drift["features"]
    st.markdown(style.months_table(months, [results.model_status(item, drift["reference"]) for item in months]),
                unsafe_allow_html=True)
    st.markdown(style.features_table(features, [results.data_status(item["psi_worst"]) for item in features]),
                unsafe_allow_html=True)


def tracking_hash() -> str:
    """Same fingerprint as src.tracking.file_hash, without loading MLflow in the dashboard."""
    return hashlib.sha256(config.MODEL_PATH.read_bytes()).hexdigest()


def render() -> None:
    st.markdown(style.title("Model versions & retraining", "Pipeline history, deployed model and analyst decisions."),
                unsafe_allow_html=True)
    try:
        counts, reviews, sessions = queries.feedback(), queries.latest_reviews(), queries.streaming_sessions()
    except psycopg2.Error:
        st.error("PostgreSQL does not answer. Start it with: docker compose up -d postgres")
        return

    cards = [
        style.card("shield", "Confirmed frauds", f"{counts['confirmed']:,}", "marked by the analyst", orange=True),
        style.card("target", "False positives", f"{counts['false_positives']:,}", "normal purchases wrongly flagged"),
        style.card("clock", "Under investigation", f"{counts['investigating']:,}", "being checked, no label yet"),
        style.card("bell", "Waiting for review", f"{counts['waiting']:,}", "alerts with no decision yet"),
    ]
    st.markdown(f'<div class="cards">{"".join(cards)}</div>', unsafe_allow_html=True)

    history = results.load_history()
    if history:
        st.markdown(style.deployment(history[-1]), unsafe_allow_html=True)
        st.markdown(style.versions_table(results.registry(history)), unsafe_allow_html=True)
        st.markdown(style.versions_comparison(history[-1]), unsafe_allow_html=True)
    else:
        st.info("No retraining yet. Review some alerts, then run: python -m src.retrain")

    drift_panels()
    st.markdown(style.pipeline(), unsafe_allow_html=True)
    st.markdown(style.sessions_table(sessions), unsafe_allow_html=True)
    st.markdown(deployed_model(), unsafe_allow_html=True)
    st.markdown(style.reviews_table(reviews, queries.STATUSES), unsafe_allow_html=True)

"""Page MLOps: pipeline history, deployed model and analyst feedback (real), then what phase 4 will add."""
from datetime import datetime
from zoneinfo import ZoneInfo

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
    st.markdown(style.sessions_table(sessions), unsafe_allow_html=True)
    st.markdown(deployed_model(), unsafe_allow_html=True)

    st.markdown(style.reviews_table(reviews, queries.STATUSES), unsafe_allow_html=True)
    st.markdown(style.roadmap(), unsafe_allow_html=True)

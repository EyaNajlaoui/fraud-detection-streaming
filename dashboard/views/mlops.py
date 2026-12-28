"""Page MLOps: the feedback of the analyst (real), then what phase 4 will add (not built yet)."""
import psycopg2
import streamlit as st

import queries
import style


def render() -> None:
    st.markdown(style.title("Model versions & retraining", "Analyst decisions, the labels of the next retraining."),
                unsafe_allow_html=True)
    try:
        counts, reviews = queries.feedback(), queries.latest_reviews()
    except psycopg2.Error:
        st.error("PostgreSQL does not answer. Start it with: docker compose up -d postgres")
        return

    cards = [
        style.card("shield", "Confirmed frauds", f"{counts['confirmed']:,}", "marked by the analyst", orange=True),
        style.card("target", "False positives", f"{counts['false_positives']:,}", "normal purchases wrongly flagged"),
        style.card("bell", "Waiting for review", f"{counts['waiting']:,}", "alerts with no decision yet"),
    ]
    st.markdown(f'<div class="cards">{"".join(cards)}</div>', unsafe_allow_html=True)

    st.markdown(style.reviews_table(reviews, queries.STATUSES), unsafe_allow_html=True)
    st.markdown(style.roadmap(), unsafe_allow_html=True)

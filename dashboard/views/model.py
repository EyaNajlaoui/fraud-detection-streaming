"""Page Model & SHAP: results of phase 1 on the test period."""
import streamlit as st

import results
import style
from src import config


def render() -> None:
    st.markdown(style.title("Model performance & explainability", "XGBoost results on the test period."),
                unsafe_allow_html=True)
    try:
        metrics = results.load_metrics()
        importance = results.importance()
    except FileNotFoundError:
        st.error("Results missing. Run: docker compose exec spark python -m src.train")
        return

    model, rule = metrics["test"]["xgboost_tuned"], metrics["test"]["amount_rule"]
    cards = [
        style.card("trend", "PR-AUC", f"{model['pr_auc']:.3f}", "main metric (imbalanced classes)"),
        style.card("target", "Recall", f"{model['recall']:.1%}", "share of frauds caught", orange=True),
        style.card("shield", "Precision", f"{model['precision']:.1%}", "share of correct alerts"),
        style.card("scale", "F1-score", f"{model['f1']:.3f}", "precision / recall balance"),
    ]
    st.markdown(f'<div class="cards">{"".join(cards)}</div>', unsafe_allow_html=True)

    period = metrics["periods"]["test"]
    threshold = metrics["thresholds_chosen_on_validation"]["xgboost_tuned"]
    left, right = st.columns(2)
    with left, st.container(border=True):
        st.markdown(
            f'<div class="h2">Confusion matrix</div><div class="note">Test period {period["start"][:10]} to '
            f'{period["end"][:10]}, {period["rows"]:,} transactions, threshold {threshold:.2f}</div>'
            + style.confusion(results.confusion(metrics)),
            unsafe_allow_html=True,
        )
    with right, st.container(border=True):
        st.markdown(
            '<div class="h2">Global feature importance</div><div class="note">Mean |SHAP value|, 8 strongest</div>'
            + style.importance_bars(importance),
            unsafe_allow_html=True,
        )

    rule_amount = metrics["thresholds_chosen_on_validation"]["amount_rule_usd"]
    with st.container():
        st.markdown(style.comparison(model, rule, rule_amount, config.ALERT_REVIEW_COST), unsafe_allow_html=True)
    st.caption("Simulated data (Sparkov).")

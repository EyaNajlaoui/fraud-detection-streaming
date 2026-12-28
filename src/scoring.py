"""Phase 2-3 - Scoring.

Loads the model and the thresholds of phase 1, then gives each transaction a score, a risk level and,
for the alerts only, the main reason
and the strongest SHAP values. The inputs and the scores come from modeling.py, exactly like in
train.py: same 25 features, same order.
"""
import json
from dataclasses import dataclass

import numpy as np
import pandas as pd
from xgboost import XGBClassifier

from src import config, modeling
from src.features import CATEGORY_FEATURES, MODEL_FEATURES

# Text shown to the analyst for each feature. The 14 category columns count as one single reason.
REASONS = {
    "amt": "amount",
    "cust_amt_sum_24h": "money spent in 24 h",
    "cust_tx_count_24h": "number of transactions in 24 h",
    "cust_tx_count_1h": "number of transactions in 1 h",
    "hour_of_day": "hour",
    "is_night": "night",
    "amt_to_cust_mean": "amount vs usual amount",
    "secs_since_last_tx": "time since the last transaction",
    "age": "age",
    "city_pop": "city size",
    "day_of_week": "day of the week",
    "category": "category",
}


@dataclass
class Scorer:
    model: XGBClassifier
    threshold: float             # alert from this score (chosen by cost in phase 1)
    high_risk_threshold: float   # HIGH from this score


def load_scorer(model_path=config.MODEL_PATH, threshold_path=config.THRESHOLD_PATH) -> Scorer:
    """Load the files saved by train.py. Stop if the model was trained with other features."""
    saved = json.loads(threshold_path.read_text())
    if saved["features"] != MODEL_FEATURES:
        raise ValueError("The saved model does not use the features of config.py. Run src.train again.")
    model = XGBClassifier()
    model.load_model(model_path)
    return Scorer(model, saved["threshold"], max(config.HIGH_RISK_MIN_SCORE, saved["threshold"]))


def risk_levels(scores, threshold: float, high_risk_threshold: float) -> np.ndarray:
    """HIGH, MEDIUM, or None when there is no alert."""
    scores = np.asarray(scores)
    levels = np.full(len(scores), None, dtype=object)
    levels[scores >= threshold] = "MEDIUM"
    levels[scores >= high_risk_threshold] = "HIGH"
    return levels


def group_contributions(contributions: np.ndarray) -> pd.DataFrame:
    """SHAP values by reason: the 14 category columns are added into one."""
    table = pd.DataFrame(contributions, columns=MODEL_FEATURES)
    table["category"] = table[CATEGORY_FEATURES].sum(axis=1)
    return table.drop(columns=CATEGORY_FEATURES)


def main_reasons(contributions: np.ndarray) -> np.ndarray:
    """Feature that pushes each score the most towards fraud (highest SHAP value)."""
    return group_contributions(contributions).idxmax(axis=1).map(REASONS).to_numpy()


def top_contributions(contributions: np.ndarray, n: int = 5) -> list:
    """For each transaction, the n strongest SHAP values (towards fraud or towards legit)."""
    result = []
    for _, row in group_contributions(contributions).iterrows():
        strongest = row.abs().sort_values(ascending=False).index[:n]
        result.append([{"feature": REASONS[name], "value": round(float(row[name]), 4)} for name in strongest])
    return result


def score_transactions(df: pd.DataFrame, scorer: Scorer) -> pd.DataFrame:
    """Add fraud_score, risk_level, main_reason and shap_values (None without an alert, except the score)."""
    df = df.reset_index(drop=True)
    df["fraud_score"] = modeling.predict_scores(scorer.model, df) if len(df) else np.array([], dtype=float)
    df["risk_level"] = risk_levels(df["fraud_score"], scorer.threshold, scorer.high_risk_threshold)
    df["main_reason"] = None
    df["shap_values"] = None
    alerts = df["risk_level"].notna()
    if alerts.any():   # SHAP is slower than the score: only for the alerts
        contributions = modeling.shap_values(scorer.model, df[alerts])
        df.loc[alerts, "main_reason"] = main_reasons(contributions)
        df.loc[alerts, "shap_values"] = pd.Series(top_contributions(contributions), index=df.index[alerts])
    return df

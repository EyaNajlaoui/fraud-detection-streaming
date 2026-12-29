"""Page "Test a transaction": turn the form into the 25 features of the model, then score them.

Same definitions as features.py and same scoring functions as the streaming job. Nothing is saved.
"""
import numpy as np
import pandas as pd

from src import alerts_sink, config, modeling, scoring
from src.features import MODEL_FEATURES, TARGET

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def check(values: dict) -> list:
    """Impossible combinations of the history, as messages for the analyst."""
    errors = []
    if values["amt"] <= 0:
        errors.append("The amount must be above 0.")
    if values["count_1h"] > values["count_24h"]:
        errors.append("Purchases in 1 h cannot exceed purchases in 24 h.")
    if (values["count_24h"] == 0) != (values["sum_24h"] == 0):
        errors.append("Purchases and money spent in 24 h must both be 0, or both above 0.")
    minutes = values["minutes"]
    if values["usual_amount"] > 0:   # the card already has a history
        if values["count_1h"] > 0 and minutes > 60:
            errors.append("With a purchase in the last hour, the last one is at most 60 minutes ago.")
        if values["count_24h"] == 0 and minutes <= 1440:
            errors.append("With no purchase in 24 h, the last one is more than 1440 minutes ago.")
        if values["count_24h"] > 0 and minutes > 1440:
            errors.append("With a purchase in 24 h, the last one is at most 1440 minutes ago.")
    elif values["count_24h"] > 0:
        errors.append("A card with purchases in 24 h has a usual amount above 0.")
    return errors


def build_row(values: dict) -> pd.DataFrame:
    """One line with the features of the model. Usual amount 0 = first purchase of the card."""
    hour = values["hour"]
    first = values["usual_amount"] == 0
    row = {
        "amt": values["amt"],
        "city_pop": values["city_pop"],
        "hour_of_day": hour,
        "day_of_week": DAYS.index(values["day"]),
        "is_night": int(hour >= config.NIGHT_START_HOUR or hour < config.NIGHT_END_HOUR),
        "age": values["age"],
        **{f"cat_{c}": int(values["category"] == c) for c in config.CATEGORIES},
        "cust_tx_count_1h": values["count_1h"],
        "cust_tx_count_24h": values["count_24h"],
        "cust_amt_sum_24h": values["sum_24h"],
        "amt_to_cust_mean": np.nan if first else values["amt"] / values["usual_amount"],
        "secs_since_last_tx": np.nan if first else values["minutes"] * 60,
    }
    return pd.DataFrame([row])[MODEL_FEATURES]


def score(values: dict, scorer) -> dict:
    row = build_row(values)
    probability = float(modeling.predict_scores(scorer.model, row)[0])
    return {
        "score": probability,
        "risk": scoring.risk_levels([probability], scorer.threshold, scorer.high_risk_threshold)[0],
        "context": alerts_sink.context_of(row.iloc[0].to_dict()),
        "shap": scoring.top_contributions(modeling.shap_values(scorer.model, row))[0],
    }


def to_form(row: pd.Series) -> dict:
    """A line of silver -> the values of the form."""
    ratio = row["amt_to_cust_mean"]
    first = pd.isna(ratio) or ratio == 0
    return {
        "amt": round(float(row["amt"]), 2),
        "category": next(c for c in config.CATEGORIES if row[f"cat_{c}"] == 1),
        "hour": int(row["hour_of_day"]),
        "day": DAYS[int(row["day_of_week"])],
        "age": int(row["age"]),
        "city_pop": int(row["city_pop"]),
        "count_1h": int(row["cust_tx_count_1h"]),
        "count_24h": int(row["cust_tx_count_24h"]),
        "sum_24h": round(float(row["cust_amt_sum_24h"]), 2),
        "usual_amount": 0.0 if first else round(float(row["amt"] / ratio), 2),
        "minutes": 0.0 if first else round(float(row["secs_since_last_tx"]) / 60, 1),
    }


def examples(path=config.SILVER_PATH) -> dict:
    """Two real transactions of the test period: the first large fraud and a first ordinary purchase."""
    columns = ["trans_ts", TARGET, *MODEL_FEATURES]
    test = pd.read_parquet(path, columns=columns, filters=[("split", "==", "test")]).sort_values("trans_ts")
    test = test[test["amt_to_cust_mean"].notna()]
    fraud = test[(test[TARGET] == 1) & (test["amt"] > 500)].iloc[0]
    normal = test[(test[TARGET] == 0) & test["amt"].between(20, 60) & test["hour_of_day"].between(10, 17)].iloc[0]
    return {"Suspicious example": to_form(fraud), "Normal example": to_form(normal)}

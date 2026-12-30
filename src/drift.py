"""Phase 4 - Data drift and model drift, month by month over the test period.

Data drift   have the inputs of the model changed since the training period? Measured with the PSI
             (Population Stability Index): under 0.10 stable, above 0.25 a clear change.
Model drift  does the deployed model still find the frauds? PR-AUC, recall and precision of each
             month, compared with the validation period.

The result is written to reports/drift.json, read by the MLOps page. It is computed on historical
periods with their labels, not on the live stream.

Run (after a new champion, or whenever you want to check):
    docker compose exec spark python -m src.drift
"""
import json
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import xgboost as xgb

from src import config, modeling, tracking
from src.features import CATEGORY_FEATURES, TARGET

NUMERIC = {   # column: name shown in the dashboard
    "amt": "amount",
    "hour_of_day": "hour of the day",
    "age": "age",
    "city_pop": "city size",
    "cust_tx_count_24h": "transactions in 24 h",
    "cust_amt_sum_24h": "money spent in 24 h",
    "amt_to_cust_mean": "amount vs usual",
    "secs_since_last_tx": "time since the last transaction",
}
CATEGORY_COLUMNS = CATEGORY_FEATURES


def psi(reference_share: np.ndarray, current_share: np.ndarray) -> float:
    """Distance between two distributions given as shares per bin."""
    reference = np.clip(reference_share, 1e-4, None)
    current = np.clip(current_share, 1e-4, None)
    return float(np.sum((current - reference) * np.log(current / reference)))


def numeric_psi(reference: pd.Series, current: pd.Series) -> float:
    """PSI with 10 bins that each hold about 10% of the reference values."""
    reference, current = reference.dropna(), current.dropna()
    inner = np.unique(np.quantile(reference, np.linspace(0.1, 0.9, 9)))
    edges = np.concatenate([[-np.inf], inner, [np.inf]])
    shares = [np.histogram(values, edges)[0] / max(len(values), 1) for values in (reference, current)]
    return psi(*shares)


def feature_drift(reference: pd.DataFrame, current: pd.DataFrame) -> dict:
    """{feature name: PSI of the current rows against the reference rows}."""
    result = {name: numeric_psi(reference[column], current[column]) for column, name in NUMERIC.items()}
    result["category"] = psi(reference[CATEGORY_COLUMNS].mean().to_numpy(), current[CATEGORY_COLUMNS].mean().to_numpy())
    return result


def report(train: pd.DataFrame, valid: pd.DataFrame, test: pd.DataFrame, model, threshold: float) -> dict:
    """Both drifts for each month of the test period."""
    reference = modeling.evaluate(valid, modeling.predict_scores(model, valid), threshold)
    months, drifts = [], {}
    for month, rows in test.groupby(test["trans_ts"].dt.strftime("%Y-%m")):
        drifts[month] = feature_drift(train, rows)
        worst = max(drifts[month], key=drifts[month].get)
        line = {"month": month, "rows": len(rows), "frauds": int(rows[TARGET].sum()),
                "max_psi": drifts[month][worst], "max_psi_feature": worst,
                "pr_auc": None, "recall": None, "precision": None}
        if 0 < line["frauds"] < len(rows):   # the metrics need both frauds and normal purchases
            metrics = modeling.evaluate(rows, modeling.predict_scores(model, rows), threshold)
            line.update({name: metrics[name] for name in ("pr_auc", "recall", "precision")})
        months.append(line)

    whole = feature_drift(train, test)
    features = []
    for name, value in sorted(whole.items(), key=lambda item: -item[1]):
        worst_month = max(drifts, key=lambda month: drifts[month][name])
        features.append({"name": name, "psi_test": value,
                         "psi_worst": drifts[worst_month][name], "worst_month": worst_month})
    return {
        "reference": {name: reference[name] for name in ("pr_auc", "recall", "precision")},
        "months": months,
        "features": features,
    }


def main() -> None:
    model = xgb.XGBClassifier()
    model.load_model(config.MODEL_PATH)
    threshold = json.loads(config.THRESHOLD_PATH.read_text())["threshold"]
    print("loading the data...")
    train, valid, test = modeling.split_by_time(modeling.load_silver())
    result = {
        "date": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model_sha256": tracking.file_hash(config.MODEL_PATH),
        **report(train, valid, test, model, threshold),
    }
    config.DRIFT_PATH.write_text(json.dumps(result, indent=2))
    print(pd.DataFrame(result["months"]).to_string(index=False, float_format="{:.3f}".format))
    print(f"\nwritten: {config.DRIFT_PATH.name}")


if __name__ == "__main__":
    main()

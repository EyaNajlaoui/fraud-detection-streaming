"""Results of phase 1, read from the files written by train.py. Nothing is typed by hand."""
import json

import pandas as pd

from src import config

NAMES = {
    "amt": "Amount", "cust_amt_sum_24h": "Money spent in 24 h", "cust_tx_count_24h": "Transactions in 24 h",
    "cust_tx_count_1h": "Transactions in 1 h", "hour_of_day": "Hour", "is_night": "Night",
    "amt_to_cust_mean": "Amount vs usual amount", "secs_since_last_tx": "Time since last transaction",
    "age": "Age", "city_pop": "City size", "day_of_week": "Day of the week",
}


def load_metrics(path=config.METRICS_PATH) -> dict:
    return json.loads(path.read_text())


def confusion(metrics: dict, model: str = "xgboost_tuned") -> dict:
    """The 4 cases of the test period, rebuilt from the saved recall and number of alerts."""
    period, result = metrics["periods"]["test"], metrics["test"][model]
    caught = round(result["recall"] * period["frauds"])
    false_alerts = result["n_alerts"] - caught
    missed = period["frauds"] - caught
    return {
        "caught": caught, "false_alerts": false_alerts, "missed": missed,
        "normal": period["rows"] - period["frauds"] - false_alerts,
    }


def importance(path=config.SHAP_PATH, n: int = 8) -> pd.DataFrame:
    """The n features with the highest mean |SHAP value|, with readable names."""
    table = pd.read_csv(path).nlargest(n, "mean_abs_shap")
    table["name"] = [NAMES.get(f, f.replace("cat_", "Category: ")) for f in table["feature"]]
    return table[["name", "mean_abs_shap"]]


def load_history(path=config.RETRAIN_HISTORY_PATH) -> list:
    """The retraining runs, oldest first. Empty before the first one."""
    return json.loads(path.read_text()) if path.exists() else []


def load_drift(path=config.DRIFT_PATH):
    """The report of src.drift, or None if it was never computed."""
    return json.loads(path.read_text()) if path.exists() else None


def registry(history: list) -> list:
    """The model versions known by the retraining history, newest first, with their status."""
    if not history:
        return []
    first = history[0]
    versions = {first["champion_version"]: {
        "version": first["champion_version"], "origin": "first training", "date": None,
        "metrics": first["champion"], "status": "Previous champion",
    }}
    champion = first["champion_version"]
    for run in history:
        versions[run["challenger_version"]] = {
            "version": run["challenger_version"], "origin": "retraining", "date": run["date"],
            "metrics": run["challenger"], "status": "Previous champion" if run["promoted"] else "Rejected",
        }
        champion = run["challenger_version"] if run["promoted"] else run["champion_version"]
    if champion in versions:
        versions[champion]["status"] = "Champion"
    return [versions[number] for number in sorted(versions, reverse=True)]


def data_status(value: float) -> str:
    if value >= config.PSI_HIGH:
        return "High"
    return "Moderate" if value >= config.PSI_MODERATE else "Stable"


def model_status(month: dict, reference: dict) -> str:
    """"Check" when a metric of a month is clearly under the validation period."""
    if month["pr_auc"] is None:
        return "No fraud"
    limits = {"pr_auc": config.METRIC_DROP, "recall": config.METRIC_DROP, "precision": config.PRECISION_DROP}
    dropped = any(reference[name] - month[name] > limit for name, limit in limits.items())
    return "Check" if dropped else "Stable"


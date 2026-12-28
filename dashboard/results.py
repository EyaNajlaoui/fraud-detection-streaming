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

"""Drift measures and the model registry shown on the MLOps page."""
import numpy as np
import pandas as pd

import sys
from src import config, drift, modeling
from src.features import MODEL_FEATURES, TARGET

sys.path.insert(0, str(config.ROOT / "dashboard"))
import results  # noqa: E402


def period(seed: int, start: str, rows: int = 600, amount_factor: float = 1.0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    df = pd.DataFrame(rng.random((rows, len(MODEL_FEATURES))) * 100, columns=MODEL_FEATURES)
    for column in [*drift.NUMERIC, *drift.CATEGORY_COLUMNS]:
        if column not in df:
            df[column] = rng.random(rows)
    one_hot = np.eye(len(drift.CATEGORY_COLUMNS))[rng.integers(0, len(drift.CATEGORY_COLUMNS), rows)]
    df[drift.CATEGORY_COLUMNS] = one_hot
    df["amt"] = rng.random(rows) * 100 * amount_factor
    df[TARGET] = (df["amt"] > 85).astype(int)
    df["is_first_fraud"] = df[TARGET] == 1
    df["trans_ts"] = pd.date_range(start, periods=rows, freq="2h")
    return df


def test_psi_sees_a_change_of_distribution():
    reference = pd.Series(np.random.default_rng(1).normal(50, 10, 5000))
    same = pd.Series(np.random.default_rng(2).normal(50, 10, 5000))
    assert drift.numeric_psi(reference, same) < 0.02
    assert drift.numeric_psi(reference, same + 20) > 0.25


def test_report_has_one_line_per_month():
    train, valid = period(1, "2019-01-01"), period(2, "2019-06-01")
    test = period(3, "2020-01-01", rows=600, amount_factor=2.0)   # 50 days, higher amounts
    model = modeling.fit_xgboost(train, np.ones(len(train)), valid, {"n_estimators": 5})

    result = drift.report(train, valid, test, model, 0.5)

    assert [line["month"] for line in result["months"]] == ["2020-01", "2020-02"]
    assert sum(line["rows"] for line in result["months"]) == 600
    assert result["features"][0]["name"] == "amount"   # the feature that changed comes first
    assert result["features"][0]["psi_test"] > 0.25


def test_statuses():
    assert [results.data_status(value) for value in (0.05, 0.15, 0.4)] == ["Stable", "Moderate", "High"]
    reference = {"pr_auc": 0.98, "recall": 0.97, "precision": 0.83}

    def status(pr_auc, recall, precision):
        return results.model_status({"pr_auc": pr_auc, "recall": recall, "precision": precision}, reference)

    assert status(0.97, 0.96, 0.76) == "Stable"
    assert status(0.97, 0.80, 0.83) == "Check"
    assert status(0.97, 0.96, 0.66) == "Check"
    assert status(None, None, None) == "No fraud"


def test_registry_gives_the_champion():
    def run(number, promoted, champion=1):
        return {"date": "2026-12-30T10:00:00", "champion_version": champion, "challenger_version": number,
                "champion": {}, "challenger": {}, "promoted": promoted}

    def statuses(history):
        return {item["version"]: item["status"] for item in results.registry(history)}

    assert results.registry([]) == []
    assert statuses([run(2, False), run(5, False)]) == {1: "Champion", 2: "Rejected", 5: "Rejected"}
    assert statuses([run(2, True), run(3, False, champion=2)]) == {1: "Previous champion", 2: "Champion", 3: "Rejected"}

"""Retraining with the analyst decisions, on invented data and a temporary model registry."""
import json

import numpy as np
import pandas as pd
import pytest
import xgboost as xgb

from src import config, modeling, retrain, tracking
from src.features import MODEL_FEATURES, TARGET


def period(seed: int, rows: int = 300) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    df = pd.DataFrame(rng.random((rows, len(MODEL_FEATURES))) * 100, columns=MODEL_FEATURES)
    df[TARGET] = (df["amt"] > 85).astype(int)
    df["is_first_fraud"] = df[TARGET] == 1
    df["trans_num"] = [f"t{seed}-{i}" for i in range(rows)]
    return df


@pytest.fixture
def setup(tmp_path):
    """A small champion and the files that src.train writes next to it."""
    train, valid, test = period(1), period(2), period(3)
    model = modeling.fit_xgboost(train, np.ones(len(train)), valid, {"n_estimators": 5})
    paths = {name: tmp_path / file for name, file in (
        ("model_path", "xgb_fraud.json"), ("threshold_path", "threshold.json"),
        ("metrics_path", "metrics.json"), ("params_path", "best_params.json"))}
    model.save_model(paths["model_path"])
    paths["threshold_path"].write_text(json.dumps({"threshold": 0.5, "features": MODEL_FEATURES}))
    paths["params_path"].write_text(json.dumps({"params": {"n_estimators": 8}}))
    paths["metrics_path"].write_text(json.dumps({
        "thresholds_chosen_on_validation": {"xgboost_tuned": 0.5, "amount_rule_usd": 85.0},
        "periods": {"test": {}},
        "validation": {"xgboost_tuned": modeling.evaluate(valid, modeling.predict_scores(model, valid), 0.5)},
        "test": {"xgboost_tuned": modeling.evaluate(test, modeling.predict_scores(model, test), 0.5)},
    }))
    options = {"paths": paths, "history_path": tmp_path / "history.json",
               "tracking_uri": (tmp_path / "mlruns").as_uri()}
    labels = {"t3-0": 1, "t3-1": 0}
    return (train, valid, test, labels), options


def test_reviewed_transactions_leave_the_test_period():
    test = period(3, rows=10)
    feedback, rest = retrain.split_feedback(test, {"t3-0": 1, "t3-1": 0, "unknown": 1})
    assert list(feedback[TARGET]) == [1, 0]        # the analyst's label, not the dataset's
    assert len(rest) == 8 and not rest["trans_num"].isin(feedback["trans_num"]).any()


def test_decision_needs_a_real_gain():
    champion = {"pr_auc": 0.90, "cost": 1000.0}
    assert retrain.decide(champion, {"pr_auc": 0.90, "cost": 900.0})[0]
    assert not retrain.decide(champion, {"pr_auc": 0.90, "cost": 995.0})[0]
    assert not retrain.decide(champion, {"pr_auc": 0.80, "cost": 500.0})[0]


@pytest.mark.parametrize("better", [True, False])
def test_only_a_better_model_replaces_the_champion(setup, monkeypatch, better):
    data, options = setup
    monkeypatch.setattr(retrain, "decide", lambda champion, challenger: (better, "test"))
    before = options["paths"]["model_path"].read_bytes()

    line = retrain.retrain(*data, **options)

    champion = tracking.champion_version(tracking.connect(options["tracking_uri"]))
    assert line["promoted"] is better
    assert (options["paths"]["model_path"].read_bytes() != before) is better
    assert int(champion.version) == (2 if better else 1)
    report = json.loads(options["paths"]["metrics_path"].read_text())
    assert report["periods"]["test"].get("rows") == (298 if better else None)
    assert len(json.loads(options["history_path"].read_text())) == 1


@pytest.mark.parametrize("better", [True, False])
def test_same_decisions_are_not_used_twice(setup, monkeypatch, better):
    data, options = setup
    monkeypatch.setattr(retrain, "decide", lambda champion, challenger: (better, "test"))
    assert retrain.retrain(*data, **options) is not None
    assert retrain.retrain(*data, **options) is None


def test_no_decision_no_training(setup):
    (train, valid, test, _), options = setup
    assert retrain.retrain(train, valid, test, {}, **options) is None


def test_nothing_to_learn(setup, monkeypatch):
    data, options = setup
    history, model = options["history_path"], options["paths"]["model_path"]
    labels = data[3]
    assert retrain.nothing_to_learn({}, history, model) == "no analyst decision yet"
    assert retrain.nothing_to_learn(labels, history, model) is None
    monkeypatch.setattr(retrain, "decide", lambda champion, challenger: (False, "test"))
    retrain.retrain(*data, **options)
    assert "no new decision" in retrain.nothing_to_learn(labels, history, model)
    assert retrain.nothing_to_learn({**labels, "t3-2": 1}, history, model) is None


def test_airflow_image_uses_the_same_versions_as_spark():
    def pins(folder):
        lines = (config.ROOT / folder / "requirements.txt").read_text().splitlines()
        return {line.split("==")[0]: line for line in lines if "==" in line}

    spark = pins("spark")
    assert all(spark[name] == line for name, line in pins("airflow").items())

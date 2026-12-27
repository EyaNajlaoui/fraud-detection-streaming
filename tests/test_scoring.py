"""Phase 2 - Unit tests for scoring.py.

The real model is not on GitHub, so a tiny one is trained here on invented data.

Run:  docker compose exec spark pytest -q
"""
import json

import numpy as np
import pandas as pd
import pytest

from src import config, modeling, scoring
from src.features import MODEL_FEATURES, TARGET


@pytest.fixture(scope="module")
def data():
    """Invented rule: a transaction is a fraud when the amount is above 80."""
    rng = np.random.default_rng(0)
    df = pd.DataFrame(rng.uniform(0, 1, (600, len(MODEL_FEATURES))), columns=MODEL_FEATURES)
    df["amt"] = rng.uniform(0, 100, 600)
    df[TARGET] = (df["amt"] > 80).astype(int)
    return df


@pytest.fixture(scope="module")
def files(data, tmp_path_factory):
    """Model and threshold saved like in train.py."""
    folder = tmp_path_factory.mktemp("models")
    model = modeling.fit_xgboost(data[:400], np.ones(400), data[400:], {"n_estimators": 20, "max_depth": 3})
    model.save_model(folder / "model.json")
    (folder / "threshold.json").write_text(json.dumps({"threshold": 0.3, "features": MODEL_FEATURES}))
    return model, folder / "model.json", folder / "threshold.json"


def test_risk_levels_and_their_limits():
    levels = scoring.risk_levels([0.0, 0.0899, 0.09, 0.79, 0.80, 1.0], threshold=0.09, high_risk_threshold=0.80)
    assert list(levels) == [None, None, "MEDIUM", "MEDIUM", "HIGH", "HIGH"]


def test_high_threshold_is_never_below_the_alert_threshold(files, tmp_path):
    _, model_path, _ = files
    path = tmp_path / "threshold.json"
    path.write_text(json.dumps({"threshold": 0.95, "features": MODEL_FEATURES}))
    assert scoring.load_scorer(model_path, path).high_risk_threshold == 0.95


def contributions(**values):
    row = np.zeros((1, len(MODEL_FEATURES)))
    for name, value in values.items():
        row[0, MODEL_FEATURES.index(name)] = value
    return row


def test_main_reason_is_the_strongest_push_towards_fraud():
    # age has the largest value, but it pushes towards "legit"
    assert scoring.main_reasons(contributions(amt=1.0, is_night=2.0, age=-5.0))[0] == "night"


def test_category_columns_are_added_together():
    row = contributions(amt=1.0, cat_travel=0.7, cat_home=0.6)
    assert scoring.main_reasons(row)[0] == "category"
    row = contributions(amt=1.0, cat_travel=1.5, cat_home=-1.0)
    assert scoring.main_reasons(row)[0] == "amount"


def test_every_model_feature_has_a_text():
    names = {"category" if f.startswith("cat_") else f for f in MODEL_FEATURES}
    assert names == set(scoring.REASONS)


def test_scores_are_those_of_the_model(data, files):
    model, *paths = files
    shuffled = data[data.columns[::-1]]   # the order of the columns must not matter
    scored = scoring.score_transactions(shuffled, scoring.load_scorer(*paths))
    assert np.array_equal(scored["fraud_score"], modeling.predict_scores(model, data))


def test_only_alerts_have_a_reason(data, files):
    _, *paths = files
    scored = scoring.score_transactions(data, scoring.load_scorer(*paths))
    alerts = scored["fraud_score"] >= 0.3
    assert alerts.any() and not alerts.all()
    assert scored.loc[alerts, "risk_level"].isin(["MEDIUM", "HIGH"]).all()
    assert set(scored.loc[alerts, "main_reason"]) == {"amount"}   # the only useful feature here
    assert scored.loc[~alerts, ["risk_level", "main_reason"]].isna().all().all()


def test_missing_history_is_accepted(data, files):
    _, *paths = files
    first = data.head(3).assign(amt_to_cust_mean=np.nan, secs_since_last_tx=np.nan)
    assert scoring.score_transactions(first, scoring.load_scorer(*paths))["fraud_score"].notna().all()


def test_empty_batch(data, files):
    _, *paths = files
    assert len(scoring.score_transactions(data.head(0), scoring.load_scorer(*paths))) == 0


def test_model_with_other_features_is_refused(files, tmp_path):
    _, model_path, _ = files
    path = tmp_path / "threshold.json"
    path.write_text(json.dumps({"threshold": 0.3, "features": MODEL_FEATURES[::-1]}))
    with pytest.raises(ValueError, match="features"):
        scoring.load_scorer(model_path, path)

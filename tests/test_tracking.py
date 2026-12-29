"""The model registry, tested in a temporary folder (no MLflow server needed)."""
import json

import numpy as np
import pytest
import xgboost as xgb
from mlflow import MlflowClient

from src import tracking


def write_training(folder, seed: int, threshold: float = 0.2) -> dict:
    """A tiny model and the files that src.train writes next to it."""
    rng = np.random.default_rng(seed)
    x, y = rng.random((80, 3)), rng.integers(0, 2, 80)
    model = xgb.XGBClassifier(n_estimators=3, early_stopping_rounds=2)
    model.fit(x, y, eval_set=[(x, y)], verbose=False)

    paths = {name: folder / f"{name}.json" for name in ("model", "threshold", "metrics", "params")}
    model.save_model(paths["model"])
    paths["threshold"].write_text(json.dumps({"threshold": threshold, "features": ["a", "b", "c"]}))
    paths["metrics"].write_text(json.dumps({
        "thresholds_chosen_on_validation": {"xgboost_tuned": threshold},
        "validation": {"xgboost_tuned": {"pr_auc": 0.9}},
        "test": {"xgboost_tuned": {"pr_auc": 0.8}},
    }))
    paths["params"].write_text(json.dumps({"params": {"max_depth": 3}}))
    return {f"{name}_path": path for name, path in paths.items()}


@pytest.fixture
def uri(tmp_path):
    return (tmp_path / "mlruns").as_uri()


def test_same_model_is_recorded_once(tmp_path, uri):
    files = write_training(tmp_path, seed=1)
    assert tracking.record_champion(**files, tracking_uri=uri) == (1, True)
    assert tracking.record_champion(**files, tracking_uri=uri) == (1, False)


def test_new_model_becomes_champion_with_its_metrics(tmp_path, uri):
    tracking.record_champion(**write_training(tmp_path, seed=1), tracking_uri=uri)
    version, new = tracking.record_champion(**write_training(tmp_path, seed=2), tracking_uri=uri)

    client = MlflowClient(uri)
    champion = tracking.champion_version(client)
    assert (version, new, int(champion.version)) == (2, True, 2)
    run = client.get_run(champion.run_id)
    assert run.data.metrics == {"valid_pr_auc": 0.9, "test_pr_auc": 0.8}
    assert run.data.params["max_depth"] == "3"


def test_files_of_two_trainings_are_refused(tmp_path, uri):
    files = write_training(tmp_path, seed=1)
    files["threshold_path"].write_text(json.dumps({"threshold": 0.5, "features": ["a"]}))
    with pytest.raises(ValueError, match="two different trainings"):
        tracking.record_champion(**files, tracking_uri=uri)

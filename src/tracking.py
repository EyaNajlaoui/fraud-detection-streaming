"""Phase 4 - Records a trained model in MLflow: parameters, metrics, files and model version.

The registry keeps every version of the model "klyrisk-fraud". The alias "champion" marks the
version that is deployed, the one in models/xgb_fraud.json.

Run (records the deployed model, without training it again):
    docker compose --profile mlops up -d mlflow
    docker compose exec spark python -m src.tracking
MLflow UI: http://localhost:5000
"""
import hashlib
import json
import os
from pathlib import Path

# Fail after a few seconds (not minutes) when the MLflow server is stopped
os.environ.setdefault("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "1")
os.environ.setdefault("MLFLOW_HTTP_REQUEST_TIMEOUT", "20")

import mlflow
import mlflow.xgboost
import xgboost as xgb
from mlflow import MlflowClient
from mlflow.exceptions import MlflowException

from src import config

CHAMPION = "champion"
MODEL_NAME = "klyrisk-fraud"


def file_hash(path: Path) -> str:
    """Fingerprint of a model file: the same model is recorded only once."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def champion_version(client: MlflowClient, name: str = MODEL_NAME):
    """The deployed version in the registry, or None if nothing is recorded yet."""
    try:
        return client.get_model_version_by_alias(name, CHAMPION)
    except MlflowException as error:
        if error.error_code in ("RESOURCE_DOES_NOT_EXIST", "INVALID_PARAMETER_VALUE"):
            return None
        raise


def run_content(model_path: Path, threshold_path: Path, metrics_path: Path, params_path: Path):
    """(model, parameters, metrics) of the run, read from the files written by src.train."""
    threshold = json.loads(Path(threshold_path).read_text())
    report = json.loads(Path(metrics_path).read_text())
    reported = report["thresholds_chosen_on_validation"]["xgboost_tuned"]
    if abs(reported - threshold["threshold"]) > 1e-9:
        raise ValueError("metrics.json and threshold.json come from two different trainings: "
                         "run  python -m src.train  again.")

    model = xgb.XGBClassifier()
    model.load_model(model_path)
    params = json.loads(Path(params_path).read_text())["params"] if Path(params_path).exists() else {}
    params = {
        **params,
        "threshold": threshold["threshold"],
        "n_features": len(threshold["features"]),
        "trees_used": model.best_iteration + 1,
        "negative_sample_rate": config.NEGATIVE_SAMPLE_RATE,
        "review_cost_usd": config.ALERT_REVIEW_COST,
        "random_state": config.RANDOM_STATE,
    }
    metrics = {
        f"{prefix}_{name}": value
        for prefix, period in (("valid", "validation"), ("test", "test"))
        for name, value in report[period]["xgboost_tuned"].items()
    }
    return model, params, metrics


def connect(tracking_uri: str = config.MLFLOW_TRACKING_URI) -> MlflowClient:
    mlflow.set_tracking_uri(tracking_uri)
    return MlflowClient()


def log_version(client: MlflowClient, run_name: str, files: dict, tags: dict = None) -> int:
    """Log one training as a run and a new version of the model. Return the version number.

    files: model_path, threshold_path, metrics_path and params_path, as written by src.train.
    The alias "champion" is not moved here: recording a model is not deploying it.
    """
    model, params, metrics = run_content(**files)
    fingerprint = file_hash(files["model_path"])
    mlflow.set_experiment(config.MLFLOW_EXPERIMENT)
    with mlflow.start_run(run_name=run_name) as run:
        mlflow.set_tags({"data": "Sparkov (simulated)", "model_sha256": fingerprint, **(tags or {})})
        mlflow.log_params(params)
        mlflow.log_metrics(metrics)
        mlflow.log_artifact(str(files["threshold_path"]))
        mlflow.log_artifact(str(files["metrics_path"]))
        mlflow.xgboost.log_model(
            model, artifact_path="model", registered_model_name=MODEL_NAME, model_format="json",
            pip_requirements=[f"xgboost=={xgb.__version__}"],
        )
    version = client.search_model_versions(f"run_id='{run.info.run_id}'")[0].version
    for key, value in {"model_sha256": fingerprint, **(tags or {})}.items():
        client.set_model_version_tag(MODEL_NAME, version, key, value)
    return int(version)


def record_champion(
    model_path: Path = config.MODEL_PATH,
    threshold_path: Path = config.THRESHOLD_PATH,
    metrics_path: Path = config.METRICS_PATH,
    params_path: Path = config.BEST_PARAMS_PATH,
    tracking_uri: str = config.MLFLOW_TRACKING_URI,
):
    """Record the deployed model as champion. Return (version, True if it is a new one)."""
    files = {"model_path": model_path, "threshold_path": threshold_path,
             "metrics_path": metrics_path, "params_path": params_path}
    run_content(**files)   # fails now if the files do not belong together
    client = connect(tracking_uri)
    current = champion_version(client)
    if current is not None and current.tags.get("model_sha256") == file_hash(model_path):
        return int(current.version), False
    version = log_version(client, "deployed model", files)
    client.set_registered_model_alias(MODEL_NAME, CHAMPION, str(version))   # the server wants text
    return version, True


def main() -> None:
    try:
        version, new = record_champion()
    except MlflowException as error:
        raise SystemExit(
            f"MLflow does not answer at {config.MLFLOW_TRACKING_URI}.\n"
            f"Start it: docker compose --profile mlops up -d mlflow\n({error.message[:200]})"
        )
    state = "recorded as" if new else "already recorded as"
    print(f"deployed model {state} {MODEL_NAME} version {version} (alias: {CHAMPION})")


if __name__ == "__main__":
    main()

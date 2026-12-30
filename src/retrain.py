"""Phase 4 - Retrains the model with the analyst decisions and keeps the better of the two.

    1. reads the alerts marked CONFIRMED_FRAUD or FALSE_POSITIVE in PostgreSQL
    2. adds these transactions to the training data, with the analyst's label
    3. trains a challenger with the same hyperparameters as the deployed model (champion)
    4. compares both on the VALIDATION period: the challenger is deployed only if it is better
    5. records the challenger in MLflow and adds a line to reports/retraining_history.json

The reviewed transactions come from the test period. They are removed from the test period before
it is measured, so no model is evaluated on a transaction it has learned. The test period only
reports the result, it never decides.

Run (streaming stopped):
    docker compose --profile mlops up -d mlflow
    docker compose exec spark python -m src.retrain
Every week, Airflow runs it: airflow/dags/retrain_fraud_model.py
"""
import argparse
import copy
import hashlib
import json
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import xgboost as xgb
from mlflow.exceptions import MlflowException

from src import alerts_sink, config, modeling, tracking
from src.features import MODEL_FEATURES, TARGET

LABELS = {"CONFIRMED_FRAUD": 1, "FALSE_POSITIVE": 0}   # "Under investigation" has no label yet
SKIP_CODE = 99   # the default "skip this task" code of the Airflow BashOperator

PATHS = {
    "model_path": config.MODEL_PATH,
    "threshold_path": config.THRESHOLD_PATH,
    "metrics_path": config.METRICS_PATH,
    "params_path": config.BEST_PARAMS_PATH,
}


def load_feedback(url: str = config.POSTGRES_URL) -> dict:
    """{transaction id: 1 (fraud) or 0 (normal)} for the alerts the analyst has decided."""
    conn = alerts_sink.connect(url)
    try:
        with conn, conn.cursor() as cursor:
            cursor.execute("SELECT trans_num, status FROM fraud_alerts WHERE status IN %s", (tuple(LABELS),))
            return {trans_num: LABELS[status] for trans_num, status in cursor.fetchall()}
    finally:
        conn.close()


def split_feedback(test: pd.DataFrame, labels: dict):
    """(reviewed transactions with the analyst's label, test period without them)."""
    reviewed = test["trans_num"].isin(list(labels))
    feedback = test[reviewed].copy()
    feedback[TARGET] = feedback["trans_num"].map(labels).astype(int)
    return feedback, test[~reviewed]


def decide(champion: dict, challenger: dict):
    """(True to deploy the challenger, reason), from the validation metrics of both models."""
    gain = (champion["cost"] - challenger["cost"]) / champion["cost"] if champion["cost"] else 0.0
    drop = champion["pr_auc"] - challenger["pr_auc"]
    if drop > config.MAX_PR_AUC_DROP:
        return False, f"PR-AUC is lower by {drop:.4f}"
    if gain < config.MIN_COST_GAIN:
        change = "identical" if abs(gain) < 0.0005 else f"{abs(gain):.1%} {'lower' if gain > 0 else 'higher'}"
        return False, f"cost is {change}, at least {config.MIN_COST_GAIN:.0%} lower is needed"
    return True, f"cost is {gain:.1%} lower and PR-AUC is not worse"


def read_history(path: Path) -> list:
    return json.loads(path.read_text()) if path.exists() else []


def signature(labels: dict, model_path: Path) -> str:
    """Fingerprint of (analyst decisions, deployed model): this pair has already been tried."""
    text = json.dumps(sorted(labels.items())) + tracking.file_hash(model_path)
    return hashlib.sha256(text.encode()).hexdigest()


def already_tried(history: list, labels: dict, model_path: Path) -> bool:
    return any(line["signature"] == signature(labels, model_path) for line in history)


def nothing_to_learn(labels: dict, history_path: Path = config.RETRAIN_HISTORY_PATH,
                     model_path: Path = config.MODEL_PATH):
    """Why there is no retraining to run, or None if there is one."""
    if not labels:
        return "no analyst decision yet"
    if already_tried(read_history(history_path), labels, model_path):
        return "no new decision since the last retraining"
    return None


def summary(report: dict) -> dict:
    """The few values of one model kept in the history."""
    return {
        "threshold": report["thresholds_chosen_on_validation"]["xgboost_tuned"],
        **{f"{period}_{name}": report[key]["xgboost_tuned"][name]
           for period, key in (("valid", "validation"), ("test", "test"))
           for name in ("pr_auc", "recall", "precision", "cost")},
    }


def measured(report: dict, model, threshold: float, valid: pd.DataFrame, test: pd.DataFrame) -> dict:
    """A copy of metrics.json with the results of this model and this threshold."""
    report = copy.deepcopy(report)
    report["thresholds_chosen_on_validation"]["xgboost_tuned"] = threshold
    report["validation"]["xgboost_tuned"] = modeling.evaluate(valid, modeling.predict_scores(model, valid), threshold)
    report["test"]["xgboost_tuned"] = modeling.evaluate(test, modeling.predict_scores(model, test), threshold)
    rule_amount = report["thresholds_chosen_on_validation"]["amount_rule_usd"]
    report["test"]["amount_rule"] = modeling.evaluate_rule(test, rule_amount)
    report["periods"]["test"].update(
        rows=len(test), frauds=int(test[TARGET].sum()), first_frauds=int(test["is_first_fraud"].sum()))
    return report


def retrain(train, valid, test, labels: dict, paths: dict = PATHS,
            history_path: Path = config.RETRAIN_HISTORY_PATH,
            tracking_uri: str = config.MLFLOW_TRACKING_URI):
    """Train the challenger, compare, deploy it if better. Return the history line, or None."""
    feedback, test_eval = split_feedback(test, labels)
    if feedback.empty:
        return None
    champion_version, _ = tracking.record_champion(**paths, tracking_uri=tracking_uri)

    # Same decisions and same champion as after an earlier run: nothing new to learn
    history = read_history(history_path)
    if already_tried(history, labels, paths["model_path"]):
        return None

    champion = xgb.XGBClassifier()
    champion.load_model(paths["model_path"])
    champion_threshold = json.loads(paths["threshold_path"].read_text())["threshold"]
    report = json.loads(paths["metrics_path"].read_text())
    champion_report = measured(report, champion, champion_threshold, valid, test_eval)

    params = (json.loads(paths["params_path"].read_text())["params"]
              if paths["params_path"].exists() else None)
    sample, weights = modeling.sample_training_rows(train)
    sample = pd.concat([sample, feedback])
    weights = [*weights, *[1.0] * len(feedback)]
    challenger = modeling.fit_xgboost(sample, weights, valid, params)
    threshold = modeling.choose_threshold(valid[TARGET], modeling.predict_scores(challenger, valid), valid["amt"])
    challenger_report = measured(report, challenger, threshold, valid, test_eval)

    promoted, reason = decide(champion_report["validation"]["xgboost_tuned"],
                              challenger_report["validation"]["xgboost_tuned"])

    client = tracking.connect(tracking_uri)
    with tempfile.TemporaryDirectory() as folder:
        files = {name: Path(folder) / Path(path).name for name, path in paths.items()}
        challenger.save_model(files["model_path"])
        files["threshold_path"].write_text(json.dumps({"threshold": threshold, "features": MODEL_FEATURES}, indent=2))
        files["metrics_path"].write_text(json.dumps(challenger_report, indent=2))
        files["params_path"] = paths["params_path"]
        version = tracking.log_version(client, "retraining", files, tags={
            "decision": "promoted" if promoted else "rejected", "reason": reason,
            "feedback_rows": str(len(feedback)),
        })
        if promoted:
            for name in ("model_path", "threshold_path", "metrics_path"):
                shutil.copyfile(files[name], paths[name])
            client.set_registered_model_alias(tracking.MODEL_NAME, tracking.CHAMPION, str(version))   # the server wants text

    line = {
        "date": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "feedback_frauds": int(feedback[TARGET].sum()),
        "feedback_normal": int((feedback[TARGET] == 0).sum()),
        "champion_version": champion_version,
        "challenger_version": version,
        "champion": summary(champion_report),
        "challenger": summary(challenger_report),
        "promoted": promoted,
        "reason": reason,
        "signature": signature(labels, paths["model_path"]),   # champion after the decision
    }
    history_path.write_text(json.dumps([*history, line], indent=2))
    return line


def publish_reports(test: pd.DataFrame) -> None:
    """SHAP importance and age check of the new champion (read by the dashboard and the README)."""
    from src import train   # imports matplotlib and shap, only needed after a promotion

    model = xgb.XGBClassifier()
    model.load_model(config.MODEL_PATH)
    threshold = json.loads(config.THRESHOLD_PATH.read_text())["threshold"]
    _, age_effect = train.shap_report(model, test)
    train.age_report(test, modeling.predict_scores(model, test) >= threshold, age_effect)


def check() -> None:
    """First task of the Airflow DAG: exit code 99 means "skip", not "failed"."""
    labels = load_feedback()
    reason = nothing_to_learn(labels)
    if reason:
        print(f"skipped: {reason}")
        raise SystemExit(SKIP_CODE)
    print(f"{len(labels)} analyst decisions, retraining is needed")


def main() -> None:
    labels = load_feedback()
    if not labels:
        raise SystemExit("No analyst decision yet: mark alerts as Confirmed fraud or False positive "
                         "on the Alerts page, then run this again.")
    frauds = sum(labels.values())
    print(f"analyst decisions: {frauds} confirmed frauds, {len(labels) - frauds} false positives")
    print("loading the data and training the challenger (a few minutes)...")
    train, valid, test = modeling.split_by_time(modeling.load_silver(extra_columns=("trans_num",)))
    try:
        line = retrain(train, valid, test, labels)
    except MlflowException as error:
        raise SystemExit(f"MLflow error ({config.MLFLOW_TRACKING_URI}). Is it started?\n"
                         f"docker compose --profile mlops up -d mlflow\n{error.message[:300]}")
    if line is None:
        print("nothing new: these decisions are not in the test data, or were already used for this champion.")
        return
    if line["promoted"]:
        publish_reports(split_feedback(test, labels)[1])

    table = pd.DataFrame({"champion": line["champion"], "challenger": line["challenger"]})
    print(table.to_string(float_format="{:,.4f}".format))
    verdict = "PROMOTED to champion" if line["promoted"] else "REJECTED, the champion stays"
    print(f"\nversion {line['challenger_version']} {verdict}: {line['reason']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="only say if a retraining is needed")
    check() if parser.parse_args().check else main()

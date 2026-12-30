# MLflow (phase 4)

Experiment tracking for the fraud model: parameters, metrics (PR-AUC, savings, alerts), model files and versions.

- Start: `docker compose --profile mlops up -d mlflow`
- UI: http://localhost:5000
- Record the deployed model (no new training): `docker compose exec spark python -m src.tracking`
- Model registry: model `klyrisk-fraud`; the alias `champion` marks the deployed version.
- Runs are stored in `mlflow/mlflow.db`, files in `mlflow/artifacts/` (both ignored by Git).
- Retrain with the analyst decisions (streaming stopped): `docker compose exec spark python -m src.retrain`
  The new model becomes champion only if its validation cost is at least 1% lower and its PR-AUC is not worse.
  Do it before emptying `fraud_alerts`: the decisions are stored there.

## Drift

`docker compose exec spark python -m src.drift` writes `reports/drift.json` (data and model drift by
month of the test period), shown on the MLOps page. Run it again after a new champion.

## Weekly retraining (Airflow)

- Start: `docker compose --profile mlops up -d --build airflow mlflow` then open http://localhost:8081
- Login `admin`, password: `docker compose exec airflow cat /opt/airflow/standalone_admin_password.txt`
- DAG `klyrisk_retraining`: `check_decisions` then `retrain_and_compare`, every Sunday at 02:00 UTC.
  Without a new analyst decision, both tasks are skipped.

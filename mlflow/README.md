# MLflow (phase 4)

Experiment tracking for the fraud model: parameters, metrics (PR-AUC, savings, alerts), model files and versions.

- Start: `docker compose --profile mlops up -d mlflow`
- UI: http://localhost:5000
- Record the deployed model (no new training): `docker compose exec spark python -m src.tracking`
- Model registry: model `klyrisk-fraud`; the alias `champion` marks the deployed version.
- Runs are stored in `mlflow/mlflow.db`, files in `mlflow/artifacts/` (both ignored by Git).

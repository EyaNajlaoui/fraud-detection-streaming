"""Phase 4 - Scheduled retraining of the fraud model (every Sunday at 02:00).

Airflow runs only when the streaming job is stopped (12 GB laptop).
Start it with: docker compose --profile mlops up -d airflow mlflow

Planned tasks:
    collect_feedback  ->  rebuild_silver  ->  train_model  ->  check_metrics  ->  publish_model
    - collect_feedback reads the analyst labels (fraud_alerts.status = CONFIRMED_FRAUD /
      FALSE_POSITIVE) from PostgreSQL and adds them to the training data.
    - train_model logs params, metrics and the model to MLflow.
    - check_metrics compares the new PR-AUC and cost savings with the current model.
    - publish_model replaces models/xgb_fraud.json and threshold.json only if better.

TODO (phase 4): write the DAG with PythonOperator or BashOperator calling src.ingest and src.train.
"""

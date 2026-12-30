"""Phase 4 - Weekly retraining of the fraud model with the analyst decisions (Sunday 02:00 UTC).

    check_decisions  ->  retrain_and_compare

check_decisions      skips the run when there is no new analyst decision
retrain_and_compare  runs src.retrain: trains a challenger, compares it with the champion,
                     records it in MLflow and deploys it only if it is better

Airflow runs only when the streaming job is stopped (12 GB laptop):
    docker compose --profile mlops up -d airflow mlflow        http://localhost:8081
"""
from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.bash import BashOperator

# The project is mounted in /project; its libraries are in their own environment (airflow/Dockerfile)
RETRAIN = "PYTHONPATH=/project /home/airflow/klyrisk/bin/python -m src.retrain"

with DAG(
    dag_id="klyrisk_retraining",
    description="Retrain the fraud model with the analyst decisions, keep the better model",
    schedule="0 2 * * 0",
    start_date=datetime(2026, 1, 1),
    catchup=False,        # no run for the past weeks
    max_active_runs=1,    # two trainings at once would not fit in memory
    tags=["klyrisk", "mlops"],
) as dag:
    check_decisions = BashOperator(
        task_id="check_decisions", bash_command=f"{RETRAIN} --check", cwd="/project",
    )
    retrain_and_compare = BashOperator(
        task_id="retrain_and_compare", bash_command=RETRAIN, cwd="/project",
        execution_timeout=timedelta(hours=1),
    )
    check_decisions >> retrain_and_compare

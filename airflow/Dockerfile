# Airflow (phase 4). The libraries of the project live in their own environment, so their
# versions never conflict with those of Airflow. No Java: the retraining does not use Spark.
FROM apache/airflow:2.10.3-python3.11

USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*
USER airflow

COPY requirements.txt /tmp/requirements.txt
# PIP_USER=false: the Airflow image installs in the user folder by default, a venv refuses it
RUN python -m venv /home/airflow/klyrisk \
    && PIP_USER=false /home/airflow/klyrisk/bin/pip install --no-cache-dir -r /tmp/requirements.txt

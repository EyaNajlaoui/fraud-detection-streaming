# Klyrisk — Real-Time Card Fraud Detection

[![CI](https://github.com/EyaNajlaoui/fraud-detection-streaming/actions/workflows/ci.yml/badge.svg)](https://github.com/EyaNajlaoui/fraud-detection-streaming/actions/workflows/ci.yml)

> **See risk clearly.** Score every card transaction in real time, flag the riskiest ones and tell the analyst why.
> An end-to-end pipeline: Kafka (Redpanda), Spark Structured Streaming, XGBoost, SHAP, PostgreSQL, a Streamlit
> dashboard, MLflow and Airflow, all in Docker.
>
> The data is **simulated** (Sparkov dataset): no real customer or card appears in this project.

![PySpark](https://img.shields.io/badge/PySpark-E25A1C?style=flat-square&logo=apachespark&logoColor=white)
![Kafka](https://img.shields.io/badge/Kafka%20API-Redpanda-231F20?style=flat-square&logo=apachekafka&logoColor=white)
![XGBoost](https://img.shields.io/badge/XGBoost-337AB7?style=flat-square)
![SHAP](https://img.shields.io/badge/SHAP-explainability-4361EE?style=flat-square)
![Docker](https://img.shields.io/badge/Docker-0db7ed?style=flat-square&logo=docker&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?style=flat-square&logo=postgresql&logoColor=white)
![Streamlit](https://img.shields.io/badge/Streamlit-FF4B4B?style=flat-square&logo=streamlit&logoColor=white)
![MLflow](https://img.shields.io/badge/MLflow-0194E2?style=flat-square&logo=mlflow&logoColor=white)
![Airflow](https://img.shields.io/badge/Airflow-017CEE?style=flat-square&logo=apacheairflow&logoColor=white)

![Klyrisk dashboard during a live run](docs/images/demo.gif)

*The dashboard during a live run (simulated data): monitoring, then an alert with the reasons behind its score.*

| Test period | XGBoost | Simple rule on the amount |
|---|---|---|
| Frauds caught (recall) | **96.2%** | 73.4% |
| Correct alerts (precision) | **77.9%** | 10.5% |
| Alerts to review | **2,647** | 15,027 |
| Cost: missed frauds + $5 per alert | **$29,921** | $98,679 |

## Business problem

Card fraud must be stopped **before** the money is gone. When a card is stolen, the fraudster usually
makes several purchases in a short time, often at night, online, and for amounts far above the
customer's usual spending. Simple rules such as "flag every purchase above a fixed amount" either miss most
frauds or block many legitimate customers.

This project builds a streaming pipeline that scores each transaction within seconds and raises alerts with
the reasons behind the score (SHAP). Alerts are stored, an analyst confirms or rejects them in a dashboard,
and the model is retrained with these decisions. The alert threshold is chosen by **money**, not by accuracy.

## Architecture

```mermaid
flowchart LR
    CSV[Sparkov CSV] --> Lake[PySpark data lake<br/>bronze and silver]
    Lake --> Train[XGBoost<br/>threshold chosen by cost]
    Lake -- test period --> Producer
    Producer --> Kafka[Redpanda<br/>Kafka API]
    Kafka --> Spark[Spark Structured Streaming<br/>card history, score, SHAP]
    Train -- model --> Spark
    Spark --> DB[(PostgreSQL<br/>alerts and metrics)]
    DB --> Dash[Klyrisk dashboard]
    Dash -- analyst decisions --> DB
    DB --> Retrain[Weekly retraining<br/>Airflow]
    Retrain --> MLflow[MLflow<br/>model registry]
    Retrain -- only if better --> Spark
```

## Data

[Credit Card Transactions Fraud Detection Dataset](https://www.kaggle.com/datasets/kartik2112/fraud-detection).
The data is **simulated**: it was generated with the Sparkov simulator, and the customers, cards and frauds are
not real. It has about 1.85 million card transactions from 1,000 customers at 800 merchants, January 2019 to
December 2020, with the transaction time, merchant category, amount, customer and merchant locations, and a fraud
label. It comes as two files covering two consecutive periods: `fraudTrain.csv` (training) and `fraudTest.csv`
(later period, used for the final test and replayed in streaming).

## Key design choices

- **No data leakage.** Only information known when the transaction is requested is used. The card
  history features look strictly at **earlier** transactions of the same card.
- **Time-based split.** A stolen card produces several frauds within a few days; a random split would put
  some of them in training and the others in test. The model is trained on the past and evaluated on a
  later period, like in production.
- **Behavioural features.** Transactions of the card in the last hour / 24 h, amount compared with the
  card's usual amount, seconds since the previous transaction, night-time purchase, customer age, merchant
  category. Three of the 28 computed features (customer–merchant distance, first purchase at this merchant,
  number of earlier transactions) are not used by the model: removing them did not lower the validation PR-AUC.
- **Privacy and fairness.** Personal columns (name, street, gender, job, zip code) are dropped at ingestion
  and never used by the model. Alerts show only the last 4 digits of the card. Recall is checked by age group (see Results).
- **Same features in batch and streaming.** The batch pipeline uses Spark window functions; the streaming
  job keeps the same card history as state, starting from the end of the training period. Tests check that
  both give the same values.
- **Restart without loss.** Spark saves its position in the topic and the card history in a checkpoint. After
  a stop or a crash, the job continues where it was.
- **Imbalance.** All frauds + 25% of legit transactions for training, legit rows weighted ×4 to keep
  probabilities calibrated.
- **Threshold by business cost.** `cost = missed fraud amount + review cost × alerts`, minimized on a
  validation period. The metric that matters is **PR-AUC** and the **share of fraud money caught**.
- **Explainability.** Each alert keeps its 5 strongest SHAP factors with the real values of the variables. The
  dashboard turns them into sentences with fixed Python rules (no language model).

## Results (test period)

Measured once on the test period of the simulated data (21 June to 31 December 2020: 555,719 transactions,
2,145 frauds). Both thresholds were chosen by cost on an earlier validation period.

| Metric | Tuned XGBoost | Simple rule (`amt >= 254.74`) |
|---|---|---|
| PR-AUC | **0.970** | – |
| Recall | **96.2%** | 73.4% |
| Precision | **77.9%** | 10.5% |
| First fraud of each card caught | **87.4%** (187 / 214) | 66.8% (143 / 214) |
| Fraud amount caught | **98.5%** | 97.9% |
| Alerts (share of transactions) | **2,647** (0.48%) | 15,027 (2.70%) |
| Cost (missed frauds + $5 per alert) | **$29,921** | $98,679 |
| Savings vs. doing nothing | **$1,103,404** | $1,034,647 |

The rule already catches most of the money, because large frauds hold most of it. The model catches more
frauds with **5.7 times fewer alerts**. The first fraud of a card is reported separately: in a real bank the
card would be blocked after the first alert, so this is the one that matters most.

Results by group:

- **Amount:** recall is 91% below $50 and 72% between $50 and $200, against about 99% above $200.
- **Age:** recall is lowest for the 45–54 group (93.4%), and the first fraud is caught for 73% of its cards
  (32 / 44), against 87% overall. The group is small, so the gap must be confirmed on more data.

## Streaming in action

The producer replays the test period as if the payments were arriving live. On a laptop (Spark limited to 4 GB of
RAM), a run of 12,000 transactions at 50 per second gave 51 alerts, with an **average latency of 6.5 s** between
the moment a transaction is sent and its score.

![Producer](docs/images/02_producer.png)

*The producer sends the transactions in time order, 50 per second.*

![Redpanda topic](docs/images/03_redpanda.png)

*The messages in the Redpanda topic: the key is the (simulated) card number, so the transactions of a card stay in order.*

![Spark streaming query](docs/images/04_spark_query.png)

*The scoring query running in the Spark UI: it processes transactions faster than they arrive.*

![Spark streaming statistics](docs/images/05_spark_stats.png)

*Input rate and processing rate during the run: the input stays at 50 transactions per second and Spark processes about 57 per second, so no delay builds up.*

![Spark state](docs/images/06_spark_state.png)

*Duration of each micro-batch (about 5 s or less after the start) and number of cards whose history is kept in the state.*

### Is streaming really the same as batch?

`src/check_streaming.py` runs the real producer and the real streaming job, stops the job cleanly, kills it in the
middle of a micro-batch, restarts it, then compares every result with the batch pipeline.

![End-to-end check](docs/images/08_streaming_check.png)

*After a clean stop and a crash, 6,000 transactions: same scores, alerts and reasons as in batch, none lost, none processed twice.*

## The dashboard

**Real-time monitoring:** throughput, alerts, amount flagged and scoring latency, refreshed every 5 seconds.

![Real-time monitoring](docs/images/10_realtime.png)

**Alerts and investigation:** transaction context, factors that raise or lower the score, and three decisions:
confirmed fraud, false positive or under investigation.

![Alert details with SHAP factors](docs/images/11_alerts_shap.png)

**Model & SHAP:** results compared with the rule, confusion matrix, cost and global feature importance.

![Model page](docs/images/12_model.png)

**Test a transaction:** score an invented purchase with the same model file and thresholds as the streaming job.

![Test a transaction](docs/images/13_test.png)

## MLOps

### Retraining with the analyst's decisions

1. The confirmed frauds and false positives are added to the training data, with the analyst's label.
2. A **challenger** is trained with the same hyperparameters as the deployed model (**champion**).
3. It is deployed only if, on the **validation** period, its cost is at least 1% lower and its PR-AUC is not
   lower by more than 0.001.
4. The reviewed transactions are removed from the test period before it is measured. The test period only
   reports the result, it never decides.

In the last run (10 confirmed frauds, 4 false positives), the challenger cost 0.9% **more** on validation
($9,417 against $9,332): it was **rejected** and the champion stayed.

![Model registry and deployment status](docs/images/14_mlops_registry.png)

**Airflow** runs this every Sunday, and skips the run when there is no new decision.

![Airflow DAG](docs/images/airflow_dag.png)

**MLflow** keeps the parameters, metrics and files of each version.

![MLflow versions](docs/images/mlflow_retraining.png)

### Drift

The champion is measured month by month on the test period, and the inputs of each month are compared with the
training period with the PSI (under 0.10 stable, above 0.25 high).

![Model drift](docs/images/15_mlops_drift.png)

In **December 2020**, there are about twice as many transactions as in the previous months. The card activity
features move clearly (PSI 0.585 for the number of transactions in 24 h). Recall holds at 95.3%, but precision
falls to **65.6%**: more false alarms. The share of frauds is also lower that month, which contributes to it.

![Data drift](docs/images/16_mlops_data_drift.png)

These measures are computed on historical periods with their labels, not on the live stream.

### Tests and CI

73 tests cover the features (same values in batch and streaming), the scoring, the alerts, the dashboard, the
retraining and the drift measures. GitHub Actions runs them on every push, with PostgreSQL.

## How to run

Requirements: Docker Desktop (8 GB of RAM for Docker is enough, see `.wslconfig.example` on Windows).

**1. Batch: data and model**

```bash
docker compose up -d --build                                    # first build takes a few minutes
# put fraudTrain.csv and fraudTest.csv in data/raw/
docker compose exec spark python -m src.ingest                  # CSV -> bronze -> silver
docker compose exec spark python -m src.train                   # model + threshold + reports
docker compose exec spark python -m pytest -q                   # unit tests
```

**2. Streaming: prepare (once)**

```bash
docker compose exec spark python -m src.customer_state          # card history at the end of the training period
docker compose exec redpanda rpk topic create transactions --partitions 3 --replicas 1
```

**3. Streaming: run, in two terminals**

```bash
# terminal 1: scoring (Ctrl+C to stop, same command to resume)
docker compose exec spark python -m src.streaming_job

# terminal 2, once terminal 1 shows "streaming started": send the transactions
docker compose exec spark python -m src.producer --speed 50 --limit 12000
```

The alerts appear in terminal 1 after about 45 seconds. One line per micro-batch is saved in `reports/stream_metrics.csv`.

**4. Check that streaming = batch** (about 3 minutes, on a temporary topic)

```bash
docker compose exec spark python -m src.check_streaming
```

**Start again from zero.** The producer always restarts from the first transaction, so stop the streaming job, then
delete the topic and its checkpoint together, and create the topic again:

```bash
docker compose exec redpanda rpk topic delete transactions
docker compose exec spark rm -rf checkpoints/transactions
docker compose exec redpanda rpk topic create transactions --partitions 3 --replicas 1
```

**5. Dashboard:** http://localhost:8501 (started by `docker compose up`). Run the streaming job to fill it.

**6. MLOps** (stop the streaming job first to free memory)

```bash
docker compose --profile mlops up -d mlflow
docker compose exec spark python -m src.tracking    # record the deployed model (version 1)
docker compose exec spark python -m src.retrain     # retrain with the analyst decisions
docker compose exec spark python -m src.drift       # drift report for the MLOps page

docker compose --profile mlops up -d --build airflow    # then wait 1 to 2 minutes
docker compose exec airflow airflow users reset-password --username admin --password <your-password>
```

Then open http://localhost:8081 and switch on the DAG `klyrisk_retraining`.

| URL | Service |
|---|---|
| http://localhost:8501 | Klyrisk dashboard |
| http://localhost:5000 | MLflow |
| http://localhost:8081 | Airflow |
| http://localhost:8080 | Redpanda Console (topics and messages) |
| http://localhost:4040 | Spark UI (while a job runs) |
| http://localhost:8888 | JupyterLab (notebooks) |

## Project structure

```
fraud-detection-streaming/
├── docker-compose.yml     redpanda, console, postgres, spark, dashboard (+ mlflow, airflow with --profile mlops)
├── spark/                 Docker image (Python 3.11, Java 17, PySpark) and requirements
├── sql/init.sql           fraud_alerts and stream_metrics tables
├── src/
│   ├── ingest.py · features.py · modeling.py · tuning.py · train.py      batch and model
│   ├── producer.py · customer_state.py · scoring.py · streaming_job.py   streaming
│   ├── check_streaming.py · alerts_sink.py                               end-to-end check, alerts
│   └── tracking.py · retrain.py · drift.py                               MLOps
├── dashboard/             Klyrisk dashboard (Streamlit)
├── airflow/               Docker image and weekly retraining DAG
├── mlflow/                experiment tracking and model registry
├── reports/               metrics, retraining history, drift, figures
├── notebooks/             exploration, features, modeling
├── tests/                 unit tests
└── .github/workflows/     CI
```

## Limitations

The model is trained on simulated data; its performance would need to be validated on real transactions.

## Tech stack

PySpark · Spark Structured Streaming · Redpanda (Kafka API) · XGBoost · SHAP · scikit-learn · Optuna ·
Parquet · PostgreSQL · Streamlit · MLflow · Airflow · Docker Compose · pytest · GitHub Actions

---

**Author:** Eya Najlaoui · [Portfolio](https://eya-najlaoui.vercel.app) · [LinkedIn](https://www.linkedin.com/in/eya-najlaoui/) · [GitHub](https://github.com/EyaNajlaoui)
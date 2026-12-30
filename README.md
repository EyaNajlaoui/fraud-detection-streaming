# Klyrisk — Real-Time Card Fraud Detection

[![CI](https://github.com/EyaNajlaoui/fraud-detection-streaming/actions/workflows/ci.yml/badge.svg)](https://github.com/EyaNajlaoui/fraud-detection-streaming/actions/workflows/ci.yml)

> **See risk clearly.** Score every card transaction in real time, flag the riskiest ones and tell the analyst why.
> Kafka (Redpanda) + Spark Structured Streaming + XGBoost + SHAP, all in Docker. PostgreSQL alerts, dashboard, Airflow and MLflow come next.
>
> The data is **simulated** (Sparkov dataset): no real customer or card appears in this project.

![PySpark](https://img.shields.io/badge/PySpark-E25A1C?style=flat-square&logo=apachespark&logoColor=white)
![Kafka](https://img.shields.io/badge/Kafka%20API-Redpanda-231F20?style=flat-square&logo=apachekafka&logoColor=white)
![XGBoost](https://img.shields.io/badge/XGBoost-337AB7?style=flat-square)
![SHAP](https://img.shields.io/badge/SHAP-explainability-4361EE?style=flat-square)
![Docker](https://img.shields.io/badge/Docker-0db7ed?style=flat-square&logo=docker&logoColor=white)

![Alerts raised by the streaming job](docs/images/01_alerts.png)

*Live alerts in the terminal: each one has a score, a risk level and its main reason (`is_fraud` is shown only to check the simulation).*

## Business problem

Card fraud must be stopped **before** the money is gone. When a card is stolen, the fraudster usually
makes several purchases in a short time, often at night, online, and for amounts far above the
customer's usual spending. Simple rules such as "flag every purchase above a fixed amount" either miss most
frauds or block many legitimate customers.

This project builds a streaming pipeline that scores each transaction within seconds and raises alerts with
the main reason behind the score (SHAP). The next phases store the alerts, let analysts confirm or reject
them, and retrain the model with this feedback. The alert threshold is chosen by **money**, not by accuracy.

## Architecture

```
 BATCH (phase 1)
 Sparkov CSV ──► bronze ──► silver ──► XGBoost + threshold chosen by cost
 (simulated)       │      (features)              │
                   │                              │ model, threshold and card history
      test period  │                              │ at the end of the training period
                   ▼                              ▼
 STREAMING (phase 2)
                Producer ──► Redpanda ──► Spark Structured Streaming ──► alerts in the console
                             (Kafka API)   1. row features               + stream_metrics.csv
                                           2. card history kept as state
                                           3. XGBoost score + main SHAP reason
                                                  │
                                                  └── checkpoint: resumes after a stop

 NEXT (phases 3 and 4)
 PostgreSQL alerts ──► Klyrisk dashboard ──► analyst feedback ──► retraining (Airflow, MLflow)
```

## Roadmap

| Phase | Content | Status |
|---|---|---|
| 1. Batch PySpark | Ingestion to a Parquet lake (bronze/silver), data-quality checks, features, XGBoost, cost-based threshold, SHAP | ✅ |
| 2. Streaming | Producer replaying transactions into Redpanda, stateful card history, Spark Structured Streaming scoring, checkpoint and metrics | ✅ |
| 3. Alerts & dashboard | Alerts with SHAP reasons in PostgreSQL, Klyrisk dashboard with analyst feedback | ⏳ |
| 4. MLOps | MLflow tracking and registry, Airflow retraining DAG, tests and CI | ⏳ |

## Project structure

```
fraud-detection-streaming/
├── docker-compose.yml     redpanda, console, postgres, spark, dashboard (+ mlflow, airflow with --profile mlops)
├── spark/                 Docker image (Python 3.11, Java 17, PySpark) and requirements
├── sql/init.sql           fraud_alerts and stream_metrics tables
├── src/
│   ├── ingest.py · features.py · modeling.py · tuning.py · train.py      phase 1 (batch)
│   ├── producer.py · customer_state.py · scoring.py · streaming_job.py   phase 2 (streaming)
│   ├── check_streaming.py                                                phase 2 (end-to-end check)
│   └── alerts_sink.py                                                    phase 3 (alerts)
├── dashboard/app.py       Klyrisk dashboard (Streamlit)                   phase 3
├── airflow/dags/          scheduled retraining DAG                        phase 4
├── mlflow/                experiment tracking                             phase 4
├── .github/workflows/     CI (pytest)                                     phase 4
├── notebooks/             exploration, features, modeling
├── docs/images/           screenshots
└── tests/                 unit tests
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
- **Explainability.** Each alert comes with its main reason: the feature with the highest SHAP value.

## Results (phase 1, test period)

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

## Streaming in action (phase 2)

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

![Unit tests](docs/images/07_tests.png)

*The 41 unit tests pass: features, card history in streaming, and scoring.*

## How to run

Requirements: Docker Desktop (8 GB of RAM for Docker is enough, see `.wslconfig.example` on Windows).

**1. Batch: data and model**

```bash
docker compose up -d --build --no-deps redpanda console spark   # first build takes a few minutes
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

| URL | Service |
|---|---|
| http://localhost:8888 | JupyterLab (notebooks) |
| http://localhost:4040 | Spark UI (while a job runs) |
| http://localhost:8080 | Redpanda Console (topics and messages) |
| http://localhost:8501 | Klyrisk dashboard (phase 3) |

## Limitations

The model is trained on simulated data; its performance would need to be validated on real transactions.

## Tech stack

PySpark · Spark Structured Streaming · Redpanda (Kafka API) · XGBoost · SHAP · scikit-learn · Optuna ·
Parquet · Docker Compose · pytest

Coming in phases 3 and 4: PostgreSQL · Streamlit · Airflow · MLflow

---

**Author:** Eya Najlaoui · [Portfolio](https://eya-najlaoui.vercel.app) · [LinkedIn](https://www.linkedin.com/in/eya-najlaoui/) · [GitHub](https://github.com/EyaNajlaoui)
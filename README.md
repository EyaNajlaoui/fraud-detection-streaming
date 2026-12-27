# Klyrisk — Real-Time Card Fraud Detection

> **See risk clearly.** Score every card transaction in real time, flag the riskiest ones and tell the analyst why.
> Kafka (Redpanda) + Spark Structured Streaming + XGBoost + SHAP + PostgreSQL + Airflow + MLflow, all in Docker.

![PySpark](https://img.shields.io/badge/PySpark-E25A1C?style=flat-square&logo=apachespark&logoColor=white)
![Kafka](https://img.shields.io/badge/Kafka%20API-Redpanda-231F20?style=flat-square&logo=apachekafka&logoColor=white)
![XGBoost](https://img.shields.io/badge/XGBoost-337AB7?style=flat-square)
![SHAP](https://img.shields.io/badge/SHAP-explainability-4361EE?style=flat-square)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-316192?style=flat-square&logo=postgresql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-0db7ed?style=flat-square&logo=docker&logoColor=white)

<!-- TODO: add the architecture diagram and a GIF of the dashboard once phase 3 is done -->

## Business problem

Card fraud must be stopped **before** the money is gone. When a card is stolen, the fraudster usually
makes several purchases in a short time, often at night, online, and for amounts far above the
customer's usual spending. Simple rules such as "flag every purchase above $500" either miss most
frauds or block many legitimate customers.

This project builds a streaming pipeline that scores each transaction within seconds, stores alerts
with the reasons behind the score (SHAP), lets analysts confirm or reject them, and retrains the model
with this feedback. The alert threshold is chosen by **money**, not by accuracy.

## Architecture

```
Transaction replay (Python) ──► Redpanda (Kafka API) ──► Spark Structured Streaming
                                                           • row features (time, age, distance, category)
                                                           • card history kept as state (last 1 h / 24 h)
                                                           • XGBoost score + SHAP reasons
                                                                │
                                  ┌─────────────────────────────┼──────────────────────────┐
                                  ▼                             ▼                          ▼
                        PostgreSQL (alerts)        Data lake (Parquet: bronze/silver)   Klyrisk dashboard (Streamlit)
                                  ▲                                                        │
                                  └──────── analyst feedback (confirm / false positive) ◄──┘
                 Airflow: weekly retraining with feedback  ·  MLflow: experiments and model registry
```

## Roadmap

| Phase | Content | Status |
|---|---|---|
| 1. Batch PySpark | Ingestion to a Parquet lake (bronze/silver), data-quality checks, features, XGBoost, cost-based threshold, SHAP | ✅ |
| 2. Streaming | Producer replaying transactions into Redpanda, stateful card history, Spark Structured Streaming scoring | ⏳ |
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
│   └── alerts_sink.py                                                    phase 3 (alerts)
├── dashboard/app.py       Klyrisk dashboard (Streamlit)                   phase 3
├── airflow/dags/          scheduled retraining DAG                        phase 4
├── mlflow/                experiment tracking                             phase 4
├── .github/workflows/     CI (pytest)                                     phase 4
├── notebooks/             exploration, features, modeling
└── tests/                 unit tests
```

## Data

[Credit Card Transactions Fraud Detection Dataset](https://www.kaggle.com/datasets/kartik2112/fraud-detection)
(generated with the Sparkov simulator): about 1.85 million card transactions from 1,000 customers at 800
merchants, January 2019 to December 2020, with the transaction time, merchant category, amount, customer
and merchant locations, and a fraud label. It comes as two files covering two consecutive periods:
`fraudTrain.csv` (training) and `fraudTest.csv` (later period, used for the final test and replayed in streaming).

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
  and never used by the model. Alerts store only the last 4 digits of the card.
- **Same features in batch and streaming.** The batch pipeline uses Spark window functions; the streaming
  job keeps the same card history as state, and a test checks that both give identical values.
- **Imbalance.** All frauds + 25% of legit transactions for training, legit rows weighted ×4 to keep
  probabilities calibrated.
- **Threshold by business cost.** `cost = missed fraud amount + review cost × alerts`, minimized on a
  validation period. The metric that matters is **PR-AUC** and the **share of fraud money caught**.
- **Explainability.** Each alert stores its SHAP reasons, shown to the analyst in the dashboard.

## Results (phase 1, test period)

Measured once on the test period (21 June to 31 December 2020: 555,719 transactions, 2,145 frauds). Both
thresholds were chosen by cost on an earlier validation period.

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

## How to run

Requirements: Docker Desktop (8 GB of RAM for Docker is enough, see `.wslconfig.example` on Windows).

```bash
docker compose up -d --build                       # first build takes a few minutes
# put fraudTrain.csv and fraudTest.csv in data/raw/
docker compose exec spark python -m src.ingest     # CSV -> bronze -> silver
docker compose exec spark python -m src.train      # model + threshold + reports
docker compose exec spark pytest -q                # unit tests
```

| URL | Service |
|---|---|
| http://localhost:8888 | JupyterLab (notebooks) |
| http://localhost:4040 | Spark UI (while a job runs) |
| http://localhost:8080 | Redpanda Console (topics and messages) |
| http://localhost:8501 | Klyrisk dashboard (phase 3) |

## Limitations & next steps

- The model is trained on simulated data; its performance would need to be validated on real transactions.
- Small frauds are harder to detect: recall is 91% below $50 and 72% between $50 and $200, against about 99%
  above $200. They are also harder to catch when they are the first fraud of the card.
- The 45–54 age group needs monitoring: it has the lowest recall (93.4%), and the first fraud is caught for
  73% of its cards (32 / 44), against 87% overall. The group is small, so the gap must be confirmed on more data.
- Next steps: graph features on the customer–merchant network, drift monitoring in production.

## Tech stack

PySpark · Spark Structured Streaming · Redpanda (Kafka API) · XGBoost · SHAP · scikit-learn · PostgreSQL ·
Parquet · Docker Compose · pytest · Streamlit · Airflow · MLflow

---

**Author:** Eya Najlaoui · [Portfolio](https://eya-najlaoui.vercel.app) · [LinkedIn](https://www.linkedin.com/in/eya-najlaoui/) · [GitHub](https://github.com/EyaNajlaoui)

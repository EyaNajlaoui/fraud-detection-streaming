# Structure globale du projet

Ce fichier décrit chaque dossier, la phase où il sert et son état.
✅ = prêt · 🧩 = fichier vide à écrire (son rôle est décrit en haut du fichier + TODO).

```
fraud-detection-streaming/
├── docker-compose.yml          Tous les services : redpanda, console, postgres, spark, dashboard,
│                               et mlflow + airflow (profil "mlops", lancés seulement en phase 4)
├── spark/                      Image Docker Python + Java + PySpark, et requirements.txt        ✅
├── sql/init.sql                Tables fraud_alerts (avec statut analyste) et stream_metrics    ✅
│
├── data/
│   ├── raw/                    fraudTrain.csv et fraudTest.csv (Sparkov, Kaggle, non versionnés)
│   └── lake/                   Data lake Parquet : bronze/ et silver/ (régénéré)
│
├── src/
│   ├── config.py               Chemins et paramètres de toutes les phases                     ✅
│   ├── spark_session.py        Création de la session Spark                                   ✅
│   ├── ingest.py               CSV → bronze → silver                                          ✅  phase 1
│   ├── features.py             Variables, historique de la carte (batch), contrôles qualité   ✅  phase 1
│   ├── modeling.py             Découpage par période, XGBoost, seuil selon le coût            ✅  phase 1
│   ├── tuning.py               Recherche des hyperparamètres (Optuna), sur la validation     ✅  phase 1
│   ├── train.py                Entraînement complet + rapports + SHAP                         ✅  phase 1
│   ├── producer.py             Rejoue fraudTest.csv dans le topic Redpanda                    🧩  phase 2
│   ├── customer_state.py       Historique de la carte en streaming (état)                     🧩  phase 2
│   ├── scoring.py              Chargement du modèle, score, niveau de risque, raison SHAP     🧩  phase 2
│   ├── streaming_job.py        Spark Structured Streaming : lecture Kafka → score → alertes  🧩  phase 2
│   └── alerts_sink.py          Écriture des alertes et métriques dans PostgreSQL              🧩  phase 3
│
├── dashboard/app.py            Dashboard Klyrisk (Streamlit) : 5 pages, alertes, retours      🧩  phase 3
├── airflow/dags/               DAG de ré-entraînement planifié                                🧩  phase 4
├── mlflow/                     Suivi des expériences (runs dans mlflow/mlruns/)               🧩  phase 4
├── .github/workflows/ci.yml    Tests automatiques à chaque push                               🧩  phase 4
│
├── notebooks/                  01_exploration, 02_features, 03_modeling                       ✅  phase 1
├── tests/                      test_features ✅ (phase 1), test_scoring 🧩 (phase 2)
├── models/                     Modèle XGBoost et seuil (générés par train.py)
├── reports/                    metrics.json, importance SHAP, figures
├── checkpoints/                Checkpoints du streaming Spark (non versionnés)
├── guides/                     Un guide par phase : à quoi elle sert, notions, étapes (non versionné)
├── README.md                   Présentation du projet (anglais, pour GitHub)
└── DEMARRAGE.md                Guide pas à pas pour toi (non versionné)
```

## Ports utiles

| Service | Adresse | Phase |
|---|---|---|
| Console Redpanda | http://localhost:8080 | 2 |
| JupyterLab | http://localhost:8888 | 1 |
| Spark UI | http://localhost:4040 | 1-2 |
| Dashboard Streamlit | http://localhost:8501 | 3 |
| MLflow | http://localhost:5000 | 4 |
| Airflow | http://localhost:8081 | 4 |

## Commandes

- Phases 1 à 3 : `docker compose up -d --build`
- Phase 4 (sans le streaming, pour la RAM) : `docker compose --profile mlops up -d mlflow airflow`

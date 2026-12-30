"""Paths and settings shared by the notebooks and scripts."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# ---------- Data (Sparkov: "Credit Card Transactions Fraud Detection Dataset" on Kaggle) ----------
RAW_DIR = ROOT / "data" / "raw"
TRAIN_CSV = RAW_DIR / "fraudTrain.csv"   # 2019-01-01 -> 2020-06-21, used to train the model
TEST_CSV = RAW_DIR / "fraudTest.csv"     # 2020-06-21 -> 2020-12-31, held out + replayed in streaming

LAKE_DIR = ROOT / "data" / "lake"
BRONZE_PATH = LAKE_DIR / "bronze" / "transactions"   # raw data, typed, personal columns removed
SILVER_PATH = LAKE_DIR / "silver" / "transactions"   # cleaned + features, ready for ML

MODELS_DIR = ROOT / "models"
REPORTS_DIR = ROOT / "reports"
FIGURES_DIR = REPORTS_DIR / "figures"

MODEL_PATH = MODELS_DIR / "xgb_fraud.json"
THRESHOLD_PATH = MODELS_DIR / "threshold.json"
BEST_PARAMS_PATH = MODELS_DIR / "best_params.json"
TRIALS_PATH = REPORTS_DIR / "optuna_trials.csv"
METRICS_PATH = REPORTS_DIR / "metrics.json"
SHAP_PATH = REPORTS_DIR / "shap_importance.csv"
AGE_GROUPS_PATH = REPORTS_DIR / "age_groups.csv"


def raw_csvs() -> dict:
    """The two Sparkov files, by split name. Raises a clear error if one is missing."""
    files = {"train": TRAIN_CSV, "test": TEST_CSV}
    missing = [p.name for p in files.values() if not p.exists()]
    if missing:
        raise FileNotFoundError(
            f"Missing {missing} in {RAW_DIR}. Download the Kaggle dataset "
            "'Credit Card Transactions Fraud Detection Dataset' (kartik2112/fraud-detection) "
            "and put fraudTrain.csv and fraudTest.csv there."
        )
    return files


# ---------- Spark ----------
SPARK_MASTER = os.getenv("SPARK_MASTER", "local[2]")          # 2 cores: fits a 12 GB laptop
SPARK_DRIVER_MEMORY = os.getenv("SPARK_DRIVER_MEMORY", "3g")
SHUFFLE_PARTITIONS = int(os.getenv("SHUFFLE_PARTITIONS", "8"))  # default 200 is too many locally

# ---------- Features ----------
# The 14 merchant categories of Sparkov (one-hot encoded, so SHAP can say "category = shopping_net")
CATEGORIES = [
    "entertainment", "food_dining", "gas_transport", "grocery_net", "grocery_pos",
    "health_fitness", "home", "kids_pets", "misc_net", "misc_pos", "personal_care",
    "shopping_net", "shopping_pos", "travel",
]
NIGHT_START_HOUR = 22        # a transaction between 22:00 and 05:59 counts as "night"
NIGHT_END_HOUR = 6
SHORT_WINDOW_SECONDS = 3600      # customer history over the last hour
LONG_WINDOW_SECONDS = 24 * 3600  # customer history over the last 24 hours

# ---------- Modeling ----------
# Columns of silver that the model does not use. Tested on the validation period: removing them does not
# lower the PR-AUC. The first two also change with time, because the card history starts in January 2019.
EXCLUDED_FEATURES = ["cust_tx_count_before", "is_new_merchant", "distance_km"]
RANDOM_STATE = 42
VALID_SHARE = 0.15           # last 15% of the training period (in time) is used to choose the threshold
NEGATIVE_SAMPLE_RATE = 0.25  # keep 25% of legit transactions for training (all frauds are kept)

# XGBoost before tuning: library defaults, with a high maximum number of trees (early stopping decides)
XGB_PARAMS = {"n_estimators": 1000}
EARLY_STOPPING_ROUNDS = 50   # stop after 50 trees without a better validation PR-AUC
OPTUNA_TRIALS = int(os.getenv("OPTUNA_TRIALS", "50"))   # size of the hyperparameter search
OPTUNA_PARALLEL_TRIALS = 3   # trials trained at the same time...
XGB_THREADS = 4              # ...with 4 threads each (more threads are not faster on this data)

# Explanations and check of the age groups
SHAP_SAMPLE_SIZE = 20_000
AGE_EDGES = [0, 25, 35, 45, 55, 65, 75]   # start of each age range

# Business costs used to choose the decision threshold (amounts are in US dollars)
ALERT_REVIEW_COST = 5.0      # cost of reviewing one alert (analyst time)
# A missed fraud costs its full amount (the money is lost)

# ---------- Streaming (phase 2) ----------
KAFKA_BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "localhost:19092")  # redpanda:9092 inside Docker
TRANSACTIONS_TOPIC = os.getenv("TRANSACTIONS_TOPIC", "transactions")
KAFKA_PACKAGE = "org.apache.spark:spark-sql-kafka-0-10_2.12:3.5.3"
CHECKPOINT_DIR = ROOT / "checkpoints" / TRANSACTIONS_TOPIC     # progress of the job + card states
STREAM_METRICS_PATH = REPORTS_DIR / "stream_metrics.csv"       # one line per micro-batch
# Card history at the end of train (the tests use another file)
SNAPSHOT_PATH = Path(os.getenv("SNAPSHOT_PATH", LAKE_DIR / "state" / "card_snapshot.parquet"))
STATE_PARTITIONS = 4                # the card states are split in 4 (fixed once a checkpoint exists)
TRIGGER_SECONDS = int(os.getenv("TRIGGER_SECONDS", "5"))           # one micro-batch every 5 s
MAX_MESSAGES_PER_BATCH = 5000       # at most this many messages in one micro-batch
STREAMING_DRIVER_MEMORY = "2g"      # less than in batch: the producer runs in the same 4 GB container
REPLAY_SPEED = float(os.getenv("REPLAY_SPEED", "200"))             # transactions sent per second

# ---------- Alerts and dashboard (phase 3) ----------
POSTGRES_URL = os.getenv("POSTGRES_URL", "postgresql://fraud:fraud@localhost:5432/fraud")
HIGH_RISK_MIN_SCORE = 0.80  # HIGH if score >= max(0.80, threshold), MEDIUM between threshold and HIGH

# ---------- MLOps (phase 4) ----------
MLFLOW_TRACKING_URI = os.getenv("MLFLOW_TRACKING_URI", "http://localhost:5000")
MLFLOW_EXPERIMENT = "fraud-detection"
RETRAIN_HISTORY_PATH = REPORTS_DIR / "retraining_history.json"
# A retrained model replaces the champion only if, on the VALIDATION period:
MIN_COST_GAIN = 0.01         # its total cost is at least 1% lower
MAX_PR_AUC_DROP = 0.001      # and its PR-AUC is not lower by more than this

# Drift (src/drift.py): usual PSI limits, and the drop of a monthly metric worth checking
DRIFT_PATH = REPORTS_DIR / "drift.json"
PSI_MODERATE = 0.10
PSI_HIGH = 0.25
METRIC_DROP = 0.05           # PR-AUC and recall
PRECISION_DROP = 0.10        # precision moves more with the share of frauds: wider limit

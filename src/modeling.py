"""Phase 1 - Modeling helpers (used by tuning.py, train.py, scoring.py and notebook 03).

    1. load_silver(), split_by_time()     train / validation / test, split by period, never at random
    2. sample_training_rows()             all the frauds + 25% of the legit transactions, with weights
    3. fit_xgboost(), predict_scores(), shap_values()   early stopping on the validation PR-AUC
    4. cost_curve(), choose_threshold()   alert threshold with the lowest business cost
    5. evaluate()                         metrics of a model
    6. choose_rule_amount(), evaluate_rule()   simple rule on the amount, to compare with

The validation period is used to stop the training and to choose the threshold, so its scores are
slightly optimistic. Only the test period gives an honest measure of the final model.
"""
import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.metrics import average_precision_score, roc_auc_score
from xgboost import XGBClassifier

from src import config
from src.features import FEATURE_COLUMNS, MODEL_FEATURES, TARGET


# ---------- Data ----------
def load_silver(extra_columns: tuple = ()) -> pd.DataFrame:
    """Silver in pandas, with only the columns needed for modeling (it fits in memory).

    Adds is_first_fraud: the first fraud of each card, over the two years. In a real bank the card
    would be blocked after it, so catching this one matters most. Only for evaluation: it comes from
    the labels and is never a model input.
    """
    df = pd.read_parquet(
        config.SILVER_PATH, columns=[*FEATURE_COLUMNS, TARGET, "trans_ts", "split", "cc_num", *extra_columns]
    )
    frauds = df[df[TARGET] == 1]
    first_date = frauds["cc_num"].map(frauds.groupby("cc_num")["trans_ts"].min())
    df["is_first_fraud"] = False
    df.loc[frauds.index[frauds["trans_ts"] == first_date], "is_first_fraud"] = True
    return df.drop(columns="cc_num")


def split_by_time(df: pd.DataFrame):
    """Return (train, valid, test).

    test  = fraudTest.csv
    valid = the last 15% of the fraudTrain period (share of the duration, not of the rows)
    train = everything before
    """
    past = df[df["split"] == "train"]
    test = df[df["split"] == "test"]
    start, end = past["trans_ts"].min(), past["trans_ts"].max()
    cutoff = end - config.VALID_SHARE * (end - start)
    return past[past["trans_ts"] < cutoff], past[past["trans_ts"] >= cutoff], test


def get_x(df: pd.DataFrame) -> pd.DataFrame:
    """Model inputs, always in the same column order (float32 = half the memory)."""
    return df[MODEL_FEATURES].astype("float32")


def sample_training_rows(train: pd.DataFrame):
    """Keep all the frauds and a share of the legit transactions. Return (rows, weights).

    Each legit row kept stands for 1 / 0.25 = 4 real ones, so it weighs 4. The model then sees the
    real fraud rate, and its scores can still be read as probabilities.
    Only for training: validation and test always keep all their rows.
    """
    is_fraud = train[TARGET] == 1
    legit = train[~is_fraud].sample(
        frac=config.NEGATIVE_SAMPLE_RATE, random_state=config.RANDOM_STATE
    )
    sample = pd.concat([train[is_fraud], legit])
    weights = np.where(sample[TARGET] == 1, 1.0, 1 / config.NEGATIVE_SAMPLE_RATE)
    return sample, weights


# ---------- Model ----------
def fit_xgboost(sample: pd.DataFrame, weights, valid: pd.DataFrame, params: dict = None) -> XGBClassifier:
    """Train XGBoost and stop when the validation PR-AUC no longer improves.

    params replaces some values of config.XGB_PARAMS (used by the hyperparameter search).
    """
    model = XGBClassifier(
        **{**config.XGB_PARAMS, **(params or {})},
        tree_method="hist",
        eval_metric="aucpr",   # PR-AUC: the right metric when frauds are very rare
        early_stopping_rounds=config.EARLY_STOPPING_ROUNDS,
        random_state=config.RANDOM_STATE,
        n_jobs=config.XGB_THREADS,
    )
    model.fit(
        get_x(sample), sample[TARGET], sample_weight=weights,
        eval_set=[(get_x(valid), valid[TARGET])], verbose=False,
    )
    return model


def predict_scores(model, df: pd.DataFrame) -> np.ndarray:
    """Fraud probability of each row (XGBoost uses its best iteration)."""
    return model.predict_proba(get_x(df))[:, 1].astype("float64")


def shap_values(model, df: pd.DataFrame) -> np.ndarray:
    """SHAP value of each feature (log-odds): above 0, it pushes the score towards fraud.

    XGBoost computes them itself (exact TreeSHAP). The last column, the constant, is dropped.
    """
    return model.get_booster().predict(
        xgb.DMatrix(get_x(df)), pred_contribs=True,
        iteration_range=(0, model.best_iteration + 1),
    )[:, :-1]


# ---------- Alert threshold ----------
def cost_curve(y, scores, amounts) -> pd.DataFrame:
    """Cost of every possible threshold (alert if score >= threshold).

    cost = amount of the missed frauds + review cost x number of alerts
    """
    ranked = pd.DataFrame({
        "threshold": np.asarray(scores),
        "fraud_amount": np.asarray(amounts) * np.asarray(y),
    }).sort_values("threshold", ascending=False, ignore_index=True)
    # Going down the ranking = lowering the threshold: one more alert at each row
    ranked["alerts"] = ranked.index + 1
    ranked["missed_amount"] = ranked["fraud_amount"].sum() - ranked["fraud_amount"].cumsum()
    # Rows with the same score are alerted together: keep the last one
    curve = ranked.drop_duplicates("threshold", keep="last").drop(columns="fraud_amount")
    return curve.assign(
        cost=curve["missed_amount"] + config.ALERT_REVIEW_COST * curve["alerts"]
    ).reset_index(drop=True)


def choose_threshold(y, scores, amounts) -> float:
    """Threshold with the lowest cost. Call it on the validation period only."""
    curve = cost_curve(y, scores, amounts)
    return float(curve.loc[curve["cost"].idxmin(), "threshold"])


# ---------- Evaluation ----------
def alert_metrics(df: pd.DataFrame, alerts) -> dict:
    """Metrics of any yes/no alert decision (the model or the simple rule)."""
    is_fraud, alerts = df[TARGET].to_numpy() == 1, np.asarray(alerts)
    amounts, is_first = df["amt"].to_numpy(), df["is_first_fraud"].to_numpy()
    n_alerts = int(alerts.sum())
    caught = int((alerts & is_fraud).sum())
    recall = caught / is_fraud.sum()
    precision = caught / n_alerts if n_alerts else 0.0
    fraud_amount = amounts[is_fraud].sum()               # cost of "doing nothing"
    caught_amount = amounts[alerts & is_fraud].sum()
    cost = fraud_amount - caught_amount + config.ALERT_REVIEW_COST * n_alerts
    return {
        "recall": float(recall),
        "precision": float(precision),
        "f1": float(2 * precision * recall / (precision + recall)) if caught else 0.0,
        "first_fraud_recall": float(alerts[is_first].mean()),
        "fraud_amount_caught_share": float(caught_amount / fraud_amount),
        "n_alerts": n_alerts,
        "cost": float(cost),
        "savings_vs_doing_nothing": float(fraud_amount - cost),
    }


def evaluate(df: pd.DataFrame, scores, threshold: float) -> dict:
    """All the metrics of a model at a given threshold."""
    return {
        "pr_auc": float(average_precision_score(df[TARGET], scores)),
        "roc_auc": float(roc_auc_score(df[TARGET], scores)),
        **alert_metrics(df, np.asarray(scores) >= threshold),
    }


# ---------- Reference rule: alert if amount >= threshold ----------
def choose_rule_amount(valid: pd.DataFrame) -> float:
    """Amount threshold with the lowest cost on the validation period.

    Same formula as for the model: the amount simply plays the role of the score.
    """
    return choose_threshold(valid[TARGET], valid["amt"], valid["amt"])


def evaluate_rule(df: pd.DataFrame, rule_amount: float) -> dict:
    """Metrics of the rule "alert on every transaction of rule_amount or more"."""
    return alert_metrics(df, df["amt"] >= rule_amount)

"""Phase 1 - Final training and evaluation on the test period.

    1. best hyperparameters: read models/best_params.json, or run the Optuna search if it is missing
    2. train the tuned model and the default one (for comparison)
    3. choose the thresholds (models and amount rule) on the VALIDATION period
    4. evaluate everything once on the TEST period
    5. SHAP importance, and check of the age groups

Saves models/xgb_fraud.json, models/threshold.json, reports/metrics.json,
reports/shap_importance.csv, reports/age_groups.csv, reports/figures/shap_summary.png
and reports/figures/age_groups.png.

Run:                      docker compose exec spark python -m src.train
Run with a new search:    docker compose exec spark python -m src.train --tune
"""
import argparse
import json

import matplotlib
matplotlib.use("Agg")   # draw in files, without a screen
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import shap
import xgboost as xgb

from src import config, modeling, tuning
from src.features import MODEL_FEATURES, TARGET


def get_params(train: pd.DataFrame, valid: pd.DataFrame, force_search: bool) -> dict:
    """Best hyperparameters, from the saved file when it exists."""
    if force_search or not config.BEST_PARAMS_PATH.exists():
        return tuning.tune(train, valid)
    print(f"using the saved hyperparameters of {config.BEST_PARAMS_PATH.name}")
    return json.loads(config.BEST_PARAMS_PATH.read_text())["params"]


def fit_and_choose_threshold(sample, weights, valid, params):
    """Train a model and choose its threshold on the validation period."""
    model = modeling.fit_xgboost(sample, weights, valid, params)
    scores = modeling.predict_scores(model, valid)
    threshold = modeling.choose_threshold(valid[TARGET], scores, valid["amt"])
    return model, threshold


def shap_values(model, df: pd.DataFrame) -> np.ndarray:
    """SHAP value of each feature (log-odds): above 0, it pushes the score towards fraud.

    XGBoost computes them itself (exact TreeSHAP). The last column, the constant, is dropped.
    """
    return model.get_booster().predict(
        xgb.DMatrix(modeling.get_x(df)), pred_contribs=True,
        iteration_range=(0, model.best_iteration + 1),
    )[:, :-1]


def shap_report(model, test: pd.DataFrame):
    """Importance = mean absolute SHAP value. Also returns the mean effect of age by age range."""
    everyday = test.sample(config.SHAP_SAMPLE_SIZE, random_state=config.RANDOM_STATE)
    values = shap_values(model, everyday)
    importance = pd.DataFrame({
        "feature": MODEL_FEATURES,
        "mean_abs_shap": np.abs(values).mean(axis=0),   # on a random sample: nearly all legit
        "mean_abs_shap_frauds": np.abs(shap_values(model, test[test[TARGET] == 1])).mean(axis=0),
    }).sort_values("mean_abs_shap", ascending=False)
    importance.to_csv(config.SHAP_PATH, index=False)

    shap.summary_plot(values, modeling.get_x(everyday), max_display=15, show=False)
    plt.title("SHAP values on the test period (random sample)")
    plt.tight_layout()
    plt.savefig(config.FIGURES_DIR / "shap_summary.png", dpi=150)
    plt.close("all")

    age_effect = pd.Series(values[:, MODEL_FEATURES.index("age")])
    return importance, age_effect.groupby(age_range(everyday).to_numpy()).mean()


def age_range(df: pd.DataFrame) -> pd.Series:
    edges = config.AGE_EDGES
    labels = [f"{a}-{b - 1}" for a, b in zip(edges[:-1], edges[1:])] + [f"{edges[-1]}+"]
    return pd.cut(df["age"], [*edges, np.inf], right=False, labels=labels).astype(str)


def age_report(test: pd.DataFrame, alerts: np.ndarray, age_effect: pd.Series) -> pd.DataFrame:
    """Does the model treat the age groups differently?

    false_alert_rate = share of the LEGIT transactions that raise an alert. It is the most
    direct measure of an unfair treatment. Precision also depends on the fraud rate of the group.
    """
    rows = []
    for name, group in test.assign(alert=alerts).groupby(age_range(test)):
        metrics = modeling.alert_metrics(group, group["alert"])
        legit = group[group[TARGET] == 0]
        rows.append({
            "age_range": name, "transactions": len(group), "frauds": int(group[TARGET].sum()),
            "fraud_rate_pct": 100 * group[TARGET].mean(),
            "recall": metrics["recall"], "precision": metrics["precision"],
            "first_frauds": int(group["is_first_fraud"].sum()),
            "first_fraud_recall": metrics["first_fraud_recall"],
            "false_alerts": int(legit["alert"].sum()),
            "false_alert_rate_pct": 100 * legit["alert"].mean(),
            "mean_shap_of_age": float(age_effect[name]),
        })
    table = pd.DataFrame(rows)
    table.to_csv(config.AGE_GROUPS_PATH, index=False)

    fig, axes = plt.subplots(1, 4, figsize=(17, 4))
    for ax, col, title in zip(
        axes, ["recall", "precision", "false_alert_rate_pct", "mean_shap_of_age"],
        ["Recall", "Precision", "Legit transactions alerted (%)", "Mean SHAP value of age"],
    ):
        ax.bar(table["age_range"], table[col], color="#257de0", width=0.7)
        ax.set(title=title, xlabel="age")
        ax.set_axisbelow(True)
        ax.grid(axis="y", color="#e6e6e6")
        ax.tick_params(axis="x", labelsize=8)
    fig.suptitle("Tuned model by age group (test period)", fontweight="bold")
    fig.tight_layout()
    fig.savefig(config.FIGURES_DIR / "age_groups.png", dpi=150)
    plt.close(fig)
    return table


def main(force_search: bool = False) -> None:
    train, valid, test = modeling.split_by_time(modeling.load_silver())
    params = get_params(train, valid, force_search)

    print("training the tuned and the default models...")
    sample, weights = modeling.sample_training_rows(train)
    model, threshold = fit_and_choose_threshold(sample, weights, valid, params)
    default, default_threshold = fit_and_choose_threshold(sample, weights, valid, tuning.DEFAULT_PARAMS)
    rule_amount = modeling.choose_rule_amount(valid)

    # The thresholds are now fixed. From here, the test period is only used to measure.
    test_scores = modeling.predict_scores(model, test)
    results = {
        "validation": {
            "xgboost_tuned": modeling.evaluate(valid, modeling.predict_scores(model, valid), threshold),
            "xgboost_default": modeling.evaluate(valid, modeling.predict_scores(default, valid), default_threshold),
            "amount_rule": modeling.evaluate_rule(valid, rule_amount),
        },
        "test": {
            "xgboost_tuned": modeling.evaluate(test, test_scores, threshold),
            "xgboost_default": modeling.evaluate(test, modeling.predict_scores(default, test), default_threshold),
            "amount_rule": modeling.evaluate_rule(test, rule_amount),
        },
    }

    model.save_model(config.MODEL_PATH)
    config.THRESHOLD_PATH.write_text(json.dumps({"threshold": threshold, "features": MODEL_FEATURES}, indent=2))
    config.METRICS_PATH.write_text(json.dumps({
        "thresholds_chosen_on_validation": {
            "xgboost_tuned": threshold, "xgboost_default": default_threshold, "amount_rule_usd": rule_amount,
        },
        "periods": {
            name: {"rows": len(df), "frauds": int(df[TARGET].sum()), "first_frauds": int(df["is_first_fraud"].sum()),
                   "start": str(df["trans_ts"].min()), "end": str(df["trans_ts"].max())}
            for name, df in [("train", train), ("validation", valid), ("test", test)]
        },
        **results,
    }, indent=2))

    importance, age_effect = shap_report(model, test)
    ages = age_report(test, test_scores >= threshold, age_effect)

    pd.set_option("display.width", 200, "display.max_columns", 20, "display.float_format", "{:,.4f}".format)
    for period, metrics in results.items():
        print(f"\n=== {period} ===\n{pd.DataFrame(metrics)}")
    print(f"\n=== SHAP importance ===\n{importance.to_string(index=False)}")
    print(f"\n=== age groups (test) ===\n{ages.to_string(index=False)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--tune", action="store_true", help="run the Optuna search again")
    main(parser.parse_args().tune)

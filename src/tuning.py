"""Phase 1 - Hyperparameter search with Optuna (called by train.py).

Each trial trains XGBoost on the train period and is scored by its PR-AUC on the VALIDATION period,
with early stopping. This module never receives the test period.

The first trial uses the XGBoost default values, so the search starts from a known reference.
Trials run in parallel, so a new search may follow a slightly different path. The best parameters are
saved, and training with them always gives the same model.

Saves models/best_params.json, reports/optuna_trials.csv and reports/figures/optuna_history.png.

Run alone:  docker compose exec spark python -m src.tuning
"""
import json

import matplotlib
matplotlib.use("Agg")   # draw in a file, without a screen
import matplotlib.pyplot as plt
import optuna
import pandas as pd
from sklearn.metrics import average_precision_score

from src import config, modeling
from src.features import TARGET

# Library defaults (n_estimators is only a maximum: early stopping decides)
DEFAULT_PARAMS = {
    **config.XGB_PARAMS, "learning_rate": 0.3, "max_depth": 6, "min_child_weight": 1, "gamma": 0.0,
    "subsample": 1.0, "colsample_bytree": 1.0, "reg_alpha": 0.0, "reg_lambda": 1.0, "max_delta_step": 0,
}


def suggest_params(trial: optuna.Trial) -> dict:
    """Search space."""
    return {
        "n_estimators": trial.suggest_int("n_estimators", 200, 1500, step=100),
        "learning_rate": trial.suggest_float("learning_rate", 0.02, 0.3, log=True),
        "max_depth": trial.suggest_int("max_depth", 3, 10),
        "min_child_weight": trial.suggest_int("min_child_weight", 1, 20),
        "gamma": trial.suggest_float("gamma", 0.0, 5.0),              # minimum gain to split a node
        "subsample": trial.suggest_float("subsample", 0.5, 1.0),
        "colsample_bytree": trial.suggest_float("colsample_bytree", 0.5, 1.0),
        "reg_alpha": trial.suggest_float("reg_alpha", 0.0, 5.0),
        "reg_lambda": trial.suggest_float("reg_lambda", 0.1, 10.0, log=True),
        "max_delta_step": trial.suggest_int("max_delta_step", 0, 10),  # limits each step: useful when frauds are rare
    }


def tune(train: pd.DataFrame, valid: pd.DataFrame, n_trials: int = config.OPTUNA_TRIALS) -> dict:
    """Search, save the results, and return the best hyperparameters."""
    sample, weights = modeling.sample_training_rows(train)

    def objective(trial: optuna.Trial) -> float:
        model = modeling.fit_xgboost(sample, weights, valid, suggest_params(trial))
        trial.set_user_attr("trees_used", model.best_iteration + 1)
        return average_precision_score(valid[TARGET], modeling.predict_scores(model, valid))

    def show_progress(study, trial):
        print(f"trial {trial.number + 1}/{n_trials}: PR-AUC {trial.value:.4f} "
              f"({trial.duration.total_seconds():.0f} s) | best {study.best_value:.4f}", flush=True)

    optuna.logging.set_verbosity(optuna.logging.WARNING)
    study = optuna.create_study(
        direction="maximize",
        # constant_liar: parallel trials avoid testing the same region twice
        sampler=optuna.samplers.TPESampler(seed=config.RANDOM_STATE, constant_liar=True),
    )
    study.enqueue_trial(DEFAULT_PARAMS)
    study.optimize(objective, n_trials=n_trials, n_jobs=config.OPTUNA_PARALLEL_TRIALS, callbacks=[show_progress])
    save_results(study)
    return study.best_params


def save_results(study: optuna.Study) -> None:
    """Best parameters (JSON), all the trials (CSV) and the progress of the search (chart)."""
    config.BEST_PARAMS_PATH.write_text(json.dumps({
        "params": study.best_params,
        "valid_pr_auc": study.best_value,
        "trees_used": study.best_trial.user_attrs["trees_used"],
        "n_trials": len(study.trials),
    }, indent=2))

    trials = study.trials_dataframe(attrs=("number", "value", "duration", "params", "user_attrs"))
    trials = trials.rename(columns={"value": "valid_pr_auc"})
    trials["duration"] = trials["duration"].dt.total_seconds().round(1)
    trials.to_csv(config.TRIALS_PATH, index=False)

    fig, ax = plt.subplots(figsize=(9, 4.5))
    ax.scatter(trials["number"] + 1, trials["valid_pr_auc"], color="#257de0", s=30, label="trial")
    ax.plot(trials["number"] + 1, trials["valid_pr_auc"].cummax(), color="#f47230", lw=2, label="best so far")
    ax.axhline(trials["valid_pr_auc"].iloc[0], color="#8a8a8a", ls="--", lw=1.2, label="default parameters")
    ax.set(title="Optuna search: PR-AUC on the validation period", xlabel="trial", ylabel="PR-AUC (validation)")
    ax.grid(color="#e6e6e6")
    ax.legend(frameon=False, loc="lower right")
    fig.tight_layout()
    fig.savefig(config.FIGURES_DIR / "optuna_history.png", dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    train_rows, valid_rows, _ = modeling.split_by_time(modeling.load_silver())   # test is ignored
    print("best parameters:", tune(train_rows, valid_rows))

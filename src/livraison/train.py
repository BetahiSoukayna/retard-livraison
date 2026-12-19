"""Entraînement + évaluation + règle de promotion + enregistrement de la version.

Usage : python -m livraison.train
  - données : data/train (version D1/D2/D3, suivie par DVC) et data/test (fixe)
  - config  : params.yaml -> train.config (C1 ou C2)
Codes de sortie : 0 = promu (nouvelle version vN), 2 = refusé (ÉCHEC CONTRÔLÉ), 1 = erreur.

Registre local (synchronisé avec S3 par la CI) :
  models/registry.json    historique des versions promues et des candidats refusés
  models/vN/              chaque version promue (model.joblib + metadata.json)
  models/production/      copie de la version en ligne (c'est elle que l'image Docker embarque)
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
import yaml
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import (
    average_precision_score,
    confusion_matrix,
    f1_score,
    precision_recall_curve,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline

from livraison.build import FEATURES, TARGET
from livraison.config import load_params, project_root
from livraison.datasets import TEST_DIR, TRAIN_DIR, read_dataset
from livraison.features import add_engineered_features, build_preprocessor
from livraison.promotion import decide_promotion

DATA_SOURCE = (
    "Olist, « Brazilian E-Commerce Public Dataset by Olist », Kaggle, 2018. "
    "https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce — licence CC BY-NC-SA 4.0. "
    "Commandes réelles anonymisées, Brésil, 2016-2018."
)


# ------------------------------------------------------------------ traçabilité
def git_commit(root: Path) -> str:
    if os.environ.get("GITHUB_SHA"):
        return os.environ["GITHUB_SHA"]
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True,  # NOSONAR
                             text=True, timeout=5, check=True)
        return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def dvc_hash(root: Path) -> str:
    """Hash DVC de data/train (lu dans data/train.dvc) ; à défaut, MD5 calculé localement."""
    pointer = root / "data" / "train.dvc"
    if pointer.exists():
        return yaml.safe_load(pointer.read_text(encoding="utf-8"))["outs"][0]["md5"]
    h = hashlib.md5()  # NOSONAR - empreinte de contenu, pas de sécurité
    for f in sorted((root / TRAIN_DIR).iterdir()):
        h.update(f.read_bytes())
    return "local-" + h.hexdigest()


# ------------------------------------------------------------------ modèle
def build_model(config: dict, class_weight: str, seed: int) -> Pipeline:
    if config["architecture"] != "RandomForestClassifier":
        raise ValueError(f"Architecture non prise en charge : {config['architecture']}")
    clf = RandomForestClassifier(**config["params"], class_weight=class_weight, random_state=seed, n_jobs=-1)
    return Pipeline([("prep", build_preprocessor()), ("clf", clf)])


def best_threshold(y_true, proba) -> float:
    """Seuil qui maximise le F1 sur la VALIDATION (jamais sur le test : ce serait tricher)."""
    p, r, th = precision_recall_curve(y_true, proba)
    f1 = 2 * p * r / np.clip(p + r, 1e-9, None)
    return float(th[int(np.argmax(f1[:-1]))])


def evaluate(model: Pipeline, X: pd.DataFrame, y: pd.Series, threshold: float) -> dict:
    proba = model.predict_proba(X)[:, 1]
    pred = (proba >= threshold).astype(int)
    tn, fp, fn, tp = confusion_matrix(y, pred, labels=[0, 1]).ravel()
    return {
        "pr_auc": round(float(average_precision_score(y, proba)), 4),
        "roc_auc": round(float(roc_auc_score(y, proba)), 4),
        "f1_late": round(float(f1_score(y, pred, zero_division=0)), 4),
        "recall_late": round(float(recall_score(y, pred, zero_division=0)), 4),
        "precision_late": round(float(precision_score(y, pred, zero_division=0)), 4),
        "confusion_matrix": {"tn": int(tn), "fp": int(fp), "fn": int(fn), "tp": int(tp)},
    }


def reference_stats(train: pd.DataFrame) -> dict:
    """Repères historiques affichés dans l'interface pour contextualiser une prédiction."""
    eng = add_engineered_features(train[FEATURES])
    return {
        "late_rate": round(float(train[TARGET].mean()), 4),
        "late_rate_by_month": {int(k): round(float(v), 4) for k, v in train.groupby("purchase_month")[TARGET].mean().items()},
        "late_rate_by_state": {k: round(float(v), 4) for k, v in train.groupby("seller_state")[TARGET].mean().items()},
        "km_per_day_median": round(float(eng["km_per_day"].median()), 1),
        "km_per_day_p90": round(float(eng["km_per_day"].quantile(0.9)), 1),
        "promised_days_median": float(train["promised_days"].median()),
    }


# ------------------------------------------------------------------ registre
def load_registry(models: Path) -> dict:
    path = models / "registry.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"production": None, "versions": [], "rejected": []}


def save_registry(models: Path, registry: dict) -> None:
    models.mkdir(parents=True, exist_ok=True)
    (models / "registry.json").write_text(json.dumps(registry, indent=2, ensure_ascii=False), "utf-8")


def log_mlflow(run_name: str, params: dict, metrics: dict, tags: dict, model: Pipeline) -> str | None:
    """Journalise dans MLflow si MLFLOW_TRACKING_URI est défini (candidats promus ET refusés)."""
    if not os.environ.get("MLFLOW_TRACKING_URI"):
        return None
    import mlflow
    import mlflow.sklearn

    mlflow.set_experiment("retard-livraison")
    with mlflow.start_run(run_name=run_name) as run:
        mlflow.log_params(params)
        mlflow.log_metrics({k: v for k, v in metrics.items() if isinstance(v, (int, float))})
        mlflow.set_tags(tags)
        mlflow.sklearn.log_model(model, artifact_path="model")
        return run.info.run_id


def run(params: dict, root: Path | None = None) -> dict:
    root = root or project_root()
    models = root / "models"
    seed = params["seed"]
    config_name = params["train"]["config"]
    config = params["configs"][config_name]

    train_all, dataset_version = read_dataset(root / TRAIN_DIR)
    test, _ = read_dataset(root / TEST_DIR)
    tr, val = train_test_split(train_all, test_size=params["data"]["val_size"],
                               stratify=train_all[TARGET], random_state=seed)

    model = build_model(config, params["train"]["class_weight"], seed)
    start = time.perf_counter()
    model.fit(tr[FEATURES], tr[TARGET])
    duration = time.perf_counter() - start
    threshold = best_threshold(val[TARGET], model.predict_proba(val[FEATURES])[:, 1])
    metrics = evaluate(model, test[FEATURES], test[TARGET], threshold)

    registry = load_registry(models)
    champion_meta, champion_metrics = None, None
    if (models / "production" / "model.joblib").exists():
        champion = joblib.load(models / "production" / "model.joblib")
        champion_meta = json.loads((models / "production" / "metadata.json").read_text(encoding="utf-8"))
        champion_metrics = evaluate(champion, test[FEATURES], test[TARGET], champion_meta["decision_threshold"])
    base_rate = float(test[TARGET].mean())
    decision = decide_promotion(metrics, champion_metrics, base_rate, params["promotion"]["min_lift"])

    commit, data_hash = git_commit(root), dvc_hash(root)
    next_version = f"v{len(registry['versions']) + 1}"
    run_name = next_version if decision.promote else f"candidat-refuse-{dataset_version}-{config_name}"
    run_id = log_mlflow(
        run_name,
        {**config["params"], "architecture": config["architecture"], "config": config_name,
         "dataset_version": dataset_version, "class_weight": params["train"]["class_weight"],
         "decision_threshold": round(threshold, 4)},
        {**{k: v for k, v in metrics.items() if k != "confusion_matrix"}, "training_duration_s": round(duration, 2)},
        {"git_commit": commit, "dvc_hash": data_hash, "promoted": str(decision.promote),
         "champion_version": champion_meta["model_version"] if champion_meta else "aucun"},
        model,
    )

    card = {
        "model_version": next_version if decision.promote else None,
        "architecture": config["architecture"],
        "config": config_name,
        "params": {**config["params"], "class_weight": params["train"]["class_weight"]},
        "dataset_version": dataset_version,
        "dvc_hash": data_hash,
        "git_commit": commit,
        "mlflow_run_id": run_id,
        "metrics": {k: v for k, v in metrics.items() if k != "confusion_matrix"},
        "confusion_matrix_test": metrics["confusion_matrix"],
        "decision_threshold": round(threshold, 4),
        "test_set": {"n": int(len(test)), "late_rate": round(base_rate, 4)},
        "training": {"n_train": int(len(tr)), "n_validation": int(len(val)),
                     "duration_s": round(duration, 2),
                     "period": [f"{train_all['purchase_date'].min():%Y-%m-%d}",
                                f"{train_all['purchase_date'].max():%Y-%m-%d}"]},
        "promotion": {**decision.to_dict(),
                      "champion_version": champion_meta["model_version"] if champion_meta else None,
                      "champion_metrics_same_test": champion_metrics},
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sklearn_version": sklearn.__version__,
        "features": FEATURES,
        "categories": sorted(train_all["product_category"].unique().tolist()),
        "reference": reference_stats(train_all),
        "data_source": DATA_SOURCE,
        "intended_use": "Aider le gestionnaire logistique à repérer les commandes à risque de retard "
                        "pour prévenir le client ou changer de transporteur. Aide à la décision uniquement.",
        "limitations": [
            "Données du marché brésilien 2016-2018 : à revalider avant tout autre contexte.",
            "Les causes principales des retards (transporteur, grèves, météo) ne sont pas dans les données : "
            "environ 1 alerte sur 5 correspond à un vrai retard.",
            "Commandes d'un seul article uniquement.",
        ],
    }

    reports = root / "reports"
    reports.mkdir(exist_ok=True)
    (reports / "metrics.json").write_text(json.dumps(
        {"promoted": decision.promote, "dataset_version": dataset_version, "config": config_name,
         **card["metrics"]}, indent=2), "utf-8")
    (reports / "last_candidate.json").write_text(json.dumps(card, indent=2, ensure_ascii=False), "utf-8")

    summary = {"dataset_version": dataset_version, "config": config_name, "mlflow_run_id": run_id,
               "git_commit": commit, "dvc_hash": data_hash, "metrics": card["metrics"],
               "created_at": card["created_at"]}
    if decision.promote:
        vdir = models / next_version
        vdir.mkdir(parents=True, exist_ok=True)
        joblib.dump(model, vdir / "model.joblib", compress=3)
        (vdir / "metadata.json").write_text(json.dumps(card, indent=2, ensure_ascii=False), "utf-8")
        if (models / "production").exists():
            shutil.rmtree(models / "production")
        shutil.copytree(vdir, models / "production")
        registry["versions"].append({"model_version": next_version, **summary})
        registry["production"] = next_version
    else:
        registry["rejected"].append({**summary, "reasons": decision.reasons})
    save_registry(models, registry)
    return card


def main() -> int:
    card = run(load_params())
    m = card["metrics"]
    p = card["promotion"]
    print(f"\n=== Candidat : {card['dataset_version']} + {card['config']} {card['params']} ===")
    print(f"PR-AUC {m['pr_auc']:.4f} | ROC-AUC {m['roc_auc']:.4f} | F1 {m['f1_late']:.4f} | "
          f"recall {m['recall_late']:.3f} | précision {m['precision_late']:.3f} | seuil {card['decision_threshold']}")
    print(f"Entraînement : {card['training']['duration_s']} s sur {card['training']['n_train']} commandes")
    if p["champion_metrics_same_test"]:
        c = p["champion_metrics_same_test"]
        print(f"Modèle en ligne {p['champion_version']} sur le même test : PR-AUC {c['pr_auc']:.4f} | F1 {c['f1_late']:.4f}")
    for r in p["reasons"]:
        print(" -", r)
    if p["promote"]:
        print(f"=> PROMU : {card['model_version']} est la nouvelle version en ligne.")
        return 0
    print("=> REFUSÉ : la version en ligne est conservée (résultat gardé dans MLflow et reports/).")
    return 2


if __name__ == "__main__":
    sys.exit(main())

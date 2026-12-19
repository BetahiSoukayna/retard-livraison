"""Mesures demandées par le cahier des charges : durée d'entraînement, mémoire à
l'inférence, latence, stockage. Résultat : reports/measures.json + affichage.

Usage : python scripts/measure.py   (depuis la racine, après `dvc repro`)
"""

from __future__ import annotations

import gc
import json
import os
import statistics
import time
from pathlib import Path

import joblib
import psutil

from livraison.datasets import TEST_DIR, TRAIN_DIR, read_dataset
from livraison.features import to_frame
from livraison.train import build_model
from livraison.config import load_params

ROOT = Path.cwd()
MB = 1024 * 1024
proc = psutil.Process(os.getpid())


def rss() -> float:
    gc.collect()
    return proc.memory_info().rss / MB


def size(path: Path) -> float:
    if path.is_file():
        return path.stat().st_size / MB
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) / MB


def main() -> None:
    params = load_params()
    out: dict = {}

    # --- 1. Durée d'entraînement : 3 répétitions par configuration (machine locale)
    train, version = read_dataset(ROOT / TRAIN_DIR)
    from livraison.build import FEATURES, TARGET

    for name in ("C1", "C2"):
        times = []
        for _ in range(3):
            m = build_model(params["configs"][name], "balanced", params["seed"])
            t = time.perf_counter()
            m.fit(train[FEATURES], train[TARGET])
            times.append(time.perf_counter() - t)
        out[f"training_{name}_s"] = {"median": round(statistics.median(times), 2),
                                     "min": round(min(times), 2), "max": round(max(times), 2),
                                     "rows": len(train), "dataset": version}

    # --- 2. Mémoire à l'inférence : processus avant / après chargement / après 1000 prédictions
    before = rss()
    model = joblib.load(ROOT / "models" / "production" / "model.joblib")
    model.named_steps["clf"].n_jobs = 1  # comme dans l'API
    loaded = rss()
    test, _ = read_dataset(ROOT / TEST_DIR)
    rows = test[FEATURES].head(1000).to_dict("records")
    lat = []
    for r in rows:
        t = time.perf_counter()
        model.predict_proba(to_frame(r))
        lat.append((time.perf_counter() - t) * 1000)
    after = rss()
    out["inference_memory_mb"] = {"process_before_model": round(before, 1), "after_load": round(loaded, 1),
                                  "after_1000_predictions": round(after, 1),
                                  "model_in_memory": round(loaded - before, 1)}
    lat.sort()
    out["inference_latency_ms"] = {"p50": round(lat[len(lat) // 2], 2), "p95": round(lat[int(len(lat) * 0.95)], 2),
                                   "note": "prédiction seule, hors réseau et validation"}

    # --- 3. Stockage
    out["storage_mb"] = {
        "raw_zip": round(size(ROOT / "data" / "raw" / "archive.zip"), 1),
        "train_dataset_csv": round(size(ROOT / TRAIN_DIR), 1),
        "test_dataset_csv": round(size(ROOT / TEST_DIR), 1),
        "model_production_joblib": round(size(ROOT / "models" / "production" / "model.joblib"), 2),
        "all_model_versions": round(sum(size(p) for p in (ROOT / "models").glob("v*")), 2),
        "dvc_cache": round(size(ROOT / ".dvc" / "cache"), 1) if (ROOT / ".dvc" / "cache").exists() else None,
    }

    (ROOT / "reports").mkdir(exist_ok=True)
    (ROOT / "reports" / "measures.json").write_text(json.dumps(out, indent=2), "utf-8")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()

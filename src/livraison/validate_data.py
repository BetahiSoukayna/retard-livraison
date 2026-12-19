"""Contrôles de qualité des données AVANT l'entraînement (étape `validate` du pipeline).

Un jeu de données cassé (colonne manquante, valeurs absurdes, lot vide…) doit
arrêter le pipeline AVANT d'entraîner : sinon on gaspille du calcul et on risque
de produire un modèle trompeur. Code de sortie 1 si un contrôle échoue.

Limite assumée : ces contrôles détectent les données CASSÉES, pas les données
FAUSSES mais plausibles (ex. D3 : étiquettes bruitées). C'est la règle de
promotion, en aval, qui attrape ce second cas.

Usage : python -m livraison.validate_data
"""

from __future__ import annotations

import json
import sys

import pandas as pd

from livraison.build import FEATURES, TARGET
from livraison.config import load_params, project_root
from livraison.datasets import TEST_DIR, TRAIN_DIR, read_dataset


def check(df: pd.DataFrame, params: dict, min_rows: int | None = None) -> list[tuple[str, bool, str]]:
    cfg, ranges = params["data_checks"], params["validation"]["ranges"]
    results: list[tuple[str, bool, str]] = []
    missing_cols = [c for c in [*FEATURES, TARGET] if c not in df.columns]
    results.append(("colonnes attendues présentes", not missing_cols, f"manquantes : {missing_cols}"))
    if missing_cols:
        return results
    min_rows = cfg["min_rows"] if min_rows is None else min_rows
    results.append((f"au moins {min_rows} lignes", len(df) >= min_rows, f"{len(df)} lignes"))
    ratio = float(df[[*FEATURES, TARGET]].isna().mean().max())
    results.append(("valeurs manquantes", ratio <= cfg["max_missing_ratio"], f"max {ratio:.2%}"))
    rate = float(df[TARGET].mean())
    lo, hi = cfg["late_rate"]["min"], cfg["late_rate"]["max"]
    results.append((f"taux de retard dans [{lo}, {hi}]", lo <= rate <= hi, f"{rate:.2%}"))
    results.append(("étiquette binaire 0/1", set(df[TARGET].unique()) <= {0, 1}, str(sorted(df[TARGET].unique()))))
    for col, b in ranges.items():
        bad = int(((df[col] < b["min"]) | (df[col] > b["max"])).sum())
        results.append((f"{col} dans [{b['min']}, {b['max']}]", bad == 0, f"{bad} hors plage"))
    return results


def main() -> int:
    params = load_params()
    root = project_root()
    report = {}
    ok = True
    for name, directory in (("train", TRAIN_DIR), ("test", TEST_DIR)):
        df, version = read_dataset(root / directory)
        results = check(df, params, params["data_checks"]["min_rows_test"] if name == "test" else None)
        report[name] = {"version": version, "checks": [{"check": c, "ok": r, "detail": d} for c, r, d in results]}
        print(f"--- {name} ({version}, {len(df)} lignes)")
        for c, r, d in results:
            print(f"  [{'OK' if r else 'KO'}] {c} ({d})")
            ok &= r
    (root / "reports").mkdir(exist_ok=True)
    (root / "reports" / "data_checks.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), "utf-8")
    print("=> Données valides." if ok else "=> DONNÉES INVALIDES : pipeline arrêté avant l'entraînement.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

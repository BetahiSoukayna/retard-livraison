"""Fixtures partagées.

Les tests n'utilisent PAS les données Olist : ils génèrent un petit jeu
synthétique au même format. Avantages : la CI tourne sur chaque pull request
sans accès au stockage DVC/S3 (donc sans secret), en quelques secondes, et les
tests n'écrivent jamais dans le vrai dossier models/.
"""

from __future__ import annotations

import copy
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from livraison.config import load_params

ROOT = Path(__file__).resolve().parents[1]
STATES = ["SP", "RJ", "MG", "PR", "SC", "RS", "BA"]
CATEGORIES = ["health_beauty", "bed_bath_table", "furniture_decor", "watches_gifts", "unknown"]

VALID_ORDER = {
    "product_category": "health_beauty", "product_weight_g": 400, "product_length_cm": 20,
    "product_height_cm": 10, "product_width_cm": 15, "price": 59.9, "freight_value": 8.5,
    "distance_km": 18, "seller_state": "SP", "purchase_month": 6, "promised_days": 12,
}
RISKY_ORDER = {
    "product_category": "furniture_decor", "product_weight_g": 9000, "product_length_cm": 70,
    "product_height_cm": 45, "product_width_cm": 50, "price": 320, "freight_value": 95,
    "distance_km": 2600, "seller_state": "SP", "purchase_month": 3, "promised_days": 10,
}


def synthetic_orders(n: int, seed: int) -> pd.DataFrame:
    """Commandes synthétiques avec un signal appris facilement :
    vitesse exigée élevée + mois chargés => retard."""
    rng = np.random.default_rng(seed)
    distance = rng.uniform(5, 3000, n).round(1)
    promised = rng.integers(5, 45, n)
    month = rng.integers(1, 13, n)
    speed = distance / promised
    logit = -4.2 + 0.035 * speed + 1.2 * np.isin(month, [2, 3, 11]) + rng.normal(0, 0.6, n)
    late = (rng.uniform(0, 1, n) < 1 / (1 + np.exp(-logit))).astype(int)
    dates = pd.to_datetime("2017-01-01") + pd.to_timedelta(rng.integers(0, 600, n), unit="D")
    return pd.DataFrame({
        "order_id": [f"o{i}" for i in range(n)],
        "purchase_date": dates,
        "product_category": rng.choice(CATEGORIES, n),
        "product_weight_g": rng.uniform(100, 20000, n).round(0),
        "product_length_cm": rng.uniform(10, 100, n).round(0),
        "product_height_cm": rng.uniform(2, 80, n).round(0),
        "product_width_cm": rng.uniform(6, 90, n).round(0),
        "price": rng.uniform(10, 800, n).round(2),
        "freight_value": rng.uniform(0, 150, n).round(2),
        "distance_km": distance,
        "seller_state": rng.choice(STATES, n),
        "purchase_month": month,
        "promised_days": promised,
        "late": late,
    }).sort_values("purchase_date").reset_index(drop=True)


def write(df: pd.DataFrame, directory: Path, version: str) -> None:
    from livraison.datasets import write_dataset

    write_dataset(df, directory, version)


@pytest.fixture(scope="session")
def params() -> dict:
    p = copy.deepcopy(load_params(ROOT / "params.yaml"))
    p["data_checks"]["min_rows"] = 1000          # jeu synthétique plus petit
    p["data_checks"]["min_rows_test"] = 1000
    p["data_checks"]["late_rate"] = {"min": 0.02, "max": 0.40}
    p["train"]["config"] = "C1"                  # indépendant de la config en cours dans params.yaml
    return p


@pytest.fixture(scope="session")
def sandbox(tmp_path_factory, params) -> Path:
    """Arborescence de projet miniature : data/train (D1 synthétique) + data/test."""
    root = tmp_path_factory.mktemp("projet")
    write(synthetic_orders(4000, seed=1), root / "data" / "train", "D1")
    write(synthetic_orders(1500, seed=2), root / "data" / "test", "TEST")
    return root


@pytest.fixture(scope="session")
def trained_model_dir(sandbox, params) -> Path:
    """Entraîne v1 dans la sandbox (vrai pipeline) et renvoie le dossier du modèle en ligne."""
    from livraison.train import run

    card = run(params, root=sandbox)
    assert card["model_version"] == "v1", card["promotion"]
    return sandbox / "models" / "production"


@pytest.fixture()
def valid_order() -> dict:
    return dict(VALID_ORDER)


@pytest.fixture()
def fresh_sandbox(sandbox, tmp_path) -> Path:
    """Copie modifiable de la sandbox (pour les tests qui écrivent dans models/)."""
    dest = tmp_path / "copie"
    shutil.copytree(sandbox, dest)
    return dest

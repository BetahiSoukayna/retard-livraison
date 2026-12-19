"""Prétraitement partagé entre l'entraînement et l'API.

Le prétraitement est intégré au Pipeline scikit-learn sauvegardé avec le
modèle : impossible d'avoir un calcul différent en production et à
l'entraînement (« training/serving skew »).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer, OneHotEncoder

from livraison.build import FEATURES

CATEGORICAL = ["product_category", "seller_state"]
NUMERIC = [f for f in FEATURES if f not in CATEGORICAL]
ENGINEERED = ["km_per_day", "volume_cm3", "freight_ratio"]


def add_engineered_features(X: pd.DataFrame) -> pd.DataFrame:
    """Variables dérivées des champs saisis (aucune donnée supplémentaire demandée).

    - km_per_day    : distance / délai promis = vitesse EXIGÉE du transporteur.
                      Un délai serré pour une longue distance est risqué.
    - volume_cm3    : encombrement du colis.
    - freight_ratio : frais de port / prix. Un port anormalement bas ou haut
                      trahit souvent un mode d'expédition particulier.
    """
    X = X.copy()
    X["km_per_day"] = X["distance_km"] / X["promised_days"].clip(lower=1)
    X["volume_cm3"] = X["product_length_cm"] * X["product_height_cm"] * X["product_width_cm"]
    X["freight_ratio"] = X["freight_value"] / X["price"].clip(lower=0.01)
    return X.replace([np.inf, -np.inf], 0)


def build_preprocessor() -> Pipeline:
    encoder = ColumnTransformer(
        [
            # Les catégories vues moins de 30 fois sont regroupées en « rare » ;
            # une catégorie jamais vue n'active aucune colonne (pas de plantage).
            ("cat", OneHotEncoder(handle_unknown="infrequent_if_exist", min_frequency=30), CATEGORICAL),
            ("num", "passthrough", NUMERIC + ENGINEERED),
        ],
        verbose_feature_names_out=False,
    )
    return Pipeline([("engineer", FunctionTransformer(add_engineered_features, validate=False)),
                     ("encode", encoder)])


def to_frame(payload: dict) -> pd.DataFrame:
    return pd.DataFrame([{c: payload[c] for c in FEATURES}])

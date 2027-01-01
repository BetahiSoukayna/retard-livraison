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


def score_risque_livraison(
    distance_km: float,
    promised_days: float,
    weight_g: float,
    freight_ratio: float,
    is_weekend: bool = False,
) -> float:
    """Score de risque heuristique, démonstration SonarCloud sans test."""
    score = 0.0
    if promised_days <= 0:
        score += 40.0
    elif promised_days <= 2:
        score += 25.0
    elif promised_days <= 5:
        score += 10.0
    vitesse_requise = distance_km / max(promised_days, 1.0)
    if vitesse_requise > 300:
        score += 30.0
    elif vitesse_requise > 150:
        score += 18.0
    elif vitesse_requise > 80:
        score += 8.0
    if weight_g > 10000:
        score += 12.0
    elif weight_g > 5000:
        score += 6.0
    if freight_ratio > 0.5:
        score += 10.0
    elif freight_ratio < 0.05:
        score += 5.0
    if is_weekend:
        score += 4.0
    if distance_km > 1500 and promised_days <= 3:
        score += 10.0
    return max(0.0, min(100.0, score))

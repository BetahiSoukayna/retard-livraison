"""Assemblage des tables Olist en UN jeu d'entraînement (une ligne = une commande).

Tables utilisées (jeu « Brazilian E-Commerce Public Dataset by Olist ») :
  orders        dates d'achat, de livraison réelle et de livraison PROMISE
  order_items   produit, vendeur, prix, frais de port
  products      catégorie, poids, dimensions
  sellers       code postal et état du vendeur
  customers     code postal du client
  geolocation   coordonnées GPS par préfixe de code postal  -> distance

RÈGLE D'OR : n'utiliser que ce qui est CONNU AU MOMENT DE LA COMMANDE.
La date de livraison réelle sert uniquement à calculer l'étiquette (retard
oui/non) ; la date de remise au transporteur, l'avis client, etc. sont
exclus : les utiliser serait une fuite de données (le modèle « tricherait »
avec des informations qui n'existent pas encore quand on veut prédire).

Usage : python -m livraison.build    ->  data/interim/orders.csv
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from livraison.config import load_params, project_root

# Colonnes du jeu final (noms utilisés partout : entraînement, API, tests)
FEATURES = [
    "product_category",  # catégorie du produit (texte)
    "product_weight_g",
    "product_length_cm",
    "product_height_cm",
    "product_width_cm",
    "price",             # prix du produit (BRL)
    "freight_value",     # frais de port (BRL)
    "distance_km",       # distance vendeur -> client
    "seller_state",      # état du vendeur (SP, RJ, ...)
    "purchase_month",    # 1..12
    "promised_days",     # délai de livraison annoncé au client (jours)
]
TARGET = "late"
DATE_COL = "purchase_date"


def haversine_km(lat1, lon1, lat2, lon2):
    """Distance à vol d'oiseau entre deux points GPS (formule de haversine)."""
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * np.arcsin(np.sqrt(a))


def zip_coordinates(geo: pd.DataFrame) -> pd.DataFrame:
    """Une coordonnée (médiane) par préfixe de code postal, points hors Brésil écartés."""
    in_brazil = geo["geolocation_lat"].between(-34, 6) & geo["geolocation_lng"].between(-74, -34)
    return (
        geo[in_brazil]
        .groupby("geolocation_zip_code_prefix")[["geolocation_lat", "geolocation_lng"]]
        .median()
    )


def build_orders(raw_dir: Path) -> pd.DataFrame:
    read = lambda name, **kw: pd.read_csv(raw_dir / f"olist_{name}_dataset.csv", **kw)  # noqa: E731
    orders = read("orders", parse_dates=["order_purchase_timestamp", "order_delivered_customer_date",
                                         "order_estimated_delivery_date"])
    items = read("order_items")
    products = read("products")
    sellers = read("sellers")
    customers = read("customers")
    geo = zip_coordinates(read("geolocation"))
    translation = pd.read_csv(raw_dir / "product_category_name_translation.csv")

    # 1. Commandes livrées (sinon on ne connaît pas l'étiquette)
    orders = orders[(orders["order_status"] == "delivered") & orders["order_delivered_customer_date"].notna()]

    # 2. Commandes d'UN seul article : le formulaire décrit un produit.
    n_items = items.groupby("order_id").size()
    items = items[items["order_id"].isin(n_items[n_items == 1].index)]

    df = (
        orders.merge(items, on="order_id")
        .merge(products, on="product_id", how="left")
        .merge(translation, on="product_category_name", how="left")
        .merge(sellers, on="seller_id", how="left")
        .merge(customers, on="customer_id", how="left")
    )

    # 3. Distance vendeur -> client
    s = geo.reindex(df["seller_zip_code_prefix"]).to_numpy()
    c = geo.reindex(df["customer_zip_code_prefix"]).to_numpy()
    df["distance_km"] = haversine_km(s[:, 0], s[:, 1], c[:, 0], c[:, 1]).round(1)

    # 4. Variables connues à la commande
    out = pd.DataFrame({
        "order_id": df["order_id"],
        DATE_COL: df["order_purchase_timestamp"],
        "product_category": df["product_category_name_english"].fillna("unknown"),
        "product_weight_g": df["product_weight_g"],
        "product_length_cm": df["product_length_cm"],
        "product_height_cm": df["product_height_cm"],
        "product_width_cm": df["product_width_cm"],
        "price": df["price"],
        "freight_value": df["freight_value"],
        "distance_km": df["distance_km"],
        "seller_state": df["seller_state"],
        "purchase_month": df["order_purchase_timestamp"].dt.month,
        "promised_days": (df["order_estimated_delivery_date"].dt.normalize()
                          - df["order_purchase_timestamp"].dt.normalize()).dt.days,
    })
    # 5. Étiquette : livré APRÈS la date promise (comparaison au jour près)
    out[TARGET] = (df["order_delivered_customer_date"].dt.normalize()
                   > df["order_estimated_delivery_date"].dt.normalize()).astype(int)

    # 6. Qualité : on écarte les lignes incomplètes ou absurdes (et on le dit)
    before = len(out)
    out = out.dropna(subset=FEATURES)
    out = out[(out["product_weight_g"] > 0) & (out["price"] > 0) & (out["promised_days"] > 0)]
    print(f"Lignes écartées (données manquantes ou incohérentes) : {before - len(out)} / {before}")
    return out.sort_values(DATE_COL).reset_index(drop=True)


def main() -> None:
    params = load_params()
    root = project_root()
    df = build_orders(root / params["data"]["raw_dir"])
    out = root / params["data"]["orders_path"]
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out, index=False)
    print(f"{len(df)} commandes, {df[TARGET].mean() * 100:.2f} % de retards -> {out}")


if __name__ == "__main__":
    main()

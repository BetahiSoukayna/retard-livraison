"""Tests unitaires du prétraitement : assemblage des tables, distance, variables dérivées."""

import math

import pandas as pd
import pytest

from livraison.build import FEATURES, build_orders, haversine_km
from livraison.features import ENGINEERED, add_engineered_features, build_preprocessor, to_frame


def test_haversine_sao_paulo_rio():
    # São Paulo (-23.55, -46.63) -> Rio (-22.91, -43.17) : ~360 km à vol d'oiseau
    assert haversine_km(-23.55, -46.63, -22.91, -43.17) == pytest.approx(360, abs=10)
    assert haversine_km(0, 0, 0, 0) == 0


def test_engineered_features():
    X = pd.DataFrame([{"distance_km": 1000.0, "promised_days": 10, "product_length_cm": 10,
                       "product_height_cm": 20, "product_width_cm": 30, "freight_value": 20.0, "price": 80.0}])
    out = add_engineered_features(X)
    assert out.loc[0, "km_per_day"] == 101  # démonstration CI rouge, à corriger
    assert out.loc[0, "volume_cm3"] == 6000
    assert out.loc[0, "freight_ratio"] == 0.25
    assert "km_per_day" not in X.columns  # pas d'effet de bord


def test_engineered_features_never_divide_by_zero():
    X = pd.DataFrame([{"distance_km": 10.0, "promised_days": 0, "product_length_cm": 1,
                       "product_height_cm": 1, "product_width_cm": 1, "freight_value": 5.0, "price": 0.0}])
    out = add_engineered_features(X)
    assert all(math.isfinite(v) for v in out[ENGINEERED].iloc[0])


def test_preprocessor_handles_unseen_category(valid_order):
    from tests.conftest import synthetic_orders

    df = synthetic_orders(300, seed=3)
    prep = build_preprocessor().fit(df[FEATURES])
    unseen = dict(valid_order, product_category="never_seen")
    assert prep.transform(to_frame(unseen)).shape[0] == 1


def _write_tables(d, orders, items, products, sellers, customers, geo):
    tables = {"orders": orders, "order_items": items, "products": products, "sellers": sellers,
              "customers": customers, "geolocation": geo}
    for name, rows in tables.items():
        pd.DataFrame(rows).to_csv(d / f"olist_{name}_dataset.csv", index=False)
    pd.DataFrame([{"product_category_name": "beleza_saude", "product_category_name_english": "health_beauty"}]) \
        .to_csv(d / "product_category_name_translation.csv", index=False)


def test_build_orders_label_filters_and_no_leakage(tmp_path):
    base = {"order_purchase_timestamp": "2017-05-02 10:00:00", "order_estimated_delivery_date": "2017-05-20"}
    orders = [
        {"order_id": "late", "customer_id": "c1", "order_status": "delivered",
         "order_delivered_customer_date": "2017-05-25 12:00:00", **base},
        {"order_id": "ontime", "customer_id": "c1", "order_status": "delivered",
         "order_delivered_customer_date": "2017-05-20 18:00:00", **base},  # même jour = à l'heure
        {"order_id": "canceled", "customer_id": "c1", "order_status": "canceled",
         "order_delivered_customer_date": None, **base},
        {"order_id": "two_items", "customer_id": "c1", "order_status": "delivered",
         "order_delivered_customer_date": "2017-05-10 12:00:00", **base},
    ]
    item = {"product_id": "p1", "seller_id": "s1", "price": 50.0, "freight_value": 10.0}
    items = [{"order_id": o, **item} for o in ("late", "ontime", "canceled", "two_items", "two_items")]
    products = [{"product_id": "p1", "product_category_name": "beleza_saude", "product_weight_g": 500,
                 "product_length_cm": 20, "product_height_cm": 10, "product_width_cm": 15}]
    sellers = [{"seller_id": "s1", "seller_zip_code_prefix": 1000, "seller_state": "SP"}]
    customers = [{"customer_id": "c1", "customer_zip_code_prefix": 20000}]
    geo = [{"geolocation_zip_code_prefix": 1000, "geolocation_lat": -23.55, "geolocation_lng": -46.63},
           {"geolocation_zip_code_prefix": 20000, "geolocation_lat": -22.91, "geolocation_lng": -43.17},
           {"geolocation_zip_code_prefix": 20000, "geolocation_lat": 40.0, "geolocation_lng": 2.0}]  # hors Brésil
    _write_tables(tmp_path, orders, items, products, sellers, customers, geo)

    df = build_orders(tmp_path).set_index("order_id")
    assert set(df.index) == {"late", "ontime"}           # ni annulée, ni multi-articles
    assert df.loc["late", "late"] == 1 and df.loc["ontime", "late"] == 0
    assert df.loc["late", "promised_days"] == 18
    assert df.loc["late", "distance_km"] == pytest.approx(360, abs=10)  # point hors Brésil ignoré
    assert df.loc["late", "product_category"] == "health_beauty"
    # aucune information postérieure à la commande dans les variables du modèle
    assert not any("deliver" in c or "review" in c for c in FEATURES)

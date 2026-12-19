"""Tests d'intégration API <-> modèle : l'API charge un VRAI modèle entraîné par le pipeline."""

import pytest
from fastapi.testclient import TestClient

from livraison.api import app
from tests.conftest import RISKY_ORDER


@pytest.fixture()
def client(trained_model_dir, monkeypatch):
    monkeypatch.setenv("MODEL_DIR", str(trained_model_dir))
    with TestClient(app) as c:  # le `with` déclenche le chargement du modèle
        yield c


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok" and r.json()["model_version"] == "v1"


def test_predict_returns_version_of_loaded_model(client, valid_order):
    r = client.post("/predict", json=valid_order)
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"late", "prediction", "probability", "model_version"}
    assert body["model_version"] == client.get("/model-card").json()["model_version"] == "v1"
    assert body["late"] is False and body["prediction"] == "à l'heure"


def test_risky_order_is_flagged(client):
    body = client.post("/predict", json=RISKY_ORDER).json()
    assert body["late"] is True and body["prediction"] == "en retard"


def test_invalid_then_valid_request(client, valid_order):
    """Scénario du PDF : entrée vide -> 4xx explicite, puis la requête valide suivante réussit."""
    r = client.post("/predict", json={})
    assert r.status_code == 422
    assert len(r.json()["details"]) == 11
    assert client.post("/predict", json=valid_order).status_code == 200


@pytest.mark.parametrize("change,code", [
    ({"product_weight_g": -1}, "negative"),
    ({"seller_state": "ZZ"}, "unknown_state"),
    ({"product_category": "spaceships"}, "unknown_category"),
    ({"purchase_month": 13}, "out_of_range"),
    ({"promised_days": "demain"}, "not_a_number"),
])
def test_invalid_inputs_422(client, valid_order, change, code):
    valid_order.update(change)
    r = client.post("/predict", json=valid_order)
    assert r.status_code == 422
    assert r.json()["details"][0]["code"] == code


def test_malformed_json_400(client):
    r = client.post("/predict", content=b"{pas du json", headers={"Content-Type": "application/json"})
    assert r.status_code == 400 and r.json()["details"][0]["code"] == "invalid_json"


def test_model_card_matches_pdf_format(client):
    card = client.get("/model-card").json()
    for key in ("model_version", "architecture", "config", "params", "dataset_version",
                "dvc_hash", "git_commit", "mlflow_run_id", "metrics"):
        assert key in card, key
    assert card["architecture"] == "RandomForestClassifier"
    assert card["config"] == "C1" and card["params"]["max_depth"] == 5
    assert card["dataset_version"] == "D1"
    assert {"pr_auc", "f1_late"} <= card["metrics"].keys()


def test_metrics_volume_latency_errors(client, valid_order):
    client.post("/predict", json=valid_order)
    client.post("/predict", json={"seller_state": "ZZ"})
    text = client.get("/metrics").text
    assert 'http_requests_total{route="/predict",status="200"}' in text
    assert 'http_requests_total{route="/predict",status="422"}' in text
    assert "http_request_duration_seconds_bucket" in text
    assert 'input_errors_total{reason="unknown_state"}' in text


def test_rejected_counter_counts_requests(client):
    def value():
        line = next(x for x in client.get("/metrics").text.splitlines()
                    if x.startswith('rejected_inputs_total{status="422"}'))
        return float(line.split()[-1])

    before = value()
    client.post("/predict", json={})  # 1 requête, 11 erreurs
    assert value() == before + 1


def test_page_is_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "Risque de retard de livraison" in r.text


def test_503_without_model(tmp_path, monkeypatch, valid_order):
    monkeypatch.setenv("MODEL_DIR", str(tmp_path))
    with TestClient(app) as c:
        assert c.get("/health").status_code == 503
        assert c.post("/predict", json=valid_order).status_code == 503

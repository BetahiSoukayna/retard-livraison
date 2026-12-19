"""API FastAPI : navigateur -> page web -> API -> modèle chargé en mémoire.

    GET  /            page web du gestionnaire logistique
    POST /predict     {"late", "prediction", "probability", "model_version"}
    GET  /health      santé (sondes Kubernetes, smoke test)
    GET  /model-card  fiche du modèle, générée depuis les métadonnées de l'artefact chargé
    GET  /metrics     métriques Prometheus (volume, latence, erreurs)
"""

from __future__ import annotations

import json
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import joblib
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from pydantic import BaseModel, Field

from livraison import __version__
from livraison.config import load_params, model_dir
from livraison.features import to_frame
from livraison.validation import validate

logger = logging.getLogger("livraison.api")
STATIC = Path(__file__).parent / "static"

# ------------------------------------------------------------- métriques Prometheus
REQUESTS = Counter("http_requests_total", "Requêtes HTTP (volume)", ["route", "status"])
LATENCY = Histogram("http_request_duration_seconds", "Latence des requêtes HTTP", ["route"],
                    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5))
REJECTED = Counter("rejected_inputs_total", "Requêtes /predict refusées (4xx)", ["status"])
INPUT_ERRORS = Counter("input_errors_total", "Erreurs de saisie par cause", ["reason"])
PREDICTIONS = Counter("predictions_total", "Prédictions servies", ["outcome"])
PROBA = Histogram("predicted_late_probability", "Probabilités de retard prédites",
                  buckets=(0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0))
MODEL_INFO = Gauge("model_info", "Modèle chargé (1)", ["model_version"])

# Piège Prometheus : une série n'existe qu'après son 1er incrément ; si elle apparaît
# directement à 5, increase() ne voit aucune hausse et l'alerte ne part jamais.
for _s in ("400", "422"):
    REJECTED.labels(status=_s)
for _r in ("missing", "not_a_number", "not_an_integer", "negative", "out_of_range",
           "unknown_category", "unknown_state", "invalid_body", "invalid_json"):
    INPUT_ERRORS.labels(reason=_r)
for _o in ("late", "on_time"):
    PREDICTIONS.labels(outcome=_o)


class Order(BaseModel):
    """Schéma documentaire (Swagger). La validation réelle est faite par validate()
    pour renvoyer des messages en français qui expliquent comment corriger."""

    product_category: str = Field(..., examples=["health_beauty"])
    product_weight_g: float = Field(..., examples=[750])
    product_length_cm: float = Field(..., examples=[30])
    product_height_cm: float = Field(..., examples=[15])
    product_width_cm: float = Field(..., examples=[20])
    price: float = Field(..., examples=[89.9])
    freight_value: float = Field(..., examples=[15.5])
    distance_km: float = Field(..., examples=[430])
    seller_state: str = Field(..., examples=["SP"])
    purchase_month: int = Field(..., examples=[11])
    promised_days: int = Field(..., examples=[20])


class Prediction(BaseModel):
    late: bool
    prediction: str
    probability: float
    model_version: str


class State:
    model: Any = None
    card: dict | None = None


state = State()


def load_model(directory: Path | None = None) -> None:
    directory = directory or model_dir()
    if not (directory / "model.joblib").exists():
        logger.error("Aucun modèle dans %s : lancez le pipeline d'entraînement.", directory)
        state.model, state.card = None, None
        return
    state.model = joblib.load(directory / "model.joblib")
    # Entraîné avec n_jobs=-1 (tous les cœurs). Pour UNE commande à la fois, répartir
    # 100 arbres sur plusieurs cœurs coûte plus cher que le calcul : 1 cœur suffit.
    state.model.named_steps["clf"].n_jobs = 1
    state.card = json.loads((directory / "metadata.json").read_text(encoding="utf-8"))
    MODEL_INFO.labels(model_version=state.card["model_version"]).set(1)
    logger.info("Modèle %s chargé", state.card["model_version"])


@asynccontextmanager
async def lifespan(_: FastAPI):
    load_model()
    yield


app = FastAPI(title="API Retards de livraison (Olist)", version=__version__, lifespan=lifespan,
              description="Prédit si une commande e-commerce sera livrée en retard.")


@app.middleware("http")
async def observe(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    route = request.scope.get("route")
    path = route.path if route else "non_trouvee"  # évite une série par URL inconnue
    if path != "/metrics":
        REQUESTS.labels(route=path, status=str(response.status_code)).inc()
        LATENCY.labels(route=path).observe(time.perf_counter() - start)
    return response


def reject(status: int, issues: list[dict]) -> JSONResponse:
    REJECTED.labels(status=str(status)).inc()
    for i in issues:
        INPUT_ERRORS.labels(reason=i["code"]).inc()
    return JSONResponse(status_code=status, content={"error": "Entrée invalide", "details": issues})


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.post("/predict", response_model=Prediction,
          responses={400: {"description": "JSON mal formé"}, 422: {"description": "Entrée invalide (détails en français)"},
                     503: {"description": "Aucun modèle chargé"}},
          openapi_extra={"requestBody": {"required": True, "content": {"application/json": {
              "schema": Order.model_json_schema()}}}})
async def predict(request: Request) -> Any:
    try:
        payload = await request.json()
    except ValueError:
        return reject(400, [{"field": "body", "code": "invalid_json",
                             "message": "Le corps de la requête n'est pas un JSON valide : vérifiez les "
                                        "guillemets, les virgules et l'en-tête Content-Type: application/json."}])
    if state.model is None:
        return JSONResponse(status_code=503, content={"error": "Aucun modèle chargé."})
    result = validate(payload, load_params()["validation"], state.card["categories"])
    if not result.ok:
        return reject(422, [i.to_dict() for i in result.issues])

    proba = float(state.model.predict_proba(to_frame(result.clean))[0, 1])
    late = proba >= state.card["decision_threshold"]
    PREDICTIONS.labels(outcome="late" if late else "on_time").inc()
    PROBA.observe(proba)
    return Prediction(late=late, prediction="en retard" if late else "à l'heure",
                      probability=round(proba, 4), model_version=state.card["model_version"])


@app.get("/health")
def health() -> JSONResponse:
    ok = state.model is not None
    return JSONResponse(status_code=200 if ok else 503, content={
        "status": "ok" if ok else "model_not_loaded",
        "model_version": state.card["model_version"] if ok else None,
        "app_commit": os.environ.get("GIT_COMMIT", "unknown"),  # commit de l'IMAGE (injecté au build)
    })


@app.get("/model-card")
def model_card() -> JSONResponse:
    if state.card is None:
        return JSONResponse(status_code=503, content={"error": "Aucun modèle chargé."})
    return JSONResponse(content=state.card)


@app.get("/metrics", include_in_schema=False)
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

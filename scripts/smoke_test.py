"""Smoke test : vérifie en quelques secondes qu'une API DÉPLOYÉE répond correctement.

Utilisé (1) sur l'image Docker avant de la pousser et (2) après chaque
déploiement Kubernetes. Bibliothèque standard uniquement : tourne partout.

Usage : python scripts/smoke_test.py http://localhost:8000 [--expect-version v3] [--retries 30]
Code de sortie 0 si tout est OK, 1 sinon (=> le pipeline s'arrête).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

ORDER = {
    "product_category": "health_beauty", "product_weight_g": 400, "product_length_cm": 20,
    "product_height_cm": 10, "product_width_cm": 15, "price": 59.9, "freight_value": 8.5,
    "distance_km": 18, "seller_state": "SP", "purchase_month": 6, "promised_days": 12,
}


def call(url: str, payload: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:  # NOSONAR - URL fournie par l'opérateur
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("base_url")
    ap.add_argument("--expect-version")
    ap.add_argument("--retries", type=int, default=30)
    a = ap.parse_args()
    base = a.base_url.rstrip("/")

    for i in range(a.retries):  # le pod peut mettre quelques secondes à être prêt
        try:
            status, health = call(base + "/health")
            if status == 200:
                break
        except (urllib.error.URLError, OSError, json.JSONDecodeError):
            pass
        print(f"  attente du service ({i + 1}/{a.retries})…")
        time.sleep(2)
    else:
        print("ÉCHEC : /health ne répond pas 200")
        return 1

    checks = []
    checks.append(("GET /health = ok", health.get("status") == "ok"))
    s, pred = call(base + "/predict", ORDER)
    checks.append(("POST /predict valide -> 200", s == 200 and set(pred) >= {"late", "probability", "model_version"}))
    s, card = call(base + "/model-card")
    checks.append(("GET /model-card -> 200", s == 200))
    checks.append(("version /predict == version /model-card", pred.get("model_version") == card.get("model_version")))
    if a.expect_version:
        checks.append((f"version attendue {a.expect_version}", pred.get("model_version") == a.expect_version))
    s, err = call(base + "/predict", {})
    checks.append(("POST /predict vide -> 422 explicite", s == 422 and len(err.get("details", [])) == 11))
    s, _ = call(base + "/predict", ORDER)
    checks.append(("requête valide suivante -> 200", s == 200))

    for name, ok in checks:
        print(f"  [{'OK' if ok else 'KO'}] {name}")
    print(f"Modèle servi : {pred.get('model_version')} | commit image : {health.get('app_commit')}")
    return 0 if all(ok for _, ok in checks) else 1


if __name__ == "__main__":
    sys.exit(main())

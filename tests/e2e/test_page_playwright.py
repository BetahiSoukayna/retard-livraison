"""Test de bout en bout DEPUIS LA PAGE : un vrai navigateur (Chromium, via
Playwright) pilote la vraie page servie par un vrai serveur uvicorn.

Parcours testé (celui demandé par le PDF) :
  1. une entrée valide produit une prédiction visible avec la version du modèle ;
  2. une entrée vide/incompatible affiche une erreur 4xx explicite sous le champ ;
  3. la requête valide suivante réussit.
"""

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.e2e
playwright = pytest.importorskip("playwright.sync_api")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server(trained_model_dir):
    port = free_port()
    env = {**os.environ, "MODEL_DIR": str(trained_model_dir), "PARAMS_PATH": str(ROOT / "params.yaml")}
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "livraison.api:app", "--port", str(port)],
                            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    for _ in range(60):
        try:
            if httpx.get(base + "/health", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.5)
    else:
        proc.kill()
        pytest.fail("le serveur n'a pas démarré")
    yield base
    proc.terminate()
    proc.wait(timeout=10)


@pytest.fixture(scope="module")
def browser():
    with playwright.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def test_page_valid_invalid_then_valid(server, browser):
    page = browser.new_page()
    page.goto(server)
    page.get_by_text("Service opérationnel").wait_for()

    # 1. Entrée valide (exemple chargé au démarrage) -> prédiction visible
    page.get_by_role("button", name="Évaluer le risque").click()
    page.locator("#verdict").wait_for()
    assert page.locator("#version").inner_text() == "v1"
    assert "%" in page.locator("#proba").inner_text()

    # 2. Champ vidé + mois impossible via l'API : erreur explicite sous le champ
    page.fill("#distance_km", "")
    page.fill("#product_weight_g", "-3")
    page.get_by_role("button", name="Évaluer le risque").click()
    page.locator("#errors").wait_for()
    assert "2 valeurs à corriger" in page.locator("#errors").inner_text()
    assert "Champ manquant" in page.locator("#err-distance_km").inner_text()
    assert "négatif" in page.locator("#err-product_weight_g").inner_text()

    # 3. Correction -> la requête valide suivante réussit
    page.fill("#distance_km", "2600")
    page.fill("#product_weight_g", "9000")
    page.fill("#promised_days", "10")
    page.select_option("#purchase_month", "3")
    page.get_by_role("button", name="Évaluer le risque").click()
    page.locator("#verdict").wait_for()
    assert page.locator("#err-distance_km").is_hidden()
    assert "Retard probable" in page.locator("#verdict").inner_text()
    page.close()


def test_example_chip_runs_prediction(server, browser):
    page = browser.new_page()
    page.goto(server)
    page.get_by_text("Service opérationnel").wait_for()
    page.get_by_role("button", name="Livraison locale").click()
    page.locator("#verdict").wait_for()
    assert "à l'heure" in page.locator(".meta").inner_text()
    page.close()

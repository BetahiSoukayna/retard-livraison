"""Entraîne un petit modèle sur données SYNTHÉTIQUES dans models/production.

Sert uniquement à tester l'image Docker dans la CI des pull requests, sans
accès au stockage S3 (donc sans secret AWS). Le vrai modèle vient du registre.

Usage : python scripts/make_demo_model.py
"""

import copy
import shutil
import sys
from pathlib import Path

import os  # noqa: E402

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT))
if not os.environ.get("CI") and "--force" not in sys.argv:
    sys.exit("Refusé hors CI : ce script ÉCRASE models/production. Ajoutez --force si c'est voulu.")

from livraison.config import load_params  # noqa: E402
from livraison.train import run  # noqa: E402
from tests.conftest import synthetic_orders, write  # noqa: E402

work = ROOT / ".demo-model"
shutil.rmtree(work, ignore_errors=True)
write(synthetic_orders(4000, seed=1), work / "data" / "train", "DEMO")
write(synthetic_orders(1500, seed=2), work / "data" / "test", "TEST")
params = copy.deepcopy(load_params())
params["data_checks"].update(min_rows=1000, min_rows_test=1000)
card = run(params, root=work)
dest = ROOT / "models" / "production"
shutil.rmtree(dest, ignore_errors=True)
shutil.copytree(work / "models" / "production", dest)
print(f"Modèle de démonstration {card['model_version']} copié dans {dest}")

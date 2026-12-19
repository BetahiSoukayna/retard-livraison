"""Tests d'intégration du pipeline : registre de versions et échec contrôlé."""

import json

from livraison.train import run
from tests.conftest import synthetic_orders, write


def registry(root):
    return json.loads((root / "models" / "registry.json").read_text(encoding="utf-8"))


def test_v1_is_registered_with_traceability(trained_model_dir):
    card = json.loads((trained_model_dir / "metadata.json").read_text(encoding="utf-8"))
    assert card["model_version"] == "v1"
    assert card["promotion"]["promote"] is True
    assert card["dvc_hash"] and card["git_commit"]
    assert len(card["categories"]) == 5
    assert 0 < card["decision_threshold"] < 1


def test_degraded_candidate_refused_and_production_kept(fresh_sandbox, params):
    root = fresh_sandbox
    # D3 : on efface 90 % des retards du jeu d'entraînement
    d = synthetic_orders(4000, seed=1)
    late = d.index[d["late"] == 1]
    d.loc[late[: int(len(late) * 0.9)], "late"] = 0
    write(d, root / "data" / "train", "D3")

    card = run(params, root=root)

    assert card["promotion"]["promote"] is False
    assert card["model_version"] is None
    reg = registry(root)
    assert reg["production"] == "v1" and len(reg["versions"]) == 1
    assert reg["rejected"][-1]["dataset_version"] == "D3"
    served = json.loads((root / "models" / "production" / "metadata.json").read_text(encoding="utf-8"))
    assert served["model_version"] == "v1"  # la version stable reste en ligne


def test_better_candidate_becomes_v2(fresh_sandbox, params):
    root = fresh_sandbox
    write(synthetic_orders(12000, seed=1), root / "data" / "train", "D2")  # beaucoup plus d'exemples
    card = run(params, root=root)
    assert card["promotion"]["promote"] is True, card["promotion"]["reasons"]
    assert card["model_version"] == "v2"
    assert registry(root)["production"] == "v2"

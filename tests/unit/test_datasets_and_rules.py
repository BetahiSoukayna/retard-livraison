"""Tests unitaires : jeux D1/D2/D3, contrôles qualité, règle de promotion."""

import pytest

from livraison.datasets import make_dataset, split_test
from livraison.promotion import decide_promotion
from livraison.validate_data import check
from tests.conftest import synthetic_orders


@pytest.fixture(scope="module")
def pool_and_test(params):
    return split_test(synthetic_orders(5000, seed=5), params)


def test_test_set_is_stratified_and_disjoint(pool_and_test):
    pool, test = pool_and_test
    assert not set(pool["order_id"]) & set(test["order_id"])
    assert abs(pool["late"].mean() - test["late"].mean()) < 0.01


def test_d1_cutoff_and_d2_adds_examples(pool_and_test, params):
    pool, _ = pool_and_test
    d1, d2 = make_dataset("D1", pool, params), make_dataset("D2", pool, params)
    assert (d1["purchase_date"] < params["data"]["d1_end"]).all()
    assert set(d1["order_id"]) < set(d2["order_id"])  # D2 = D1 + nouveaux exemples


def test_d3_only_changes_labels(pool_and_test, params):
    pool, _ = pool_and_test
    d2, d3 = make_dataset("D2", pool, params), make_dataset("D3", pool, params)
    assert d3.drop(columns="late").equals(d2.drop(columns="late"))
    flipped_late = ((d2["late"] == 1) & (d3["late"] == 0)).sum() / (d2["late"] == 1).sum()
    assert flipped_late == pytest.approx(0.60, abs=0.01)


def test_unknown_dataset_name(pool_and_test, params):
    with pytest.raises(ValueError):
        make_dataset("D9", pool_and_test[0], params)


def test_data_checks_pass_then_fail(params):
    df = synthetic_orders(2000, seed=6)
    assert all(ok for _, ok, _ in check(df, params))
    broken = df.copy()
    broken.loc[0, "purchase_month"] = 14
    broken.loc[1, "price"] = None
    failed = {name for name, ok, _ in check(broken, params) if not ok}
    assert "purchase_month dans [1, 12]" in failed and "valeurs manquantes" in failed
    assert not all(ok for _, ok, _ in check(df.drop(columns="price"), params))


def m(pr_auc, f1):
    return {"pr_auc": pr_auc, "f1_late": f1}


def test_first_model_needs_lift_over_random():
    assert decide_promotion(m(0.12, 0.1), None, base_rate=0.07, min_lift=1.5).promote
    assert not decide_promotion(m(0.09, 0.1), None, base_rate=0.07, min_lift=1.5).promote


def test_better_on_both_is_promoted():
    assert decide_promotion(m(0.19, 0.26), m(0.17, 0.25), 0.07, 1.5).promote


def test_regression_on_either_metric_is_refused():
    d = decide_promotion(m(0.20, 0.20), m(0.19, 0.26), 0.07, 1.5)
    assert not d.promote and any("REFUS F1" in r for r in d.reasons)
    d = decide_promotion(m(0.18, 0.30), m(0.19, 0.26), 0.07, 1.5)
    assert not d.promote and any("REFUS PR-AUC" in r for r in d.reasons)

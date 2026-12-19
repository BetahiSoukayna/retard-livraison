"""Tests unitaires de la validation des entrées (erreurs 4xx)."""

import pytest

from livraison.config import load_params
from livraison.validation import validate
from tests.conftest import ROOT

CFG = load_params(ROOT / "params.yaml")["validation"]
CATS = ["health_beauty", "furniture_decor", "unknown"]


def codes(res):
    return {(i.field, i.code) for i in res.issues}


def test_valid_order_is_cleaned(valid_order):
    res = validate(valid_order, CFG, CATS)
    assert res.ok
    assert res.clean["purchase_month"] == 6 and isinstance(res.clean["purchase_month"], int)
    assert res.clean["price"] == pytest.approx(59.9)


def test_case_spaces_and_comma_are_tolerated(valid_order):
    valid_order.update(product_category=" Health_Beauty ", seller_state="sp", price="59,90")
    res = validate(valid_order, CFG, CATS)
    assert res.ok
    assert res.clean["seller_state"] == "SP" and res.clean["product_category"] == "health_beauty"


@pytest.mark.parametrize("field", ["product_category", "seller_state", "distance_km", "promised_days"])
def test_missing_field(valid_order, field):
    del valid_order[field]
    res = validate(valid_order, CFG, CATS)
    assert codes(res) == {(field, "missing")}
    assert "Renseignez-le" in res.issues[0].message


@pytest.mark.parametrize("field", ["product_weight_g", "price", "distance_km", "freight_value"])
def test_negative_value(valid_order, field):
    valid_order[field] = -10
    assert codes(validate(valid_order, CFG, CATS)) == {(field, "negative")}


def test_unknown_category(valid_order):
    valid_order["product_category"] = "spaceships"
    res = validate(valid_order, CFG, CATS)
    assert codes(res) == {("product_category", "unknown_category")}
    assert "/model-card" in res.issues[0].message


def test_unknown_state(valid_order):
    valid_order["seller_state"] = "XX"
    res = validate(valid_order, CFG, CATS)
    assert codes(res) == {("seller_state", "unknown_state")}
    assert "SP" in res.issues[0].message


@pytest.mark.parametrize("field,value", [("purchase_month", 13), ("purchase_month", 0),
                                         ("distance_km", 9000), ("promised_days", 400)])
def test_out_of_range(valid_order, field, value):
    valid_order[field] = value
    assert codes(validate(valid_order, CFG, CATS)) == {(field, "out_of_range")}


def test_weight_in_kilograms_hint(valid_order):
    valid_order["product_weight_g"] = 0.4
    msg = validate(valid_order, CFG, CATS).issues[0].message
    assert "kilogrammes" in msg


def test_month_must_be_integer(valid_order):
    valid_order["purchase_month"] = 6.5
    assert codes(validate(valid_order, CFG, CATS)) == {("purchase_month", "not_an_integer")}


@pytest.mark.parametrize("value", ["lourd", True, float("nan"), [1]])
def test_not_a_number(valid_order, value):
    valid_order["product_weight_g"] = value
    assert codes(validate(valid_order, CFG, CATS)) == {("product_weight_g", "not_a_number")}


def test_empty_body_lists_every_missing_field():
    res = validate({}, CFG, CATS)
    assert len(res.issues) == 11 and all(i.code == "missing" for i in res.issues)


def test_body_must_be_object():
    assert codes(validate(["x"], CFG, CATS)) == {("body", "invalid_body")}

"""Validation des entrées de l'API, avec des messages qui disent COMMENT corriger.

Fonction pure (dict -> résultat) : testable sans serveur. Toutes les erreurs
sont renvoyées en une fois. Chaque erreur a un `code` stable (utilisé par les
métriques Prometheus et par la page web) et un `message` en français.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

FIELDS = {
    # nom: (libellé, exemple, entier ?)
    "product_category": ("catégorie du produit", '"health_beauty"', False),
    "product_weight_g": ("poids du produit en grammes", "750", False),
    "product_length_cm": ("longueur du colis en cm", "30", False),
    "product_height_cm": ("hauteur du colis en cm", "15", False),
    "product_width_cm": ("largeur du colis en cm", "20", False),
    "price": ("prix du produit en BRL", "89.90", False),
    "freight_value": ("frais de port en BRL", "15.50", False),
    "distance_km": ("distance vendeur-client en km", "430", False),
    "seller_state": ("état du vendeur (sigle à 2 lettres)", '"SP"', False),
    "purchase_month": ("mois de la commande (1 à 12)", "11", True),
    "promised_days": ("délai annoncé au client en jours", "20", True),
}
NUMERIC = [k for k in FIELDS if k not in ("product_category", "seller_state")]


@dataclass
class Issue:
    field: str
    code: str  # missing | not_a_number | not_an_integer | negative | out_of_range | unknown_category | unknown_state | invalid_body
    message: str

    def to_dict(self) -> dict[str, str]:
        return {"field": self.field, "code": self.code, "message": self.message}


@dataclass
class Result:
    clean: dict[str, Any] = field(default_factory=dict)
    issues: list[Issue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.issues


def _number(value: Any) -> float | None:
    if isinstance(value, bool):  # True n'est pas un poids !
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) else None
    if isinstance(value, str):
        try:
            n = float(value.strip().replace(",", "."))
        except ValueError:
            return None
        return n if math.isfinite(n) else None
    return None


def _missing(name: str) -> Issue:
    label, example, _ = FIELDS[name]
    return Issue(name, "missing", f"Champ manquant : '{name}' ({label}). "
                                  f"Renseignez-le, par exemple {example}.")


def validate(payload: Any, cfg: dict, categories: list[str]) -> Result:
    """cfg = section `validation` de params.yaml ; categories = catégories connues du modèle."""
    res = Result()
    if not isinstance(payload, dict):
        res.issues.append(Issue("body", "invalid_body",
                                "Le corps de la requête doit être un objet JSON avec les 11 champs de la commande."))
        return res

    # --- catégorie ---------------------------------------------------------
    cat = payload.get("product_category")
    if cat in (None, ""):
        res.issues.append(_missing("product_category"))
    elif str(cat).strip().lower() not in categories:
        res.issues.append(Issue("product_category", "unknown_category",
                                f"Catégorie inconnue : '{cat}'. Choisissez une des {len(categories)} catégories "
                                "de la liste (voir GET /model-card, champ categories), ou 'unknown' si elle "
                                "n'est pas renseignée."))
    else:
        res.clean["product_category"] = str(cat).strip().lower()

    # --- état du vendeur ---------------------------------------------------
    st = payload.get("seller_state")
    states = cfg["seller_states"]
    if st in (None, ""):
        res.issues.append(_missing("seller_state"))
    elif str(st).strip().upper() not in states:
        res.issues.append(Issue("seller_state", "unknown_state",
                                f"État inconnu : '{st}'. Utilisez le sigle à 2 lettres d'un des 27 états "
                                f"brésiliens, par exemple SP (São Paulo), RJ (Rio de Janeiro), MG (Minas Gerais)."))
    else:
        res.clean["seller_state"] = str(st).strip().upper()

    # --- champs numériques -------------------------------------------------
    for name in NUMERIC:
        label, example, integer = FIELDS[name]
        if payload.get(name) in (None, ""):
            res.issues.append(_missing(name))
            continue
        n = _number(payload[name])
        if n is None:
            res.issues.append(Issue(name, "not_a_number",
                                    f"'{name}' doit être un nombre ({label}), reçu : {payload[name]!r}. "
                                    f"Exemple : {example}."))
            continue
        if integer and not n.is_integer():
            res.issues.append(Issue(name, "not_an_integer",
                                    f"'{name}' doit être un nombre entier ({label}), reçu : {n:g}."))
            continue
        if n < 0:
            res.issues.append(Issue(name, "negative",
                                    f"'{name}' ne peut pas être négatif (reçu : {n:g}). "
                                    f"Saisissez une valeur positive ({label}), par exemple {example}."))
            continue
        b = cfg["ranges"][name]
        if not b["min"] <= n <= b["max"]:
            hint = ""
            if name == "product_weight_g" and 0 < n < b["min"]:  # ex. 0.75 saisi pour 750 g
                hint = " Le poids est-il en kilogrammes ? Multipliez par 1000 pour l'avoir en grammes."
            res.issues.append(Issue(name, "out_of_range",
                                    f"'{name}' = {n:g} est hors de la plage acceptée [{b['min']:g} ; {b['max']:g}] "
                                    f"({label}).{hint} Vérifiez la saisie."))
            continue
        res.clean[name] = int(n) if integer else n
    return res

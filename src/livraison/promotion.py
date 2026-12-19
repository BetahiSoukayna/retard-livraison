"""Règle de promotion champion / challenger (voir params.yaml, section promotion)."""

from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass
class PromotionDecision:
    promote: bool
    reasons: list[str]

    def to_dict(self) -> dict:
        return asdict(self)


def decide_promotion(candidate: dict, champion: dict | None, base_rate: float, min_lift: float) -> PromotionDecision:
    """candidate / champion : métriques sur le MÊME jeu de test (pr_auc, f1_late)."""
    reasons: list[str] = []
    ok = True
    if champion is None:
        floor = min_lift * base_rate
        if candidate["pr_auc"] >= floor:
            reasons.append(f"Premier modèle : PR-AUC {candidate['pr_auc']:.3f} >= {floor:.3f} "
                           f"({min_lift} x taux de retard {base_rate:.3f}).")
        else:
            ok = False
            reasons.append(f"REFUS : PR-AUC {candidate['pr_auc']:.3f} < {floor:.3f} — à peine mieux que le hasard.")
        return PromotionDecision(ok, reasons)

    for key, label in (("pr_auc", "PR-AUC"), ("f1_late", "F1 retard")):
        c, ch = candidate[key], champion[key]
        if c >= ch:
            reasons.append(f"{label} OK : {c:.4f} >= {ch:.4f} (modèle en ligne).")
        else:
            ok = False
            reasons.append(f"REFUS {label} : {c:.4f} < {ch:.4f} (modèle en ligne).")
    return PromotionDecision(ok, reasons)

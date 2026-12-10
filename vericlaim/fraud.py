"""Explainable risk index (NOT a probability of fraud). It never routes a claim."""

from __future__ import annotations

from .schemas import Fraud, FraudDetail


def risk_index(details: list[FraudDetail], checks_run: int, checks_possible: int) -> Fraud:
    # one signal per underlying evidence pair: keep the strongest per pair
    best: dict[frozenset, FraudDetail] = {}
    for d in details:
        key = frozenset(d.cites)
        if key not in best or d.weight > best[key].weight:
            best[key] = d
    keep = list(best.values())
    prod = 1.0
    for d in keep:
        prod *= 1 - d.weight
    return Fraud(score=round(1 - prod, 4), signals=[f"{d.signal_id}: {d.description}" for d in keep],
                 details=keep, checks_run=checks_run, checks_possible=checks_possible)

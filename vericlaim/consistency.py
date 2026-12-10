"""Cross-source checks. Each check compares exactly one pair of evidences and may emit one signal.

Material (row 3) = two POSITIVE facts disagree. Supporting (row 5) = weak anomaly.
Absence is never a contradiction: missing quotes and "no damage" photos feed nothing here.
"""

from __future__ import annotations

from datetime import date, datetime
from itertools import combinations

from . import config
from .schemas import SEVERITY_ORDER, Evidence, FraudDetail
from .text import eur, zones_conflict


def _by_prefix(evs: list[Evidence], prefix: str, suffix: str = "") -> list[Evidence]:
    return [e for e in evs if e.evidence_id.startswith(prefix) and e.evidence_id.endswith(suffix)]


def _get(evs: list[Evidence], eid: str) -> Evidence | None:
    return next((e for e in evs if e.evidence_id == eid), None)


def damage_images(evs: list[Evidence]) -> list[Evidence]:
    return [e for e in _by_prefix(evs, "ev-image-") if e.attributes.get("damage_present") is True]


def amount_ratio_out(declared: int, quote: int) -> bool:
    if quote <= 0:
        return declared > 0
    r = declared / quote
    return not (config.AMOUNT_RATIO_MIN <= r <= config.AMOUNT_RATIO_MAX)


def run_checks(evs: list[Evidence]) -> tuple[list[FraudDetail], list[str], int, int]:
    """Return (signals, issues, checks_run, checks_possible)."""
    sig: list[FraudDetail] = []
    issues: list[str] = []
    run = possible = 0
    inc = _get(evs, "ev-form-incident-date")
    declared = _get(evs, "ev-form-declared-amount")
    desc = _get(evs, "ev-form-description")
    period = _get(evs, "ev-policy-period")
    declared_at = _get(evs, "ev-form-declared-at")

    # 1. quote date before incident (material)
    for q in _by_prefix(evs, "ev-pdf-", "-date"):
        possible += 1
        if inc:
            run += 1
            if date.fromisoformat(q.attributes["date"]) < date.fromisoformat(inc.attributes["date"]):
                sig.append(FraudDetail(signal_id="S-QUOTE-BEFORE-INCIDENT", kind="material", weight=config.WEIGHT_MATERIAL,
                                       description=f"Devis daté du {q.attributes['date']}, antérieur au sinistre déclaré le {inc.attributes['date']}.",
                                       cites=[q.evidence_id, inc.evidence_id]))
    # 2. declared vs quote amount (material)
    for q in _by_prefix(evs, "ev-pdf-", "-amount"):
        possible += 1
        if declared:
            run += 1
            d, a = declared.attributes["amount_cents"], q.attributes["amount_cents"]
            if amount_ratio_out(d, a):
                sig.append(FraudDetail(signal_id="S-AMOUNT-MISMATCH", kind="material", weight=config.WEIGHT_MATERIAL,
                                       description=f"Montant déclaré {eur(d)} EUR contre {eur(a)} EUR au devis (écart hors [{config.AMOUNT_RATIO_MIN}, {config.AMOUNT_RATIO_MAX}]).",
                                       cites=[declared.evidence_id, q.evidence_id]))
    # 3. zones: every pair among positive damage-zone sources (material)
    zone_sources = [e for e in damage_images(evs)] + _by_prefix(evs, "ev-pdf-", "-zone") + ([desc] if desc else [])
    possible += 3
    for a, b in combinations(zone_sources, 2):
        za, zb = a.attributes.get("zones") or [], b.attributes.get("zones") or []
        if [z for z in za if z != "unknown"] and [z for z in zb if z != "unknown"]:
            run += 1
            if zones_conflict(za, zb):
                sig.append(FraudDetail(signal_id="S-ZONE-CONFLICT", kind="material", weight=config.WEIGHT_MATERIAL,
                                       description=f"Zones incompatibles : {', '.join(za)} ({a.evidence_id}) contre {', '.join(zb)} ({b.evidence_id}).",
                                       cites=[a.evidence_id, b.evidence_id]))
    # 4. severity gap description vs damage image (supporting)
    possible += 1
    if desc and desc.attributes.get("severity") in SEVERITY_ORDER:
        for img in damage_images(evs):
            if img.attributes.get("severity") in SEVERITY_ORDER:
                run += 1
                gap = abs(SEVERITY_ORDER[desc.attributes["severity"]] - SEVERITY_ORDER[img.attributes["severity"]])
                if gap >= config.SEVERITY_GAP:
                    sig.append(FraudDetail(signal_id="S-SEVERITY-GAP", kind="supporting", weight=config.WEIGHT_SUPPORTING,
                                           description=f"Gravité décrite « {desc.attributes['severity']} » contre « {img.attributes['severity']} » sur l'image.",
                                           cites=[desc.evidence_id, img.evidence_id]))
    # 5. incident shortly after policy start (supporting)
    possible += 1
    if inc and period and period.attributes.get("effective_from"):
        run += 1
        days = (date.fromisoformat(inc.attributes["date"]) - date.fromisoformat(period.attributes["effective_from"])).days
        if 0 <= days < config.EARLY_INCIDENT_DAYS:
            sig.append(FraudDetail(signal_id="S-EARLY-INCIDENT", kind="supporting", weight=config.WEIGHT_SUPPORTING,
                                   description=f"Sinistre {days} jours après le début du contrat.", cites=[inc.evidence_id, period.evidence_id]))
    # 6. late declaration (supporting)
    possible += 1
    if inc and declared_at:
        run += 1
        days = (datetime.fromisoformat(declared_at.attributes["datetime"]).date() - date.fromisoformat(inc.attributes["date"])).days
        if days > config.LATE_DECLARATION_DAYS:
            sig.append(FraudDetail(signal_id="S-LATE-DECLARATION", kind="supporting", weight=config.WEIGHT_SUPPORTING,
                                   description=f"Déclaration {days} jours après le sinistre.", cites=[inc.evidence_id, declared_at.evidence_id]))

    for s in sig:
        issues.append(f"{s.signal_id} ({s.kind}) : {s.description}")
    return sig, issues, run, possible

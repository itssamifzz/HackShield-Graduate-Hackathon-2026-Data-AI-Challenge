"""Form specialist: the declared facts, confidence 1.0 (they are what the claimant wrote)."""

from __future__ import annotations

from .. import config
from ..schemas import ClaimDossier, Evidence
from ..text import collision_mention, eur, severity_from_text, zones_from_text


def _ev(d: ClaimDossier, eid: str, ptr: str, claim: str, **attrs) -> Evidence:
    attrs["provenance"] = {"method": "form", "location": f"#/{ptr}"}
    return Evidence(evidence_id=eid, source_type="form", source_ref=f"{d.claim_file}/{ptr}", claim=claim,
                    confidence=config.CONF_FORM, attributes=attrs)


def run(d: ClaimDossier) -> tuple[list[Evidence], list[dict]]:
    out: list[Evidence] = []
    if d.incident_date:
        out.append(_ev(d, "ev-form-incident-date", "incident/date",
                       f"La date du sinistre déclarée est le {d.incident_date.isoformat()}.", date=d.incident_date.isoformat()))
    if d.incident_type:
        out.append(_ev(d, "ev-form-incident-type", "incident/type",
                       f"Le type de sinistre déclaré est « {d.incident_type} ».", incident_type=d.incident_type))
    if d.description and d.description.strip():
        mention, phrases = collision_mention(d.description)  # wording rule: affirmed / negated / none, matched text kept
        out.append(_ev(d, "ev-form-description", "incident/description",
                       f"Description déclarée : « {d.description} ».", text=d.description,
                       zones=zones_from_text(d.description), severity=severity_from_text(d.description),
                       collision_mention=mention, collision_phrases=phrases))
    if d.declared_amount_cents is not None:
        out.append(_ev(d, "ev-form-declared-amount", "estimated_amount_eur",
                       f"Le montant déclaré est de {eur(d.declared_amount_cents)} EUR.", amount_cents=d.declared_amount_cents))
    if d.declared_at:
        out.append(_ev(d, "ev-form-declared-at", "declared_at",
                       f"Le sinistre a été déclaré le {d.declared_at.date().isoformat()}.", datetime=d.declared_at.isoformat()))
    return out, []

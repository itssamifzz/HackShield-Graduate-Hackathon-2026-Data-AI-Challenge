"""Assemble the EvidenceStore and validate it against the official JSON schema."""

from __future__ import annotations

import json
from functools import lru_cache

import jsonschema

from . import config
from .consistency import damage_images, run_checks
from .fraud import risk_index
from .schemas import ClaimDossier, Consistency, Evidence, EvidenceStore


@lru_cache(maxsize=1)
def _schema() -> dict:
    return json.loads(config.OFFICIAL_SCHEMA.read_text(encoding="utf-8"))


def _absence(d: ClaimDossier, what: str, claim: str, ptr: str = "attachments") -> Evidence:
    return Evidence(evidence_id=f"ev-dossier-missing-{what}", source_type="form", source_ref=f"{d.claim_file}/{ptr}",
                    claim=claim, confidence=config.CONF_ABSENCE,
                    attributes={"missing": what, "provenance": {"method": "absence", "location": f"#/{ptr}"}})


def build_store(d: ClaimDossier, evidences: list[Evidence], issues: list[dict]) -> EvidenceStore:
    evs = list(evidences)
    if d.intake_errors:
        evs.append(Evidence(evidence_id="ev-dossier-intake-errors", source_type="form", source_ref=d.claim_file,
                            claim="Le dossier est invalide : " + " ; ".join(d.intake_errors) + ".", confidence=1.0,
                            attributes={"errors": list(d.intake_errors), "provenance": {"method": "form", "location": "intake"}}))
    if issues:
        evs.append(Evidence(evidence_id="ev-dossier-attachment-issues", source_type="form", source_ref=f"{d.claim_file}/attachments",
                            claim="Pièces non exploitables : " + " ; ".join(f"{i['ref']} ({i['error_state']} : {i['detail']})" for i in issues) + ".",
                            confidence=1.0, attributes={"issues": issues, "provenance": {"method": "form", "location": "#/attachments"}}))
    if not any(e.evidence_id.startswith("ev-pdf-") and e.evidence_id.endswith("-amount") for e in evs):
        evs.append(_absence(d, "repair-estimate", "Aucun montant de devis de réparation exploitable dans le dossier."))
    if not damage_images(evs):
        evs.append(_absence(d, "damage-image", "Aucune image exploitable montrant un dommage dans le dossier."))
    if not any(e.evidence_id == "ev-form-description" for e in evs):  # C-03 requires a description
        evs.append(_absence(d, "description", "Aucune description de l'incident (champ absent ou vide).", "incident/description"))

    details, issue_txt, run, possible = run_checks(evs)
    fraud = risk_index(details, run, possible)
    if any(x.kind == "material" for x in fraud.details):
        status = "inconsistent"
    elif fraud.details or any(e.evidence_id.startswith("ev-dossier-") for e in evs):
        status = "ambiguous"
    else:
        status = "consistent"
    store = EvidenceStore(claim_id=d.claim_id, evidences=evs, fraud=fraud, consistency=Consistency(status=status, issues=issue_txt))
    jsonschema.validate(store.to_json_dict(), _schema())
    return store

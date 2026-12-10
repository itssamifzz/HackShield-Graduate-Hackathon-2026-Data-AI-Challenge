"""Policy specialist: period, coverage and deductible of the policy attached to the claim."""

from __future__ import annotations

from .. import config
from ..schemas import ClaimDossier, Evidence
from ..text import eur


def run(d: ClaimDossier) -> tuple[list[Evidence], list[dict]]:
    p = d.policy
    if p is None:
        return [], []
    embedded = p.origin == "embedded"
    ref = f"{d.claim_file}/policy" if embedded else f"policies.json#{p.policy_id}"
    prov = {"method": "policy", "location": ref}
    period_conf = config.EMBEDDED_POLICY_CONFIDENCE if embedded and not (p.effective_from or p.effective_to) else config.CONF_POLICY
    frm = p.effective_from.isoformat() if p.effective_from else None
    to = p.effective_to.isoformat() if p.effective_to else None
    period_txt = (f"du {frm or '?'} au {to or '?'}" if (frm or to)
                  else "sans dates : active pour ce dossier (hypothèse A5)")
    return [
        Evidence(evidence_id="ev-policy-period", source_type="contract", source_ref=f"{ref}#period",
                 claim=f"Le contrat {p.policy_id} est en vigueur {period_txt}.", confidence=period_conf,
                 attributes={"effective_from": frm, "effective_to": to, "policy_id": p.policy_id, "provenance": prov}),
        Evidence(evidence_id="ev-policy-coverage", source_type="contract", source_ref=f"{ref}#coverage",
                 claim=f"Garanties du contrat {p.policy_id} : {', '.join(p.coverage) or 'aucune'}.",
                 confidence=config.CONF_POLICY if not embedded else config.EMBEDDED_POLICY_CONFIDENCE,
                 attributes={"coverage": list(p.coverage), "provenance": prov}),
        Evidence(evidence_id="ev-policy-deductible", source_type="contract", source_ref=f"{ref}#deductible",
                 claim=f"La franchise du contrat {p.policy_id} est de {eur(p.deductible_cents)} EUR.",
                 confidence=config.CONF_POLICY, attributes={"deductible_cents": p.deductible_cents, "provenance": prov}),
    ], []

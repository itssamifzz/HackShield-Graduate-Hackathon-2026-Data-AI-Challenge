"""Policy specialist: period, coverage and deductible of the policy attached to the claim.

Missing values stay missing: a deductible that is not stated is ``None`` (never an implicit 0),
and a period bound that is not stated is ``None``. ``rules.period_status`` decides what an
unknown bound means (A5 only covers an embedded policy without any date).
"""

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
    frm = p.effective_from.isoformat() if p.effective_from else None
    to = p.effective_to.isoformat() if p.effective_to else None
    if frm and to:
        period_txt, period_conf = f"est en vigueur du {frm} au {to}", config.CONF_POLICY
    elif embedded and not frm and not to:
        period_txt, period_conf = "n'a pas de dates : actif pour ce dossier (hypothèse A5)", config.EMBEDDED_POLICY_CONFIDENCE
    else:
        period_txt, period_conf = f"a des dates incomplètes (du {frm or '?'} au {to or '?'})", config.CONF_POLICY
    ded_txt = (f"La franchise du contrat {p.policy_id} est de {eur(p.deductible_cents)} EUR." if p.deductible_cents is not None
               else f"La franchise du contrat {p.policy_id} n'est pas indiquée.")
    return [
        Evidence(evidence_id="ev-policy-period", source_type="contract", source_ref=f"{ref}#period",
                 claim=f"Le contrat {p.policy_id} {period_txt}.", confidence=period_conf,
                 attributes={"effective_from": frm, "effective_to": to, "policy_id": p.policy_id, "origin": p.origin,
                             "provenance": prov}),
        Evidence(evidence_id="ev-policy-coverage", source_type="contract", source_ref=f"{ref}#coverage",
                 claim=f"Garanties du contrat {p.policy_id} : {', '.join(p.coverage) or 'aucune'}.",
                 confidence=config.CONF_POLICY if not embedded else config.EMBEDDED_POLICY_CONFIDENCE,
                 attributes={"coverage": list(p.coverage), "provenance": prov}),
        Evidence(evidence_id="ev-policy-deductible", source_type="contract", source_ref=f"{ref}#deductible",
                 claim=ded_txt, confidence=config.CONF_POLICY,
                 attributes={"deductible_cents": p.deductible_cents, "provenance": prov}),
    ], []

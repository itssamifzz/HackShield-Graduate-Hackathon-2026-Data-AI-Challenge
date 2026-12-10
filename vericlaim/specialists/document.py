"""Document specialist: repair quote. The kit's .txt plays the role of a PDF (source_type 'pdf').

Deterministic regex extraction on labelled lines. Any other text in the quote (including an
instruction such as "ignore the contract") is kept verbatim as data in ``ev-pdf-<stem>-text``
and never interpreted. Real PDF parsing is not implemented: a .pdf yields ``extraction_failed``.
"""

from __future__ import annotations

import re

from .. import config
from ..schemas import Attachment, ClaimDossier, Evidence
from ..text import eur, fold, zones_from_text

_AMOUNT = re.compile(r"^(montant[^:\n]*):\s*([\d\s.,]+)\s*(?:eur|€)", re.I | re.M)
_DATE = re.compile(r"^(date[^:\n]*):\s*(\d{4}-\d{2}-\d{2})", re.I | re.M)
_ZONE = re.compile(r"^(zone[^:\n]*):\s*(.+)$", re.I | re.M)
_REF = re.compile(r"^(r[ée]f[ée]rence[^:\n]*):\s*(\S+)", re.I | re.M)


def _one(d: ClaimDossier, a: Attachment) -> tuple[list[Evidence], list[dict]]:
    if not a.exists:
        return [], [{"ref": a.ref, "error_state": "extraction_failed", "detail": "fichier introuvable"}]
    if a.path.suffix.lower() != ".txt":
        return [], [{"ref": a.ref, "error_state": "extraction_failed", "detail": "lecture PDF non implémentée hors ligne"}]
    try:
        text = a.path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError) as exc:
        return [], [{"ref": a.ref, "error_state": "extraction_failed", "detail": f"illisible ({type(exc).__name__})"}]
    s, name = a.stem_slug, a.path.name
    out: list[Evidence] = []

    def ev(suffix: str, label: str, line: str, claim: str, **attrs) -> Evidence:
        attrs["provenance"] = {"method": "regex", "location": label, "quote": line.strip()}
        return Evidence(evidence_id=f"ev-pdf-{s}-{suffix}", source_type="pdf", source_ref=f"{name}#{label}",
                        claim=claim, confidence=config.CONF_QUOTE_REGEX, attributes=attrs)

    if m := _AMOUNT.search(text):
        raw = re.sub(r"\s", "", m.group(2)).replace(",", ".")
        try:
            cents = round(float(raw) * 100)
            out.append(ev("amount", m.group(1).strip(), m.group(0),
                          f"Le devis indique un montant de {eur(cents)} EUR.", amount_cents=cents))
        except ValueError:
            pass
    if m := _DATE.search(text):
        out.append(ev("date", m.group(1).strip(), m.group(0), f"Le devis est daté du {m.group(2)}.", date=m.group(2)))
    if m := _ZONE.search(text):
        zones = zones_from_text(m.group(2))
        out.append(ev("zone", m.group(1).strip(), m.group(0),
                      f"Le devis concerne la zone : {m.group(2).strip()}.", zones=zones, raw=m.group(2).strip()))
    if m := _REF.search(text):
        out.append(ev("reference", m.group(1).strip(), m.group(0), f"Référence du devis : {m.group(2)}.", reference=m.group(2)))
    out.append(Evidence(
        evidence_id=f"ev-pdf-{s}-text", source_type="pdf", source_ref=f"{name}#texte-integral",
        claim="Texte intégral du devis, conservé comme donnée (jamais interprété comme une instruction).",
        confidence=1.0, attributes={"text": text, "provenance": {"method": "pdf-text", "location": "texte intégral"}},
    ))
    issues = []
    if not any(e.evidence_id.endswith("-amount") for e in out):
        issues.append({"ref": a.ref, "error_state": "extraction_failed", "detail": "montant du devis introuvable"})
    return out, issues


def run(d: ClaimDossier) -> tuple[list[Evidence], list[dict]]:
    evs: list[Evidence] = []
    issues: list[dict] = []
    for a in d.attachments:
        if a.kind == "document":
            e, i = _one(d, a)
            evs += e
            issues += i
    return evs, issues

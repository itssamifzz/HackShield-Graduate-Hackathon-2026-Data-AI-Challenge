"""Document specialist: repair quote. The kit's .txt plays the role of a PDF (source_type 'pdf').

Deterministic extraction on labelled lines. Any other text in the quote (including an
instruction such as "ignore the contract") is kept verbatim as data in ``ev-pdf-<stem>-text``
and never interpreted. Real PDF parsing is not implemented: a .pdf yields ``extraction_failed``.

Amount: only an explicitly identifiable FINAL repair total, tax-inclusive and named as a total
("Montant total TTC", "Total TTC", "Total amount incl. VAT"), becomes ``ev-pdf-<stem>-amount``,
parsed to exact cents. A deposit, partial payment, balance, subtotal, parts or labour total is never
paid on, even when labelled TTC; nor is a pre-tax amount (HT), a tax line or an unqualified
"Montant"/"Total". When such lines sit next to one final total, the final total is selected.
No final total, several different final totals, a negative or an unreadable total yield no amount
and an ``extraction_failed`` issue naming the lines found.
Date: ISO, day-first numeric (18/11/2026) and month names (18 novembre 2026, November 18, 2026);
a date line that is present but unreadable or contradictory is recorded as an issue, not dropped.
"""

from __future__ import annotations

import re

from .. import config
from ..schemas import Attachment, ClaimDossier, Evidence
from ..text import amount_label_class, eur, fold, money_in_line, parse_date_text, zones_from_text

_ZONE = re.compile(r"^(zone[^:\n]*):\s*(.+)$", re.I | re.M)
_REF = re.compile(r"^(r[ée]f[ée]rence[^:\n]*):\s*(\S+)", re.I | re.M)
_DATE_LABEL = re.compile(r"\bdate\b|fait le|etabli le|emis le|issued")
_QUOTE_DATE = re.compile(r"devis|quote|estimate|emission|issue|etabli|fait le")
_OTHER_DATE = re.compile(r"sinistre|incident|accident|validit|expir|echeance|naissance|circulation|livraison|intervention|reparation")


_CLASS_FR = {"total": "total final TTC", "partial": "montant intermédiaire (acompte, solde, sous-total, pièces ou main d'œuvre)",
             "ttc-other": "TTC non désigné comme total", "ht": "hors taxes", "tax": "taxe", "other": "non qualifié"}


def _amount(lines: list[str]) -> tuple[dict | None, str | None]:
    """-> (selected final TTC total, None) or (None, failure detail)."""
    found = []
    for line in lines:
        hits = money_in_line(line)
        if not hits:
            continue
        label = line[:hits[0]["start"]].strip().rstrip(":=").strip()
        found.append({"line": line.strip(), "label": label or "?", "cls": amount_label_class(label), "hits": hits})
    if not found:
        return None, "montant du devis introuvable"
    ttc = [f for f in found if f["cls"] == "total"]
    if not ttc:
        seen = "; ".join(f"« {f['line']} » ({_CLASS_FR[f['cls']]})" for f in found)
        return None, f"aucun total final TTC identifiable ; lignes de montant trouvées : {seen}"
    if any(len(f["hits"]) != 1 for f in ttc):
        return None, "ligne TTC ambiguë (plusieurs montants sur la ligne) : " + "; ".join(f"« {f['line']} »" for f in ttc if len(f["hits"]) != 1)
    if any(f["hits"][0]["negative"] for f in ttc):
        return None, "total TTC négatif : " + "; ".join(f"« {f['line']} »" for f in ttc if f["hits"][0]["negative"])
    if any(f["hits"][0]["cents"] is None for f in ttc):
        return None, "total TTC illisible : " + "; ".join(f"« {f['line']} »" for f in ttc if f["hits"][0]["cents"] is None)
    values = sorted({f["hits"][0]["cents"] for f in ttc})
    if len(values) > 1:
        return None, "plusieurs totaux finals TTC différents dans le même devis : " + "; ".join(f"« {f['line']} »" for f in ttc)
    pick = ttc[0]
    return {"label": pick["label"], "line": pick["line"], "cents": values[0]}, None


def _date(lines: list[str]) -> tuple[dict | None, str | None]:
    """-> (selected quote date, None), (None, failure detail) or (None, None) when the quote has no date line."""
    cands = []
    for line in lines:
        if ":" not in line:
            continue
        label, value = line.split(":", 1)
        fl = fold(label)
        if not _DATE_LABEL.search(fl) or _OTHER_DATE.search(fl) or money_in_line(line):
            continue
        iso, fmt = parse_date_text(value)
        cands.append({"label": label.strip(), "line": line.strip(), "iso": iso, "fmt": fmt, "preferred": bool(_QUOTE_DATE.search(fl))})
    if not cands:
        return None, None
    tier = [c for c in cands if c["preferred"]] or cands
    bad = [c for c in tier if c["iso"] is None]
    if bad:
        return None, "date du devis non reconnue : " + "; ".join(f"« {c['line']} »" for c in bad)
    if len({c["iso"] for c in tier}) > 1:
        return None, "plusieurs dates de devis différentes : " + "; ".join(f"« {c['line']} »" for c in tier)
    return tier[0], None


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
    lines = text.splitlines()
    out: list[Evidence] = []
    issues: list[dict] = []

    def ev(suffix: str, label: str, line: str, claim: str, **attrs) -> Evidence:
        prov = {"method": "regex", "location": label, "quote": line.strip()}
        attrs["provenance"] = prov
        return Evidence(evidence_id=f"ev-pdf-{s}-{suffix}", source_type="pdf", source_ref=f"{name}#{label}",
                        claim=claim, confidence=config.CONF_QUOTE_REGEX, attributes=attrs)

    amount, why = _amount(lines)
    if amount:
        out.append(ev("amount", amount["label"], amount["line"],
                      f"Le devis indique un total TTC de {eur(amount['cents'])} EUR.", amount_cents=amount["cents"], basis="TTC"))
    else:
        issues.append({"ref": a.ref, "error_state": "extraction_failed", "detail": why})
    qdate, why = _date(lines)
    if qdate:
        out.append(ev("date", qdate["label"], qdate["line"], f"Le devis est daté du {qdate['iso']}.", date=qdate["iso"], format=qdate["fmt"]))
    elif why:
        issues.append({"ref": a.ref, "error_state": "extraction_failed", "detail": why})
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

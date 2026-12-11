"""Deterministic text helpers: zone and severity vocabulary, money formatting."""

from __future__ import annotations

import re
import unicodedata

ZONES = {"front", "rear", "left", "right", "left-front", "left-rear", "right-front", "right-rear", "side", "engine", "unknown"}

# Specific patterns first; matched text is consumed so generic words do not match again.
_ZONE_PATTERNS: list[tuple[str, str]] = [
    (r"(avant|front)[ -]?(gauche|left)|(gauche|left)[ -]?(avant|front)", "left-front"),
    (r"(arriere|rear)[ -]?(gauche|left)|(gauche|left)[ -]?(arriere|rear)", "left-rear"),
    (r"(avant|front)[ -]?(droite?|right)|(droite?|right)[ -]?(avant|front)", "right-front"),
    (r"(arriere|rear)[ -]?(droite?|right)|(droite?|right)[ -]?(arriere|rear)", "right-rear"),
    (r"pare-?chocs avant|\bavant\b|\bfront\b", "front"),
    (r"\barriere\b|\brear\b", "rear"),
    (r"\bgauche\b|\bleft\b", "left"),
    (r"\bdroite?\b|\bright\b", "right"),
    (r"lateral|\bside\b|\bcote\b", "side"),
    (r"moteur|engine", "engine"),
]

_CHILDREN = {
    "left": {"left-front", "left-rear"},
    "right": {"right-front", "right-rear"},
    "front": {"left-front", "right-front"},
    "rear": {"left-rear", "right-rear"},
    "side": {"left", "right", "left-front", "left-rear", "right-front", "right-rear"},
}


def fold(text: str) -> str:
    """Lowercase and strip accents: 'Portière' -> 'portiere'."""
    nfkd = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in nfkd if not unicodedata.combining(c)).lower()


def zones_from_text(text: str) -> list[str]:
    t = fold(text)
    found: set[str] = set()
    for pattern, zone in _ZONE_PATTERNS:
        if re.search(pattern, t):
            found.add(zone)
            t = re.sub(pattern, " ", t)
    # keep the most specific zones: drop a generic zone when one of its children is present
    for parent, kids in _CHILDREN.items():
        if parent in found and found & kids:
            found.discard(parent)
    return sorted(found)


def zone_compatible(a: str, b: str) -> bool:
    return a == b or b in _CHILDREN.get(a, set()) or a in _CHILDREN.get(b, set())


def zones_conflict(a: list[str], b: list[str]) -> bool:
    """Two POSITIVE zone sets conflict when no pair of zones is compatible."""
    a2 = [z for z in a if z != "unknown"]
    b2 = [z for z in b if z != "unknown"]
    if not a2 or not b2:
        return False
    return not any(zone_compatible(x, y) for x in a2 for y in b2)


def severity_from_text(text: str) -> str:
    t = fold(text)
    if re.search(r"\b(major|severe|importants?|grave)\b", t):
        return "major"
    if re.search(r"low speed|\bminor\b|rayure|leger|faible vitesse", t):
        return "minor"
    return "unknown"


def eur(cents: int) -> str:
    """155000 -> '1550'; 155050 -> '1550.50' (plain digits: the validator parses them back)."""
    return str(cents // 100) if cents % 100 == 0 else f"{cents / 100:.2f}"


_AMOUNT_RE = re.compile(r"(\d[\d   ]*(?:[.,]\d{1,2})?)\s*(?:EUR|€)")


def amounts_in_text(text: str) -> list[int]:
    """Every '<number> EUR' in a text, in integer cents."""
    out = []
    for m in _AMOUNT_RE.finditer(text):
        raw = re.sub(r"[\s  ]", "", m.group(1)).replace(",", ".")
        out.append(round(float(raw) * 100))
    return out


# --------------------------------------------------------------------------- money in documents (exact cents)
_CUR = r"(?:€|\beur(?:os?)?\b)"
_NUM = r"[-−–]?\s?\d(?:[\d \u00a0\u202f.,']*\d)?"
_MONEY = re.compile(rf"(?P<c1>{_CUR})\s*(?P<n1>{_NUM})|(?P<n2>{_NUM})\s*(?P<c2>{_CUR})", re.I)


def parse_amount_cents(raw: str) -> int | None:
    """'1 850,55' / '1.850,55' / '1,850.55' / '1850' -> exact integer cents. None if ambiguous or invalid.

    A single separator followed by 1-2 digits is decimal; followed by groups of 3 digits it is a
    thousands separator (no EUR amount has 3 decimals). Anything else is refused, never guessed.
    """
    s = re.sub(r"[ \u00a0\u202f']", "", raw)
    if not re.fullmatch(r"\d[\d.,]*", s):
        return None
    if "," in s and "." in s:
        dec = "," if s.rfind(",") > s.rfind(".") else "."
        th = "." if dec == "," else ","
        ip, frac = s.rsplit(dec, 1)
        if not re.fullmatch(rf"\d{{1,3}}(?:{re.escape(th)}\d{{3}})*", ip):
            return None
        ip = ip.replace(th, "")
    elif "," in s or "." in s:
        parts = s.split("," if "," in s else ".")
        if len(parts) == 2 and len(parts[1]) in (1, 2):
            ip, frac = parts
        elif 1 <= len(parts[0]) <= 3 and all(len(p) == 3 for p in parts[1:]):
            ip, frac = "".join(parts), ""
        else:
            return None
    else:
        ip, frac = s, ""
    if not ip.isdigit() or (frac and (not frac.isdigit() or len(frac) > 2)):
        return None
    return int(ip) * 100 + (int((frac + "0")[:2]) if frac else 0)


def money_in_line(line: str) -> list[dict]:
    """Every currency amount on one line: {'start', 'raw', 'cents' (None if unreadable), 'negative'}."""
    out = []
    for m in _MONEY.finditer(line):
        raw = (m.group("n1") or m.group("n2") or "").strip()
        negative = raw[:1] in "-−–"
        out.append({"start": m.start(), "raw": raw, "negative": negative,
                    "cents": None if negative else parse_amount_cents(raw)})
    return out


# label classes for an amount line of a quote (labels are folded first)
_LABEL_TTC = re.compile(r"\bttc\b|t\.t\.c|toutes taxes comprises|tva (?:comprise|incluse)|\bincl(?:\.|uding|uded)?\s*(?:of\s+)?(?:vat|tax)"
                        r"|(?:vat|tax|taxes) incl|gross total")
_LABEL_HT = re.compile(r"\bht\b|h\.t\.|hors tax|sous[- ]?total|subtotal|\bexcl(?:\.|uding|uded)?\s*(?:of\s+)?(?:vat|tax)|before tax"
                       r"|pre-?tax|\bnet\b")
_LABEL_TAX = re.compile(r"\btva\b|\bvat\b|\btaxes?\b")
# An intermediate amount, even when labelled TTC / incl. VAT: deposit, partial payment, balance, subtotal,
# parts or labour total. It is never the repair total on which C-05 applies.
_LABEL_PARTIAL = re.compile(
    r"sous[- ]?totaux?|subtotal|acomptes?|\bavances?\b|arrhes|deja (?:verse|paye|regle)|\bversee?s?\b|versement"
    r"|reste (?:a payer|du)|\bsolde\b|partiel|\bpartial|deposit|down ?payment|\badvance|already paid|\bpaid\b"
    r"|\bbalance\b|amount due|\bdue\b|\bpieces?\b|\bparts?\b|main[- ]d['’]?\s?(?:oe|œ)uvre|\blabou?r\b|fournitures?")
_LABEL_TOTAL = re.compile(r"\btotal\b|\bmontant\b|\bamount\b")


def amount_label_class(label: str) -> str:
    """Class of an amount line of a quote, from its label.

    'total' = the final repair total: tax-inclusive (TTC / incl. VAT) AND named as a total or an amount
    ("Montant total TTC", "Total TTC", "Total amount incl. VAT"); the only class that can be paid on.
    'partial' = deposit, partial payment, balance, subtotal, parts or labour total, even when TTC.
    'ttc-other' = tax-inclusive but not identifiable as the total ("Prix TTC"). 'ht' = pre-tax,
    'tax' = the tax itself, 'other' = unqualified ("Total", "Montant").
    """
    t = fold(label)
    if _LABEL_PARTIAL.search(t):
        return "partial"
    if _LABEL_TTC.search(t):
        return "total" if _LABEL_TOTAL.search(t) else "ttc-other"
    if _LABEL_HT.search(t):
        return "ht"
    if _LABEL_TAX.search(t):
        return "tax"
    return "other"


# --------------------------------------------------------------------------- dates in documents
_MONTHS = {
    "janvier": 1, "janv": 1, "jan": 1, "january": 1, "fevrier": 2, "fevr": 2, "fev": 2, "feb": 2, "february": 2,
    "mars": 3, "mar": 3, "march": 3, "avril": 4, "avr": 4, "apr": 4, "april": 4, "mai": 5, "may": 5,
    "juin": 6, "jun": 6, "june": 6, "juillet": 7, "juil": 7, "jul": 7, "july": 7, "aout": 8, "aug": 8, "august": 8,
    "septembre": 9, "sept": 9, "sep": 9, "september": 9, "octobre": 10, "oct": 10, "october": 10,
    "novembre": 11, "nov": 11, "november": 11, "decembre": 12, "dec": 12, "december": 12,
}
_D_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_D_NUM = re.compile(r"\b(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})\b")
_D_DMY = re.compile(r"\b(\d{1,2})(?:er|st|nd|rd|th)?\s+([a-z]+)\.?,?\s+(\d{4})\b")
_D_MDY = re.compile(r"\b([a-z]+)\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b")


def parse_date_text(text: str) -> tuple[str | None, str | None]:
    """First supported date in a text -> (ISO date, format). Numeric dates are DAY-FIRST (French usage).

    Supported: 2026-11-18, 18/11/2026, 18.11.2026, 18-11-2026, 18 novembre 2026, 18 nov. 2026,
    November 18, 2026, 18 November 2026. An impossible day-first date is refused, never swapped.
    """
    from datetime import date

    t = fold(text)
    candidates = []
    for rx, fmt in ((_D_ISO, "iso"), (_D_NUM, "dd/mm/yyyy"), (_D_DMY, "d month yyyy"), (_D_MDY, "month d, yyyy")):
        for m in rx.finditer(t):
            candidates.append((m.start(), fmt, m.groups()))
    for _, fmt, g in sorted(candidates, key=lambda x: x[0]):
        if fmt == "iso":
            y, mo, d = int(g[0]), int(g[1]), int(g[2])
        elif fmt == "dd/mm/yyyy":
            d, mo, y = int(g[0]), int(g[1]), int(g[2])
        elif fmt == "d month yyyy":
            d, mo, y = int(g[0]), _MONTHS.get(g[1]), int(g[2])
        else:
            mo, d, y = _MONTHS.get(g[0]), int(g[1]), int(g[2])
        if mo is None:
            continue  # a word that is not a month name
        try:
            return date(y, mo, d).isoformat(), fmt
        except ValueError:
            return None, fmt  # date-shaped but impossible: refused, not guessed
    return None, None


# --------------------------------------------------------------------------- collision mentions in a narrative
_COLLISION = re.compile(r"\b(collisions?|chocs?|accidents?|accroch\w*|percut\w*|heurt\w*|impacts?|crash\w*|carambolages?"
                        r"|tamponn\w*|embout\w*|hit|struck|rear-ended|bumped)\b")
_NEGATOR = re.compile(r"^(sans|aucune?|pas|ni|jamais|without|no|not|never|nor|non|n't)$")
_CLAUSE_END = re.compile(r"[.;:!?()]|\bmais\b|\bbut\b|\bpuis\b|\bhowever\b|\bcependant\b")
# A predicate placed AFTER the mention that denies the event itself ("la collision a ete exclue",
# "le choc n'a pas eu lieu", "the collision was ruled out", "a collision never happened").
_POST_DENIAL = re.compile(
    r"\b(?:exclue?s?|ecartee?s?|dementie?s?|niee?s?|infirmee?s?|refutee?s?|inexistante?s?)\b"
    r"|\b(?:pas|jamais) eu lieu\b|ne s'est (?:pas|jamais) produite?s?\b|n'est (?:pas|jamais) survenue?s?\b"
    r"|\bruled out\b|\bexcluded\b|\bdenied\b|\bdisproved\b"
    r"|\b(?:did not|didn't|has not|hasn't|had not|hadn't) (?:occur|happen|take place)\w*|\bnever (?:occurred|happened|took place)\b")
# Any other verbal negation right after the mention leaves the narrative undecided ("le choc n'a pas ete confirme").
_POST_NEGATION = re.compile(r"\bne\b|\bn'|\bnot\b|\bnever\b|n't\b|\bpas\b|\bjamais\b")
_POST_DENIAL_WORDS, _POST_NEGATION_WORDS = 8, 4


def collision_mention(text: str) -> tuple[str, list[str]]:
    """Does a narrative affirm or deny a collision?
    -> ('affirmed' | 'negated' | 'ambiguous' | 'none', matched phrases).

    Each mention is negated by a negator among the 3 words before it ('sans', 'aucun', 'no'...) or by
    a denial predicate among the 8 words after it, in the same clause ('exclue', 'n'a pas eu lieu',
    'ruled out'...). Any other negation among the 4 words after it makes it uncertain. The narrative
    is 'affirmed' or 'negated' only when every mention agrees; mixed or uncertain mentions make it
    'ambiguous' (human review). Deterministic wording rule, not language understanding: it only
    blocks automatic outcomes, it never infers a missing incident type.
    """
    t = fold(text).replace("’", "'")
    status: dict[str, list[str]] = {"affirmed": [], "negated": [], "uncertain": []}
    for m in _COLLISION.finditer(t):
        before = _CLAUSE_END.split(t[max(0, m.start() - 60):m.start()])[-1]
        pre = re.findall(r"[a-z]+(?:'[a-z]+)?", before.replace("n't", " n't"))[-3:]
        after = _CLAUSE_END.split(t[m.end():m.end() + 120])[0]
        post = re.findall(r"[a-z]+(?:'[a-z]+)?", after)
        denial = _POST_DENIAL.search(" ".join(post[:_POST_DENIAL_WORDS]))
        if any(_NEGATOR.match(w) for w in pre):
            status["negated"].append(" ".join(pre + [m.group(0)]))
        elif denial:
            status["negated"].append(" ".join([m.group(0)] + post[:_POST_DENIAL_WORDS]).split(denial.group(0))[0] + denial.group(0))
        elif _POST_NEGATION.search(" ".join(post[:_POST_NEGATION_WORDS])):
            status["uncertain"].append(" ".join([m.group(0)] + post[:_POST_NEGATION_WORDS]))
        else:
            status["affirmed"].append(" ".join(pre + [m.group(0)]).strip())
    found = [k for k, v in status.items() if v]
    phrases = status["affirmed"] + status["negated"] + status["uncertain"]
    if not found:
        return "none", []
    if found in (["affirmed"], ["negated"]):
        return found[0], phrases
    return "ambiguous", phrases

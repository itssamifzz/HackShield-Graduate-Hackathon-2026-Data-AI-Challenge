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

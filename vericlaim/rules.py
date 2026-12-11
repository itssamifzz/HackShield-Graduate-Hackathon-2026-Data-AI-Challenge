"""Pure rule functions shared by the arbiter (to decide) and the validator (to recompute)."""

from __future__ import annotations

from datetime import date
from typing import Literal

from . import config


def period_status(incident: str, period: dict) -> Literal["in", "out", "unknown"]:
    """C-01 period check on the ``ev-policy-period`` attributes.

    'out' only when a KNOWN bound is violated. 'in' needs both bounds, or an embedded policy
    without any date (assumption A5). Any other missing bound is 'unknown': it never pays and
    never denies on its own (audit P0: an external policy without dates was paid automatically).
    """
    d = date.fromisoformat(incident)
    frm, to = period.get("effective_from"), period.get("effective_to")
    if frm and d < date.fromisoformat(frm):
        return "out"
    if to and d > date.fromisoformat(to):
        return "out"
    if frm and to:
        return "in"
    if not frm and not to and period.get("origin") == "embedded":
        return "in"  # A5: embedded policy without dates is active for this dossier
    return "unknown"


def needed_coverage(incident_type: str) -> str | None:
    return config.COVERAGE_FOR_TYPE.get(incident_type)


def type_narrative_conflict(incident_type: str, collision_mention: str) -> bool:
    """Declared type contradicted, or left in doubt, by the declared narrative: mechanical failure
    whose description affirms a collision (C-02 needs 'without an insured collision'), a collision
    whose description only denies any collision, or either type with an ambiguous description
    (mixed or uncertain mentions): never decided automatically."""
    if incident_type in config.EXCLUDED_TYPES:
        return collision_mention in ("affirmed", "ambiguous")
    if incident_type == "collision":
        return collision_mention in ("negated", "ambiguous")
    return False


def eligible(quote_cents: int, deductible_cents: int) -> int:
    if not isinstance(quote_cents, int) or not isinstance(deductible_cents, int):
        raise TypeError("eligible amount needs a quote total and a deductible in integer cents")
    return max(0, quote_cents - deductible_cents)

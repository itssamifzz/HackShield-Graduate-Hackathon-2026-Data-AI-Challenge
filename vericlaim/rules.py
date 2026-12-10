"""Pure rule functions shared by the arbiter (to decide) and the validator (to recompute)."""

from __future__ import annotations

from datetime import date

from . import config


def in_period(incident: str, effective_from: str | None, effective_to: str | None) -> bool:
    d = date.fromisoformat(incident)
    if effective_from and d < date.fromisoformat(effective_from):
        return False
    if effective_to and d > date.fromisoformat(effective_to):
        return False
    return True  # A5: missing bounds do not exclude


def needed_coverage(incident_type: str) -> str | None:
    return config.COVERAGE_FOR_TYPE.get(incident_type)


def eligible(quote_cents: int, deductible_cents: int) -> int:
    return max(0, quote_cents - deductible_cents)

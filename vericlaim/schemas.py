"""VeriClaim - frozen Gate 0 contract.

Every module (and every teammate) codes against these types. Changing this file
needs the team lead's OK: it is the only point where the work is split.

Mirrors the official ``contracts/evidence-store.schema.json``. The official schema
does not forbid extra keys, so ``fraud.details`` / ``fraud.checks_*`` are allowed
additions; required keys and value ranges are kept exactly.

Conventions
-----------
* Money is always integer cents (``*_cents``). EUR values only appear in output JSON.
* Dates are ISO strings ``YYYY-MM-DD`` inside ``attributes``.
* Two id namespaces: evidence ``ev-...`` and contract clauses ``C-NN``.
* ``source_ref`` is omitted from JSON when unknown (never ``null``).
"""

from __future__ import annotations

import re
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator, model_validator

EV_ID_PATTERN = r"^ev-[a-z0-9-]+$"
CLAUSE_ID_PATTERN = r"^C-\d{2}$"
_EV_ID = re.compile(EV_ID_PATTERN)
_CLAUSE_ID = re.compile(CLAUSE_ID_PATTERN)

SourceType = Literal["form", "image", "pdf", "audio", "contract"]
ErrorState = Literal["invalid_input", "low_quality", "extraction_failed", "citation_invalid", "needs_human_review"]
CoverageDecision = Literal["covered", "not_covered", "undetermined"]
Route = Literal["automatic", "human_review", "fraud_review"]
FraudRisk = Literal["low", "medium", "high", "unknown"]
ConsistencyStatus = Literal["consistent", "ambiguous", "inconsistent"]
Severity = Literal["none", "minor", "moderate", "major", "unknown"]
SignalKind = Literal["material", "supporting", "insufficient_evidence"]
PrecedenceRow = Literal["0", "1", "2a", "2b", "2c", "3", "4", "5", "6", "7", "V"]
AssertionKind = Literal[
    "policy_active",          # row 7 / 1   : incident date inside the policy period        (C-01)
    "out_of_period",          # row 1       : incident date outside the policy period       (C-01)
    "excluded",               # row 2a      : explicit contractual exclusion                (C-02)
    "coverage_absent",        # row 2b      : needed coverage not on the policy (no clause)
    "no_clause_basis",        # row 2c      : no clause lets us decide
    "contradiction",          # row 3       : two positive facts disagree                   (C-04)
    "evidence_insufficient",  # row 4       : quote amount or damage image missing/unusable (C-03)
    "supporting_anomaly",     # row 5       : weak signal only, human review
    "low_confidence",         # row 6       : cited evidence below the confidence floor
    "eligible_amount",        # row 7       : max(0, quote - deductible)                   (C-05)
]
ProvenanceMethod = Literal[
    "form", "policy", "contract-index", "absence", "regex", "pdf-text", "svg-adapter", "vlm", "llm",
]

SEVERITY_ORDER: dict[str, int] = {"none": 0, "minor": 1, "moderate": 2, "major": 3}


def is_evidence_id(ref: str) -> bool:
    return bool(_EV_ID.match(ref))


def is_clause_id(ref: str) -> bool:
    return bool(_CLAUSE_ID.match(ref))


def slug(text: str) -> str:
    """File stem -> id fragment: 'Repair Estimate_2.txt' stem -> 'repair-estimate-2'."""
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s or "x"


# --------------------------------------------------------------------------- intake
class Attachment(BaseModel):
    """One file of the dossier. Intake guarantees ``path`` is inside the dossier root."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["image", "document", "unsupported"]
    path: Path
    ref: str  # as written in the claim file, e.g. "../sample-claim/repair-estimate.txt"
    stem_slug: str  # unique within the dossier; used to build evidence ids
    exists: bool
    readable: bool = True


class PolicyRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policy_id: str
    product: str | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    coverage: list[str]  # normalised: "collision_damage", "theft", "glass", "third_party_liability", ...
    # None = not stated in the policy (never an implicit 0: C-05 needs the stated deductible). 0 = explicit zero.
    deductible_cents: int | None = Field(default=None, ge=0)
    origin: Literal["policies_file", "embedded"]


class ClaimDossier(BaseModel):
    """Normalised claim: both kit formats (sample-claim/claim.json, synthetic claims.json) map to this."""

    model_config = ConfigDict(extra="forbid")
    claim_id: str
    domain: Literal["auto"] = "auto"
    root: Path  # attachments may not resolve outside this folder
    claim_file: str  # e.g. "claims.json#CLM-SYN-001" - used in source_ref
    incident_date: date | None = None
    incident_type: str | None = None  # normalised: "collision", "mechanical_failure", "theft", ...
    description: str | None = None
    declared_amount_cents: int | None = Field(default=None, ge=0)
    declared_at: datetime | None = None
    policy: PolicyRecord | None = None
    attachments: list[Attachment] = Field(default_factory=list)
    intake_errors: list[str] = Field(default_factory=list)  # each one is reported with error state invalid_input


# --------------------------------------------------------------------------- evidence
class Provenance(BaseModel):
    model_config = ConfigDict(extra="forbid")
    method: ProvenanceMethod
    location: str | None = None  # "Montant total TTC", "#/incident/date", "page 1"
    quote: str | None = None  # verbatim supporting text from the source, when there is one


# Attribute keys each evidence family must carry (checked on construction).
_REQUIRED_ATTRS: list[tuple[re.Pattern[str], set[str]]] = [
    (re.compile(r"^ev-form-incident-date$"), {"date"}),
    (re.compile(r"^ev-form-incident-type$"), {"incident_type"}),
    (re.compile(r"^ev-form-declared-amount$"), {"amount_cents"}),
    (re.compile(r"^ev-policy-period$"), {"effective_from", "effective_to"}),
    (re.compile(r"^ev-policy-coverage$"), {"coverage"}),
    (re.compile(r"^ev-policy-deductible$"), {"deductible_cents"}),
    (re.compile(r"^ev-contract-c-\d{2}$"), {"clause_id", "title"}),
    (re.compile(r"^ev-dossier-missing-[a-z0-9-]+$"), {"missing"}),
    (re.compile(r"^ev-pdf-[a-z0-9-]+-amount$"), {"amount_cents"}),
    (re.compile(r"^ev-pdf-[a-z0-9-]+-date$"), {"date"}),
    (re.compile(r"^ev-pdf-[a-z0-9-]+-zone$"), {"zones"}),
    (re.compile(r"^ev-image-[a-z0-9-]+$"), {"damage_present", "severity", "zones"}),
]


def _check_attribute_values(attrs: dict[str, Any]) -> None:
    for key, value in attrs.items():
        if key.endswith("_cents") and value is not None:
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError(f"{key} must be a non-negative integer number of cents, got {value!r}")
        if key in {"date", "effective_from", "effective_to"} and value is not None:
            date.fromisoformat(value)  # raises on a bad date
        if key == "severity" and value not in SEVERITY_ORDER and value != "unknown":
            raise ValueError(f"severity must be one of {sorted(SEVERITY_ORDER)} or 'unknown', got {value!r}")


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    evidence_id: str = Field(pattern=EV_ID_PATTERN)
    source_type: SourceType
    source_ref: str | None = None
    claim: str = Field(min_length=1)  # readable statement, French
    confidence: float = Field(ge=0, le=1)
    attributes: dict[str, Any] = Field(default_factory=dict)  # must contain "provenance"

    @model_validator(mode="after")
    def _check(self) -> "Evidence":
        prov = self.attributes.get("provenance")
        if prov is None:
            raise ValueError(f"{self.evidence_id}: attributes.provenance is required")
        Provenance.model_validate(prov)
        for pattern, keys in _REQUIRED_ATTRS:
            if pattern.match(self.evidence_id):
                missing = keys - self.attributes.keys()
                if missing:
                    raise ValueError(f"{self.evidence_id}: missing attributes {sorted(missing)}")
        _check_attribute_values(self.attributes)
        return self


class FraudDetail(BaseModel):
    model_config = ConfigDict(extra="forbid")
    signal_id: str  # e.g. "S-QUOTE-BEFORE-INCIDENT"
    kind: SignalKind
    weight: float = Field(ge=0, le=1)
    description: str
    cites: list[str]  # evidence ids the signal is computed from


class Fraud(BaseModel):
    """Explainable risk index (NOT a probability of fraud). It never routes a claim."""

    model_config = ConfigDict(extra="forbid")
    score: float = Field(ge=0, le=1)
    signals: list[str] = Field(default_factory=list)  # official field: readable strings
    details: list[FraudDetail] = Field(default_factory=list)
    checks_run: int = Field(default=0, ge=0)
    checks_possible: int = Field(default=0, ge=0)


class Consistency(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: ConsistencyStatus
    issues: list[str] = Field(default_factory=list)


class EvidenceStore(BaseModel):
    """The only thing the arbiter may read."""

    model_config = ConfigDict(extra="forbid")
    claim_id: str
    domain: Literal["auto"] = "auto"
    evidences: list[Evidence]
    fraud: Fraud
    consistency: Consistency

    @model_validator(mode="after")
    def _unique_ids(self) -> "EvidenceStore":
        seen: set[str] = set()
        dupes = sorted({e.evidence_id for e in self.evidences if e.evidence_id in seen or seen.add(e.evidence_id)})
        if dupes:
            raise ValueError(f"duplicate evidence ids: {dupes}")
        return self

    def get(self, evidence_id: str) -> Evidence | None:
        return next((e for e in self.evidences if e.evidence_id == evidence_id), None)

    def clause_ids(self) -> set[str]:
        """Clause ids that are present in the store as contract evidence."""
        return {
            e.attributes["clause_id"]
            for e in self.evidences
            if e.source_type == "contract" and "clause_id" in e.attributes
        }

    def to_json_dict(self) -> dict[str, Any]:
        """Official-schema shape: None fields (e.g. source_ref) are omitted, never null."""
        return self.model_dump(mode="json", exclude_none=True)


# --------------------------------------------------------------------------- decision
class Assertion(BaseModel):
    """One checkable statement. validator.py recomputes ``value`` from the cited evidence."""

    model_config = ConfigDict(extra="forbid")
    kind: AssertionKind
    statement: str
    value: str | int | bool | None = None  # amounts in integer cents
    cites: list[str] = Field(min_length=1)

    @field_validator("cites")
    @classmethod
    def _namespaces(cls, cites: list[str]) -> list[str]:
        bad = [c for c in cites if not (is_evidence_id(c) or is_clause_id(c))]
        if bad:
            raise ValueError(f"citations outside the ev-*/C-NN namespaces: {bad}")
        return cites


class Decision(BaseModel):
    """Superset of RESULTS_EXPECTATIONS.md ``results/example-decision.json``."""

    model_config = ConfigDict(extra="forbid")
    claim_id: str
    decision: CoverageDecision
    route: Route
    precedence_row: PrecedenceRow
    fraud_score: float = Field(ge=0, le=1)
    fraud_risk: FraudRisk
    fraud_signals: list[str] = Field(default_factory=list)
    eligible_amount_cents: int | None = Field(default=None, ge=0)
    citations: list[str]
    assertions: list[Assertion]
    confidence: float = Field(ge=0, le=1)
    needs_human_review: bool
    error_states: list[ErrorState] = Field(default_factory=list)
    explanation: str  # generated ONLY from validated assertions

    @computed_field  # type: ignore[prop-decorator]
    @property
    def eligible_amount_eur(self) -> float | None:
        return None if self.eligible_amount_cents is None else self.eligible_amount_cents / 100

    @model_validator(mode="after")
    def _structural_invariants(self) -> "Decision":
        if self.needs_human_review != (self.route != "automatic"):
            raise ValueError("needs_human_review must be True exactly when route is not 'automatic'")
        if (self.decision == "covered") != (self.eligible_amount_cents is not None):
            raise ValueError("eligible_amount_cents is set exactly when decision is 'covered'")
        cited = sorted({c for a in self.assertions for c in a.cites})
        if sorted(set(self.citations)) != cited:
            raise ValueError("citations must equal the union of the assertions' cites")
        return self

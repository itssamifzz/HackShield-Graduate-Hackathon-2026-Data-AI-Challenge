"""Load and normalise both kit claim formats into ClaimDossier. Row-0 checks and path confinement.

Dossier-level problems (row 0) are collected in ``ClaimDossier.intake_errors``; the pipeline
still runs and the arbiter sees them through the ``ev-dossier-intake-errors`` evidence.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

from . import config
from .schemas import Attachment, ClaimDossier, PolicyRecord, slug
from .text import fold

_COVERAGE_ALIASES = {
    "dommages collision": "collision_damage",
    "dommage collision": "collision_damage",
    "collision": "collision_damage",
    "vol": "theft",
    "bris de glace": "glass",
    "responsabilite civile": "third_party_liability",
}


def normalise_coverage(value: str) -> str:
    v = fold(value).strip()
    return _COVERAGE_ALIASES.get(v, v.replace(" ", "_").replace("-", "_"))


def normalise_type(value: str | None) -> str | None:
    if not value or not str(value).strip():
        return None
    return fold(str(value)).strip().replace(" ", "_").replace("-", "_")


def default_allowed_root(folder: Path) -> Path:
    """Kit sets live under data/: their attachments may point to sibling kit folders."""
    folder = folder.resolve()
    return folder.parent if folder.parent.name == "data" else folder


def _euros_to_cents(value: Any, what: str, errors: list[str]) -> int | None:
    if value is None:
        return None
    try:
        cents = round(float(value) * 100)
    except (TypeError, ValueError):
        errors.append(f"{what} is not a number: {value!r}")
        return None
    if cents < 0:
        errors.append(f"{what} is negative: {value!r}")
        return None
    return cents


def _parse_date(value: Any, what: str, errors: list[str]) -> date | None:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        errors.append(f"{what} is not an ISO date: {value!r}")
        return None


def _attachments(refs: list[Any], base: Path, root: Path, errors: list[str]) -> list[Attachment]:
    out: list[Attachment] = []
    used: set[str] = set()
    root_r = root.resolve()
    for item in refs:
        ref = item.get("path") if isinstance(item, dict) else item
        if not isinstance(ref, str) or not ref:
            errors.append(f"attachment without a path: {item!r}")
            continue
        path = (base / ref).resolve()
        if not path.is_relative_to(root_r):
            errors.append(f"attachment path outside allowed root: {ref}")
            continue
        ext = path.suffix.lower()
        kind = "image" if ext in config.IMAGE_EXT else "document" if ext in config.DOCUMENT_EXT else "unsupported"
        stem = slug(path.stem)
        candidate, n = stem, 2
        while candidate in used:
            candidate, n = f"{stem}-{n}", n + 1
        used.add(candidate)
        out.append(Attachment(kind=kind, path=path, ref=ref, stem_slug=candidate, exists=path.is_file()))
    return out


def _check_required(d: dict[str, Any], errors: list[str]) -> None:
    if d.get("incident_date") is None:
        errors.append("missing incident date")
    if d.get("incident_type") is None:
        errors.append("missing incident type")


def _invalid(claim_id: str, root: Path, claim_file: str, msg: str) -> ClaimDossier:
    return ClaimDossier(claim_id=claim_id, root=root, claim_file=claim_file, intake_errors=[msg])


def load_synthetic(folder: Path, allowed_root: Path) -> list[ClaimDossier]:
    claims_path = folder / "claims.json"
    try:
        claims = json.loads(claims_path.read_text(encoding="utf-8"))
        assert isinstance(claims, list)
    except Exception as exc:  # unreadable claims file -> one row-0 dossier
        return [_invalid("UNREADABLE", allowed_root, "claims.json", f"claims file unreadable: {type(exc).__name__}")]
    try:
        policies = {p["policy_id"]: p for p in json.loads((folder / "policies.json").read_text(encoding="utf-8"))}
    except Exception:
        policies = {}

    out = []
    for i, c in enumerate(claims):
        errors: list[str] = []
        claim_id = str(c.get("claim_id") or f"CLAIM-{i + 1:03d}")
        inc = c.get("incident") or {}
        pol_raw = policies.get(c.get("policy_id"))
        policy = None
        if pol_raw is None:
            errors.append(f"unknown policy id: {c.get('policy_id')!r}")
        else:
            ded = _euros_to_cents(pol_raw.get("deductible_eur", 0), "deductible", errors)
            policy = PolicyRecord(
                policy_id=pol_raw["policy_id"],
                product=pol_raw.get("product"),
                effective_from=_parse_date(pol_raw.get("effective_from"), "effective_from", errors),
                effective_to=_parse_date(pol_raw.get("effective_to"), "effective_to", errors),
                coverage=[normalise_coverage(x) for x in pol_raw.get("coverage", [])],
                deductible_cents=ded or 0,
                origin="policies_file",
            )
        fields = dict(
            incident_date=_parse_date(inc.get("date"), "incident date", errors),
            incident_type=normalise_type(inc.get("type")),
            description=inc.get("description"),
            declared_amount_cents=_euros_to_cents(c.get("estimated_amount_eur"), "declared amount", errors),
        )
        _check_required(fields, errors)
        attachments = _attachments(c.get("attachments") or [], folder, allowed_root, errors)
        out.append(
            ClaimDossier(
                claim_id=claim_id, root=allowed_root, claim_file=f"claims.json#{claim_id}",
                policy=policy, attachments=attachments, intake_errors=errors, **fields,
            )
        )
    return out


def load_sample(folder: Path, allowed_root: Path) -> list[ClaimDossier]:
    path = folder / "claim.json"
    try:
        c = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return [_invalid("UNREADABLE", allowed_root, "claim.json", f"claims file unreadable: {type(exc).__name__}")]
    errors: list[str] = []
    claim_id = str(c.get("claim_id") or "CLAIM-001")
    inc = c.get("incident") or {}
    pol = c.get("policy") or {}
    coverage = pol.get("coverage") or []
    coverage = [coverage] if isinstance(coverage, str) else coverage
    policy = None
    if pol.get("policy_id"):
        policy = PolicyRecord(
            policy_id=pol["policy_id"],
            effective_from=_parse_date(pol.get("effective_from"), "effective_from", errors),
            effective_to=_parse_date(pol.get("effective_to"), "effective_to", errors),
            coverage=[normalise_coverage(x) for x in coverage],
            deductible_cents=_euros_to_cents(pol.get("deductible_eur", 0), "deductible", errors) or 0,
            origin="embedded",
        )
    else:
        errors.append("unknown policy id: None")
    declared_at = None
    if c.get("declared_at"):
        try:
            declared_at = datetime.fromisoformat(str(c["declared_at"]).replace("Z", "+00:00"))
        except ValueError:
            errors.append(f"declared_at is not an ISO datetime: {c['declared_at']!r}")
    fields = dict(
        incident_date=_parse_date(inc.get("date"), "incident date", errors),
        incident_type=normalise_type(inc.get("type")),
        description=inc.get("description"),
        declared_amount_cents=_euros_to_cents(inc.get("estimated_amount_eur", c.get("estimated_amount_eur")), "declared amount", errors),
    )
    _check_required(fields, errors)
    return [
        ClaimDossier(
            claim_id=claim_id, root=allowed_root, claim_file=f"claim.json#{claim_id}", declared_at=declared_at,
            policy=policy, attachments=_attachments(c.get("attachments") or [], folder, allowed_root, errors),
            intake_errors=errors, **fields,
        )
    ]


def load_dataset(folder: Path, allowed_root: Path | None = None) -> list[ClaimDossier]:
    folder = Path(folder)
    root = Path(allowed_root) if allowed_root else default_allowed_root(folder)
    if (folder / "claim.json").is_file() and not (folder / "claims.json").exists():
        return load_sample(folder, root)
    return load_synthetic(folder, root)

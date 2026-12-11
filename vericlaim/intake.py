"""Load and normalise both kit claim formats into ClaimDossier. Row-0 checks and path confinement.

Dossier-level problems (row 0) are collected in ``ClaimDossier.intake_errors``; the pipeline
still runs and the arbiter sees them through the ``ev-dossier-intake-errors`` evidence.

Each record is checked on its own: a malformed record becomes one row-0 dossier and never aborts
the batch. Claim ids name the output files, so an id that is not filename-safe, or that appears
twice in a batch, is a row-0 error and the dossier gets a generated, unique, safe id. A missing
deductible stays ``None`` (C-05 needs the stated deductible; an explicit 0 remains valid).
"""

from __future__ import annotations

import json
import re
from collections import Counter
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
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
_SAFE_ID = re.compile(config.SAFE_CLAIM_ID)


def normalise_coverage(value: str) -> str:
    v = fold(value).strip()
    return _COVERAGE_ALIASES.get(v, v.replace(" ", "_").replace("-", "_"))


def normalise_type(value: str | None) -> str | None:
    if not value or not str(value).strip():
        return None
    return fold(str(value)).strip().replace(" ", "_").replace("-", "_")


def claim_id_problem(raw: Any) -> str | None:
    """Why a claim id cannot name output files (None = safe)."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return "claim_id manquant"
    if not isinstance(raw, str):
        return f"claim_id n'est pas une chaîne : {type(raw).__name__}"
    if not _SAFE_ID.fullmatch(raw):
        return f"claim_id non sûr pour un nom de fichier : {raw[:80]!r}"
    if raw.split(".")[0].upper() in config.RESERVED_FILE_NAMES:
        return f"claim_id réservé par le système de fichiers : {raw!r}"
    return None


def default_allowed_root(folder: Path) -> Path:
    """Kit sets live under data/: their attachments may point to sibling kit folders."""
    folder = folder.resolve()
    return folder.parent if folder.parent.name == "data" else folder


def _euros_to_cents(value: Any, what: str, errors: list[str]) -> int | None:
    if value is None:
        return None
    try:
        if isinstance(value, bool):
            raise TypeError
        cents = int((Decimal(str(value)) * 100).to_integral_value(rounding=ROUND_HALF_UP))
    except (TypeError, ValueError, ArithmeticError, InvalidOperation):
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


def _text(value: Any) -> str | None:
    """A description: blank or non-text is missing (C-03 then sends the claim to human review)."""
    return value.strip() if isinstance(value, str) and value.strip() else None


def _coverage(value: Any, errors: list[str]) -> list[str]:
    """Normalised coverage list. Missing, null or blank coverage is NOT an empty cover: it is recorded as
    a dossier error (row 0, human review) so that no automatic refusal rests on absent information.
    An explicitly empty list states that nothing is covered (row 2b applies)."""
    if value is None or (isinstance(value, str) and not value.strip()):
        errors.append("policy coverage not stated (missing, null or blank): never read as an absence of cover")
        return []
    items = [value] if isinstance(value, str) else value if isinstance(value, list) else None
    if items is None:
        errors.append(f"policy coverage is not a list: {value!r}")
        return []
    bad = [x for x in items if not isinstance(x, str)]
    if bad:
        errors.append(f"policy coverage has non-text entries: {bad!r}")
    return [normalise_coverage(x) for x in items if isinstance(x, str)]


def _attachments(refs: Any, base: Path, root: Path, errors: list[str]) -> list[Attachment]:
    if refs is None:
        return []
    if not isinstance(refs, list):
        errors.append(f"attachments is not a list: {type(refs).__name__}")
        return []
    out: list[Attachment] = []
    used: set[str] = set()
    root_r = root.resolve()
    for item in refs:
        ref = item.get("path") if isinstance(item, dict) else item
        if not isinstance(ref, str) or not ref or "\x00" in ref:
            errors.append(f"attachment without a usable path: {item!r}")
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


def _policy(pol: dict, origin: str, errors: list[str]) -> PolicyRecord:
    product = pol.get("product")
    return PolicyRecord(
        policy_id=pol["policy_id"],
        product=product if isinstance(product, str) else None,
        effective_from=_parse_date(pol.get("effective_from"), "effective_from", errors),
        effective_to=_parse_date(pol.get("effective_to"), "effective_to", errors),
        coverage=_coverage(pol.get("coverage"), errors),  # absent/null stays "not stated", never []
        deductible_cents=_euros_to_cents(pol.get("deductible_eur"), "deductible", errors),  # absent/null stays None
        origin=origin,
    )


def _load_policies(folder: Path) -> tuple[dict[str, dict], set[str]]:
    """Valid policy records by id, and ids that appear more than once (ambiguous)."""
    try:
        raw = json.loads((folder / "policies.json").read_text(encoding="utf-8"))
    except Exception:
        return {}, set()
    if not isinstance(raw, list):
        return {}, set()
    pols: dict[str, dict] = {}
    dup: set[str] = set()
    for p in raw:
        if not isinstance(p, dict) or not isinstance(p.get("policy_id"), str) or not p["policy_id"]:
            continue  # a malformed policy entry is skipped; a claim pointing to it gets "unknown policy id"
        if p["policy_id"] in pols:
            dup.add(p["policy_id"])
        pols[p["policy_id"]] = p
    return pols, dup


def _synthetic_record(i: int, c: Any, folder: Path, allowed_root: Path, policies: dict, dup_policies: set) -> ClaimDossier:
    fallback = f"RECORD-{i + 1:03d}"
    if not isinstance(c, dict):
        return _invalid(fallback, allowed_root, f"claims.json#record-{i + 1}",
                        f"enregistrement n°{i + 1} illisible : objet JSON attendu, reçu {type(c).__name__}")
    errors: list[str] = []
    raw_id = c.get("claim_id")
    if problem := claim_id_problem(raw_id):
        errors.append(problem)
        claim_id, claim_file = fallback, f"claims.json#record-{i + 1}"
    else:
        claim_id, claim_file = raw_id, f"claims.json#{raw_id}"
    inc = c.get("incident")
    if inc is None:
        inc = {}
    elif not isinstance(inc, dict):
        errors.append(f"incident is not an object: {type(inc).__name__}")
        inc = {}
    pid = c.get("policy_id")
    policy = None
    if isinstance(pid, str) and pid in dup_policies:
        errors.append(f"policy id ambiguous (several entries in policies.json): {pid!r}")
    elif isinstance(pid, str) and pid in policies:
        policy = _policy(policies[pid], "policies_file", errors)
    else:
        errors.append(f"unknown policy id: {pid!r}")
    fields = dict(
        incident_date=_parse_date(inc.get("date"), "incident date", errors),
        incident_type=normalise_type(inc.get("type")) if isinstance(inc.get("type"), (str, type(None))) else None,
        description=_text(inc.get("description")),
        declared_amount_cents=_euros_to_cents(c.get("estimated_amount_eur"), "declared amount", errors),
    )
    _check_required(fields, errors)
    attachments = _attachments(c.get("attachments"), folder, allowed_root, errors)
    return ClaimDossier(claim_id=claim_id, root=allowed_root, claim_file=claim_file,
                        policy=policy, attachments=attachments, intake_errors=errors, **fields)


def load_synthetic(folder: Path, allowed_root: Path) -> list[ClaimDossier]:
    claims_path = folder / "claims.json"
    try:
        claims = json.loads(claims_path.read_text(encoding="utf-8"))
        assert isinstance(claims, list)
    except Exception as exc:  # unreadable claims file -> one row-0 dossier
        return [_invalid("UNREADABLE", allowed_root, "claims.json", f"claims file unreadable: {type(exc).__name__}")]
    policies, dup_policies = _load_policies(folder)
    out = []
    for i, c in enumerate(claims):
        try:
            out.append(_synthetic_record(i, c, folder, allowed_root, policies, dup_policies))
        except Exception as exc:  # isolate the record, keep the batch
            out.append(_invalid(f"RECORD-{i + 1:03d}", allowed_root, f"claims.json#record-{i + 1}",
                                f"enregistrement n°{i + 1} invalide ({type(exc).__name__})"))
    return _unique_ids(out)


def _unique_ids(dossiers: list[ClaimDossier]) -> list[ClaimDossier]:
    """A claim id used by several records is ambiguous: every such record is row 0, and the output
    names stay unique (later occurrences get a -DUPn suffix) so that no result overwrites another."""
    counts = Counter(d.claim_id for d in dossiers)
    taken = set(counts)
    seen: Counter = Counter()
    for d in dossiers:
        cid = d.claim_id
        if counts[cid] < 2:
            continue
        seen[cid] += 1
        d.intake_errors.append(f"claim_id dupliqué dans le lot : {cid!r} ({counts[cid]} enregistrements)")
        if seen[cid] > 1:
            n = seen[cid]
            new = f"{cid[:56]}-DUP{n}"
            while new in taken:
                n += 1
                new = f"{cid[:56]}-DUP{n}"
            taken.add(new)
            d.claim_id = new
    return dossiers


def load_sample(folder: Path, allowed_root: Path) -> list[ClaimDossier]:
    path = folder / "claim.json"
    try:
        c = json.loads(path.read_text(encoding="utf-8"))
        assert isinstance(c, dict)
    except Exception as exc:
        return [_invalid("UNREADABLE", allowed_root, "claim.json", f"claims file unreadable: {type(exc).__name__}")]
    try:
        errors: list[str] = []
        raw_id = c.get("claim_id")
        if problem := claim_id_problem(raw_id):
            errors.append(problem)
            claim_id = "RECORD-001"
        else:
            claim_id = raw_id
        inc = c.get("incident") if isinstance(c.get("incident"), dict) else {}
        pol = c.get("policy") if isinstance(c.get("policy"), dict) else {}
        policy = None
        if isinstance(pol.get("policy_id"), str) and pol["policy_id"]:
            policy = _policy(pol, "embedded", errors)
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
            incident_type=normalise_type(inc.get("type")) if isinstance(inc.get("type"), (str, type(None))) else None,
            description=_text(inc.get("description")),
            declared_amount_cents=_euros_to_cents(inc.get("estimated_amount_eur", c.get("estimated_amount_eur")), "declared amount", errors),
        )
        _check_required(fields, errors)
        return [
            ClaimDossier(
                claim_id=claim_id, root=allowed_root, claim_file=f"claim.json#{claim_id}", declared_at=declared_at,
                policy=policy, attachments=_attachments(c.get("attachments"), folder, allowed_root, errors),
                intake_errors=errors, **fields,
            )
        ]
    except Exception as exc:
        return [_invalid("RECORD-001", allowed_root, "claim.json", f"dossier invalide ({type(exc).__name__})")]


def load_dataset(folder: Path, allowed_root: Path | None = None) -> list[ClaimDossier]:
    folder = Path(folder)
    root = Path(allowed_root) if allowed_root else default_allowed_root(folder)
    if (folder / "claim.json").is_file() and not (folder / "claims.json").exists():
        return load_sample(folder, root)
    return load_synthetic(folder, root)

"""Image specialist. Offline it only has the SYNTHETIC SVG ADAPTER.

The adapter reads what is drawn in the kit's synthetic SVGs: red damage-overlay shapes, the
visible caption text and <title>/<desc>. It is NOT a damage-detection model. Real photos
(.png/.jpg) get no offline reading: ``low_quality`` + "no vision backend configured".
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from .. import config
from ..schemas import Attachment, ClaimDossier, Evidence
from ..text import fold, zones_from_text

_NO_DAMAGE = re.compile(r"aucun dommage|sans dommage|pas de dommage|intact|no damage")
_DAMAGE = re.compile(r"dommage|damage|choc|impact|enfonc|rayure")


def _is_red(fill: str | None) -> bool:
    if not fill or not re.fullmatch(r"#[0-9a-fA-F]{6}", fill):
        return False
    r, g, b = (int(fill[i:i + 2], 16) for i in (1, 3, 5))
    return r >= 180 and g <= 110 and b <= 110


def _one(a: Attachment) -> tuple[list[Evidence], list[dict]]:
    if not a.exists:
        return [], [{"ref": a.ref, "error_state": "low_quality", "detail": "image introuvable"}]
    if a.path.suffix.lower() != ".svg":
        return [], [{"ref": a.ref, "error_state": "low_quality", "detail": "no vision backend configured"}]
    try:
        root = ET.fromstring(a.path.read_bytes())
    except (ET.ParseError, OSError, ValueError) as exc:
        return [], [{"ref": a.ref, "error_state": "low_quality", "detail": f"image illisible ({type(exc).__name__})"}]
    texts, overlay = [], False
    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag in {"title", "desc", "text"} and el.text:
            texts.append(el.text.strip())
        if tag in {"path", "rect", "circle", "ellipse", "polygon"} and _is_red(el.get("fill")):
            overlay = True
    caption = " | ".join(texts)
    t = fold(caption)
    if _NO_DAMAGE.search(t) and not overlay:
        damage, severity, conf = False, "none", config.CONF_SVG_TEXT
    elif overlay:
        damage, severity, conf = True, "moderate", config.CONF_SVG_OVERLAY  # adapter default for a drawn overlay
    elif _DAMAGE.search(t):
        damage, severity, conf = True, "unknown", config.CONF_SVG_TEXT
    else:
        damage, severity, conf = False, "unknown", 0.5
    zones = zones_from_text(caption) or ["unknown"]
    claim = (f"L'image synthétique montre un dommage (zones : {', '.join(zones)})." if damage
             else "L'image synthétique ne montre pas de dommage notable.")
    return [Evidence(
        evidence_id=f"ev-image-{a.stem_slug}", source_type="image", source_ref=f"{a.path.name}#svg",
        claim=claim, confidence=conf,
        attributes={"damage_present": damage, "severity": severity, "zones": zones, "red_overlay": overlay,
                    "provenance": {"method": "svg-adapter", "location": "title/desc/text + formes rouges", "quote": caption[:300]}},
    )], []


def run(d: ClaimDossier) -> tuple[list[Evidence], list[dict]]:
    evs: list[Evidence] = []
    issues: list[dict] = []
    for a in d.attachments:
        if a.kind == "image":
            e, i = _one(a)
            evs += e
            issues += i
        elif a.kind == "unsupported":
            issues.append({"ref": a.ref, "error_state": "invalid_input", "detail": f"type de fichier non pris en charge ({a.path.suffix})"})
    return evs, issues

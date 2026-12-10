"""Every threshold and weight in one place. Each one is an assumption (see DECISIONS.md)."""

from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_ROOT.parent
DEFAULT_CONTRACT = REPO_ROOT / "data" / "synthetic-dataset" / "contracts" / "auto-policy-synthetic.md"
OFFICIAL_SCHEMA = REPO_ROOT / "contracts" / "evidence-store.schema.json"

# Row 3: declared / quote amount ratio outside this closed interval is a material contradiction.
AMOUNT_RATIO_MIN = 0.67
AMOUNT_RATIO_MAX = 1.5

# Row 5: supporting anomalies.
EARLY_INCIDENT_DAYS = 30      # incident less than N days after the policy start
LATE_DECLARATION_DAYS = 30    # declared more than N days after the incident
SEVERITY_GAP = 2              # gap in levels none<minor<moderate<major (unknown never counts)

# Row 6: a cited evidence strictly below this confidence sends the claim to human review (0.7 passes).
CONFIDENCE_FLOOR = 0.7

# Risk index (NOT a probability): noisy-OR 1 - prod(1 - w), one signal per evidence pair.
WEIGHT_MATERIAL = 0.6
WEIGHT_SUPPORTING = 0.25

# A5: an embedded policy without dates is taken as active for the dossier, with this confidence.
EMBEDDED_POLICY_CONFIDENCE = 0.95

# Coverage needed per incident type (row 2b). Types not listed and not excluded -> row 2c.
COVERAGE_FOR_TYPE = {"collision": "collision_damage", "theft": "theft", "glass": "glass"}
EXCLUDED_TYPES = {"mechanical_failure"}  # C-02

# Extraction confidences (offline, deterministic extractors).
CONF_FORM = 1.0
CONF_POLICY = 1.0
CONF_CONTRACT = 1.0
CONF_ABSENCE = 1.0
CONF_QUOTE_REGEX = 0.99
CONF_SVG_OVERLAY = 0.9   # red overlay shape + caption agree
CONF_SVG_TEXT = 0.86     # caption / title only

IMAGE_EXT = {".svg", ".png", ".jpg", ".jpeg", ".webp"}
DOCUMENT_EXT = {".txt", ".pdf"}

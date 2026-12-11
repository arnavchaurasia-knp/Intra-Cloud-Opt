"""Feature anchors (D-ANCHORS): per service class, COMPUTE (run the analysis) and DISPLAY (show it) are independent."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping


@dataclass(frozen=True)
class Anchor:
    compute: bool
    display: bool


def load_anchors(path: Path) -> Mapping[str, Anchor]:
    raw = json.loads(path.read_text())["anchors"]
    return {a["id"]: Anchor(bool(a["compute"]), bool(a["display"])) for a in raw}

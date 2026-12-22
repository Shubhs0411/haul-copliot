"""Pull the headline risk/status level out of a formatted compliance answer.

The synthesizer writes answers as status -> findings -> recommendations, e.g.
"SAFETY STATUS: CRITICAL - CONDITIONAL" or "Risk Level: High". The UI badge
uses this instead of guessing from the routed intent.
"""

from __future__ import annotations

import re

# Order matters: more specific / more severe phrases first.
_VALUE_MAP: list[tuple[str, str]] = [
    (r"non[\s_-]?compliant|not compliant|disqualif\w*|unsatisfactory|out[\s-]of[\s-]service|do not (?:use|approve)", "non_compliant"),
    (r"critical|severe", "critical"),
    (r"high", "high"),
    (r"medium|moderate|elevated", "medium"),
    (r"conditional", "conditional"),
    (r"low|minimal", "low"),
    (r"compliant|satisfactory|qualified|approved", "compliant"),
]

_LABEL_RE = re.compile(
    r"(?:overall\s+)?(?:safety\s+status|risk(?:\s+level|\s+rating)?|compliance\s+status|status)"
    r"\s*\**\s*[:\-]\s*\**\s*(?P<value>[^\n]{1,60})",
    re.IGNORECASE,
)


def _classify(value: str) -> str | None:
    v = value.lower()
    # Use the first level mentioned in the value ("CRITICAL - CONDITIONAL" -> critical)
    best: tuple[int, str] | None = None
    for pattern, level in _VALUE_MAP:
        m = re.search(rf"\b(?:{pattern})\b", v)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), level)
    return best[1] if best else None


def extract_risk_level(text: str | None) -> str:
    """Return one of: critical, high, medium, low, non_compliant, conditional, compliant, unknown."""
    if not text:
        return "unknown"
    for m in _LABEL_RE.finditer(text[:4000]):
        level = _classify(m.group("value"))
        if level:
            return level
    # No labeled headline: fall back to an explicit "X risk" phrase near the top.
    head = text[:600].lower()
    for phrase, level in (("critical risk", "critical"), ("high risk", "high"),
                          ("medium risk", "medium"), ("moderate risk", "medium"), ("low risk", "low")):
        if phrase in head:
            return level
    return "unknown"

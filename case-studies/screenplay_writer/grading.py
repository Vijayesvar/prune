"""Checks a script against the format the upstream formatter task asks for.

The task wants only dialogue, two people, each line under a ``## (person):`` header, alternating,
with no parentheticals. Five checks, each worth 0.2.
"""

from __future__ import annotations

import re

_HEADER = re.compile(r"^##\s*\(?\s*([^():\n]+?)\s*\)?\s*:\s*$")


def format_score(text: str) -> float:
    lines = [ln.strip() for ln in (text or "").strip().splitlines() if ln.strip()]
    speakers: list[str] = []
    stray = 0
    bracketed = 0
    seen_header = False
    for ln in lines:
        m = _HEADER.match(ln)
        if m:
            speakers.append(m.group(1).strip().lower())
            seen_header = True
        elif not seen_header or ln.startswith("#"):
            stray += 1  # notes before the script, or a malformed header
        elif re.search(r"[()\[\]]", ln):
            bracketed += 1
    checks = [
        len(speakers) >= 4,
        len(set(speakers)) == 2,
        len(speakers) >= 2 and all(a != b for a, b in zip(speakers, speakers[1:], strict=False)),
        bracketed == 0 and bool(speakers),
        stray == 0 and bool(speakers),
    ]
    return sum(checks) / len(checks)

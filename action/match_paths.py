"""Print ``skipped=true|false`` for GITHUB_OUTPUT: does any changed file match the globs?"""

from __future__ import annotations

import fnmatch
import re
import sys
from pathlib import Path


def patterns(raw: str) -> list[str]:
    """Split globs given one per line or comma-separated."""
    return [p.strip() for p in re.split(r"[\n,]", raw) if p.strip()]


def matches(path: str, pattern: str) -> bool:
    """fnmatch with ``**`` also matching files at the top level."""
    return fnmatch.fnmatch(path, pattern) or (pattern.startswith("**/") and fnmatch.fnmatch(path, pattern[3:]))


def main(changed_file: str, raw: str) -> str:
    changed = [line.strip() for line in Path(changed_file).read_text().splitlines() if line.strip()]
    pats = patterns(raw)
    hit = any(matches(c, p) for c in changed for p in pats) if pats else True
    return f"skipped={'false' if hit else 'true'}"


if __name__ == "__main__":
    print(main(sys.argv[1], sys.argv[2]))

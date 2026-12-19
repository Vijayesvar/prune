"""Scores the coding team's real-model output by running hidden unit tests.

The code under test is whatever the crew wrote, so it runs in a separate, isolated Python
process (``python -I``) in a temporary folder, with a time limit. Only used when
``PRUNE_EXAMPLE_MODEL`` is set.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

_BLOCK = re.compile(r"```(?:python|py)?[ \t]*\n(.*?)```", re.DOTALL | re.IGNORECASE)

_RUNNER = """
import json, sys
ns = {}
try:
    exec(open(sys.argv[1], encoding="utf-8").read(), ns)
except Exception as e:
    print(json.dumps({"passed": 0, "error": f"code failed to load: {type(e).__name__}: {e}"}))
    sys.exit(0)
tests = json.load(open(sys.argv[2], encoding="utf-8"))
passed = 0
for t in tests:
    try:
        exec(t, dict(ns))
        passed += 1
    except Exception:
        pass
print(json.dumps({"passed": passed}))
"""


def extract_code(texts: list[str], function: str) -> str | None:
    """The last code block in ``texts`` that defines ``function`` (bare code if there are no blocks)."""
    found: str | None = None
    for text in texts:
        blocks = _BLOCK.findall(text or "") or [text or ""]
        for block in blocks:
            if re.search(rf"^\s*def\s+{re.escape(function)}\s*\(", block, re.MULTILINE):
                found = block
    return found


def run_tests(code: str, tests: list[str], timeout_s: float = 10.0) -> float:
    """Fraction of ``tests`` (each a snippet of asserts) that pass against ``code``."""
    if not tests:
        return 0.0
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "solution.py").write_text(code, encoding="utf-8")
        (d / "tests.json").write_text(json.dumps(tests), encoding="utf-8")
        (d / "runner.py").write_text(_RUNNER, encoding="utf-8")
        try:
            proc = subprocess.run([sys.executable, "-I", "runner.py", "solution.py", "tests.json"], cwd=d,
                                  capture_output=True, text=True, timeout=timeout_s, check=False)
        except subprocess.TimeoutExpired:
            return 0.0
    try:
        result = json.loads(proc.stdout.strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError):
        return 0.0
    return int(result.get("passed", 0)) / len(tests)


def grade(task: Any, texts: list[str]) -> float:
    """Fraction of the task's hidden tests passed by the crew's code (0 when there is no code)."""
    expected = getattr(task, "expected", None) or {}
    code = extract_code(texts, expected.get("function", ""))
    return run_tests(code, list(expected.get("tests", []))) if code else 0.0

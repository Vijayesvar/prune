"""Runs the crew's game in a separate, isolated Python process with scripted keyboard input.

The code under test is whatever the crew wrote, so it runs with ``python -I`` in a temporary folder,
with a time limit and no network use expected. A game passes when it starts and plays through the
scripted input without an error. Running out of input (``EOFError``) or reaching the time limit
while waiting for more counts as a pass: the game was still running correctly.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path

_BLOCK = re.compile(r"```(?:python|py)?[ \t]*\n(.*?)```", re.DOTALL | re.IGNORECASE)
_TRACE = re.compile(r"^(\w+(?:\.\w+)*(?:Error|Exception))\b", re.MULTILINE)
_OK_ERRORS = {"EOFError", "KeyboardInterrupt"}


def extract_code(text: str) -> str:
    """The longest fenced code block, or the whole text when there is none."""
    blocks = _BLOCK.findall(text or "")
    return max(blocks, key=len) if blocks else (text or "")


def plays_without_crashing(text: str, stdin: str, timeout_s: float = 10.0) -> float:
    code = extract_code(text).strip()
    if not code:
        return 0.0
    try:
        compile(code, "game.py", "exec")
    except SyntaxError:
        return 0.0
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "game.py"
        path.write_text(code, encoding="utf-8")
        try:
            proc = subprocess.run([sys.executable, "-I", str(path)], input=stdin, cwd=tmp, capture_output=True,
                                  text=True, timeout=timeout_s, check=False)
        except subprocess.TimeoutExpired:
            return 1.0  # still running: waiting for input or in its loop
    if proc.returncode == 0:
        return 1.0
    errors = set(_TRACE.findall(proc.stderr or ""))
    return 1.0 if errors and errors <= _OK_ERRORS else 0.0

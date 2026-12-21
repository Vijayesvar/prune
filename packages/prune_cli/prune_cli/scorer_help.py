"""Suggest a scorer from the shape of the team's own outputs, for ``prune init --suggest-scorer``.

Structured outputs get a field-match scorer with the fields listed, code gets a stub that runs your
tests, and free text gets the LLM judge with a rubric drafted from the team's agents and a sample
input. Every suggestion is written commented out, so nothing changes until you opt in.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Literal

from prune_core.config import DEFAULT_IGNORE_FIELDS

Shape = Literal["structured", "code", "text", "empty"]

CODE_HINTS = re.compile(r"(^|\n)\s*(```|def |class |import |from \S+ import |function |const |public |#include)")
MARK = "# --- Suggested scorer (prune init --suggest-scorer)"


def _parse(value: Any) -> Any:
    if isinstance(value, str) and value.strip()[:1] in "{[":
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


def output_shape(outputs: list[Any]) -> Shape:
    """The shape most sample outputs share."""
    values = [_parse(o) for o in outputs if o not in (None, "", {}, [])]
    if not values:
        return "empty"
    if sum(isinstance(v, dict) for v in values) * 2 > len(values):
        return "structured"
    texts = [v if isinstance(v, str) else json.dumps(v, default=str) for v in values]
    if sum(bool(CODE_HINTS.search(t)) for t in texts) * 2 > len(texts):
        return "code"
    return "text"


def fields_of(outputs: list[Any]) -> list[str]:
    """Top-level keys seen in dict outputs, run metadata left out, most common first."""
    counts: dict[str, int] = {}
    for o in outputs:
        v = _parse(o)
        if isinstance(v, dict):
            for k in v:
                if k not in DEFAULT_IGNORE_FIELDS:
                    counts[str(k)] = counts.get(str(k), 0) + 1
    return sorted(counts, key=lambda k: (-counts[k], k))


def rubric_draft(workflow: str, roles: list[tuple[str, str]], sample_input: Any) -> str:
    """A rubric template built from the team's own description; edit it before use."""
    team = "\n".join(f"- {a}: {r}" if r else f"- {a}" for a, r in roles) or "- (no agents found)"
    sample = json.dumps(sample_input, ensure_ascii=False, default=str)[:300] if sample_input is not None else "n/a"
    return (f"# Rubric for {workflow} (draft from prune init: edit before use)\n\n"
            "The team that produces these answers:\n"
            f"{team}\n\n"
            f"A typical request looks like: {sample}\n\n"
            "Score 1 when the answer does what the request asks, with correct facts and nothing a user\n"
            "would have to fix. Score 0.5 when it is usable but misses something the request needed.\n"
            "Score 0 when it is wrong, refuses without reason, or would mislead the user.\n"
            "Ignore style and length unless the request asks for them.\n")


CODE_STUB = '''"""Score code the team wrote by running your own tests on it (prune init --suggest-scorer draft).

Prune calls score(task, output) for every run; return a number from 0 to 1.
"""

import subprocess
import sys
import tempfile
from pathlib import Path


def score(task, output):
    code = output if isinstance(output, str) else str(output)
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "solution.py").write_text(code, encoding="utf-8")
        # Replace with your tests, for example a pytest file that imports solution.py.
        tests = (task.expected or {}).get("tests") if isinstance(task.expected, dict) else None
        if not tests:
            return 0.0
        (Path(d) / "test_solution.py").write_text(tests, encoding="utf-8")
        done = subprocess.run([sys.executable, "-m", "pytest", "-q", d], capture_output=True, timeout=120)
        return 1.0 if done.returncode == 0 else 0.0
'''


def suggestion_block(shape: Shape, outputs: list[Any], n: int) -> str:
    """The commented YAML to append to ``prune.yaml``."""
    head = f"{MARK} from {n} sample output(s): looks like {shape}.\n"
    if shape == "structured":
        fields = fields_of(outputs)
        lines = "\n".join(f"#           - {f}" for f in fields[:12]) or "#           - answer"
        return (head + "# Compares the listed fields with each task's expected value; keep the ones that decide\n"
                "# whether an answer is right and delete the rest. To use it, replace scoring.quality with:\n"
                "#   quality:\n"
                "#     - name: fields\n"
                "#       type: json_match\n"
                "#       fields:\n" + lines + "\n")
    if shape == "code":
        return (head + "# Runs your tests on the code each run produces. Fill in scorers/code_tests.py, then\n"
                "# replace scoring.quality with:\n"
                "#   quality:\n"
                '#     - {name: tests_pass, type: python, path: "scorers.code_tests:score"}\n')
    if shape == "text":
        return (head + "# Free text: an LLM judge with the rubric in rubric.md (drafted from your team; edit it).\n"
                "# Check it with prune calibrate --interactive before trusting it. Replace scoring.quality with:\n"
                "#   quality:\n"
                "#     - {name: judge, type: llm_judge, rubric: rubric.md}\n")
    return head + "# The sample outputs were empty, so no scorer is suggested. Check workflow.target.\n"


def write_suggestion(cfg_path: Path, shape: Shape, outputs: list[Any], workflow: str,
                     roles: list[tuple[str, str]], sample_input: Any) -> list[Path]:
    """Append the suggestion to ``prune.yaml`` (replacing an earlier one) and write any helper file."""
    text = cfg_path.read_text(encoding="utf-8")
    if MARK in text:
        text = text[: text.index(MARK)].rstrip() + "\n"
    cfg_path.write_text(text.rstrip() + "\n\n" + suggestion_block(shape, outputs, len(outputs)), encoding="utf-8")
    written = [cfg_path]
    base = cfg_path.parent
    if shape == "code":
        stub = base / "scorers" / "code_tests.py"
        if not stub.exists():
            stub.parent.mkdir(parents=True, exist_ok=True)
            (stub.parent / "__init__.py").touch()
            stub.write_text(CODE_STUB, encoding="utf-8")
            written.append(stub)
    if shape == "text":
        rubric = base / "rubric.md"
        if not rubric.exists():
            rubric.write_text(rubric_draft(workflow, roles, sample_input), encoding="utf-8")
            written.append(rubric)
    return written

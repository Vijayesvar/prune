import importlib.util
from pathlib import Path

import yaml

ACTION = Path(__file__).resolve().parents[1] / "action"
spec = importlib.util.spec_from_file_location("match_paths", ACTION / "match_paths.py")
mp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mp)


def test_match_paths(tmp_path):
    f = tmp_path / "changed.txt"
    f.write_text("src/agents/team.py\nREADME.md\n")
    assert mp.main(str(f), "src/agents/**") == "skipped=false"
    assert mp.main(str(f), "docs/**, prune.yaml") == "skipped=true"
    assert mp.main(str(f), "**/*.py") == "skipped=false"
    f.write_text("team.py\n")
    assert mp.main(str(f), "**/*.py") == "skipped=false"
    assert mp.main(str(f), "") == "skipped=false"


def test_action_definition():
    data = yaml.safe_load((ACTION / "action.yml").read_text())
    assert data["runs"]["using"] == "composite"
    names = [s.get("name", s.get("uses")) for s in data["runs"]["steps"]]
    assert "Run prune check" in names and "Comment on the pull request" in names
    script = next(s for s in data["runs"]["steps"] if s.get("name") == "Comment on the pull request")["with"]["script"]
    assert "<!-- prune-check -->" in script and "updateComment" in script
    assert any(s.get("uses", "").startswith("actions/upload-artifact") for s in data["runs"]["steps"])

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("PRUNE_HOME", str(ROOT / ".pytest_prune_home"))


def pytest_collection_modifyitems(config, items):
    """Skip ``slow`` tests unless PRUNE_SLOW=1 (they run nightly in CI)."""
    if os.environ.get("PRUNE_SLOW") == "1":
        return
    import pytest

    skip = pytest.mark.skip(reason="slow simulation; set PRUNE_SLOW=1 to run")
    for item in items:
        if "slow" in item.keywords:
            item.add_marker(skip)

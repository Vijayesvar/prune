"""SQLite run cache: trials, fixtures and judge results (spec 10.2)."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from prune_core.mocking import FixtureKey
from prune_core.models import Trial

_SCHEMA = """
CREATE TABLE IF NOT EXISTS trials (
    config_hash TEXT NOT NULL,
    variant_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    repeat_index INTEGER NOT NULL,
    data TEXT NOT NULL,
    PRIMARY KEY (config_hash, variant_id, task_id, repeat_index)
);
CREATE TABLE IF NOT EXISTS fixtures (
    task_id TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    args_hash TEXT NOT NULL,
    result TEXT NOT NULL,
    PRIMARY KEY (task_id, tool_name, args_hash)
);
CREATE TABLE IF NOT EXISTS judgements (
    key TEXT PRIMARY KEY,
    result TEXT NOT NULL
);
"""


class Store:
    """Thread-safe SQLite store. Each trial is written as soon as it finishes."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(_SCHEMA)
        self._lock = threading.Lock()

    def close(self) -> None:
        """Close the connection."""
        with self._lock:
            self._conn.close()

    # trials
    def put_trial(self, config_hash: str, trial: Trial) -> None:
        """Insert or replace a trial."""
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO trials VALUES (?,?,?,?,?)",
                (config_hash, trial.variant_id, trial.task_id, trial.repeat_index, trial.model_dump_json()),
            )

    def get_trial(self, config_hash: str, variant_id: str, task_id: str, repeat_index: int) -> Trial | None:
        """A stored trial or ``None``."""
        with self._lock:
            row = self._conn.execute(
                "SELECT data FROM trials WHERE config_hash=? AND variant_id=? AND task_id=? AND repeat_index=?",
                (config_hash, variant_id, task_id, repeat_index),
            ).fetchone()
        return Trial.model_validate_json(row[0]) if row else None

    def trials(self, config_hash: str, variant_id: str | None = None) -> list[Trial]:
        """All trials for a config (optionally one variant)."""
        q = "SELECT data FROM trials WHERE config_hash=?"
        args: tuple[Any, ...] = (config_hash,)
        if variant_id is not None:
            q += " AND variant_id=?"
            args += (variant_id,)
        with self._lock:
            rows = self._conn.execute(q + " ORDER BY variant_id, task_id, repeat_index", args).fetchall()
        return [Trial.model_validate_json(r[0]) for r in rows]

    def delete_trials(self, config_hash: str) -> None:
        """Forget every trial of a config (a fresh, non-resumed audit)."""
        with self._lock:
            self._conn.execute("DELETE FROM trials WHERE config_hash=?", (config_hash,))

    def count_trials(self, config_hash: str) -> int:
        """Number of stored trials for a config."""
        with self._lock:
            return int(self._conn.execute(
                "SELECT COUNT(*) FROM trials WHERE config_hash=?", (config_hash,)).fetchone()[0])

    # fixtures
    def put_fixture(self, key: FixtureKey, result: Any) -> None:
        """Store a tool fixture."""
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO fixtures VALUES (?,?,?,?)",
                (key.task_id, key.tool_name, key.args_hash, json.dumps(result, default=str)),
            )

    def fixtures(self) -> dict[FixtureKey, Any]:
        """Every stored fixture."""
        with self._lock:
            rows = self._conn.execute("SELECT task_id, tool_name, args_hash, result FROM fixtures").fetchall()
        return {FixtureKey(r[0], r[1], r[2]): json.loads(r[3]) for r in rows}

    # judge cache
    def get_judgement(self, key: str) -> dict[str, Any] | None:
        """Cached judge result."""
        with self._lock:
            row = self._conn.execute("SELECT result FROM judgements WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def put_judgement(self, key: str, value: dict[str, Any]) -> None:
        """Cache a judge result."""
        with self._lock:
            self._conn.execute("INSERT OR REPLACE INTO judgements VALUES (?,?)", (key, json.dumps(value)))

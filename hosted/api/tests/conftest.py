"""Hosted API tests run on SQLite with the fake provider; no network, no model calls."""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("PRUNE_HOME", str(ROOT / ".pytest_prune_home"))
os.environ["API_JWT_SECRET"] = "test-secret-that-is-at-least-32-bytes-long"
os.environ["RESEND_API_KEY"] = "re_test"
os.environ["INGEST_INLINE"] = "true"

from fastapi.testclient import TestClient  # noqa: E402
from prune_api import db as dbmod  # noqa: E402
from prune_api.auth import issue_user_token  # noqa: E402
from prune_api.services import notify, pdf  # noqa: E402
from prune_api.settings import get_settings  # noqa: E402

get_settings.cache_clear()


@pytest.fixture(scope="session")
def audit_results(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """A real results.json produced by an audit on the fake provider."""
    from tests.helpers import run_audit, support_world

    result, _ = run_audit(support_world("hosted"), tmp_path_factory.mktemp("audit"), n_tasks=12, max_repeats=2)
    return result.model_dump(mode="json")


@pytest.fixture()
def sent() -> list[tuple[str, dict[str, Any]]]:
    """Captured outgoing email/Slack requests."""
    out: list[tuple[str, dict[str, Any]]] = []

    def fake(url: str, payload: dict[str, Any], headers: dict[str, str]) -> int:
        out.append((url, payload))
        return 200

    notify.set_sender(fake)
    pdf.set_renderer(lambda html: b"%PDF-1.7 fake " + html[:40].encode())
    return out


@pytest.fixture()
def client(tmp_path: Path, sent: list[Any]) -> Iterator[TestClient]:
    """App on a fresh SQLite database."""
    engine = dbmod.configure(f"sqlite:///{(tmp_path / 'api.sqlite').as_posix()}")
    dbmod.Base.metadata.create_all(engine)
    from prune_api.main import create_app

    with TestClient(create_app()) as c:
        yield c
    engine.dispose()


def user_headers(email: str, org_id: int | None = None) -> dict[str, str]:
    """Headers for a signed-in user."""
    h = {"Authorization": f"Bearer {issue_user_token(email)}"}
    if org_id is not None:
        h["X-Org-Id"] = str(org_id)
    return h


def set_plan(org_id: int, plan: str) -> None:
    """Put an org on a plan directly in the database."""
    from sqlalchemy import select

    with dbmod.session_factory()() as s:
        sub = s.scalar(select(dbmod.Subscription).where(dbmod.Subscription.org_id == org_id))
        assert sub is not None
        sub.plan, sub.status = plan, "active"
        s.commit()


class Account:
    """A signed-in user with a project and an API key."""

    def __init__(self, c: TestClient, email: str, plan: str = "free") -> None:
        self.c = c
        self.h = user_headers(email)
        me = c.get("/v1/me", headers=self.h).json()
        self.org_id = me["org_id"]
        if plan != "free":
            set_plan(self.org_id, plan)
        self.project_id = c.post("/v1/projects", json={"name": "main"}, headers=self.h).json()["id"]
        self.key = c.post("/v1/api-keys", json={"project_id": self.project_id}, headers=self.h).json()["key"]
        self.kh = {"Authorization": f"Bearer {self.key}"}

    def upload(self, results: dict[str, Any], **extra: Any) -> Any:
        return self.c.post("/v1/audits", json={"results": results, **extra}, headers=self.kh)

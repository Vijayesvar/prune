"""Background worker (arq on Redis): OTLP aggregation and hourly alert evaluation.

Run with ``arq prune_api.worker.WorkerSettings``.
"""

from __future__ import annotations

from typing import Any

from prune_api.db import session_factory
from prune_api.settings import get_settings


async def ingest_job(ctx: dict[str, Any], org_id: int, project_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    """Aggregate one OTLP payload."""
    from prune_api.services.ingest import aggregate

    with session_factory()() as db:
        stats = aggregate(db, org_id, project_id, payload, drop_text=get_settings().drop_text_attributes)
        db.commit()
    return {"spans": stats.spans, "rows": stats.rows}


async def evaluate_alerts_job(ctx: dict[str, Any]) -> int:
    """Evaluate every alert rule."""
    from prune_api.services.alerts import evaluate_all

    with session_factory()() as db:
        fired = evaluate_all(db)
        db.commit()
    return len(fired)


async def enqueue_ingest(org_id: int, project_id: int, payload: dict[str, Any]) -> None:
    """Queue an ingest job."""
    from arq import create_pool
    from arq.connections import RedisSettings

    pool = await create_pool(RedisSettings.from_dsn(get_settings().redis_url))
    try:
        await pool.enqueue_job("ingest_job", org_id, project_id, payload)
    finally:
        await pool.aclose()


def _worker_settings() -> type:
    from arq import cron
    from arq.connections import RedisSettings

    class WorkerSettings:
        functions = [ingest_job, evaluate_alerts_job]
        cron_jobs = [cron(evaluate_alerts_job, minute=5)]
        redis_settings = RedisSettings.from_dsn(get_settings().redis_url)

    return WorkerSettings


def __getattr__(name: str) -> Any:
    if name == "WorkerSettings":
        return _worker_settings()
    raise AttributeError(name)

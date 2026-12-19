"""OTLP/HTTP trace ingest (JSON or protobuf)."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from prune_api.auth import KeyCtx, api_key
from prune_api.db import get_db
from prune_api.services.ingest import aggregate, protobuf_to_json
from prune_api.settings import get_settings

router = APIRouter(prefix="/v1", tags=["ingest"])
MAX_BODY = 10_000_000


@router.post("/otlp/v1/traces")
async def otlp_traces(request: Request, key: KeyCtx = Depends(api_key("otlp:write")),
                      db: Session = Depends(get_db)) -> dict[str, Any]:
    """Accept spans, keep only daily per-agent aggregates, drop the spans."""
    body = await request.body()
    if len(body) > MAX_BODY:
        raise HTTPException(413, "payload too large")
    ctype = request.headers.get("content-type", "application/json").split(";")[0].strip()
    try:
        payload = protobuf_to_json(body) if ctype == "application/x-protobuf" else json.loads(body or b"{}")
    except ImportError as e:
        raise HTTPException(415, "protobuf ingest needs the 'protobuf' extra; send JSON instead") from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"could not decode OTLP payload: {e}") from e
    settings = get_settings()
    if not settings.ingest_inline:
        from prune_api.worker import enqueue_ingest

        await enqueue_ingest(key.org_id, key.project.id, payload)
        return {"queued": True}
    stats = aggregate(db, key.org_id, key.project.id, payload, drop_text=settings.drop_text_attributes)
    return {"spans": stats.spans, "llm_spans": stats.llm_spans, "rows": stats.rows,
            "dropped_workflows": sorted(stats.dropped_workflows)}

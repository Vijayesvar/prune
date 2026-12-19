"""FastAPI application."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from prune_api import __version__
from prune_api.routes import account, alerts, audits, auth, billing, ingest
from prune_api.settings import get_settings


def create_app() -> FastAPI:
    """Build the app."""
    app = FastAPI(title="Prune API", version=__version__)
    app.add_middleware(CORSMiddleware, allow_origins=[get_settings().app_url], allow_credentials=True,
                       allow_methods=["*"], allow_headers=["*"])
    for r in (account, audits, ingest, alerts, billing, auth):
        app.include_router(r.router)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()

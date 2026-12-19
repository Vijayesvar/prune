"""Branded PDF reports with WeasyPrint (spec 13, 16.1)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from prune_core.models import AuditResult
from prune_core.report import render_html


class PdfUnavailable(Exception):
    """WeasyPrint (or its system libraries) is not installed."""


def _weasy(html: str) -> bytes:
    try:
        from weasyprint import HTML
    except Exception as e:  # noqa: BLE001 - OSError when pango is missing
        raise PdfUnavailable(f"WeasyPrint is not available: {e}") from e
    return bytes(HTML(string=html).write_pdf())


_renderer: Callable[[str], bytes] = _weasy


def set_renderer(fn: Callable[[str], bytes]) -> None:
    """Replace the HTML-to-PDF renderer (tests)."""
    global _renderer
    _renderer = fn


def audit_pdf(results_json: dict[str, Any], branding: dict[str, Any] | None) -> bytes:
    """Render an audit as PDF, white-labelled when ``branding`` is given."""
    result = AuditResult.model_validate(results_json)
    return _renderer(render_html(result, branding))

"""Email (Resend) and Slack webhook delivery."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx

from prune_api.settings import get_settings

Sender = Callable[[str, dict[str, Any], dict[str, str]], int]


def _post(url: str, payload: dict[str, Any], headers: dict[str, str]) -> int:
    return httpx.post(url, json=payload, headers=headers, timeout=15).status_code


_sender: Sender = _post


def set_sender(fn: Sender) -> None:
    """Replace the HTTP sender (tests)."""
    global _sender
    _sender = fn


def send_email(to: str, subject: str, text: str) -> bool:
    """Send through Resend. Returns False when not configured or failed."""
    s = get_settings()
    if not s.resend_api_key:
        return False
    code = _sender("https://api.resend.com/emails", {"from": s.email_from, "to": [to], "subject": subject,
                                                       "text": text},
                   {"Authorization": f"Bearer {s.resend_api_key}"})
    return 200 <= code < 300


def send_slack(webhook_url: str, text: str) -> bool:
    """Post to a Slack incoming webhook."""
    code = _sender(webhook_url, {"text": text}, {})
    return 200 <= code < 300

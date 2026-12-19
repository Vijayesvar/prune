"""Email magic-link sign-in (the frontend exchanges the link token for a session)."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from prune_api.auth import decode_token, issue_user_token
from prune_api.services import notify
from prune_api.settings import get_settings

router = APIRouter(prefix="/v1/auth", tags=["auth"])


class LinkIn(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+$", max_length=320)


@router.post("/magic-link", status_code=202)
def magic_link(body: LinkIn) -> dict[str, Any]:
    """Email a sign-in link valid for 15 minutes. Always 202, so emails cannot be enumerated."""
    s = get_settings()
    token = issue_user_token(body.email.lower(), minutes=15, purpose="magic")
    url = f"{s.app_url}/auth/verify?token={quote(token)}"
    notify.send_email(body.email, "Your Prune sign-in link", f"Sign in to Prune: {url}\n\nValid for 15 minutes.")
    return {"accepted": True}


class VerifyIn(BaseModel):
    token: str


@router.post("/verify")
def verify(body: VerifyIn) -> dict[str, Any]:
    """Check a magic-link token and return the verified email."""
    claims = decode_token(body.token, purpose="magic")
    email = str(claims.get("sub") or "")
    if not email:
        raise HTTPException(401, "invalid token")
    return {"email": email}

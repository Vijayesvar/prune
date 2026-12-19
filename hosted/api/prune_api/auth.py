"""Users (JWT from the frontend), API keys and organisation scoping (spec 17)."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from prune_api.db import ApiKey, Membership, Organization, Project, Subscription, User, get_db
from prune_api.settings import get_settings

KEY_PREFIX = "prn_"


def hash_key(secret: str) -> str:
    """SHA-256 of an API key (keys are stored hashed only)."""
    return hashlib.sha256(secret.encode()).hexdigest()


def new_api_key() -> tuple[str, str, str]:
    """Return ``(full_key, prefix, hash)``. Only the prefix is ever shown again."""
    prefix = KEY_PREFIX + secrets.token_hex(4)
    full = f"{prefix}_{secrets.token_urlsafe(24)}"
    return full, prefix, hash_key(full)


def issue_user_token(email: str, name: str | None = None, github_login: str | None = None,
                     minutes: int = 60, purpose: str = "session") -> str:
    """Sign a token the way the frontend does (used by tests and magic links)."""
    claims = {"sub": email, "name": name, "gh": github_login, "purpose": purpose,
              "exp": datetime.now(UTC) + timedelta(minutes=minutes)}
    return jwt.encode(claims, get_settings().api_jwt_secret, algorithm="HS256")


def decode_token(token: str, purpose: str = "session") -> dict[str, object]:
    """Verify a signed token; raises 401."""
    try:
        claims = jwt.decode(token, get_settings().api_jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError as e:
        raise HTTPException(401, f"invalid token: {e}") from e
    if claims.get("purpose", "session") != purpose:
        raise HTTPException(401, "wrong token type")
    return claims


@dataclass
class UserCtx:
    """The signed-in user and the organisation the request acts on."""

    user: User
    org_id: int
    role: str


def _bearer(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "missing bearer token")
    return authorization.split(" ", 1)[1].strip()


def ensure_personal_org(db: Session, user: User) -> Membership:
    """Onboarding: a user without an organisation gets one, as owner."""
    m = db.scalar(select(Membership).where(Membership.user_id == user.id).order_by(Membership.id))
    if m is not None:
        return m
    org = Organization(name=(user.name or user.email.split("@")[0]) + "'s workspace")
    db.add(org)
    db.flush()
    m = Membership(org_id=org.id, user_id=user.id, role="owner")
    db.add_all([m, Subscription(org_id=org.id, plan="free", status="active")])
    db.flush()
    return m


def current_user(authorization: str | None = Header(None), x_org_id: int | None = Header(None),
                 db: Session = Depends(get_db)) -> UserCtx:
    """Dependency for browser requests (JWT signed by the frontend)."""
    token = _bearer(authorization)
    if token.startswith(KEY_PREFIX):
        raise HTTPException(401, "API keys cannot be used for this endpoint")
    claims = decode_token(token)
    email = str(claims["sub"]).lower()
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(email=email, name=claims.get("name") or None, github_login=claims.get("gh") or None)  # type: ignore[arg-type]
        db.add(user)
        db.flush()
        # Pending invitations: memberships created for this email before the user existed are kept.
    m = ensure_personal_org(db, user)
    if x_org_id is not None:
        m2 = db.scalar(select(Membership).where(Membership.user_id == user.id, Membership.org_id == x_org_id))
        if m2 is None:
            raise HTTPException(403, "not a member of that organisation")
        m = m2
    return UserCtx(user=user, org_id=m.org_id, role=m.role)


def require_admin(ctx: UserCtx = Depends(current_user)) -> UserCtx:
    """Owner or admin of the current org."""
    if ctx.role not in ("owner", "admin"):
        raise HTTPException(403, "admins only")
    return ctx


@dataclass
class KeyCtx:
    """An authenticated API key."""

    key: ApiKey
    project: Project

    @property
    def org_id(self) -> int:
        return self.project.org_id


def api_key(scope: str):  # noqa: ANN201 - returns a dependency
    """Dependency factory: require an API key with ``scope``."""

    def dep(authorization: str | None = Header(None), db: Session = Depends(get_db)) -> KeyCtx:
        token = _bearer(authorization)
        if not token.startswith(KEY_PREFIX) or token.count("_") < 2:
            raise HTTPException(401, "invalid API key")
        prefix = "_".join(token.split("_")[:2])
        key = db.scalar(select(ApiKey).where(ApiKey.prefix == prefix))
        if key is None or key.revoked_at is not None or not hmac.compare_digest(key.hash, hash_key(token)):
            raise HTTPException(401, "invalid API key")
        if scope not in key.scopes:
            raise HTTPException(403, f"API key lacks scope {scope}")
        key.last_used_at = datetime.now(UTC)
        project = db.get(Project, key.project_id)
        assert project is not None
        return KeyCtx(key=key, project=project)

    return dep

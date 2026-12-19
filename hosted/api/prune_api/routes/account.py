"""Me, organisations, projects, members, API keys and brand settings."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from prune_api.auth import UserCtx, current_user, new_api_key, require_admin
from prune_api.db import ApiKey, BrandSettings, Membership, Organization, Project, User, get_db
from prune_api.plans import plan_for, require

router = APIRouter(prefix="/v1", tags=["account"])
SCOPES = {"audits:write", "otlp:write"}


def project_of(db: Session, ctx: UserCtx, project_id: int) -> Project:
    """A project in the caller's org, or 404 (never reveals other orgs' ids)."""
    p = db.get(Project, project_id)
    if p is None or p.org_id != ctx.org_id:
        raise HTTPException(404, "project not found")
    return p


@router.get("/me")
def me(ctx: UserCtx = Depends(current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    """The signed-in user, their organisations and the current plan."""
    orgs = db.execute(select(Organization, Membership.role).join(Membership, Membership.org_id == Organization.id)
                      .where(Membership.user_id == ctx.user.id)).all()
    plan = plan_for(db, ctx.org_id)
    return {"email": ctx.user.email, "name": ctx.user.name, "org_id": ctx.org_id, "role": ctx.role,
            "plan": plan.__dict__, "orgs": [{"id": o.id, "name": o.name, "role": r} for o, r in orgs]}


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    client_name: str | None = None


@router.get("/projects")
def list_projects(ctx: UserCtx = Depends(current_user), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """Projects of the current org."""
    rows = db.scalars(select(Project).where(Project.org_id == ctx.org_id).order_by(Project.id))
    return [{"id": p.id, "name": p.name, "client_name": p.client_name} for p in rows]


@router.post("/projects", status_code=201)
def create_project(body: ProjectIn, ctx: UserCtx = Depends(require_admin),
                   db: Session = Depends(get_db)) -> dict[str, Any]:
    """Create a project. Client workspaces (``client_name``) need the Agency plan."""
    if body.client_name:
        require("client_workspaces", plan_for(db, ctx.org_id))
    p = Project(org_id=ctx.org_id, name=body.name, client_name=body.client_name)
    db.add(p)
    db.flush()
    return {"id": p.id, "name": p.name, "client_name": p.client_name}


class KeyIn(BaseModel):
    name: str = Field(default="default", max_length=100)
    project_id: int
    scopes: list[str] = Field(default_factory=lambda: ["audits:write", "otlp:write"])


def _key_out(k: ApiKey) -> dict[str, Any]:
    return {"id": k.id, "name": k.name, "prefix": k.prefix, "project_id": k.project_id, "scopes": k.scopes,
            "created_at": k.created_at, "last_used_at": k.last_used_at, "revoked": k.revoked_at is not None}


@router.get("/api-keys")
def list_keys(ctx: UserCtx = Depends(current_user), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """API keys (prefix only; the secret is never shown again)."""
    return [_key_out(k) for k in db.scalars(select(ApiKey).where(ApiKey.org_id == ctx.org_id).order_by(ApiKey.id))]


@router.post("/api-keys", status_code=201)
def create_key(body: KeyIn, ctx: UserCtx = Depends(require_admin), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Create an API key. The full key is returned once."""
    bad = set(body.scopes) - SCOPES
    if bad:
        raise HTTPException(422, f"unknown scopes: {sorted(bad)}")
    project_of(db, ctx, body.project_id)
    full, prefix, digest = new_api_key()
    k = ApiKey(org_id=ctx.org_id, project_id=body.project_id, name=body.name, prefix=prefix, hash=digest,
               scopes=sorted(set(body.scopes)))
    db.add(k)
    db.flush()
    return {**_key_out(k), "key": full}


@router.delete("/api-keys/{key_id}", status_code=204)
def revoke_key(key_id: int, ctx: UserCtx = Depends(require_admin), db: Session = Depends(get_db)) -> None:
    """Revoke a key."""
    k = db.get(ApiKey, key_id)
    if k is None or k.org_id != ctx.org_id:
        raise HTTPException(404, "key not found")
    k.revoked_at = datetime.now(UTC)


class MemberIn(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+$")
    role: str = Field(default="member", pattern="^(admin|member)$")


@router.get("/members")
def list_members(ctx: UserCtx = Depends(current_user), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """Members of the current org."""
    rows = db.execute(select(Membership, User).join(User, User.id == Membership.user_id)
                      .where(Membership.org_id == ctx.org_id).order_by(Membership.id)).all()
    return [{"id": m.id, "email": u.email, "name": u.name, "role": m.role} for m, u in rows]


@router.post("/members", status_code=201)
def add_member(body: MemberIn, ctx: UserCtx = Depends(require_admin), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Add a member by email (the user row is created if they have not signed in yet)."""
    email = body.email.lower()
    u = db.scalar(select(User).where(User.email == email))
    if u is None:
        u = User(email=email)
        db.add(u)
        db.flush()
    if db.scalar(select(Membership).where(Membership.org_id == ctx.org_id, Membership.user_id == u.id)):
        raise HTTPException(409, "already a member")
    m = Membership(org_id=ctx.org_id, user_id=u.id, role=body.role)
    db.add(m)
    db.flush()
    return {"id": m.id, "email": u.email, "role": m.role}


@router.delete("/members/{membership_id}", status_code=204)
def remove_member(membership_id: int, ctx: UserCtx = Depends(require_admin), db: Session = Depends(get_db)) -> None:
    """Remove a member (owners cannot be removed)."""
    m = db.get(Membership, membership_id)
    if m is None or m.org_id != ctx.org_id:
        raise HTTPException(404, "member not found")
    if m.role == "owner":
        raise HTTPException(400, "cannot remove the owner")
    db.delete(m)


class BrandIn(BaseModel):
    agency_name: str | None = None
    client_name: str | None = None
    primary_color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{3,8}$")
    logo_data_uri: str | None = Field(default=None, max_length=500_000)


def brand_dict(db: Session, org_id: int) -> dict[str, Any] | None:
    """Branding for reports, or ``None``."""
    b = db.scalar(select(BrandSettings).where(BrandSettings.org_id == org_id))
    if b is None:
        return None
    return {"agency_name": b.agency_name, "client_name": b.client_name, "primary_color": b.primary_color,
            "logo_data_uri": b.logo_data_uri}


@router.get("/brand")
def get_brand(ctx: UserCtx = Depends(current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Brand settings for white-label PDFs."""
    return brand_dict(db, ctx.org_id) or {}


@router.put("/brand")
def put_brand(body: BrandIn, ctx: UserCtx = Depends(require_admin), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Update brand settings (Agency plan)."""
    require("branded_pdf", plan_for(db, ctx.org_id))
    if body.logo_data_uri and not body.logo_data_uri.startswith("data:image/"):
        raise HTTPException(422, "logo must be a data:image/... URI")
    b = db.scalar(select(BrandSettings).where(BrandSettings.org_id == ctx.org_id))
    if b is None:
        b = BrandSettings(org_id=ctx.org_id)
        db.add(b)
    for k, v in body.model_dump().items():
        setattr(b, k, v)
    db.flush()
    return brand_dict(db, ctx.org_id) or {}

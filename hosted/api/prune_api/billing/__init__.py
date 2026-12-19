"""Billing provider interface (spec 3): Paddle by default, Stripe behind the same interface."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

import httpx

from prune_api.settings import Settings


class WebhookError(Exception):
    """Bad signature or payload."""


@dataclass
class SubscriptionEvent:
    """A provider-neutral subscription change."""

    org_id: int | None
    plan: str
    status: str
    customer_id: str | None
    subscription_id: str | None
    current_period_end: datetime | None


class BillingProvider(Protocol):
    """What a billing provider implements."""

    name: str

    def checkout_url(self, org_id: int, plan: str, email: str, success_url: str) -> str:
        """Hosted checkout for ``plan``."""
        ...

    def parse_webhook(self, headers: dict[str, str], body: bytes) -> SubscriptionEvent | None:
        """Verify and parse a webhook; ``None`` for events that do not change a subscription."""
        ...


def _ts(v: Any) -> datetime | None:
    if not v:
        return None
    if isinstance(v, int | float):
        return datetime.fromtimestamp(v, UTC)
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None


class PaddleProvider:
    """Paddle Billing (merchant of record; works for a seller based in India)."""

    name = "paddle"

    def __init__(self, settings: Settings) -> None:
        self.s = settings
        self.prices = {"pro": settings.paddle_price_pro, "agency": settings.paddle_price_agency}
        base = "https://sandbox-api.paddle.com" if settings.paddle_environment == "sandbox" else "https://api.paddle.com"
        self.base = base

    def checkout_url(self, org_id: int, plan: str, email: str, success_url: str) -> str:
        """Create a transaction and return its checkout URL."""
        if not self.s.paddle_api_key:
            return f"{self.s.app_url}/settings/billing?test_checkout={plan}&org={org_id}"
        resp = httpx.post(f"{self.base}/transactions", timeout=30,
                          headers={"Authorization": f"Bearer {self.s.paddle_api_key}"},
                          json={"items": [{"price_id": self.prices[plan], "quantity": 1}],
                                "custom_data": {"org_id": org_id, "plan": plan},
                                "checkout": {"url": success_url}})
        resp.raise_for_status()
        return str(resp.json()["data"]["checkout"]["url"])

    def parse_webhook(self, headers: dict[str, str], body: bytes) -> SubscriptionEvent | None:
        """Verify ``Paddle-Signature: ts=..;h1=..`` (HMAC-SHA256 of ``ts:body``)."""
        sig = headers.get("paddle-signature", "")
        parts = dict(p.split("=", 1) for p in sig.split(";") if "=" in p)
        if "ts" not in parts or "h1" not in parts:
            raise WebhookError("missing Paddle-Signature")
        expected = hmac.new(self.s.paddle_webhook_secret.encode(), f"{parts['ts']}:".encode() + body,
                            hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, parts["h1"]):
            raise WebhookError("bad Paddle signature")
        if abs(time.time() - int(parts["ts"])) > 300:
            raise WebhookError("stale Paddle signature")
        event = json.loads(body)
        etype = event.get("event_type", "")
        if not etype.startswith("subscription."):
            return None
        data = event.get("data", {})
        custom = data.get("custom_data") or {}
        price = ((data.get("items") or [{}])[0].get("price") or {}).get("id")
        plan = custom.get("plan") or next((k for k, v in self.prices.items() if v == price), "free")
        status = data.get("status", "active")
        if etype == "subscription.canceled":
            status = "canceled"
        return SubscriptionEvent(org_id=int(custom["org_id"]) if custom.get("org_id") else None, plan=plan,
                                 status=status, customer_id=data.get("customer_id"), subscription_id=data.get("id"),
                                 current_period_end=_ts((data.get("current_billing_period") or {}).get("ends_at")))


class StripeProvider:
    """Stripe Billing, behind the same interface."""

    name = "stripe"

    def __init__(self, settings: Settings) -> None:
        self.s = settings
        self.prices = {"pro": settings.stripe_price_pro, "agency": settings.stripe_price_agency}

    def checkout_url(self, org_id: int, plan: str, email: str, success_url: str) -> str:
        """Create a Checkout Session."""
        if not self.s.stripe_api_key:
            return f"{self.s.app_url}/settings/billing?test_checkout={plan}&org={org_id}"
        resp = httpx.post("https://api.stripe.com/v1/checkout/sessions", timeout=30,
                          auth=(self.s.stripe_api_key, ""),
                          data={"mode": "subscription", "line_items[0][price]": self.prices[plan],
                                "line_items[0][quantity]": "1", "customer_email": email,
                                "success_url": success_url, "cancel_url": success_url,
                                "metadata[org_id]": str(org_id), "metadata[plan]": plan,
                                "subscription_data[metadata][org_id]": str(org_id),
                                "subscription_data[metadata][plan]": plan})
        resp.raise_for_status()
        return str(resp.json()["url"])

    def parse_webhook(self, headers: dict[str, str], body: bytes) -> SubscriptionEvent | None:
        """Verify ``Stripe-Signature: t=..,v1=..`` (HMAC-SHA256 of ``t.body``)."""
        sig = headers.get("stripe-signature", "")
        parts: dict[str, str] = {}
        for p in sig.split(","):
            if "=" in p:
                k, v = p.split("=", 1)
                parts.setdefault(k, v)
        if "t" not in parts or "v1" not in parts:
            raise WebhookError("missing Stripe-Signature")
        expected = hmac.new(self.s.stripe_webhook_secret.encode(), f"{parts['t']}.".encode() + body,
                            hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, parts["v1"]):
            raise WebhookError("bad Stripe signature")
        if abs(time.time() - int(parts["t"])) > 300:
            raise WebhookError("stale Stripe signature")
        event = json.loads(body)
        etype = event.get("type", "")
        if not etype.startswith("customer.subscription."):
            return None
        obj = event["data"]["object"]
        meta = obj.get("metadata") or {}
        status = "canceled" if etype.endswith("deleted") else obj.get("status", "active")
        return SubscriptionEvent(org_id=int(meta["org_id"]) if meta.get("org_id") else None,
                                 plan=meta.get("plan", "free"), status=status, customer_id=obj.get("customer"),
                                 subscription_id=obj.get("id"), current_period_end=_ts(obj.get("current_period_end")))


def get_provider(name: str, settings: Settings) -> BillingProvider:
    """Provider by name."""
    if name == "paddle":
        return PaddleProvider(settings)
    if name == "stripe":
        return StripeProvider(settings)
    raise KeyError(name)

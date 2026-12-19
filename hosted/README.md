# Prune hosted app (private)

- `api/` — FastAPI API, arq worker, SQLAlchemy models, Alembic migrations.
- `web/` — Next.js 14 app (Auth.js with GitHub and email magic links, Recharts).

## Local development

```bash
# API on SQLite, ingest inline (no Redis needed)
cd hosted/api
uv pip install -e ".[dev]"
alembic upgrade head
uvicorn prune_api.main:app --reload

# Web
cd hosted/web
cp .env.example .env.local     # same API_JWT_SECRET as the API
npm install && npm run dev
```

Tests: `pytest hosted/api/tests` (SQLite, no network; email, Slack and PDF rendering are faked).

Full stack with Postgres and Redis: `docker compose up` in this folder.

## Environment (API)

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | SQLAlchemy URL (`postgresql+psycopg://...` in production) |
| `REDIS_URL` | arq queue for ingest and the hourly alert job |
| `API_JWT_SECRET` | shared with the web app; signs user tokens and magic links |
| `APP_URL` | web app origin (CORS, links in emails) |
| `INGEST_INLINE` | `true` to aggregate OTLP in the request instead of the worker |
| `RESEND_API_KEY`, `EMAIL_FROM` | email alerts and sign-in links |
| `BILLING_PROVIDER` | `paddle` (default) or `stripe` |
| `PADDLE_API_KEY`, `PADDLE_WEBHOOK_SECRET`, `PADDLE_ENVIRONMENT`, `PADDLE_PRICE_PRO`, `PADDLE_PRICE_AGENCY` | Paddle Billing |
| `STRIPE_API_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_PRICE_PRO`, `STRIPE_PRICE_AGENCY` | Stripe |

Webhook URLs: `/v1/billing/webhook/paddle` and `/v1/billing/webhook/stripe`.

## Deploy

API and worker: `fly.toml` (Fly.io) or `render.yaml` (Render). Web: Vercel with root
`hosted/web`, or the `web/Dockerfile`.

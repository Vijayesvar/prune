# Build from the repository root:  docker build -f hosted/api/Dockerfile .
FROM python:3.12-slim

# WeasyPrint needs Pango for PDF reports.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY packages/prune_core /src/prune_core
COPY hosted/api /app
RUN pip install --no-cache-dir /src/prune_core ".[pdf,protobuf]"

RUN useradd --create-home prune
USER prune
ENV PYTHONUNBUFFERED=1 PORT=8000
EXPOSE 8000

# Migrations run on start; the worker image overrides the command (see docker-compose.yml).
CMD ["sh", "-c", "alembic upgrade head && uvicorn prune_api.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers"]

FROM node:24.22.1-alpine AS frontend-build
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM ghcr.io/astral-sh/uv:0.9.9 AS uv-bin

FROM python:3.11.10-slim
COPY --from=uv-bin /uv /usr/local/bin/uv
WORKDIR /app/backend
ENV UV_PYTHON_DOWNLOADS=never \
    UV_NO_CACHE=1 \
    PATH="/app/backend/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libportaudio2 && rm -rf /var/lib/apt/lists/*
# chair-mqtt is a uv path dependency (../chair, the Smart Chair git submodule).
COPY chair/pyproject.toml chair/MANIFEST.in /app/chair/
COPY chair/chair_mqtt /app/chair/chair_mqtt
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --locked --no-dev --extra vision --no-install-project
COPY backend/ ./
RUN uv sync --locked --no-dev --extra vision
RUN python -m backend.vision.model --download
COPY --from=frontend-build /web/dist /app/frontend/dist
RUN useradd --uid 10001 --create-home appuser && mkdir -p /app/data && chown appuser:appuser /app/data
USER appuser
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

# syntax=docker/dockerfile:1
FROM node:20-slim AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SWEEPARR_CONFIG_DIR=/config \
    SWEEPARR_STATIC_DIR=/app/frontend/dist \
    PUID=1000 \
    PGID=1000

RUN apt-get update \
    && apt-get install -y --no-install-recommends gosu tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY backend/pyproject.toml ./backend/pyproject.toml
COPY backend/sweeparr ./backend/sweeparr
RUN pip install --no-cache-dir ./backend
COPY --from=frontend /build/dist ./frontend/dist
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN sed -i 's/\r$//' /usr/local/bin/entrypoint.sh && chmod +x /usr/local/bin/entrypoint.sh

EXPOSE 7979
VOLUME /config

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:7979/api/v1/system/status', timeout=4).status == 200 else 1)"]

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["uvicorn", "sweeparr.main:create_app", "--factory", "--no-proxy-headers", "--host", "0.0.0.0", "--port", "7979"]

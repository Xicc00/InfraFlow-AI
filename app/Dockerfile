# InfraFlow AI — the app container: Python API + the web app, built from source. The data lives in the MySQL container
# (docker-compose.yml); without DATABASE_URL it falls back to a SQLite file on the /data volume.

# 1. The web app, built from web/src, so the server always runs the current code. If npm cannot reach its registry, the
#    bundle committed in infraflow/static is used instead (it is what a laptop install without Node.js runs).
FROM node:22-slim AS web
WORKDIR /src
COPY web/package.json web/build.mjs ./web/
COPY web/src ./web/src
COPY web/fonts ./web/fonts
COPY infraflow/static ./infraflow/static
RUN cp -r infraflow/static /tmp/committed && cd web \
    && ( (npm install --no-audit --no-fund --loglevel=error && node build.mjs) \
         || (rm -rf ../infraflow/static && cp -r /tmp/committed ../infraflow/static && echo "web build skipped: using the committed bundle") )

# 2. The server code (with the assistant's animations: original artwork, infraflow/pet/LICENSE.md)
FROM python:3.12-slim AS code
COPY infraflow /code/infraflow

# 3. The image that runs
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/data WEB_CONCURRENCY=2 \
    FORWARDED_ALLOW_IPS="127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"
# ↑ uvicorn trusts X-Forwarded-For only from these addresses (Caddy on the Docker network), so callers cannot fake their IP
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --from=code /code/infraflow ./infraflow
COPY --from=web /src/infraflow/static ./infraflow/static
RUN useradd --system --uid 10001 app && mkdir -p /data && chown app /data
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)" || exit 1
# infraflow/serve.py: WEB_CONCURRENCY worker processes (2). A worker that dies, stops answering, gets stuck (watchdog.py)
# or grows too big is replaced while the other serves; counters and cooldowns live in the database, or in Redis with
# REDIS_URL (docker compose --profile scale); the scheduled jobs run in one process only.
CMD ["python", "-m", "infraflow.serve"]

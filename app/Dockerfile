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

# 2. The server code. The assistant's dsh-pet artwork is licensed CC BY-NC-SA 4.0 (non-commercial): it goes into the image
#    only with PET_ART=1 (the course demo). deploy/update.sh sets PET_ART=0 whenever ASSISTANT_CHARACTER=simple.
FROM python:3.12-slim AS code
ARG PET_ART=1
COPY infraflow /code/infraflow
RUN if [ "$PET_ART" != "1" ]; then rm -f /code/infraflow/pet/*.mp4 /code/infraflow/pet/*.png /code/infraflow/pet/*.webp; fi

# 3. The image that runs
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/data \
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
# WEB_CONCURRENCY worker processes (default 1). With more than one, counters and cooldowns live in the database, or in
# Redis with REDIS_URL (docker compose --profile scale); the scheduled jobs still run in one process only.
CMD ["sh", "-c", "exec uvicorn infraflow.main:app --host 0.0.0.0 --port 8000 --proxy-headers --workers ${WEB_CONCURRENCY:-1}"]

# InfraFlow AI — the app container: Python API + the pre-built web app. The data lives in the MySQL container
# (docker-compose.yml); without DATABASE_URL it falls back to a SQLite file on the /data volume.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/data \
    FORWARDED_ALLOW_IPS="127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"
# ↑ uvicorn trusts X-Forwarded-For only from these addresses (Caddy on the Docker network), so callers cannot fake their IP
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY infraflow ./infraflow
RUN useradd --system --uid 10001 app && mkdir -p /data && chown app /data
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)" || exit 1
CMD ["uvicorn", "infraflow.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]

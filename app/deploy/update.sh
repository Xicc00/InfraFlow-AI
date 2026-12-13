#!/usr/bin/env bash
# Update InfraFlow AI to the newest version from GitHub and restart every part that should run, including HTTPS.
#   sudo bash /opt/infraflow/app/deploy/update.sh
# HTTPS_MODE in .env decides the HTTPS part (docs/DEPLOY.md §6). With HTTPS, Caddy listens on 80/443, sends HTTP to
# HTTPS, adds HSTS and forwards to the ONE app container (published only on 127.0.0.1:8080):
#   (empty)  → ip-cert if ./certs/fullchain.crt exists, otherwise HTTP only on port 80
#   ip-cert  → your own certificate (e.g. ZeroSSL for the IP): ./certs/fullchain.crt + ./certs/private.key
#   auto-ip  → Let's Encrypt certificate for PUBLIC_IP, renewed automatically
#   domain   → certificate for DOMAIN, renewed automatically; www.DOMAIN and the bare IP redirect to https://DOMAIN
# Database: MySQL 8.4 in its own container (passwords created in .env on the first run); an existing SQLite database moves
# into it on the first start. DATABASE_URL=mysql://… in .env → another MySQL server; DATABASE_URL=sqlite → stay on SQLite.
set -euo pipefail
DIR="${DIR:-/opt/infraflow}"
if [ "${1:-}" != "--pulled" ]; then
  git -C "$DIR" pull --ff-only
  # bash keeps running the copy of this script it started with — continue with the version just pulled instead,
  # so a new Caddyfile is never started by an old update.sh
  exec bash "$DIR/app/deploy/update.sh" --pulled
fi
cd "$DIR/app"
envval() { grep -E "^$1=" .env 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '"' | tr -d "'" || true; }
MODE="$(envval HTTPS_MODE)"
[ -z "$MODE" ] && [ -f certs/fullchain.crt ] && MODE=ip-cert
PROFILES=()
case "$MODE" in
  ip-cert)
    if [ ! -f certs/fullchain.crt ] || [ ! -f certs/private.key ]; then echo "Put fullchain.crt and private.key into $DIR/app/certs first."; exit 1; fi
    PUBLIC_IP="$(envval PUBLIC_IP)"
    if [ -z "$PUBLIC_IP" ]; then           # the address the certificate is for (browsers send no SNI for an IP)
      PUBLIC_IP="$(openssl x509 -in certs/fullchain.crt -noout -ext subjectAltName 2>/dev/null | grep -oE 'IP Address:[0-9a-fA-F.:]+' | head -1 | cut -d: -f2-)"
    fi
    if [ -z "$PUBLIC_IP" ]; then echo "Set PUBLIC_IP=<server ip> in .env first."; exit 1; fi
    export PUBLIC_IP CADDYFILE=Caddyfile.cert
    PROFILES+=(--profile https-cert) ;;
  auto-ip)
    if [ -z "$(envval PUBLIC_IP)" ]; then echo "Set PUBLIC_IP=<server ip> in .env first."; exit 1; fi
    export CADDYFILE=Caddyfile.ip
    PROFILES+=(--profile https-auto-ip) ;;
  domain)
    DOMAIN="$(envval DOMAIN | tr 'A-Z' 'a-z')"; DOMAIN="${DOMAIN#http://}"; DOMAIN="${DOMAIN#https://}"; DOMAIN="${DOMAIN%%/*}"
    if [ -z "$DOMAIN" ]; then echo "Set DOMAIN=<your domain> in .env first (e.g. DOMAIN=infraflow-ai.top)."; exit 1; fi
    resolve() { getent ahostsv4 "$1" 2>/dev/null | awk '{print $1; exit}' || true; }
    DNS_IP="$(resolve "$DOMAIN")"
    PUBLIC_IP="$(envval PUBLIC_IP)"; PUBLIC_IP="${PUBLIC_IP:-$DNS_IP}"
    if [ -z "$PUBLIC_IP" ]; then echo "$DOMAIN has no A record yet. Add one pointing to this server (or set PUBLIC_IP in .env) and try again."; exit 1; fi
    if [ -z "$DNS_IP" ]; then echo "Warning: $DOMAIN doesn't resolve yet — Caddy keeps retrying until the A record is visible."; fi
    if [ -n "$DNS_IP" ] && [ "$DNS_IP" != "$PUBLIC_IP" ]; then echo "Warning: $DOMAIN points to $DNS_IP, not $PUBLIC_IP — the certificate can't be issued until it points here."; fi
    WWW_HOST=""
    if [ "${DOMAIN#www.}" = "$DOMAIN" ] && [ "$(resolve "www.$DOMAIN")" = "$PUBLIC_IP" ]; then WWW_HOST="www.$DOMAIN"; fi
    export DOMAIN PUBLIC_IP WWW_HOST CADDYFILE=Caddyfile
    PROFILES+=(--profile https) ;;
  multi)
    # Several companies (TENANCY=multi): BASE_DOMAIN and *.BASE_DOMAIN point here; a certificate per company address
    DOMAIN="$(envval BASE_DOMAIN | tr 'A-Z' 'a-z')"
    if [ -z "$DOMAIN" ] || [ "$(envval TENANCY | tr 'A-Z' 'a-z')" != multi ]; then
      echo "HTTPS_MODE=multi needs TENANCY=multi and BASE_DOMAIN=<your domain> in .env (docs/DEPLOY.md \"Several companies\")."; exit 1
    fi
    export DOMAIN CADDYFILE=Caddyfile.multi
    PROFILES+=(--profile https) ;;
  ""|none|off) ;;
  *) echo "Unknown HTTPS_MODE=$MODE (use ip-cert, auto-ip, domain, multi or leave empty)"; exit 1 ;;
esac
# The assistant's dsh-pet artwork (CC BY-NC-SA 4.0, non-commercial) goes into the image only when it is used: the
# course demo. ASSISTANT_CHARACTER=simple — or no setting and DEMO_MODE=false — builds the image without it.
CHAR="$(envval ASSISTANT_CHARACTER | tr 'A-Z' 'a-z')"; DEMO="$(envval DEMO_MODE | tr 'A-Z' 'a-z')"
if [ "$CHAR" = simple ] || { [ -z "$CHAR" ] && [[ "$DEMO" =~ ^(false|0|no|off)$ ]]; }; then export PET_ART=0; else export PET_ART=1; fi
# Caddy owns ports 80/443; the app is reachable only from this machine (and from Caddy over the Docker network)
[ ${#PROFILES[@]} -gt 0 ] && export PORT=127.0.0.1:8080
# Database: passwords for the MySQL container, created once (random; the app reads them from .env, nobody types them)
for k in MYSQL_PASSWORD MYSQL_ROOT_PASSWORD; do
  if [ -z "$(envval "$k")" ]; then printf '\n%s=%s\n' "$k" "$(openssl rand -hex 24)" >> .env; echo "Created $k in .env (keep it secret)"; fi
done
DBURL="$(envval DATABASE_URL)"
if [ -z "$DBURL" ]; then
  DB_NOTE="MySQL 8.4 (container mysql)"
  MEM_MB="$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo 2>/dev/null || echo 0)"
  if [ "${MEM_MB:-0}" -gt 0 ] && [ "$MEM_MB" -lt 1800 ]; then echo "Note: ${MEM_MB} MB of memory — MySQL needs about 300 MB; consider a swap file (docs/DEPLOY.md)."; fi
elif [ "$DBURL" = sqlite ]; then DB_NOTE="SQLite file"; else DB_NOTE="MySQL at $(echo "$DBURL" | sed -E 's#^[a-z+]+://[^@]*@##')"; fi
# Redis for several workers (REDIS_URL pointing at the bundled container "redis"): start it with the app
RURL="$(envval REDIS_URL)"
if [[ "$RURL" == *"@redis:"* || "$RURL" == *"//redis:"* ]]; then
  PROFILES+=(--profile scale)
  if [ -z "$(envval REDIS_PASSWORD)" ]; then
    printf '\nREDIS_PASSWORD=%s\n' "$(openssl rand -hex 24)" >> .env
    echo "Created REDIS_PASSWORD in .env — put the same password in REDIS_URL=redis://:<password>@redis:6379/0 and run this again."; exit 1
  fi
fi
# Several companies with the MySQL container: the app creates one database per company (infraflow_t_<company>) and
# infraflow_control, so its MySQL account may create databases with that prefix — nothing else on the server.
if [ "$(envval TENANCY | tr 'A-Z' 'a-z')" = multi ] && [ -z "$DBURL" ]; then
  docker compose up -d --wait mysql
  docker compose exec -T mysql sh -c 'exec mysql -uroot -p"$MYSQL_ROOT_PASSWORD"' <<'SQL'
GRANT ALL PRIVILEGES ON `infraflow\_%`.* TO 'infraflow'@'%';
SQL
fi
docker compose "${PROFILES[@]}" up -d --build --force-recreate --remove-orphans   # also removes the old app-https container
docker compose "${PROFILES[@]}" ps
echo "HTTPS mode: ${MODE:-none}    Database: $DB_NOTE    Version: $(git -C "$DIR" log --oneline -1)"
[ -z "$DBURL" ] && echo "Older SQLite data moves into MySQL by itself on the first start (the file stays as a copy). Check: docker compose logs app | grep -i mysql"
[ "$MODE" = auto-ip ] && echo "First start: Caddy needs ~30 s to get the certificate. Check: docker compose logs caddy | grep -i certificate"
if [ "$MODE" = domain ]; then
  echo "Open https://$DOMAIN in ~30 s (Caddy is getting the certificate). Check: docker compose logs caddy | grep -i certificate"
  echo "Redirected to https://$DOMAIN: ${WWW_HOST:+$WWW_HOST, }http(s)://$PUBLIC_IP"
fi
[ "$MODE" = multi ] && echo "Sign-up: https://$DOMAIN   Companies: https://<company>.$DOMAIN (each gets its certificate on first visit)"
[ "$MODE" = ip-cert ] && echo "http://$PUBLIC_IP now redirects to https://$PUBLIC_IP (certificate validation files under /.well-known stay on HTTP)."
echo "In the browser press Ctrl+F5 once to load the new design."

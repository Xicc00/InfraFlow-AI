#!/usr/bin/env bash
# Update InfraFlow AI to the newest version from GitHub and restart every part that should run, including HTTPS.
#   sudo bash /opt/infraflow/app/deploy/update.sh
# HTTPS_MODE in .env decides the HTTPS part (docs/DEPLOY.md §6):
#   (empty)  → ip-cert if ./certs/fullchain.crt exists, otherwise HTTP only
#   ip-cert  → app-https serves your own certificate on 443 (e.g. ZeroSSL for the IP)
#   auto-ip  → Caddy + Let's Encrypt certificate for PUBLIC_IP, renewed automatically
#   domain   → Caddy + certificate for DOMAIN
set -euo pipefail
DIR="${DIR:-/opt/infraflow}"
git -C "$DIR" pull --ff-only
cd "$DIR/app"
envval() { grep -E "^$1=" .env 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '"' | tr -d "'" || true; }
MODE="$(envval HTTPS_MODE)"
[ -z "$MODE" ] && [ -f certs/fullchain.crt ] && MODE=ip-cert
PORT_SET="$(envval PORT)"
PROFILES=()
case "$MODE" in
  ip-cert)
    PROFILES+=(--profile https-ip)
    docker compose --profile https --profile https-auto-ip rm -sf caddy >/dev/null 2>&1 || true ;;
  auto-ip|domain)
    if [ "$MODE" = auto-ip ] && [ -z "$(envval PUBLIC_IP)" ]; then echo "Set PUBLIC_IP=<server ip> in .env first."; exit 1; fi
    if [ "$MODE" = domain ] && [ -z "$(envval DOMAIN)" ]; then echo "Set DOMAIN=<your domain> in .env first."; exit 1; fi
    case "$PORT_SET" in 127.0.0.1:*) ;; *) echo "Set PORT=127.0.0.1:8080 in .env first (Caddy needs ports 80 and 443)."; exit 1 ;; esac
    if [ "$MODE" = auto-ip ]; then export CADDYFILE=Caddyfile.ip; PROFILES+=(--profile https-auto-ip); else export CADDYFILE=Caddyfile; PROFILES+=(--profile https); fi
    docker compose --profile https-ip rm -sf app-https >/dev/null 2>&1 || true ;;
  ""|none|off) ;;
  *) echo "Unknown HTTPS_MODE=$MODE (use ip-cert, auto-ip, domain or leave empty)"; exit 1 ;;
esac
docker compose "${PROFILES[@]}" up -d --build --force-recreate
docker compose "${PROFILES[@]}" ps
echo "HTTPS mode: ${MODE:-none}    Version: $(git -C "$DIR" log --oneline -1)"
[ "$MODE" = auto-ip ] && echo "First start: Caddy needs ~30 s to get the certificate. Check: docker compose logs caddy | grep -i certificate"
echo "In the browser press Ctrl+F5 once to load the new design."

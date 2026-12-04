#!/usr/bin/env bash
# Update InfraFlow AI to the newest version from GitHub and restart every part that should run, including HTTPS.
#   sudo bash /opt/infraflow/app/deploy/update.sh
# HTTPS_MODE in .env decides the HTTPS part (docs/DEPLOY.md §6). With HTTPS, Caddy listens on 80/443, sends HTTP to
# HTTPS, adds HSTS and forwards to the ONE app container (published only on 127.0.0.1:8080):
#   (empty)  → ip-cert if ./certs/fullchain.crt exists, otherwise HTTP only on port 80
#   ip-cert  → your own certificate (e.g. ZeroSSL for the IP): ./certs/fullchain.crt + ./certs/private.key
#   auto-ip  → Let's Encrypt certificate for PUBLIC_IP, renewed automatically
#   domain   → certificate for DOMAIN, renewed automatically
set -euo pipefail
DIR="${DIR:-/opt/infraflow}"
git -C "$DIR" pull --ff-only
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
  auto-ip|domain)
    if [ "$MODE" = auto-ip ] && [ -z "$(envval PUBLIC_IP)" ]; then echo "Set PUBLIC_IP=<server ip> in .env first."; exit 1; fi
    if [ "$MODE" = domain ] && [ -z "$(envval DOMAIN)" ]; then echo "Set DOMAIN=<your domain> in .env first."; exit 1; fi
    if [ "$MODE" = auto-ip ]; then export CADDYFILE=Caddyfile.ip; PROFILES+=(--profile https-auto-ip); else export CADDYFILE=Caddyfile; PROFILES+=(--profile https); fi ;;
  ""|none|off) ;;
  *) echo "Unknown HTTPS_MODE=$MODE (use ip-cert, auto-ip, domain or leave empty)"; exit 1 ;;
esac
# Caddy owns ports 80/443; the app is reachable only from this machine (and from Caddy over the Docker network)
[ ${#PROFILES[@]} -gt 0 ] && export PORT=127.0.0.1:8080
docker compose "${PROFILES[@]}" up -d --build --force-recreate --remove-orphans   # also removes the old app-https container
docker compose "${PROFILES[@]}" ps
echo "HTTPS mode: ${MODE:-none}    Version: $(git -C "$DIR" log --oneline -1)"
[ "$MODE" = auto-ip ] && echo "First start: Caddy needs ~30 s to get the certificate. Check: docker compose logs caddy | grep -i certificate"
[ "$MODE" = ip-cert ] && echo "http://$PUBLIC_IP now redirects to https://$PUBLIC_IP (certificate validation files under /.well-known stay on HTTP)."
echo "In the browser press Ctrl+F5 once to load the new design."

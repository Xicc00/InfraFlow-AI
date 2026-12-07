#!/usr/bin/env bash
# Serve another app on this server under its own domain, through InfraFlow's Caddy (HTTPS certificate included).
#   sudo bash /opt/infraflow/app/deploy/add-site.sh flight-ai.top flightpulse-ai:8000
#   sudo bash /opt/infraflow/app/deploy/add-site.sh --reload        # after deleting a deploy/sites/*.caddy file
# The other app runs in Docker on the network "infraflow-sites" and publishes no port to the internet
# (deploy/sites/README.md). www.<domain> is added, and redirected to <domain>, when its A record points here.
set -euo pipefail
DIR="${DIR:-/opt/infraflow}"
cd "$DIR/app"
DC=(docker compose --profile https --profile https-auto-ip --profile https-cert)
envval() { grep -E "^$1=" .env 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '"' | tr -d "'" || true; }
resolve() { getent ahostsv4 "$1" 2>/dev/null | awk '{print $1; exit}' || true; }
reload() {   # check the whole configuration first, so a broken file never takes InfraFlow's site down
  if ! "${DC[@]}" exec -T caddy caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/tmp/caddy-validate.log 2>&1; then
    tail -5 /tmp/caddy-validate.log; return 1
  fi
  "${DC[@]}" exec -T caddy caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile
}

CADDY="$("${DC[@]}" ps -q caddy 2>/dev/null || true)"
if [ -z "$CADDY" ]; then echo "Caddy isn't running. Set HTTPS_MODE (e.g. domain) in .env and run deploy/update.sh first."; exit 1; fi
if ! docker inspect -f '{{json .NetworkSettings.Networks}}' "$CADDY" | grep -q '"infraflow-sites"' \
   || ! docker inspect -f '{{range .Mounts}}{{.Destination}} {{end}}' "$CADDY" | grep -q '/etc/caddy/sites'; then
  echo "Caddy still runs the older setup. Run: sudo bash $DIR/app/deploy/update.sh — then this script again."; exit 1
fi
if [ "${1:-}" = "--reload" ]; then reload && echo "Caddy reloaded."; exit; fi

DOMAIN="$(printf '%s' "${1:-}" | tr 'A-Z' 'a-z')"; DOMAIN="${DOMAIN#http://}"; DOMAIN="${DOMAIN#https://}"; DOMAIN="${DOMAIN%%/*}"; DOMAIN="${DOMAIN#www.}"
UPSTREAM="${2:-}"
if [ -z "$DOMAIN" ] || [ -z "$UPSTREAM" ]; then echo "Usage: add-site.sh <domain> <container>:<port>   (or: add-site.sh --reload)"; exit 1; fi
if ! printf '%s' "$DOMAIN" | grep -Eq '^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$'; then echo "Not a domain name: $DOMAIN"; exit 1; fi
if ! printf '%s' "$UPSTREAM" | grep -Eq '^[A-Za-z0-9_.-]+:[0-9]+$'; then echo "The app must be given as container:port, e.g. flightpulse-ai:8000"; exit 1; fi
MAIN="$(envval DOMAIN | tr 'A-Z' 'a-z')"
if [ "$DOMAIN" = "${MAIN#www.}" ]; then echo "$DOMAIN is InfraFlow's own domain."; exit 1; fi

SERVER_IP="$(envval PUBLIC_IP)"; [ -z "$SERVER_IP" ] && [ -n "$MAIN" ] && SERVER_IP="$(resolve "$MAIN")"
DNS_IP="$(resolve "$DOMAIN")"
if [ -z "$DNS_IP" ]; then
  echo "$DOMAIN doesn't resolve yet. Add its A record (→ ${SERVER_IP:-the server IP}), wait until 'nslookup $DOMAIN' shows it, then run this again."; exit 1
fi
if [ -n "$SERVER_IP" ] && [ "$DNS_IP" != "$SERVER_IP" ]; then
  echo "$DOMAIN points to $DNS_IP, but this server is $SERVER_IP. Fix the A record, then run this again."; exit 1
fi
SERVER_IP="${SERVER_IP:-$DNS_IP}"
HOSTS="$DOMAIN"; [ "$(resolve "www.$DOMAIN")" = "$SERVER_IP" ] && HOSTS="$DOMAIN, www.$DOMAIN"

if ! "${DC[@]}" exec -T caddy wget -q -O /dev/null -T 5 "http://$UPSTREAM/" 2>/dev/null; then
  echo "Note: Caddy can't reach $UPSTREAM yet — is that container running on the network infraflow-sites?"
fi

FILE="deploy/sites/$DOMAIN.caddy"
mkdir -p deploy/sites
[ -f "$FILE" ] && cp "$FILE" "$FILE.bak"
cat > "$FILE" <<SITE
# $DOMAIN → $UPSTREAM (written by deploy/add-site.sh on $(date +%F))
$HOSTS {
	@www host www.$DOMAIN
	redir @www https://$DOMAIN{uri} 308
	header ?Strict-Transport-Security "max-age=31536000"
	encode gzip
	reverse_proxy $UPSTREAM
}
SITE
chmod 644 "$FILE"
if ! reload; then
  echo "Caddy rejected the new site; nothing changed for the sites already running."
  if [ -f "$FILE.bak" ]; then mv "$FILE.bak" "$FILE"; else rm -f "$FILE"; fi
  reload >/dev/null 2>&1 || true; exit 1
fi
rm -f "$FILE.bak"
WWW_NOTE=""; [ "$HOSTS" != "$DOMAIN" ] && WWW_NOTE=" (www.$DOMAIN redirects there)"
echo "Added: https://$DOMAIN → $UPSTREAM$WWW_NOTE"
echo "Open https://$DOMAIN in ~30 s (Caddy is getting its certificate). Check: cd $DIR/app && docker compose logs caddy | grep -i '$DOMAIN'"

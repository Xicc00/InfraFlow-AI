#!/usr/bin/env bash
# Install or update FlightPulse AI (github.com/Xicc00/Flight_AI) on this server next to InfraFlow AI, at its own domain.
#   sudo bash /opt/infraflow/app/deploy/flight-ai.sh                  # https://flight-ai.top
#   sudo bash /opt/infraflow/app/deploy/flight-ai.sh another-domain.com
# It lives in /opt/flightpulse with its own containers, data volume and .env; InfraFlow's Caddy forwards the domain to it
# (deploy/add-site.sh). Limits so it can't slow InfraFlow down: 1 CPU, 768 MB of memory, uploads up to 10 MB, no port
# open to the internet. Run it again to update FlightPulse to the newest version on GitHub (data and .env stay).
set -euo pipefail
DOMAIN="${1:-flight-ai.top}"
FDIR="${FDIR:-/opt/flightpulse}"
REPO="${REPO:-https://github.com/Xicc00/Flight_AI.git}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if ! docker network inspect infraflow-sites >/dev/null 2>&1; then
  echo "Update InfraFlow first (it creates the shared network): sudo bash /opt/infraflow/app/deploy/update.sh"; exit 1
fi

if [ -d "$FDIR/.git" ]; then git -C "$FDIR" pull --ff-only; else git clone "$REPO" "$FDIR"; fi
cd "$FDIR"
grep -qx docker-compose.override.yml .git/info/exclude 2>/dev/null || echo docker-compose.override.yml >> .git/info/exclude

# Settings in /opt/flightpulse/.env (readable by root only). Values already there are kept.
touch .env && chmod 600 .env
envval() { grep -E "^$1=" .env 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '"' | tr -d "'" || true; }
setenv() { { grep -vE "^$1=" .env || true; printf '%s=%s\n' "$1" "$2"; } > .env.tmp && cat .env.tmp > .env && rm -f .env.tmp; }
setdefault() { [ -n "$(envval "$1")" ] || setenv "$1" "$2"; }
setdefault APP_ENV production
setdefault DEMO_LOGIN_ENABLED true        # one-click demo accounts for class demos; set false when it should be private
setdefault MAX_UPLOAD_MB 10
setdefault LLM_PROVIDER gemini
setdefault JWT_SECRET_KEY "$(openssl rand -hex 32)"
setenv PORT 127.0.0.1:8001                # only this machine; visitors come in through Caddy (HTTPS)
if [ -z "$(envval GEMINI_API_KEY)$(envval LLM_API_KEY)" ]; then
  if [ -t 0 ]; then
    read -rsp "Gemini API key for FlightPulse AI (typing stays hidden; Enter = none, answers are then rule-based): " KEY; echo
    if [ -n "$KEY" ]; then setenv GEMINI_API_KEY "$KEY"; echo "Key saved in $FDIR/.env."; fi
    unset KEY
  else
    echo "No Gemini key yet — put GEMINI_API_KEY=… into $FDIR/.env and run this script again."
  fi
fi

# This server only (not in the Flight_AI repository): join InfraFlow's network and stay within limits
cat > docker-compose.override.yml <<'YML'
# Written by InfraFlow AI's deploy/flight-ai.sh for this server.
services:
  flightpulse:
    networks: [default, sites]   # InfraFlow's Caddy reaches it as flightpulse-ai:8000
    cpus: 1.0                    # model training uses every core it gets: leave the rest to InfraFlow
    mem_limit: 768m
networks:
  sites:
    name: infraflow-sites
    external: true
YML

echo "Building and starting FlightPulse AI (the first build takes a few minutes)…"
docker compose up -d --build
OK=""
for _ in $(seq 1 60); do
  if curl -fsS -o /dev/null http://127.0.0.1:8001/api/health 2>/dev/null; then OK=1; break; fi
  sleep 2
done
if [ -z "$OK" ]; then echo "FlightPulse AI didn't answer in 2 minutes. Check: cd $FDIR && docker compose logs --tail 50"; exit 1; fi
echo "FlightPulse AI is running ($(git log --oneline -1))."
bash "$HERE/add-site.sh" "$DOMAIN" flightpulse-ai:8000 \
  || echo "When $DOMAIN points to this server, finish with: sudo bash $HERE/add-site.sh $DOMAIN flightpulse-ai:8000"

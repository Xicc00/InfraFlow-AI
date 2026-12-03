#!/usr/bin/env bash
# Update InfraFlow AI on the server to the newest version from GitHub and restart EVERY running part
# (including the HTTPS service when a certificate is installed).   sudo bash /opt/infraflow/app/deploy/update.sh
set -euo pipefail
DIR="${DIR:-/opt/infraflow}"
git -C "$DIR" pull --ff-only
cd "$DIR/app"
PROFILES=()
[ -f certs/fullchain.crt ] && PROFILES+=(--profile https-ip)
docker compose "${PROFILES[@]}" up -d --build --force-recreate
docker compose "${PROFILES[@]}" ps
echo "Now on version: $(git -C "$DIR" log --oneline -1)"
echo "In the browser press Ctrl+F5 once to load the new design."

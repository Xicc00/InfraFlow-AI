#!/usr/bin/env bash
# One-command install of InfraFlow AI on a fresh Ubuntu 22.04 / 24.04 server (e.g. Alibaba Cloud ECS, AWS, any VPS).
#   sudo bash setup-ubuntu.sh
# or directly from GitHub:
#   curl -fsSL https://raw.githubusercontent.com/Xicc00/InfraFlow-AI/main/app/deploy/setup-ubuntu.sh | sudo bash
set -euo pipefail
REPO="${REPO:-https://github.com/Xicc00/InfraFlow-AI.git}"
DIR="${DIR:-/opt/infraflow}"
[ "$(id -u)" -eq 0 ] || { echo "Please run as root (sudo)."; exit 1; }

echo "==> 1/4 Installing Docker and git"
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y ca-certificates curl git openssl
if ! command -v docker >/dev/null 2>&1; then
  apt-get install -y docker.io || curl -fsSL https://get.docker.com | sh
fi
if ! docker compose version >/dev/null 2>&1; then
  apt-get install -y docker-compose-v2 || apt-get install -y docker-compose-plugin || curl -fsSL https://get.docker.com | sh
fi
systemctl enable --now docker

echo "==> 2/4 Getting the code into $DIR"
if [ -d "$DIR/.git" ]; then git -C "$DIR" pull --ff-only; else git clone --depth 1 "$REPO" "$DIR"; fi
cd "$DIR/app"

echo "==> 3/4 Creating .env (only the first time)"
if [ ! -f .env ]; then
  cp .env.example .env
  sed -i "s/^SECRET_KEY=.*/SECRET_KEY=$(openssl rand -hex 32)/" .env
  printf '\nMYSQL_PASSWORD=%s\nMYSQL_ROOT_PASSWORD=%s\n' "$(openssl rand -hex 24)" "$(openssl rand -hex 24)" >> .env   # database logins, never shown
  echo "    Created $DIR/app/.env — add GEMINI_API_KEY (or ANTHROPIC_API_KEY) there, then run:"
  echo "    cd $DIR/app && docker compose up -d"
fi

echo "==> 4/4 Building and starting"
docker compose up -d --build
sleep 4
IP="$(curl -fs4 --max-time 4 https://ifconfig.me || hostname -I | awk '{print $1}')"
if curl -fs --max-time 5 "http://127.0.0.1:${PORT:-80}/api/health" >/dev/null 2>&1 || curl -fs --max-time 5 http://127.0.0.1/api/health >/dev/null 2>&1; then
  echo; echo "InfraFlow AI is running:  http://$IP"
else
  echo; echo "Started — if the page does not open, check: docker compose logs app"
fi
echo "Remember: open port 80 (and 443 for HTTPS) in the cloud security group."

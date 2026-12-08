#!/usr/bin/env bash
# Harden the Ubuntu server that runs InfraFlow AI (and any other site behind its Caddy). Opt-in and safe to re-run.
#   sudo bash /opt/infraflow/app/deploy/harden-ubuntu.sh            → dry run: shows what it would do, changes nothing
#   sudo bash /opt/infraflow/app/deploy/harden-ubuntu.sh --apply    → applies it
# What it does:
#   1. Firewall (ufw): deny incoming except SSH (the port sshd really listens on), 80 and 443. Outgoing stays open.
#   2. fail2ban: bans an address for 1 hour after 5 failed SSH logins in 10 minutes.
#   3. unattended-upgrades: security updates install by themselves every day.
#   4. Docker log rotation: at most 3 × 10 MB of logs per container (in /etc/docker/daemon.json, only if that file has no
#      log settings yet). Docker is NOT restarted — it applies after the next restart or reboot, so no site goes down now.
# It never touches the app, its .env, the database or Caddy. Note: Docker publishes ports past ufw; InfraFlow publishes
# only 80/443 (Caddy) and 127.0.0.1:8080, and MySQL no port at all — keep it that way for other containers too.
set -euo pipefail
APPLY=0
[ "${1:-}" = "--apply" ] && APPLY=1
[ "$(id -u)" -eq 0 ] || { echo "Please run as root (sudo)."; exit 1; }
command -v apt-get >/dev/null 2>&1 || { echo "This script is for Ubuntu/Debian."; exit 1; }

run() { if [ "$APPLY" = 1 ]; then echo "+ $*"; "$@"; else echo "  would run: $*"; fi; }
say() { echo; echo "==> $*"; }

# The SSH port(s) sshd really uses — never lock ourselves out
SSH_PORTS="$(sshd -T 2>/dev/null | awk '$1=="port"{print $2}' | sort -u | tr '\n' ' ' || true)"
if [ -z "${SSH_PORTS// }" ]; then
  SSH_PORTS="$(ss -ltnp 2>/dev/null | awk '/sshd/ {n=split($4,a,":"); print a[n]}' | sort -u | tr '\n' ' ' || true)"
fi
SSH_PORTS="${SSH_PORTS:-22}"
CLIENT="${SSH_CLIENT:-}"; CLIENT="${CLIENT%% *}"

[ "$APPLY" = 1 ] && echo "Applying the hardening." || echo "Dry run — nothing is changed. Run again with --apply to apply."
echo "SSH port(s): $SSH_PORTS ${CLIENT:+· you are connected from $CLIENT}"

if ! command -v ufw >/dev/null 2>&1 || ! command -v fail2ban-client >/dev/null 2>&1 || ! dpkg -s unattended-upgrades >/dev/null 2>&1; then
  export DEBIAN_FRONTEND=noninteractive
  run apt-get update -y
fi

say "1/4 Firewall (ufw): allow SSH ($SSH_PORTS), 80, 443; deny other incoming"
if ! command -v ufw >/dev/null 2>&1; then run apt-get install -y ufw; fi
for p in $SSH_PORTS; do run ufw allow "$p/tcp" comment "SSH"; done
run ufw allow 80/tcp comment "HTTP (Caddy)"
run ufw allow 443/tcp comment "HTTPS (Caddy)"
run ufw allow 443/udp comment "HTTP/3 (Caddy)"
run ufw default deny incoming
run ufw default allow outgoing
run ufw --force enable
[ "$APPLY" = 1 ] && ufw status verbose | sed 's/^/    /'

say "2/4 fail2ban for SSH"
if ! command -v fail2ban-client >/dev/null 2>&1; then run apt-get install -y fail2ban; fi
JAIL=/etc/fail2ban/jail.d/infraflow-sshd.local
if [ "$APPLY" = 1 ]; then
  mkdir -p /etc/fail2ban/jail.d
  cat > "$JAIL" <<EOF
# written by InfraFlow deploy/harden-ubuntu.sh
[sshd]
enabled = true
port = $(echo $SSH_PORTS | tr ' ' ',')
maxretry = 5
findtime = 10m
bantime = 1h
EOF
  echo "+ wrote $JAIL"
  systemctl enable --now fail2ban
  systemctl restart fail2ban
else
  echo "  would write $JAIL (sshd: 5 failures in 10 min → banned 1 h) and enable fail2ban"
fi

say "3/4 Automatic security updates (unattended-upgrades)"
if ! dpkg -s unattended-upgrades >/dev/null 2>&1; then run apt-get install -y unattended-upgrades; fi
AUTO=/etc/apt/apt.conf.d/20auto-upgrades
if [ "$APPLY" = 1 ]; then
  printf 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n' > "$AUTO"
  echo "+ wrote $AUTO"
else
  echo "  would write $AUTO (update lists and install security updates daily)"
fi

say "4/4 Docker log rotation"
DJ=/etc/docker/daemon.json
if [ -f "$DJ" ] && grep -q '"log-opts"\|"log-driver"' "$DJ"; then
  echo "  $DJ already has log settings — left as it is"
elif [ -f "$DJ" ] && [ -s "$DJ" ]; then
  echo "  $DJ exists with other settings — add this yourself: \"log-driver\": \"json-file\", \"log-opts\": {\"max-size\": \"10m\", \"max-file\": \"3\"}"
elif [ "$APPLY" = 1 ]; then
  mkdir -p /etc/docker
  printf '{\n  "log-driver": "json-file",\n  "log-opts": { "max-size": "10m", "max-file": "3" }\n}\n' > "$DJ"
  echo "+ wrote $DJ — applies after the next Docker restart or reboot (not restarted now, so the sites stay up)"
else
  echo "  would write $DJ (json-file logs, 3 × 10 MB per container)"
fi

echo
if [ "$APPLY" = 1 ]; then
  echo "Done. Keep the cloud security group in step: SSH ($SSH_PORTS), 80 and 443 only."
else
  echo "Nothing was changed. To apply: sudo bash $0 --apply"
fi

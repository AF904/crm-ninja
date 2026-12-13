#!/usr/bin/env bash
# CRM Ninja: set up or update on a fresh Ubuntu server (Amazon Lightsail).
# Run:  curl -fsSL https://raw.githubusercontent.com/AF904/crm-ninja/main/deploy/setup.sh | bash
set -euo pipefail
DIR="$HOME/crm-ninja"
say(){ printf '\n\033[1;33m=== %s ===\033[0m\n' "$1"; }

if ! command -v docker >/dev/null 2>&1; then
  say "Installing Docker (about 1 minute)"
  curl -fsSL https://get.docker.com | sudo sh
fi
if [ "$(free -m | awk '/Mem:/{print $2}')" -lt 3000 ] && [ ! -f /swapfile ]; then
  say "Adding 2 GB of swap"
  sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile >/dev/null && sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
fi

say "Getting the latest CRM Ninja"
if [ -d "$DIR/.git" ]; then git -C "$DIR" pull --ff-only; else git clone https://github.com/AF904/crm-ninja.git "$DIR"; fi
cd "$DIR"

if [ ! -f .env ]; then
  say "First-time setup"
  exec 3</dev/tty
  read -r -u 3 -p "Web address [crm.billerbolt.com]: " DOMAIN; DOMAIN=${DOMAIN:-crm.billerbolt.com}
  read -r -u 3 -p "Your email (for the HTTPS certificate and your login): " EMAIL
  read -r -u 3 -p "Owner username [adam]: " U; U=${U:-adam}
  read -r -u 3 -p "Owner full name [Adam Friedman]: " N; N=${N:-Adam Friedman}
  while true; do
    read -r -s -u 3 -p "Owner password (8+ characters): " P; echo
    [ ${#P} -ge 8 ] && break; echo "Too short, try again."
  done
  umask 077
  cat > .env <<ENV
CRM_DOMAIN=$DOMAIN
ACME_EMAIL=$EMAIL
DJANGO_SECRET_KEY=$(openssl rand -hex 32)
DB_PASSWORD=$(openssl rand -hex 16)
CRM_OWNER_USERNAME=$U
CRM_OWNER_NAME=$N
CRM_OWNER_EMAIL=$EMAIL
CRM_OWNER_PASSWORD=$P
ENV
  echo "Saved settings to $DIR/.env (only you can read it)."
fi
DOMAIN=$(grep '^CRM_DOMAIN=' .env | cut -d= -f2)

say "Building and starting (first time takes 3-5 minutes)"
sudo docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
# Restart Caddy so a changed deploy/Caddyfile takes effect. (A reload isn't enough: git replaces the file, and a
# container with a single-file mount keeps seeing the old copy until it restarts.) Takes a second or two.
sudo docker compose -f docker-compose.yml -f docker-compose.prod.yml restart caddy
sudo docker image prune -f >/dev/null || true

IP=$(curl -fsS https://checkip.amazonaws.com || echo "this server's IP")
DNS=$(getent hosts "$DOMAIN" | awk '{print $1}' | head -1 || true)
say "Done"
if [ "$DNS" = "$IP" ]; then
  echo "CRM Ninja is live at https://$DOMAIN"
else
  echo "Almost there: point $DOMAIN to $IP (an A record at your DNS host)."
  echo "Once that's in, https://$DOMAIN works within a few minutes (the certificate is automatic)."
fi
echo "To update later, run this same command again."

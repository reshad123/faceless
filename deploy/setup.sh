#!/usr/bin/env bash
# One-time VPS setup for Faceless Studio (Ubuntu / Debian).
#   sudo bash setup.sh studio.example.com
# Needs: a DNS A record for that name pointing at this server.
# Installs the app in /opt/faceless, runs it as a service on 127.0.0.1:7070,
# puts HTTPS + a login password in front of it, and auto-updates from GitHub.
# Safe to run again: it updates instead of reinstalling.
set -euo pipefail

DOMAIN="${1:-}"
[ -n "$DOMAIN" ] || { echo "Usage: sudo bash setup.sh your.domain.com"; exit 1; }
[ "$(id -u)" = 0 ] || { echo "Run as root (sudo)."; exit 1; }

APP=/opt/faceless
REPO="${FACELESS_REPO:-https://github.com/reshad123/faceless.git}"
ENVFILE=/etc/yaas.env

echo "==> Packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y git curl ca-certificates python3 python3-venv python3-pip ffmpeg fonts-dejavu

echo "==> Service user and code"
id yaas >/dev/null 2>&1 || useradd --system --create-home --shell /usr/sbin/nologin yaas
mkdir -p "$APP"; chown yaas:yaas "$APP"
if [ -d "$APP/.git" ]; then
  runuser -u yaas -- git -C "$APP" fetch -q origin main
  runuser -u yaas -- git -C "$APP" reset -q --hard origin/main
else
  runuser -u yaas -- git clone -q "$REPO" "$APP"
fi

echo "==> Python environment"
PYV=$(python3 -c 'import sys;print("%d%02d" % sys.version_info[:2])')
if [ ! -x "$APP/venv/bin/python" ]; then
  if [ "$PYV" -ge 313 ]; then
    # numpy<2 (pinned by moviepy 1.0.3) has no wheels for Python 3.13: use a standalone 3.12
    echo "System Python is new (3.13+); fetching Python 3.12 with uv"
    runuser -u yaas -- bash -c 'curl -LsSf https://astral.sh/uv/install.sh | sh'
    UV=/home/yaas/.local/bin/uv
    [ -x "$UV" ] || UV=$(runuser -u yaas -- bash -c 'echo $HOME')/.local/bin/uv
    runuser -u yaas -- "$UV" venv --python 3.12 "$APP/venv"
  else
    runuser -u yaas -- python3 -m venv "$APP/venv"
  fi
fi
if [ -x /home/yaas/.local/bin/uv ] && [ "$PYV" -ge 313 ]; then
  runuser -u yaas -- /home/yaas/.local/bin/uv pip install -q --python "$APP/venv/bin/python" -r "$APP/requirements.txt"
else
  runuser -u yaas -- "$APP/venv/bin/pip" install -q -r "$APP/requirements.txt"
fi

echo "==> Login password and settings"
if [ ! -f "$ENVFILE" ]; then
  PW="${STUDIO_PASSWORD:-}"
  if [ -z "$PW" ]; then
    read -r -s -p "Choose a login password for the studio (10+ characters): " PW; echo
  fi
  [ "${#PW}" -ge 10 ] || { echo "Password must be at least 10 characters."; exit 1; }
  ESC=${PW//\\/\\\\}; ESC=${ESC//\"/\\\"}
  ( umask 077
    cat > "$ENVFILE" <<ENV
STUDIO_PASSWORD="$ESC"
STUDIO_ALLOWED_HOSTS=$DOMAIN
STUDIO_HTTPS=1
STUDIO_NO_BROWSER=1
ENV
  )
else
  # keep the existing password, make sure this domain is allowed
  grep -q "^STUDIO_ALLOWED_HOSTS=.*\b$DOMAIN\b" "$ENVFILE" || \
    sed -i "s|^STUDIO_ALLOWED_HOSTS=\(.*\)|STUDIO_ALLOWED_HOSTS=\1,$DOMAIN|" "$ENVFILE"
  echo "(keeping the existing password in $ENVFILE)"
fi
chmod 600 "$ENVFILE"

echo "==> Service"
cat > /etc/systemd/system/yaas.service <<UNIT
[Unit]
Description=Faceless Studio (YAAS fork)
After=network-online.target
Wants=network-online.target

[Service]
User=yaas
WorkingDirectory=$APP
EnvironmentFile=$ENVFILE
ExecStart=$APP/venv/bin/python gui.py
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now yaas
systemctl restart yaas
sleep 4
CODE=$(curl -s -o /dev/null -w '%{http_code}' -H "Host: $DOMAIN" http://127.0.0.1:7070/login || true)
[ "$CODE" = "200" ] || { echo "App did not start (HTTP $CODE). Check: journalctl -u yaas -n 50"; exit 1; }
echo "App is running on 127.0.0.1:7070"

echo "==> HTTPS reverse proxy"
if command -v caddy >/dev/null 2>&1 && systemctl is-enabled caddy >/dev/null 2>&1; then
  if ! grep -q "^$DOMAIN" /etc/caddy/Caddyfile 2>/dev/null; then
    cat >> /etc/caddy/Caddyfile <<CADDY

$DOMAIN {
    reverse_proxy 127.0.0.1:7070 {
        flush_interval -1
    }
}
CADDY
  fi
  systemctl reload caddy
  echo "Added $DOMAIN to your existing Caddy."
elif command -v nginx >/dev/null 2>&1; then
  cat > /etc/nginx/sites-available/yaas.conf <<NGINX
server {
    listen 80;
    server_name $DOMAIN;
    client_max_body_size 200m;
    location / {
        proxy_pass http://127.0.0.1:7070;
        proxy_set_header Host \$host;
        proxy_set_header X-Forwarded-For \$remote_addr;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_http_version 1.1;
        proxy_buffering off;
        proxy_read_timeout 3600s;
    }
}
NGINX
  ln -sf /etc/nginx/sites-available/yaas.conf /etc/nginx/sites-enabled/yaas.conf
  nginx -t && systemctl reload nginx
  apt-get install -y certbot python3-certbot-nginx
  certbot --nginx -d "$DOMAIN" --non-interactive --agree-tos --register-unsafely-without-email --redirect
  echo "Added $DOMAIN to your existing nginx with a Let's Encrypt certificate."
else
  apt-get install -y debian-keyring debian-archive-keyring apt-transport-https gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor --yes -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' > /etc/apt/sources.list.d/caddy-stable.list
  apt-get update -y
  apt-get install -y caddy
  cat > /etc/caddy/Caddyfile <<CADDY
$DOMAIN {
    reverse_proxy 127.0.0.1:7070 {
        flush_interval -1
    }
}
CADDY
  systemctl enable --now caddy
  systemctl reload caddy
  echo "Installed Caddy (automatic HTTPS) for $DOMAIN."
fi

echo "==> Auto-update from GitHub (checks every 2 minutes, never during a render)"
chmod +x "$APP/deploy/update.sh"
echo "*/2 * * * * root $APP/deploy/update.sh >> /var/log/yaas-update.log 2>&1" > /etc/cron.d/yaas-update

echo
echo "Done. Open https://$DOMAIN and sign in with the password you chose."
echo "Logs: journalctl -u yaas -f      Update log: /var/log/yaas-update.log"

#!/usr/bin/env bash
# Rend Nieuwna accessible par http://nieuwna.local (sans :8502)
set -euo pipefail
NOM=nieuwna

echo "==> Paquets : nginx (proxy port 80) + avahi (nom .local sur le reseau local)"
sudo apt-get update -qq
sudo apt-get install -y -qq nginx avahi-daemon

echo "==> Nom du serveur : $NOM"
sudo hostnamectl set-hostname "$NOM"
if grep -q '^127.0.1.1' /etc/hosts; then
  sudo sed -i "s/^127.0.1.1.*/127.0.1.1 $NOM $NOM.local/" /etc/hosts
else
  echo "127.0.1.1 $NOM $NOM.local" | sudo tee -a /etc/hosts >/dev/null
fi
sudo systemctl restart avahi-daemon

echo "==> Nom Tailscale : $NOM (adresse http://$NOM depuis vos appareils Tailscale)"
sudo tailscale set --hostname="$NOM" 2>/dev/null || echo "   (a faire a la main dans la console Tailscale si besoin)"

echo "==> Proxy nginx : port 80 -> Nieuwna 8502"
sudo tee /etc/nginx/sites-available/nieuwna >/dev/null <<'NGX'
server {
    listen 80 default_server;
    listen [::]:80 default_server;
    server_name nieuwna.local nieuwna nieuwna.* _;
    client_max_body_size 100m;
    location / {
        proxy_pass http://127.0.0.1:8502;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_read_timeout 300s;
    }
}
NGX
sudo rm -f /etc/nginx/sites-enabled/default
sudo ln -sf /etc/nginx/sites-available/nieuwna /etc/nginx/sites-enabled/nieuwna
sudo nginx -t
sudo systemctl enable --now nginx
sudo systemctl reload nginx

if sudo ufw status | grep -q "Status: active"; then
  sudo ufw allow 80/tcp
fi

sleep 2
if curl -fsS -o /dev/null http://127.0.0.1/; then
  echo
  echo "=============================================="
  echo " OK :  http://nieuwna.local   (PC configure + reseau local)"
  echo "       http://nieuwna         (tous vos appareils Tailscale)"
  echo "=============================================="
else
  echo "nginx ne repond pas :"; sudo journalctl -u nginx -n 30 --no-pager; exit 1
fi

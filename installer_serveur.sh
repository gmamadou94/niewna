#!/usr/bin/env bash
# Installe ou met a jour Nieuwna sur le serveur Ubuntu (service systemd, port 8502).
# Usage sur le serveur : bash installer_serveur.sh /tmp/nieuwna.tar.gz
set -euo pipefail
ARCHIVE="${1:-/tmp/nieuwna.tar.gz}"
DEST=/opt/nieuwna
UTIL="$(whoami)"
PORT=8502

echo "==> Paquets systeme"
sudo apt-get update -qq
sudo apt-get install -y -qq python3 python3-venv python3-pip tar sqlite3 curl

echo "==> Arret du service s'il existe"
sudo systemctl stop nieuwna 2>/dev/null || true

echo "==> Copie du code dans $DEST (les donnees existantes sont conservees)"
sudo mkdir -p "$DEST"
sudo chown "$UTIL":"$UTIL" "$DEST"
TMP=$(mktemp -d)
tar -xzf "$ARCHIVE" -C "$TMP"
SRC="$TMP"; [ -d "$TMP/Nieuwna" ] && SRC="$TMP/Nieuwna"
if [ -f "$DEST/donnees/nieuwna.db" ]; then
  rm -rf "$SRC/donnees"            # ne jamais ecraser la base deja en service
fi
cp -a "$SRC"/. "$DEST"/
rm -rf "$TMP"
mkdir -p "$DEST/donnees" "$DEST/logs"

echo "==> Environnement Python"
[ -x "$DEST/.venv/bin/python" ] || python3 -m venv "$DEST/.venv"
"$DEST/.venv/bin/pip" install --upgrade pip -q
"$DEST/.venv/bin/pip" install -q -r "$DEST/requirements.txt" -r "$DEST/requirements-web.txt"

echo "==> Service systemd"
sudo tee /etc/systemd/system/nieuwna.service >/dev/null <<UNIT
[Unit]
Description=Nieuwna - presences et pointage RH
After=network-online.target tailscaled.service
Wants=network-online.target

[Service]
User=$UTIL
WorkingDirectory=$DEST
Environment=NIEUWNA_DONNEES=$DEST/donnees
Environment=PYTHONUNBUFFERED=1
ExecStart=$DEST/.venv/bin/python -m serveur --port $PORT --hote 0.0.0.0
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
UNIT
sudo systemctl daemon-reload
sudo systemctl enable --now nieuwna

echo "==> Pare-feu : port $PORT ouvert seulement via Tailscale"
if sudo ufw status | grep -q "Status: active"; then
  sudo ufw allow in on tailscale0 to any port $PORT proto tcp
fi

echo "==> Sauvegarde quotidienne de la base (02:30, 14 jours gardes)"
( crontab -l 2>/dev/null | grep -v nieuwna_backup ; \
  echo "30 2 * * * mkdir -p $DEST/sauvegardes && sqlite3 $DEST/donnees/nieuwna.db \".backup '$DEST/sauvegardes/nieuwna_\$(date +\\%F).db'\" 2>/dev/null || cp $DEST/donnees/nieuwna.db $DEST/sauvegardes/nieuwna_\$(date +\\%F).db; find $DEST/sauvegardes -name 'nieuwna_*.db' -mtime +14 -delete # nieuwna_backup" ) | crontab -

sleep 4
if systemctl is-active --quiet nieuwna && curl -fsS -o /dev/null "http://127.0.0.1:$PORT/"; then
  IP=$(tailscale ip -4 2>/dev/null | head -1)
  echo
  echo "=============================================="
  echo " Nieuwna est en ligne :  http://${IP:-IP-TAILSCALE}:$PORT"
  echo " Journal : journalctl -u nieuwna -f"
  echo "=============================================="
else
  echo "Le service ne repond pas. Derniers messages :"
  sudo journalctl -u nieuwna -n 40 --no-pager
  exit 1
fi

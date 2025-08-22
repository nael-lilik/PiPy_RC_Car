#!/usr/bin/env bash
set -euo pipefail
SERVICE=rc_brain
SERVICE_FILE="$(pwd)/system/rc_brain.service"
if [ ! -f "$SERVICE_FILE" ]; then
  echo "service file not found: $SERVICE_FILE" >&2
  exit 1
fi
sudo cp "$SERVICE_FILE" /etc/systemd/system/$SERVICE.service
if [ -f system/rc_brain.env ]; then
  sudo cp system/rc_brain.env /etc/default/rc_brain
fi
if [ -f system/rc_brain.logrotate ]; then
  sudo cp system/rc_brain.logrotate /etc/logrotate.d/rc_brain
fi
# if a mag calibration file exists in project root, install it to /etc/rc_brain
if [ -f "$(pwd)/mag_cal.json" ]; then
  sudo mkdir -p /etc/rc_brain
  sudo cp "$(pwd)/mag_cal.json" /etc/rc_brain/mag_cal.json
  sudo chown root:root /etc/rc_brain/mag_cal.json
  sudo chmod 0644 /etc/rc_brain/mag_cal.json
  echo "installed mag calibration to /etc/rc_brain/mag_cal.json"
fi
sudo systemctl daemon-reload
sudo systemctl enable --now $SERVICE.service
sudo systemctl status $SERVICE.service --no-pager

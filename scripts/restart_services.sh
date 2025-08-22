#!/usr/bin/env bash
set -euo pipefail

# Restart systemd services shipped in the project `system/` directory.
# Usage:
#   sudo scripts/restart_services.sh          # restart all services found under system/
#   sudo scripts/restart_services.sh rc_brain # restart named services (without .service)
#
# The script runs `systemctl daemon-reload` first, then restarts each service and shows status.

SYS_DIR="$(cd "$(dirname "$0")/.." && pwd)/system"
if [ ! -d "$SYS_DIR" ]; then
  echo "system directory not found: $SYS_DIR" >&2
  exit 1
fi

if [ "$#" -eq 0 ]; then
  # find all .service files in system/
  mapfile -t services < <(find "$SYS_DIR" -maxdepth 1 -name '*.service' -printf '%f\n' | sort)
else
  # accept service names (with or without .service)
  services=()
  for a in "$@"; do
    if [[ "$a" == *.service ]]; then
      services+=("$a")
    else
      services+=("$a.service")
    fi
  done
fi

if [ ${#services[@]} -eq 0 ]; then
  echo "no services found to restart" >&2
  exit 0
fi

echo "Reloading systemd daemon..."
sudo systemctl daemon-reload

for svc in "${services[@]}"; do
  echo "Restarting $svc..."
  sudo systemctl restart "$svc" || { echo "failed to restart $svc" >&2; sudo systemctl status "$svc" --no-pager; }
  echo "Status for $svc:";
  sudo systemctl status "$svc" --no-pager
done

echo "All done."

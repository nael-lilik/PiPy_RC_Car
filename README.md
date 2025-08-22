# PiPy RC Car - RC Brain and Dashboard

This repository contains the Raspberry Pi "brain" for an RC car (sensor readers, mission planner, websocket telemetry) and a browser-based dashboard (Leaflet map, mission editor, telemetry HUD).

To create a GitHub repository and push this project:

1. Install git and GitHub CLI (optional):

   sudo apt update
   sudo apt install git
   sudo apt install gh   # optional, for creating repo from CLI

2. Initialize and push:

   git init
   git add .
   git commit -m "Initial commit"
   gh repo create <owner>/<repo-name> --public --source=. --push

If you don't use `gh`, create a repo on github.com and then:

   git remote add origin https://github.com/<owner>/<repo>.git
   git branch -M main
   git push -u origin main
RC Brain for ESP32 RC Car

This repo contains a minimal "RC Brain" service for Raspberry Pi 3 to act as
the autonomy and telemetry hub for an ESP32-based RC car. It provides:

- A WebSocket server (port 8765) for ESP32 and dashboard browser clients.
- A sensor reader module that attempts to read GPS (serial) and GY-87 (I2C)
  sensors with safe fallbacks to simulated data if hardware isn't present.
- A minimal web dashboard in `web/` that connects to the WebSocket and
  displays telemetry (placeholder map).

Quick start (on the Pi):

1. Install OS packages and Python deps (some may already be installed):

```bash
sudo apt update
sudo apt install -y python3-pip i2c-tools gpsd gpsd-clients
sudo pip3 install -r requirements.txt --break-system-packages
```

2. Enable I2C if you use GY-87:

```bash
sudo raspi-config
# Interface Options -> I2C -> enable
```

3. Run the brain:

```bash
python3 src/rc_brain.py
```

4. Open the dashboard in a browser (replace <pi-ip>):

http://<pi-ip>:8000/web/index.html

Notes:
- The code uses simulated sensor values if hardware is not available. Use
  the `--hw` flag to force hardware mode (will try to open serial/I2C).
- This is an initial scaffold for mission planning, telemetry and WebSocket
  communication. Navigation loops and PID controllers are left as next steps.

Hardware setup and GPS configuration
- For step-by-step instructions to wire and configure a GY-GPS6MV2 module
  (gpsd, PPS, serial port setup) see `docs/gps_setup.md`.

Installing as a system service
- A convenient Makefile and install script are provided to install the
  `rc_brain` systemd service. This runs the brain with the `--hw` flag.

To install and start the service:

```bash
make install-service
# or
./scripts/install_service.sh
```

To stop or remove the service:

```bash
make stop
make uninstall-service
```

# GY-GPS6MV2 setup on Raspberry Pi

This document shows how to wire and configure the GY-GPS6MV2 GPS module on a Raspberry Pi and how to configure `gpsd` and optional PPS kernel support.

## Wiring (recommended)
- GY-GPS6MV2 VCC -> Raspberry Pi 5V (physical pin 2 or 4)
- GY-GPS6MV2 GND -> Raspberry Pi GND (physical pin 6 or any GND)
- GY-GPS6MV2 TX -> Raspberry Pi RXD (GPIO15 / BCM15 / physical pin 10)
- GY-GPS6MV2 RX -> Raspberry Pi TXD (GPIO14 / BCM14 / physical pin 8)
- (Optional) GY-GPS6MV2 PPS -> Raspberry Pi GPIO18 (BCM18 / physical pin 12)

### ASCII wiring diagram (Pi 40-pin header)

```
	(GPS) GY-GPS6MV2      Raspberry Pi (40-pin header)
	-----------------     -----------------------
	VCC   -------------+  5V     (PIN 2)  o  o  (PIN 1)  3V3
	GND   -------------+  GND    (PIN 6)  o  o  (PIN 2)  5V
	TX    -------------+  GPIO15 (PIN10) o  o  (PIN 9)  GND
	RX    -------------+  GPIO14 (PIN8)  o  o  (PIN 7)  GPIO4
	(PPS) -------------+  GPIO18 (PIN12) o  o  (PIN11) GPIO17

	Note: cross TX/RX: GPS TX -> Pi RX (PIN10), GPS RX -> Pi TX (PIN8).
```

> Check your specific module variant: many GY‑GPS6MV2 boards include a regulator and output 3.3V TTL on TX/RX when powered from 5V, but verify with a multimeter or vendor docs. If TX is 5V, use a level shifter.

## Enable Serial UART (no login shell)
1. Run raspi-config:

```bash
sudo raspi-config
# Interfacing Options -> Serial
# When asked "Would you like a login shell to be accessible over serial?" -> <No>
# When asked "Would you like the serial port hardware to be enabled?" -> <Yes>
```

2. Reboot:

```bash
sudo reboot
```

3. Confirm device path (after reboot):

```bash
ls -l /dev/serial0 /dev/ttyAMA0 /dev/ttyS0 /dev/ttyUSB*
```

`/dev/serial0` is the recommended portable name and maps to the Pi's primary UART.

## Install gpsd and test

```bash
sudo apt update
sudo apt install -y gpsd gpsd-clients
sudo systemctl stop gpsd.socket
sudo gpsd /dev/serial0 -F /var/run/gpsd.sock
# In another terminal, check NMEA output
cgps -s
```

If `cgps` shows a valid fix and satellites, `gpsd` is working.

## Optional: enable PPS kernel support (for precise timing)

1. Add DTO overlay to `/boot/config.txt` (example uses BCM18):

```bash
sudo sed -i "$ a dtoverlay=pps-gpio,gpiopin=18" /boot/config.txt
sudo reboot
```

2. Install pps-tools and verify:

```bash
sudo apt install -y pps-tools
sudo modprobe pps_gpio
cat /sys/class/pps/pps0/ around
# Use `ppstest /dev/pps0` to see PPS events
```

3. Configure `gpsd` to use PPS (edit /etc/default/gpsd and add /dev/pps0 to DEVICES) and restart.

## Notes for `src/sensors.py`
- Default code uses `/dev/serial0`. If you use a USB serial adapter change the path to `/dev/ttyUSB0`.
- Start `src/rc_brain.py --hw` to force hardware mode. The code will still fall back to simulation if initialization fails.

## Troubleshooting
- If you see no NMEA sentences, check wiring and baud (default 9600).
- Ensure no other service (getty) is using the serial port. `raspi-config` step above disables the login shell.
- If GPS outputs but `src/sensors.py` still returns None for lat/lon, run `cat /dev/serial0` and inspect raw NMEA sentences to confirm GGA/RMC/VTG presence.

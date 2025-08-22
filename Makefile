SERVICE=rc_brain
SERVICE_FILE=system/rc_brain.service
PYTHON=python3

.PHONY: install-service uninstall-service start stop status

install-service:
	sudo cp $(SERVICE_FILE) /etc/systemd/system/$(SERVICE).service
	# install environment template if present
	if [ -f system/rc_brain.env ]; then sudo cp system/rc_brain.env /etc/default/rc_brain; fi
	# install logrotate config if present
	if [ -f system/rc_brain.logrotate ]; then sudo cp system/rc_brain.logrotate /etc/logrotate.d/rc_brain; fi
	sudo systemctl daemon-reload
	sudo systemctl enable --now $(SERVICE).service
	@echo "Service $(SERVICE) installed and started. Use 'make status' to check."

uninstall-service:
	sudo systemctl disable --now $(SERVICE).service || true
	sudo rm -f /etc/systemd/system/$(SERVICE).service
	sudo systemctl daemon-reload
	@echo "Service $(SERVICE) removed."

start:
	sudo systemctl start $(SERVICE).service

stop:
	sudo systemctl stop $(SERVICE).service

status:
	sudo systemctl status $(SERVICE).service --no-pager

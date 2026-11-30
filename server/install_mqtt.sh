#!/bin/bash
# Installs the server pieces that run outside the checkout, then restarts the MQTT services and On Air.
# Run as root after changing mqtt_guard.py, mqtt_auth.py, export_mqtt_clients.py, mqtt_report.py or any unit file.
#   - root-owned copies of the guard, the checker module it imports, the client export and the daily report
#   - the cron jobs: client export every minute, MQTT setup report at noon
#   - the systemd units (ncmesh-api is installed and enabled but not restarted: restart it yourself after a pull)
# mosquitto itself is never restarted here.
set -e
cd "$(dirname "$0")"
install -d -m 755 /usr/local/lib/ncmesh
install -o root -g root -m 644 mqtt_guard.py mqtt_auth.py /usr/local/lib/ncmesh/
install -o root -g root -m 755 export_mqtt_clients.py /usr/local/bin/ncmesh_export_mqtt_clients.py
install -o root -g root -m 755 mqtt_report.py /usr/local/lib/ncmesh/
# who is connected to the broker, for the admin page (root: mosquitto's log is root-only)
printf '%s\n' '# ncmesh.net: MQTT clients for the admin page (server/export_mqtt_clients.py)' \
  '* * * * * root /usr/local/bin/ncmesh_export_mqtt_clients.py' > /etc/cron.d/ncmesh-mqtt-clients
# daily setup report in Discord #mqtt (root: the Discord token is root-only)
printf '%s\n' '# ncmesh.net: daily MQTT setup report to Discord #mqtt (server/mqtt_report.py)' \
  '0 12 * * * root /usr/local/lib/ncmesh/mqtt_report.py --post' > /etc/cron.d/ncmesh-mqtt-report
install -o root -g root -m 644 ncmesh-api.service ncmesh-mqtt-auth.service ncmesh-mqtt-guard.service ncmesh-onair.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable -q ncmesh-api ncmesh-mqtt-auth ncmesh-mqtt-guard ncmesh-onair
systemctl restart ncmesh-mqtt-auth ncmesh-mqtt-guard ncmesh-onair

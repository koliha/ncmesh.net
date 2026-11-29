#!/bin/bash
# Install the MQTT checker's root pieces from this checkout (run as root after changing mqtt_guard.py, mqtt_auth.py,
# export_mqtt_clients.py, mqtt_report.py or the units; ncmesh-onair runs from the checkout but its unit is installed here): root-owned copies for the guard and the minute export, the units, restart.
set -e
cd "$(dirname "$0")"
install -d -m 755 /usr/local/lib/ncmesh
install -o root -g root -m 644 mqtt_guard.py mqtt_auth.py /usr/local/lib/ncmesh/
install -o root -g root -m 755 export_mqtt_clients.py /usr/local/bin/ncmesh_export_mqtt_clients.py
install -o root -g root -m 755 mqtt_report.py /usr/local/lib/ncmesh/
# daily setup report in Discord #mqtt (root: the Discord token is root-only)
printf '%s\n' '# ncmesh.net: daily MQTT setup report to Discord #mqtt (server/mqtt_report.py)' \
  '0 12 * * * root /usr/local/lib/ncmesh/mqtt_report.py --post' > /etc/cron.d/ncmesh-mqtt-report
install -o root -g root -m 644 ncmesh-mqtt-auth.service ncmesh-mqtt-guard.service ncmesh-onair.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable -q ncmesh-mqtt-auth ncmesh-mqtt-guard ncmesh-onair
systemctl restart ncmesh-mqtt-auth ncmesh-mqtt-guard ncmesh-onair

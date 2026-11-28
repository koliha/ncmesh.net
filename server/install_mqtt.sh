#!/bin/bash
# Install the MQTT checker's root pieces from this checkout (run as root after changing mqtt_guard.py, mqtt_auth.py,
# export_mqtt_clients.py or the units): root-owned copies for the guard and the minute export, the units, restart.
set -e
cd "$(dirname "$0")"
install -d -m 755 /usr/local/lib/ncmesh
install -o root -g root -m 644 mqtt_guard.py mqtt_auth.py /usr/local/lib/ncmesh/
install -o root -g root -m 755 export_mqtt_clients.py /usr/local/bin/ncmesh_export_mqtt_clients.py
install -o root -g root -m 644 ncmesh-mqtt-auth.service ncmesh-mqtt-guard.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable -q ncmesh-mqtt-auth ncmesh-mqtt-guard
systemctl restart ncmesh-mqtt-auth ncmesh-mqtt-guard

#!/bin/bash
# Publish the MQTT ban list for the status page (run by root from cron; the ACL file is root-only).
# Radios: "topic deny msh/US/2/.../!nodeid" lines in the mosquitto ACL. Bridges: count of IPs in MQTT_BRIDGE_BLOCK.
out=/var/lib/ncmesh/bans.json
radios=$(grep -oE '^topic deny msh/US/[^ ]*/(![0-9a-f]{8})$' /etc/mosquitto/mosquitto_acls 2>/dev/null | grep -oE '![0-9a-f]{8}$' | sort -u)
bridges=$(iptables -S MQTT_BRIDGE_BLOCK 2>/dev/null | grep -c -- '-j DROP')
python3 - "$out" "$bridges" $radios <<'PY'
import json, sys, time, os
out, bridges, radios = sys.argv[1], int(sys.argv[2] or 0), sys.argv[3:]
tmp = out + '.tmp'
json.dump({'updated': int(time.time()), 'radios': radios, 'bridges': bridges}, open(tmp, 'w'))
os.chmod(tmp, 0o644); os.replace(tmp, out)
PY

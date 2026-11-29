#!/usr/bin/env python3
"""Who is connected to our MQTT broker right now, for the admin page's Online tab (run by root every minute; installed
as /usr/local/bin/ncmesh_export_mqtt_clients.py, /etc/cron.d/ncmesh-mqtt-clients).

The established connections to :1883 come from /proc/net/tcp; mosquitto's log (root-only) says which client id each
address:port connected as ("New client connected from 1.2.3.4:5678 as MeshtasticAndroidMqttProxy-!542f8ef4-...").
Writes /var/lib/ncmesh/mqtt_clients.json: [{ip, port, client, since}]. Loopback (this server's own clients) is left out."""
import ipaddress, json, os, re, socket, tempfile, time

LOG, LOG1 = '/var/log/mosquitto/mosquitto.log', '/var/log/mosquitto/mosquitto.log.1'
OUT = '/var/lib/ncmesh/mqtt_clients.json'
CONNECT = re.compile(r'^(\d+): New client connected from \[?([0-9a-fA-F.:]+?)\]?:(\d+) as (\S+) \(')

def conns():
    out = []
    for f, fam in (('/proc/net/tcp', socket.AF_INET), ('/proc/net/tcp6', socket.AF_INET6)):
        try: lines = open(f).readlines()[1:]
        except OSError: continue
        for line in lines:
            x = line.split()
            if not x[1].endswith(':075B') or x[3] != '01': continue
            h, p = x[2].split(':')
            raw = bytes.fromhex(h)
            if fam == socket.AF_INET: ip = socket.inet_ntop(fam, raw[::-1])
            else: ip = socket.inet_ntop(fam, b''.join(raw[i:i + 4][::-1] for i in range(0, 16, 4)))
            a = ipaddress.ip_address(ip)
            if getattr(a, 'ipv4_mapped', None): a = a.ipv4_mapped
            if a.is_loopback: continue
            out.append((str(a), int(p, 16)))
    return out

def who(wanted):
    found = {}
    for f in (LOG, LOG1):
        try:
            with open(f, errors='replace') as fh:
                for line in fh:
                    m = CONNECT.match(line)
                    if m:
                        key = (m.group(2), int(m.group(3)))
                        if key in wanted: found[key] = (m.group(4)[:120], int(m.group(1)))
        except OSError:
            continue
        if len(found) == len(wanted): break
    return found

def main():
    now = conns()
    names = who(set(now))
    rows = [{'ip': ip, 'port': port, 'client': names.get((ip, port), (None, None))[0], 'since': names.get((ip, port), (None, None))[1]}
            for ip, port in now]
    # root writes in a folder the ncmesh account owns: a new file of our own (mkstemp never opens an existing path, so a
    # planted symlink can't redirect the write), then a rename, which replaces a link rather than following it
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(OUT), prefix='.mqtt_clients.', suffix='.tmp')
    try:
        os.fchmod(fd, 0o644)
        with os.fdopen(fd, 'w') as f: json.dump({'updated': int(time.time()), 'clients': rows}, f)
        os.replace(tmp, OUT)
    except BaseException:
        try: os.unlink(tmp)
        except OSError: pass
        raise

if __name__ == '__main__':
    main()

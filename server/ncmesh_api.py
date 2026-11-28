#!/usr/bin/env python3
"""NC Mesh data service.

Listens to our MQTT server (msh/US/#) as an ordinary client, decodes what it
can with the public default key, and keeps a small SQLite database:
  nodes     latest name, hardware, role and position per node (no history)
  messages  broadcast text on LongFast and NCMesh, kept 30 days
  hourly    packet counts for the status page, kept 8 days
and answers JSON at /api/... on 127.0.0.1 for nginx.

Everything stored came over the air in the open. Message text is stored as
text and must only ever be rendered as text.
"""
import collections, json, os, re, sqlite3, struct, subprocess, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import paho.mqtt.client as mqtt
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from meshtastic.protobuf import config_pb2, mesh_pb2, mqtt_pb2, portnums_pb2, telemetry_pb2

DB = os.environ.get('NCMESH_DB', '/var/lib/ncmesh/ncmesh.db')
BANS = os.environ.get('NCMESH_BANS', '/var/lib/ncmesh/bans.json')
LISTEN = ('127.0.0.1', int(os.environ.get('NCMESH_PORT', '8088')))
BROKER = os.environ.get('NCMESH_BROKER', '127.0.0.1')
CHANNELS = ('LongFast', 'NCMesh')            # message history is kept for these only
MSG_DAYS, NODE_DAYS = 30, 30
BROADCAST = 0xFFFFFFFF
KEY = bytes.fromhex('d4f1bb3a20290759f0bcffabcf4e6901')   # Meshtastic default key ("AQ==")
P = portnums_pb2.PortNum
ROLE = config_pb2.Config.DeviceConfig.Role
ROUTERS = {'ROUTER', 'ROUTER_LATE', 'REPEATER', 'ROUTER_CLIENT'}

SCHEMA = '''
create table if not exists nodes(
  id integer primary key, long_name text, short_name text, hw text, role text, fw text,
  lat real, lon real, alt integer, precision integer, pos_time integer,
  batt integer, volt real, chutil real, airutil real, uptime integer, telem_time integer,
  first_heard integer, last_heard integer, gateway_time integer, map_time integer, local_nodes integer);
create index if not exists nodes_last on nodes(last_heard);
create table if not exists messages(
  id integer primary key autoincrement, pkt integer, src integer, channel text, text text,
  rx integer, hops integer, gateways integer default 1, unique(src, pkt));
create index if not exists messages_ch on messages(channel, id);
create table if not exists hourly(hour integer primary key, packets integer default 0, texts integer default 0);
'''

def db(shared=False):
    c = sqlite3.connect(DB, timeout=10, check_same_thread=not shared)
    c.execute('pragma journal_mode=wal'); c.execute('pragma synchronous=normal')
    return c

def nid(n): return '!%08x' % n

def clean(s, n):
    s = re.sub(r'[\x00-\x08\x0b-\x1f\x7f]', '', s or '')
    return s[:n]

# ---------------------------------------------------------------- collector
class Collector:
    def __init__(self):
        self.c = db(shared=True); self.c.executescript(SCHEMA)
        self.errors = 0; self.lock = threading.Lock()
        self.last_packet = 0

    def touch(self, n, now):
        self.c.execute('insert into nodes(id, first_heard, last_heard) values(?,?,?) '
                       'on conflict(id) do update set last_heard=excluded.last_heard', (n, now, now))

    def count(self, now, text=False):
        h = now // 3600 * 3600
        self.c.execute('insert into hourly(hour, packets, texts) values(?,1,?) on conflict(hour) do update set '
                       'packets=packets+1, texts=texts+excluded.texts', (h, int(text)))

    def decrypt(self, p):
        nonce = struct.pack('<QI', p.id, getattr(p, 'from')) + b'\0' * 4
        d = Cipher(algorithms.AES(KEY), modes.CTR(nonce)).decryptor()
        data = mesh_pb2.Data.FromString(d.update(p.encrypted) + d.finalize())
        if not data.portnum or data.portnum not in P.values(): raise ValueError('not ours')
        return data

    def handle(self, topic, payload):
        now = int(time.time())
        se = mqtt_pb2.ServiceEnvelope.FromString(payload)
        p = se.packet; src = getattr(p, 'from')
        if not src: return
        if p.HasField('decoded'): data = p.decoded
        elif p.encrypted:
            try: data = self.decrypt(p)
            except Exception: data = None
        else: return
        with self.lock, self.c:
            self.last_packet = now
            self.count(now, bool(data and data.portnum == P.TEXT_MESSAGE_APP))
            self.touch(src, now)
            gw = se.gateway_id
            if gw.startswith('!') and len(gw) == 9:
                g = int(gw[1:], 16); self.touch(g, now)
                self.c.execute('update nodes set gateway_time=? where id=?', (now, g))
            if data is None: return
            port = data.portnum
            if port == P.TEXT_MESSAGE_APP:
                if p.to == BROADCAST and se.channel_id in CHANNELS:
                    text = clean(data.payload.decode('utf-8', 'replace'), 500)
                    if text.strip():
                        hops = p.hop_start - p.hop_limit if p.hop_start >= p.hop_limit else None
                        self.c.execute('insert into messages(pkt, src, channel, text, rx, hops) values(?,?,?,?,?,?) '
                                       'on conflict(src, pkt) do update set gateways=gateways+1, '
                                       'hops=min(coalesce(hops,99), coalesce(excluded.hops,99))',
                                       (p.id, src, se.channel_id, text, now, hops))
            elif port == P.NODEINFO_APP:
                u = mesh_pb2.User.FromString(data.payload)
                self.c.execute('update nodes set long_name=?, short_name=?, hw=?, role=? where id=?',
                               (clean(u.long_name, 40), clean(u.short_name, 8),
                                mesh_pb2.HardwareModel.Name(u.hw_model) if u.hw_model in mesh_pb2.HardwareModel.values() else None,
                                ROLE.Name(u.role) if u.role in ROLE.values() else None, src))
            elif port == P.POSITION_APP:
                pos = mesh_pb2.Position.FromString(data.payload)
                self.position(src, pos.latitude_i, pos.longitude_i, pos.altitude, pos.precision_bits, now)
            elif port == P.TELEMETRY_APP:
                t = telemetry_pb2.Telemetry.FromString(data.payload)
                if t.HasField('device_metrics'):
                    m = t.device_metrics
                    self.c.execute('update nodes set batt=?, volt=?, chutil=?, airutil=?, uptime=?, telem_time=? where id=?',
                                   (m.battery_level or None, round(m.voltage, 2) or None, round(m.channel_utilization, 1),
                                    round(m.air_util_tx, 1), m.uptime_seconds or None, now, src))
            elif port == P.MAP_REPORT_APP:
                r = mqtt_pb2.MapReport.FromString(data.payload)
                self.c.execute('update nodes set long_name=?, short_name=?, hw=?, role=?, fw=?, map_time=?, local_nodes=? where id=?',
                               (clean(r.long_name, 40), clean(r.short_name, 8),
                                mesh_pb2.HardwareModel.Name(r.hw_model) if r.hw_model in mesh_pb2.HardwareModel.values() else None,
                                ROLE.Name(r.role) if r.role in ROLE.values() else None,
                                clean(r.firmware_version, 24), now, r.num_online_local_nodes, src))
                self.position(src, r.latitude_i, r.longitude_i, r.altitude, r.position_precision, now)

    def position(self, src, lat_i, lon_i, alt, prec, now):
        if not lat_i or not lon_i: return
        if 0 < prec < 32:   # keep only the precision the owner chose, centred in its box
            mask = (0xFFFFFFFF << (32 - prec)) & 0xFFFFFFFF
            fix = lambda v: struct.unpack('<i', struct.pack('<I', (struct.unpack('<I', struct.pack('<i', v))[0] & mask) + (1 << (31 - prec))))[0]
            lat_i, lon_i = fix(lat_i), fix(lon_i)
        lat, lon = lat_i / 1e7, lon_i / 1e7
        if not (-90 <= lat <= 90 and -180 <= lon <= 180): return
        self.c.execute('update nodes set lat=?, lon=?, alt=?, precision=?, pos_time=? where id=?',
                       (round(lat, 5), round(lon, 5), alt or None, prec or None, now, src))

    def prune(self):
        now = int(time.time())
        with self.lock, self.c:
            self.c.execute('delete from messages where rx < ?', (now - MSG_DAYS * 86400,))
            self.c.execute('delete from nodes where last_heard < ?', (now - NODE_DAYS * 86400,))
            self.c.execute('delete from hourly where hour < ?', (now - 8 * 86400,))

    def run(self):
        cl = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id='ncmesh-site-%d' % os.getpid())
        cl.username_pw_set('meshdev', 'large4cats')
        def on_connect(c, u, f, rc, props=None): c.subscribe('msh/US/#')
        def on_message(c, u, m):
            if '/e/' not in m.topic and '/map/' not in m.topic: return
            try: self.handle(m.topic, m.payload)
            except Exception as e:   # malformed packets are normal on a public broker; log a few
                self.errors += 1
                if self.errors <= 20 or self.errors % 1000 == 0:
                    print('packet error %d on %s: %r' % (self.errors, m.topic, e), flush=True)
        cl.on_connect, cl.on_message = on_connect, on_message
        cl.reconnect_delay_set(2, 60)
        cl.connect_async(BROKER, 1883, 60); cl.loop_start()
        while True:
            time.sleep(3600); self.prune()

# ---------------------------------------------------------------- API
def broker_status():
    clients = 0
    for f in ('/proc/net/tcp', '/proc/net/tcp6'):
        try:
            for line in open(f).readlines()[1:]:
                x = line.split()
                if x[1].endswith(':075B') and x[3] == '01': clients += 1
        except OSError: pass
    up = None
    try:
        out = subprocess.run(['systemctl', 'show', 'mosquitto', '-p', 'ActiveState,ActiveEnterTimestampMonotonic'],
                             capture_output=True, text=True, timeout=5).stdout
        kv = dict(l.split('=', 1) for l in out.split())
        if kv.get('ActiveState') == 'active':
            up = int(time.clock_gettime(time.CLOCK_MONOTONIC) - int(kv['ActiveEnterTimestampMonotonic']) / 1e6)
    except Exception: pass
    return {'online': up is not None, 'clients': clients, 'uptime': up}

_cache = {}
def cached(key, ttl, fn):
    v = _cache.get(key)
    if v and v[0] > time.time(): return v[1]
    body = json.dumps(fn(), separators=(',', ':')).encode()
    _cache[key] = (time.time() + ttl, body); return body

def q(sql, args=()):
    c = db()
    try: return c.execute(sql, args).fetchall()
    finally: c.close()

def api_nodes(days):
    since = int(time.time()) - days * 86400
    rows = q('select id, short_name, long_name, hw, role, lat, lon, alt, precision, last_heard, gateway_time, fw, batt, chutil, local_nodes, pos_time '
             'from nodes where last_heard >= ? order by last_heard desc', (since,))
    k = ('id', 'short', 'long', 'hw', 'role', 'lat', 'lon', 'alt', 'prec', 'last', 'gw', 'fw', 'batt', 'chutil', 'near', 'pos')
    out = []
    for r in rows:
        d = {a: b for a, b in zip(k, r) if b is not None}
        d['id'] = nid(r[0]); out.append(d)
    return {'now': int(time.time()), 'nodes': out}

def api_messages(ch, before, limit):
    args, w = [], []
    if ch in CHANNELS: w.append('m.channel=?'); args.append(ch)
    if before: w.append('m.id<?'); args.append(before)
    rows = q('select m.id, m.src, n.short_name, n.long_name, m.channel, m.text, m.rx, m.hops, m.gateways '
             'from messages m left join nodes n on n.id=m.src ' + ('where ' + ' and '.join(w) if w else '') +
             ' order by m.id desc limit ?', args + [limit])
    return {'now': int(time.time()), 'messages': [
        {'id': r[0], 'from': nid(r[1]), 'short': r[2], 'long': r[3], 'ch': r[4], 'text': r[5], 'rx': r[6], 'hops': r[7], 'gw': r[8]}
        for r in rows]}

def api_stats():
    now = int(time.time())
    one = lambda sql, *a: q(sql, a)[0][0]
    rr = ','.join("'%s'" % r for r in ROUTERS)
    s = {'now': now,
         'nodes24': one('select count(*) from nodes where last_heard>=?', now - 86400),
         'nodes7': one('select count(*) from nodes where last_heard>=?', now - 7 * 86400),
         'mapped': one('select count(*) from nodes where last_heard>=? and lat is not null', now - 7 * 86400),
         'routers': one('select count(*) from nodes where last_heard>=? and role in (%s)' % rr, now - 7 * 86400),
         'gateways': one('select count(*) from nodes where gateway_time>=?', now - 86400),
         'msgs24': one('select count(*) from messages where rx>=?', now - 86400),
         'last_packet': one('select max(last_heard) from nodes')}
    s['broker'] = broker_status()
    return s

def api_status():
    now = int(time.time())
    hours = q('select hour, packets, texts from hourly where hour>=? order by hour', (now // 3600 * 3600 - 47 * 3600,))
    hw = q('select hw, count(*) from nodes where last_heard>=? and hw is not null group by hw order by 2 desc', (now - 7 * 86400,))
    roles = q('select role, count(*) from nodes where last_heard>=? and role is not null group by role order by 2 desc', (now - 7 * 86400,))
    fw = collections.Counter('.'.join(r[0].split('.')[:3]) for r in
                             q("select fw from nodes where last_heard>=? and fw is not null and fw<>''", (now - 7 * 86400,)))
    try: bans = json.load(open(BANS))
    except Exception: bans = None
    return {'now': now, 'hours': hours, 'hardware': hw, 'roles': roles, 'firmware': fw.most_common(8), 'bans': bans}

class H(BaseHTTPRequestHandler):
    server_version = 'ncmesh'
    def log_message(self, *a): pass
    def send(self, body, code=200, ttl=15):
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'public, max-age=%d' % ttl)
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        u = urlparse(self.path); a = parse_qs(u.query)
        g = lambda k, d: a.get(k, [d])[0]
        try:
            if u.path == '/api/nodes':
                days = min(30, max(1, int(g('days', '7'))))
                return self.send(cached('n%d' % days, 30, lambda: api_nodes(days)), ttl=30)
            if u.path == '/api/messages':
                ch = g('ch', ''); before = int(g('before', '0')); limit = min(200, max(1, int(g('limit', '50'))))
                return self.send(cached('m%s%d%d' % (ch, before, limit), 10, lambda: api_messages(ch, before, limit)), ttl=10)
            if u.path == '/api/stats': return self.send(cached('s', 15, api_stats))
            if u.path == '/api/status': return self.send(cached('st', 60, api_status), ttl=60)
        except ValueError:
            return self.send(b'{"error":"bad request"}', 400, 0)
        self.send(b'{"error":"not found"}', 404, 0)

if __name__ == '__main__':
    col = Collector()
    threading.Thread(target=col.run, daemon=True).start()
    ThreadingHTTPServer(LISTEN, H).serve_forever()

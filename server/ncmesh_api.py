#!/usr/bin/env python3
"""NC Mesh data service.

Listens to our MQTT server (msh/US/#) as an ordinary client, decodes what it
can with the public default key, and keeps a small SQLite database:
  nodes     latest name, hardware, role, setup and position per node (no
            position history)
  messages  broadcast text on LongFast, LongTurbo and NCMesh, kept 30 days
  hourly    packet counts for the status page, kept 8 days
  heard     which MQTT-linked radios uploaded each node's packets, 7 days
  links     radio-to-radio links seen directly, in neighbour reports and in
            traceroutes, 7 days
  telem     battery, airtime and weather readings, 7 days
  traces    traceroute replies, 7 days
and answers JSON at /api/... on 127.0.0.1 for nginx.

Everything stored came over the air in the open. Message text is stored as
text and must only ever be rendered as text.
"""
import collections, io, json, math, os, re, sqlite3, struct, subprocess, sys, threading, time, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import paho.mqtt.client as mqtt
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from meshtastic.protobuf import config_pb2, mesh_pb2, mqtt_pb2, portnums_pb2, telemetry_pb2

DB = os.environ.get('NCMESH_DB', '/var/lib/ncmesh/ncmesh.db')
LISTEN = ('127.0.0.1', int(os.environ.get('NCMESH_PORT', '8088')))
BROKER = os.environ.get('NCMESH_BROKER', '127.0.0.1')
CHANNELS = ('LongFast', 'LongTurbo', 'NCMesh')   # message history is kept for these only
MSG_DAYS, NODE_DAYS, DETAIL_DAYS = 30, 30, 7
BROADCAST = 0xFFFFFFFF
KEY = bytes.fromhex('d4f1bb3a20290759f0bcffabcf4e6901')   # Meshtastic default key ("AQ==")
P = portnums_pb2.PortNum
ROLE = config_pb2.Config.DeviceConfig.Role
REGION = config_pb2.Config.LoRaConfig.RegionCode
PRESET = config_pb2.Config.LoRaConfig.ModemPreset
UNKNOWN_HOP = 0xFFFFFFFF                     # relay that did not add itself to a traceroute
DIRECT, NEIGHBOUR, TRACE = 1, 2, 4           # how a link was seen (links.kinds bits)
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
create table if not exists msg_gw(src integer, pkt integer, gw integer, primary key(src, pkt, gw)) without rowid;
create table if not exists hourly(hour integer primary key, packets integer default 0, texts integer default 0);
create table if not exists heard(node integer, gw integer, last integer, n integer default 1, hops integer,
  snr real, rssi integer, primary key(node, gw)) without rowid;
create table if not exists links(a integer, b integer, snr real, last integer, kinds integer,
  primary key(a, b)) without rowid;
create table if not exists telem(node integer, pkt integer, t integer, batt integer, volt real, chutil real,
  airutil real, temp real, hum real, press real, primary key(node, pkt)) without rowid;
create table if not exists traces(src integer, pkt integer, req integer, rx integer, fwd text, back text,
  primary key(src, pkt)) without rowid;
create index if not exists traces_rx on traces(rx);
'''
# columns added after the first release; added to an existing database on start
NODE_COLUMNS = (('region', 'text'), ('preset', 'text'), ('defch', 'integer'),
                ('temp', 'real'), ('hum', 'real'), ('press', 'real'), ('env_time', 'integer'))
# messages.gateways = distinct gateways that uploaded it, not counting the sender's own upload (own=1); reply = the
# packet id it answers, emoji=1 when that's an app reaction (shown on the original, not as a message)
MSG_COLUMNS = (('reply', 'integer'), ('emoji', 'integer'), ('own', 'integer'), ('mqtt', 'integer'))   # mqtt=1: every gateway got it over MQTT
# links.a was heard by links.b

def db(shared=False):
    c = sqlite3.connect(DB, timeout=10, check_same_thread=not shared)
    c.execute('pragma journal_mode=wal'); c.execute('pragma synchronous=normal')
    return c

def nid(n): return '!%08x' % n

def hw_name(h):   # None for UNSET (0) or unknown, so a known model is not overwritten
    return mesh_pb2.HardwareModel.Name(h) if h and h in mesh_pb2.HardwareModel.values() else None

def clean(s, n):
    s = re.sub(r'[\x00-\x08\x0b-\x1f\x7f]', '', s or '')
    return s[:n]

# ---------------------------------------------------------------- collector
class Collector:
    def __init__(self):
        self.c = db(shared=True); self.c.executescript(SCHEMA)
        have = {r[1] for r in self.c.execute('pragma table_info(nodes)')}
        for col, typ in NODE_COLUMNS:
            if col not in have: self.c.execute('alter table nodes add column %s %s' % (col, typ))
        have = {r[1] for r in self.c.execute('pragma table_info(messages)')}
        if 'own' not in have:   # older databases counted the sender's own upload as a gateway: those counts are unknown now
            with self.c: self.c.execute('update messages set gateways=null')
        for col, typ in MSG_COLUMNS:
            if col not in have: self.c.execute('alter table messages add column %s %s' % (col, typ))
        self.c.execute('create index if not exists messages_reply on messages(reply) where reply is not null')
        self.c.execute('create index if not exists messages_pkt on messages(pkt)')
        self.errors = 0; self.lock = threading.Lock()
        self.last_packet = 0

    def touch(self, n, now):
        self.c.execute('insert into nodes(id, first_heard, last_heard) values(?,?,?) '
                       'on conflict(id) do update set last_heard=excluded.last_heard', (n, now, now))

    def count(self, now, text=False):
        h = now // 3600 * 3600
        self.c.execute('insert into hourly(hour, packets, texts) values(?,1,?) on conflict(hour) do update set '
                       'packets=packets+1, texts=texts+excluded.texts', (h, int(text)))

    def link(self, a, b, snr, kind, now):
        """a was heard over the air by b."""
        if a == b or not a or not b or UNKNOWN_HOP in (a, b): return
        self.c.execute('insert into links(a, b, snr, last, kinds) values(?,?,?,?,?) on conflict(a, b) do update set '
                       'snr=case when excluded.last>=last then excluded.snr else snr end, last=max(last, excluded.last), '
                       'kinds=kinds|excluded.kinds', (a, b, snr, now, kind))

    def hop(self, a, b, raw):
        """One traceroute hop, a heard by b: dB, 'mqtt' when it crossed MQTT, 'mqtt?' when it probably did, None if unknown.
        raw is in quarter dB; -128 means unknown. Radios on firmware 2.6 and later record 0 for a packet that reached them
        over MQTT. Older ones (2.5 and before) keep the uploading gateway's reading instead, so a hop into an old MQTT
        gateway that has never heard a directly, or had it as a neighbour, most likely crossed MQTT."""
        if raw == -128 or a == UNKNOWN_HOP or b == UNKNOWN_HOP: return None
        if raw == 0: return 'mqtt'
        r = self.c.execute('select fw, gateway_time from nodes where id=?', (b,)).fetchone()
        if r and r[1] and r[0]:
            try: old = tuple(int(x) for x in r[0].split('.')[:2]) < (2, 6)
            except ValueError: old = False
            if old:
                k = self.c.execute('select kinds from links where a=? and b=?', (a, b)).fetchone()
                if not (k and k[0] & (DIRECT | NEIGHBOUR)): return 'mqtt?'
        return raw / 4

    def trace(self, src, to, pkt, want, route, snr_towards, route_back, snr_back, now):
        def walk(path, snrs):   # snrs[i] is how path[i+1] heard path[i]; hops over the air become links
            hops = [self.hop(path[i], path[i + 1], snrs[i]) for i in range(min(len(path) - 1, len(snrs)))]
            for i, h in enumerate(hops):
                if isinstance(h, float): self.link(path[i], path[i + 1], h, TRACE, now)
            return hops
        if want:   # a request still on its way out: requester, then the relays so far
            walk([src] + list(route), snr_towards); return
        fwd = [to] + list(route) + [src]   # a reply from src to the requester `to`
        back = [src] + list(route_back)
        if len(snr_back) > len(route_back): back.append(to)
        fj, bj = json.dumps([fwd, walk(fwd, snr_towards)]), json.dumps([back, walk(back, snr_back)])
        self.c.execute('insert into traces(src, pkt, req, rx, fwd, back) values(?,?,?,?,?,?) '
                       'on conflict(src, pkt) do update set fwd=excluded.fwd, back=excluded.back '
                       'where length(excluded.back) > length(back)', (src, pkt, to, now, fj, bj))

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
            # The gateway named inside the envelope is the uploader's word: trust it only when it matches the topic's
            # radio id, which the checker makes every client publish under its own (map reports go to .../map/ with
            # no id: there the uploader must be the radio reporting itself)
            last = topic.rsplit('/', 1)[-1]
            trusted = gw == last if last.startswith('!') else gw == nid(src)
            hops = p.hop_start - p.hop_limit if p.hop_start >= p.hop_limit and p.hop_start else None
            if trusted and gw.startswith('!') and len(gw) == 9:
                g = int(gw[1:], 16); self.touch(g, now)
                self.c.execute('update nodes set gateway_time=? where id=?', (now, g))
                if g != src:
                    direct = hops == 0 and not p.via_mqtt and bool(p.rx_snr or p.rx_rssi)
                    self.c.execute('insert into heard(node, gw, last, hops, snr, rssi) values(?,?,?,?,?,?) '
                                   'on conflict(node, gw) do update set last=excluded.last, n=n+1, hops=excluded.hops, '
                                   'snr=excluded.snr, rssi=excluded.rssi',
                                   (src, g, now, hops, round(p.rx_snr, 2) if direct else None, p.rx_rssi if direct else None))
                    if direct: self.link(src, g, round(p.rx_snr, 2), DIRECT, now)
            if data is None: return
            port = data.portnum
            if port == P.TEXT_MESSAGE_APP:
                if p.to == BROADCAST and se.channel_id in CHANNELS:
                    text = clean(data.payload.decode('utf-8', 'replace'), 500)
                    if text.strip():
                        self.c.execute('insert or ignore into messages(pkt, src, channel, text, rx, gateways, reply, emoji) '
                                       'values(?,?,?,?,?,0,?,?)', (p.id, src, se.channel_id, text, now,
                                                                   data.reply_id or None, 1 if data.emoji else None))
                        # each gateway once, the sender's own upload apart (it heard nothing: it sent it), and hops
                        # only from the gateways that did hear it
                        if trusted and gw == nid(src):
                            self.c.execute('update messages set own=1 where src=? and pkt=?', (src, p.id))
                        elif trusted and gw.startswith('!') and len(gw) == 9 and self.c.execute(
                                'insert or ignore into msg_gw values(?,?,?)', (src, p.id, int(gw[1:], 16))).rowcount:
                            self.c.execute('update messages set gateways=coalesce(gateways,0)+1, hops=case when ? is null '
                                           'then hops else min(coalesce(hops,99), ?) end, mqtt=min(coalesce(mqtt,1), ?) '
                                           'where src=? and pkt=?', (hops, hops, 1 if p.via_mqtt else 0, src, p.id))
            elif port == P.NODEINFO_APP:
                u = mesh_pb2.User.FromString(data.payload)
                self.c.execute('update nodes set long_name=?, short_name=?, hw=coalesce(?, hw), role=? where id=?',
                               (clean(u.long_name, 40), clean(u.short_name, 8), hw_name(u.hw_model),
                                ROLE.Name(u.role) if u.role in ROLE.values() else None, src))
            elif port == P.POSITION_APP:
                pos = mesh_pb2.Position.FromString(data.payload)
                self.position(src, pos.latitude_i, pos.longitude_i, pos.altitude, pos.precision_bits, now)
            elif port == P.TELEMETRY_APP:
                t = telemetry_pb2.Telemetry.FromString(data.payload)
                if t.HasField('device_metrics'):
                    m = t.device_metrics
                    v = (m.battery_level or None, round(m.voltage, 2) or None, round(m.channel_utilization, 1), round(m.air_util_tx, 1))
                    self.c.execute('update nodes set batt=?, volt=?, chutil=?, airutil=?, uptime=?, telem_time=? where id=?',
                                   v + (m.uptime_seconds or None, now, src))
                    self.c.execute('insert or ignore into telem(node, pkt, t, batt, volt, chutil, airutil) values(?,?,?,?,?,?,?)',
                                   (src, p.id, now) + v)
                elif t.HasField('environment_metrics'):
                    e = t.environment_metrics
                    temp = round(e.temperature, 1) if e.HasField('temperature') and -50 < e.temperature < 70 and e.temperature else None
                    hum = round(e.relative_humidity) if e.HasField('relative_humidity') and 0 < e.relative_humidity <= 100 else None
                    press = round(e.barometric_pressure, 1) if e.HasField('barometric_pressure') and 800 < e.barometric_pressure < 1100 else None
                    if temp is not None or hum is not None or press is not None:
                        self.c.execute('update nodes set temp=?, hum=?, press=?, env_time=? where id=?', (temp, hum, press, now, src))
                        self.c.execute('insert or ignore into telem(node, pkt, t, temp, hum, press) values(?,?,?,?,?,?)',
                                       (src, p.id, now, temp, hum, press))
            elif port == P.NEIGHBORINFO_APP:
                for nb in mesh_pb2.NeighborInfo.FromString(data.payload).neighbors:
                    self.link(nb.node_id, src, round(nb.snr, 2), NEIGHBOUR, now)
            elif port == P.TRACEROUTE_APP:
                r = mesh_pb2.RouteDiscovery.FromString(data.payload)
                self.trace(src, p.to, p.id, data.want_response, r.route, r.snr_towards, r.route_back, r.snr_back, now)
            elif port == P.MAP_REPORT_APP:
                r = mqtt_pb2.MapReport.FromString(data.payload)
                self.c.execute('update nodes set long_name=?, short_name=?, hw=coalesce(?, hw), role=?, fw=?, map_time=?, local_nodes=?, '
                               'region=?, preset=?, defch=? where id=?',
                               (clean(r.long_name, 40), clean(r.short_name, 8), hw_name(r.hw_model),
                                ROLE.Name(r.role) if r.role in ROLE.values() else None,
                                clean(r.firmware_version, 24), now, r.num_online_local_nodes,
                                REGION.Name(r.region) if r.region in REGION.values() else None,
                                PRESET.Name(r.modem_preset) if r.modem_preset in PRESET.values() else None,
                                int(r.has_default_channel), src))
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
            self.c.execute('delete from msg_gw where not exists(select 1 from messages m where m.src=msg_gw.src and m.pkt=msg_gw.pkt)')
            self.c.execute('delete from nodes where last_heard < ?', (now - NODE_DAYS * 86400,))
            self.c.execute('delete from hourly where hour < ?', (now - 8 * 86400,))
            old = now - DETAIL_DAYS * 86400
            for t, col in (('heard', 'last'), ('links', 'last'), ('telem', 't'), ('traces', 'rx')):
                self.c.execute('delete from %s where %s < ?' % (t, col), (old,))

    def run(self):
        cl = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id='ncmesh-site-%d' % os.getpid())
        # this server's own account (/etc/ncmesh/mqtt-local.env): the checker lets local accounts use any client id
        cl.username_pw_set(os.environ.get('NCMESH_MQTT_USER', 'meshdev'), os.environ.get('NCMESH_MQTT_PASS', 'large4cats'))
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
def cached(key, ttl, fn, raw=False):
    v = _cache.get(key)
    if v and v[0] > time.time(): return v[1]
    if len(_cache) > 1000:   # per-node keys: drop what has expired
        for k in [k for k, x in list(_cache.items()) if x[0] <= time.time()]: _cache.pop(k, None)
    body = fn() if raw else json.dumps(fn(), separators=(',', ':')).encode()
    _cache[key] = (time.time() + ttl, body); return body

def q(sql, args=()):
    c = db()
    try: return c.execute(sql, args).fetchall()
    finally: c.close()

NODE_FIELDS = {   # API name: column
    'id': 'id', 'short': 'short_name', 'long': 'long_name', 'hw': 'hw', 'role': 'role', 'lat': 'lat', 'lon': 'lon',
    'alt': 'alt', 'prec': 'precision', 'last': 'last_heard', 'gw': 'gateway_time', 'fw': 'fw', 'batt': 'batt',
    'volt': 'volt', 'chutil': 'chutil', 'airutil': 'airutil', 'uptime': 'uptime', 'telem': 'telem_time',
    'near': 'local_nodes', 'pos': 'pos_time', 'first': 'first_heard', 'region': 'region', 'preset': 'preset',
    'defch': 'defch', 'temp': 'temp', 'hum': 'hum', 'press': 'press', 'env': 'env_time'}

def api_nodes(days):
    since = int(time.time()) - days * 86400
    rows = q('select ' + ', '.join(NODE_FIELDS.values()) + ' from nodes where last_heard >= ? order by last_heard desc', (since,))
    k = tuple(NODE_FIELDS)
    out = []
    for r in rows:
        d = {a: b for a, b in zip(k, r) if b is not None}
        d['id'] = nid(r[0]); out.append(d)
    return {'now': int(time.time()), 'nodes': out}

def api_links(days):
    """Links seen in the last `days` (at most 7), one per pair: [a, b, snr, last, kinds]."""
    pairs = {}
    for a, b, snr, last, kinds in q('select a, b, snr, last, kinds from links where last >= ?', (int(time.time()) - days * 86400,)):
        key = (min(a, b), max(a, b)); x = pairs.get(key)
        if x is None: pairs[key] = [nid(key[0]), nid(key[1]), snr, last, kinds]
        else:
            if last > x[3]: x[2], x[3] = snr, last
            x[4] |= kinds
    return {'now': int(time.time()), 'links': list(pairs.values())}

def api_node(n):
    now = int(time.time()); since = now - DETAIL_DAYS * 86400
    r = q('select ' + ', '.join(NODE_FIELDS.values()) + ' from nodes where id=?', (n,))
    if not r: return None
    node = {a: b for a, b in zip(NODE_FIELDS, r[0]) if b is not None}; node['id'] = nid(n)
    name = lambda i, s, l: {'id': nid(i), 'short': s, 'long': l}
    heard = [dict(name(*x[:3]), last=x[3], n=x[4], hops=x[5], snr=x[6], rssi=x[7]) for x in
             q('select h.gw, g.short_name, g.long_name, h.last, h.n, h.hops, h.snr, h.rssi from heard h left join nodes g on g.id=h.gw '
               'where h.node=? and h.last>=? order by h.last desc limit 25', (n, since))]
    links = [dict(name(*x[:3]), heard_us=bool(x[3]), snr=x[4], last=x[5], kinds=x[6]) for x in
             q('select case when l.a=? then l.b else l.a end o, m.short_name, m.long_name, l.a=?, l.snr, l.last, l.kinds '
               'from links l left join nodes m on m.id=(case when l.a=? then l.b else l.a end) '
               'where (l.a=? or l.b=?) and l.last>=? order by l.last desc limit 60', (n, n, n, n, n, since))]
    telem = q('select t, batt, volt, chutil, airutil, temp, hum, press from telem where node=? and t>=? order by t', (n, since))
    traces, ids = [], set()
    for src, req, rx, fwd, back in q('select src, req, rx, fwd, back from traces where rx>=? order by rx desc', (since,)):
        f, b = json.loads(fwd), json.loads(back)
        if n in f[0] or n in b[0]:
            traces.append({'rx': rx, 'to': nid(src), 'from': nid(req), 'fwd': [[nid(i) for i in f[0]], f[1]], 'back': [[nid(i) for i in b[0]], b[1]]})
            ids.update(f[0]); ids.update(b[0])
            if len(traces) == 5: break
    ids.discard(UNKNOWN_HOP)
    names = {}
    if ids:
        names = {nid(i): [s, l] for i, s, l in q('select id, short_name, long_name from nodes where id in (%s)' % ','.join('?' * len(ids)), tuple(ids))}
    return {'now': now, 'node': node, 'heard': heard, 'links': links, 'telem': telem, 'traces': traces, 'names': names}

# The home page's pictures: the stored Esri tiles (server/tilebox.py) with the radios heard in the last 24 hours on
# top. Pictures, so the home page loads no map library and no tiles of its own.
#   hero   desktop background: a wide box around NC; site.css places it so NC sits right of the headline (HERO_* there)
#   phone  phone background behind the headline: NC across the width, low in a portrait frame
#   og     the 1200x630 link preview (og:image), NC across the width
OUTLINE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'nc_outline.json')   # from make_basemap.py
TILES = '/var/tiles-ncmesh/tiles/dark'
FRAMES = {   # tile zoom (512 px tiles), west, east, centre latitude, width/height, dot size, output
    'hero': dict(z=6, west=-100.0, east=-66.0, lat=34.0, aspect=1.7, dot=1.0, fmt='WEBP'),
    'phone': dict(z=7, west=-85.0, east=-75.0, lat=36.9, aspect=0.9, dot=2.0, fmt='WEBP', size=(1400, 1556)),
    'og': dict(z=7, west=-84.8, east=-75.0, lat=35.25, aspect=1200 / 630, dot=1.5, fmt='JPEG', size=(1200, 630))}
NC_BOX = (-84.32, -75.46, 36.59, 33.84)   # west, east, north, south (for site.css's HERO_* numbers)
DOT = {'router': ('#ffb547', 5.5), 'gateway': ('#5cc8ff', 4.5), 'node': ('#8ff06d', 4.5)}
_base = {}
_missing = set()   # frames drawn with a tile missing

def merc(lat, lon, z):   # pixels in the world at tile zoom z (512 px tiles)
    n = 512 * 2 ** z
    return ((lon + 180) / 360 * n,
            (1 - math.log(math.tan(math.radians(lat)) + 1 / math.cos(math.radians(lat))) / math.pi) / 2 * n)

def tile_image(z, y, x):
    from PIL import Image
    path = '%s/%d/%d/%d.png' % (TILES, z, y, x)
    if not os.path.exists(path):   # ask nginx, which fetches it from Esri once and stores it
        try:
            req = urllib.request.Request('http://127.0.0.1/tiles/dark/%d/%d/%d.png' % (z, y, x), headers={'Host': 'ncmesh.net'})
            urllib.request.urlopen(req, timeout=20).read()
        except urllib.error.HTTPError as e:
            return False if e.code == 404 else None   # 404: outside the box nginx serves, never coming
        except Exception:
            return None
    try: return Image.open(path).convert('RGB')
    except Exception: return None

def basemap(frame):
    """Tiles and NC's outline for one frame, kept a day (ten minutes if a tile was missing)."""
    from PIL import Image, ImageDraw
    b = _base.get(frame)
    if b and b[0] > time.time(): return b[1]
    F = FRAMES[frame]; z = F['z']
    x0, ymid = merc(F['lat'], F['west'], z)
    x1 = merc(F['lat'], F['east'], z)[0]
    w = int(x1 - x0); h = int(w / F['aspect']); x0 = int(x0); y0 = int(ymid - h / 2)
    img = Image.new('RGB', (w, h), '#1d1d1d'); missing = 0
    for ty in range(y0 // 512, (y0 + h) // 512 + 1):
        for tx in range(x0 // 512, (x0 + w) // 512 + 1):
            t = tile_image(z, ty, tx)
            if t is None: missing += 1
            elif t is not False: img.paste(t, (tx * 512 - x0, ty * 512 - y0))
    over = Image.new('RGBA', (w, h)); d = ImageDraw.Draw(over)
    for ring in json.load(open(OUTLINE)):
        pts = [merc(lat, lon, z) for lon, lat in ring]
        d.line([(px - x0, py - y0) for px, py in pts], fill=(111, 220, 75, 110), width=max(1, round(F['dot'] * 1.5)))
    img = Image.alpha_composite(img.convert('RGBA'), over)
    frame_info = (img, x0, y0, z)
    if missing: _missing.add(frame); print("%s: %d tiles missing" % (frame, missing), flush=True)
    _base[frame] = (time.time() + (600 if missing else 86400), frame_info)
    return frame_info

def map_picture(frame):
    from PIL import Image, ImageDraw, ImageFilter
    base, x0, y0, z = basemap(frame)
    w, h = base.size; now = int(time.time()); S = 2   # dots drawn at twice the size, then scaled down: smooth edges
    dots = {'node': [], 'gateway': [], 'router': []}
    for lat, lon, role, gw in q('select lat, lon, role, gateway_time from nodes where last_heard>=? and lat is not null', (now - 86400,)):
        k = 'router' if role in ROUTERS else 'gateway' if gw and now - gw < 86400 else 'node'
        px, py = merc(lat, lon, z); dots[k].append((px - x0, py - y0))
    F = FRAMES[frame]; scale = F['dot']
    glow = Image.new('RGBA', (w, h)); g = ImageDraw.Draw(glow)   # (the glow is blurred anyway: full size is enough)
    for k in ('node', 'gateway', 'router'):
        col, r = DOT[k]; r *= scale * 2.4
        for x, y in dots[k]: g.ellipse((x - r, y - r, x + r, y + r), fill=col + '55')
    out = Image.alpha_composite(base, glow.filter(ImageFilter.GaussianBlur(4))); del glow, g
    pts = [p for k in dots for p in dots[k]]
    if pts:   # the dots at twice the size over just the box they're in, then scaled down and laid on
        m = 8 * scale
        bx0 = max(0, int(min(x for x, _ in pts) - m)); by0 = max(0, int(min(y for _, y in pts) - m))
        bx1 = min(w, int(max(x for x, _ in pts) + m) + 1); by1 = min(h, int(max(y for _, y in pts) + m) + 1)
        layer = Image.new('RGBA', ((bx1 - bx0) * S, (by1 - by0) * S)); d = ImageDraw.Draw(layer)
        for k in ('node', 'gateway', 'router'):   # routers drawn last, on top
            col, r = DOT[k]; r *= S * scale
            for x, y in dots[k]:
                x = (x - bx0) * S; y = (y - by0) * S
                d.ellipse((x - r, y - r, x + r, y + r), fill=col, outline='#081318', width=S)
        layer = layer.resize((bx1 - bx0, by1 - by0), Image.LANCZOS); del d
        out.alpha_composite(layer, (bx0, by0)); del layer
    out = out.convert('RGB')
    if F.get('size'): out = out.resize(F['size'], Image.LANCZOS)
    buf = io.BytesIO()
    if F['fmt'] == 'JPEG': out.save(buf, 'JPEG', quality=84, optimize=True, progressive=True)
    else: out.save(buf, 'WEBP', quality=78, method=5)
    return buf.getvalue()

# The pictures are drawn every 6 hours in a child process and kept on disk; requests only read the files. (Drawing the
# hero takes a few hundred MB for a few seconds; in a child that memory goes back when it exits.)
PICS = os.path.join(os.path.dirname(DB), 'pics')
PIC_FILES = {'hero': 'hero.webp', 'phone': 'phone.webp', 'og': 'og.jpg'}
PIC_EVERY = 6 * 3600

def render_pictures():
    """--pictures: draw every picture into PICS. Exit status 3 when a tile was missing (tried again in 10 minutes)."""
    os.makedirs(PICS, exist_ok=True)
    for frame, name in PIC_FILES.items():
        body = map_picture(frame)
        tmp = os.path.join(PICS, name + '.tmp')
        with open(tmp, 'wb') as f: f.write(body)
        os.replace(tmp, os.path.join(PICS, name))
        _base.clear()
    return 3 if _missing else 0

def picture_loop():
    while True:
        try: age = time.time() - min(os.path.getmtime(os.path.join(PICS, n)) for n in PIC_FILES.values())
        except OSError: age = PIC_EVERY
        wait = PIC_EVERY - age
        if wait <= 0:
            try:
                r = subprocess.run([sys.executable, os.path.abspath(__file__), '--pictures'], capture_output=True, text=True, timeout=600)
                if r.returncode not in (0, 3): print('pictures failed (%d): %s' % (r.returncode, r.stderr[-500:]), flush=True)
                wait = 600 if r.returncode else PIC_EVERY
            except Exception as e:
                print('pictures failed: %r' % e, flush=True); wait = 600
        time.sleep(max(60, wait))

def picture(frame):
    """The stored picture, or None before the first drawing."""
    def read():
        try:
            with open(os.path.join(PICS, PIC_FILES[frame]), 'rb') as f: return f.read()
        except OSError: return b''
    return cached('pic' + frame, 60, read, raw=True) or None

def hero_geometry():
    """Where NC sits in the hero picture, as fractions (site.css's HERO_* numbers come from this)."""
    F = FRAMES['hero']; z = F['z']
    x0, ymid = merc(F['lat'], F['west'], z); x1 = merc(F['lat'], F['east'], z)[0]
    w = x1 - x0; h = w / F['aspect']; y0 = ymid - h / 2
    (wx, ny), (ex, sy) = merc(NC_BOX[2], NC_BOX[0], z), merc(NC_BOX[3], NC_BOX[1], z)
    return {'width_px': round(w), 'height_px': round(h), 'nc_w': (ex - wx) / w, 'nc_left': (wx - x0) / w,
            'nc_top': (ny - y0) / h, 'nc_h': (sy - ny) / h, 'aspect': F['aspect']}

def api_messages(ch, before, limit):
    args, w = [], []
    if ch in CHANNELS: w.append('m.channel=?'); args.append(ch)
    if before: w.append('m.id<?'); args.append(before)
    # an app reaction shows on the message it reacts to; one whose message we never got stays a message of its own
    w.append('not (coalesce(m.emoji, 0)=1 and exists(select 1 from messages o where o.pkt=m.reply and o.channel=m.channel and o.id<>m.id))')
    # new: the radio's first message we have, from a radio first heard within a week of sending it
    rows = q('select m.id, m.src, n.short_name, n.long_name, m.channel, m.text, m.rx, m.hops, m.gateways, m.own, m.pkt, m.mqtt, '
             'n.lat, n.lon, (n.first_heard > m.rx - 7*86400 and not exists(select 1 from messages e where e.src=m.src and e.id<m.id)) '
             'from messages m left join nodes n on n.id=m.src where ' + ' and '.join(w) +
             ' order by m.id desc limit ?', args + [limit])
    reacts, gws = {}, {}
    if rows:
        marks = ','.join('?' * len(rows)); pkts = [r[10] for r in rows]
        for pkt, ch, emo, n in q('select reply, channel, text, count(*) from messages where emoji=1 and reply in (%s) '
                                 'group by reply, channel, text order by min(id)' % marks, pkts):
            reacts.setdefault((pkt, ch), []).append([emo.strip()[:16], n])
        for src, pkt, g, short, lat, lon in q('select g.src, g.pkt, g.gw, n.short_name, n.lat, n.lon from msg_gw g '
                                              'left join nodes n on n.id=g.gw where g.pkt in (%s)' % marks, pkts):
            gws.setdefault((src, pkt), []).append((short or nid(g), lat, lon))
    out = []
    for r in rows:
        heard = gws.get((r[1], r[10]), [])
        far = max([miles((r[12], r[13]), (la, lo)) for _, la, lo in heard if la is not None and r[12] is not None], default=None)
        out.append({'id': r[0], 'from': nid(r[1]), 'short': r[2], 'long': r[3], 'ch': r[4], 'text': r[5], 'rx': r[6], 'hops': r[7],
                    'gw': r[8], 'own': bool(r[9]), 'mqtt': bool(r[11]) and bool(heard), 'new': bool(r[14]),
                    'gws': sorted(x[0] for x in heard), 'far': round(far, 1) if far is not None else None,
                    'reacts': reacts.get((r[10], r[4]), [])})
    return {'now': int(time.time()), 'messages': out}

def miles(a, b):
    la1, la2, dl = math.radians(a[0]), math.radians(b[0]), math.radians(b[1] - a[1])
    return 3958.8 * 2 * math.asin(math.sqrt(math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin(dl / 2) ** 2))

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
    hw = q('select hw, count(*) from nodes where last_heard>=? and hw is not null and hw<>? group by hw order by 2 desc', (now - 7 * 86400, 'UNSET'))
    roles = q('select role, count(*) from nodes where last_heard>=? and role is not null group by role order by 2 desc', (now - 7 * 86400,))
    fw = collections.Counter('.'.join(r[0].split('.')[:3]) for r in
                             q("select fw from nodes where last_heard>=? and fw is not null and fw<>''", (now - 7 * 86400,)))
    try:   # bans live in the MQTT checker's database (server/mqtt_auth.py); the public list has radio ids, never addresses
        import mqtt_auth
        bans = {'radios': [b['node'] for b in mqtt_auth.bans()], 'bridges': len(mqtt_auth.blocks()), 'updated': now}
    except Exception:
        bans = None
    return {'now': now, 'hours': hours, 'hardware': hw, 'roles': roles, 'firmware': fw.most_common(8), 'bans': bans}

def api_admin_mqtt():
    """The admin page's MQTT tab: bans, firewall blocks, the allowlist, refusals, and whether the checker is up."""
    import mqtt_auth as M, visitors
    ids = [b['node'] for b in M.bans()]
    names = visitors.node_names(ids)
    try:
        with urllib.request.urlopen('http://127.0.0.1:8089/health', timeout=3) as r: checker = json.load(r)
    except Exception as e:
        checker = {'error': str(e)}
    ref = M.refusals(24, 300)
    rnames = visitors.node_names([M.node_of(r['client']) for r in ref])
    for r in ref: r['name'] = rnames.get(M.node_of(r['client']))
    blocks = M.blocks()
    for b in blocks:
        w = visitors.whois(b['ip']); b['owner'] = w['owner'] if w else None
        b['place'] = (visitors.locate(b['ip']) or {}).get('place')
        b['tried'] = M.tried_from(b['ip'])
    return {'server_time': int(time.time()), 'checker': checker, 'rules': M.RULES,
            'bans': [dict(b, name=names.get(b['node'])) for b in M.bans()], 'blocks': blocks, 'allow': M.allowlist(),
            'refusals': ref, 'counts': M.counts(24), 'counts7': M.counts(24 * 7)}

def api_admin_mqtt_post(action, p):
    import mqtt_auth as M
    if action == 'ban': return {'node': M.ban(p.get('node'), p.get('reason'))}
    if action == 'unban': M.unban(p.get('node', '')); return {}
    if action == 'block': return {'ip': M.block(p.get('ip'), p.get('hours') or 24, p.get('reason'), source='manual')}
    if action == 'unblock': M.unblock(p.get('ip', '')); return {}
    if action == 'allow': M.allow_add(p.get('client'), p.get('prefix'), p.get('note')); return {}
    if action == 'unallow': M.allow_remove(p.get('client', '')); return {}
    raise KeyError(action)

def api_admin_status(col):
    import admin, visitors
    now = int(time.time())
    one = lambda sql, *a: q(sql, a)[0][0]
    hours = q('select hour, packets, texts from hourly where hour>=? order by hour', (now // 3600 * 3600 - 47 * 3600,))
    return {'server_time': now, 'system': admin.system(), 'processes': admin.processes(), 'db': admin.db_info(q),
            'broker': broker_status(), 'tiles': admin.tile_store(), 'health': admin.health(), 'hours': hours,
            'collector': {'last_packet': col.last_packet, 'errors': col.errors},
            'hero': {'online': visitors.online_count(), 'visitors_today': visitors.today_count(),
                     'nodes24': one('select count(*) from nodes where last_heard>=?', now - 86400),
                     'packets_hour': one('select coalesce(sum(packets), 0) from hourly where hour>=?', now // 3600 * 3600),
                     'msgs24': one('select count(*) from messages where rx>=?', now - 86400)}}

class H(BaseHTTPRequestHandler):
    server_version = 'ncmesh'
    def log_message(self, *a): pass
    def finish(self):
        try: super().finish()
        finally:   # the status page and the admin MQTT tab read the checker's database through mqtt_auth too
            import mqtt_auth, visitors
            visitors.close_db(); mqtt_auth.close_db()
    def do_POST(self):
        """Admin changes (the MQTT tab): only through nginx's password-protected /admin/api/, and only from the admin
        page itself (a plain form or fetch on another site can't post here)."""
        u = urlparse(self.path)
        if not u.path.startswith('/admin/api/mqtt/') or self.headers.get('X-NC-Admin') != '1':
            return self.send(b'{"error":"not found"}', 404, 0)
        site, origin = self.headers.get('Sec-Fetch-Site'), self.headers.get('Origin')
        if (site and site not in ('same-origin', 'none')) or (origin and urlparse(origin).netloc != self.headers.get('Host')):
            return self.send(b'{"error":"not from the admin page"}', 403, 0)
        try:
            n = int(self.headers.get('Content-Length') or 0)
            p = json.loads(self.rfile.read(min(n, 65536)) or b'{}')
            if not isinstance(p, dict): raise ValueError('expected a JSON object')
            out = api_admin_mqtt_post(u.path[len('/admin/api/mqtt/'):], p)
            return self.send(json.dumps(dict(out, ok=True)).encode(), ttl=0)
        except KeyError:
            return self.send(b'{"error":"not found"}', 404, 0)
        except ValueError as e:
            return self.send(json.dumps({'error': str(e)}).encode(), 400, 0)
        except Exception as e:
            self.fail(e)
    def fail(self, e):
        """An unexpected error: log it and answer 500 rather than dropping the connection (a gone client needs neither)."""
        if isinstance(e, (BrokenPipeError, ConnectionResetError)): return
        print('api: %s %s failed: %r' % (self.command, self.path[:200], e), flush=True)
        try: self.send(b'{"error":"server error"}', 500, 0)
        except OSError: pass
    def send(self, body, code=200, ttl=15, ctype='application/json; charset=utf-8'):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Cache-Control', 'public, max-age=%d' % ttl if ttl else 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        u = urlparse(self.path); a = parse_qs(u.query)
        g = lambda k, d: a.get(k, [d])[0]
        try:
            if u.path == '/api/seen':   # each open page, every 30 s (server/visitors.py)
                import visitors
                visitors.seen(self.headers, self.headers.get('X-Real-IP', ''), g('v', ''), g('p', ''), g('h', '0') == '1')
                return self.send(b'{}', ttl=0)
            if u.path.startswith('/admin/api/'):
                # nginx asks for the password on /admin/ and sets this header there (and clears it on /api/)
                if self.headers.get('X-NC-Admin') != '1': return self.send(b'{"error":"not found"}', 404, 0)
                import visitors
                k = u.path[len('/admin/api/'):]
                if k == 'status': return self.send(json.dumps(api_admin_status(COLLECTOR), separators=(',', ':')).encode(), ttl=0)
                if k == 'visitors': return self.send(json.dumps(visitors.snapshot(), separators=(',', ':')).encode(), ttl=0)
                if k == 'pages':
                    hours = min(24 * 30, max(1, float(g('hours', '24'))))
                    return self.send(json.dumps(visitors.page_report(hours, g('ip', '').strip() or None), separators=(',', ':')).encode(), ttl=0)
                if k == 'mqtt': return self.send(json.dumps(api_admin_mqtt(), separators=(',', ':')).encode(), ttl=0)
                if k == 'devices':
                    days = min(30, max(1, int(g('days', '30'))))
                    return self.send(json.dumps(visitors.device_days(days), separators=(',', ':')).encode(), ttl=0)
                return self.send(b'{"error":"not found"}', 404, 0)
            if u.path == '/api/nodes':
                days = min(30, max(1, int(g('days', '7'))))
                return self.send(cached('n%d' % days, 30, lambda: api_nodes(days)), ttl=30)
            if u.path == '/api/messages':
                ch = g('ch', ''); before = int(g('before', '0')); limit = min(200, max(1, int(g('limit', '50'))))
                if ch not in CHANNELS: ch = ''   # (all channels; and made-up names don't each get a cache entry)
                return self.send(cached('m%s%d%d' % (ch, before, limit), 10, lambda: api_messages(ch, before, limit)), ttl=10)
            if u.path == '/api/links':
                days = min(DETAIL_DAYS, max(1, int(g('days', '7'))))
                return self.send(cached('l%d' % days, 60, lambda: api_links(days)), ttl=60)
            if u.path == '/api/node':
                m = re.fullmatch(r'!?([0-9a-f]{8})', g('id', '').lower())
                if not m: raise ValueError
                n = int(m.group(1), 16)
                body = cached('d%d' % n, 30, lambda: api_node(n))
                if body == b'null': return self.send(b'{"error":"not found"}', 404, 30)
                return self.send(body, ttl=30)
            if u.path in ('/api/map.webp', '/api/og.jpg'):   # (nginx serves the link preview as /og.jpg)
                frame = 'og' if u.path == '/api/og.jpg' else g('f', 'hero')
                if frame not in PIC_FILES or (frame == 'og') != (u.path == '/api/og.jpg'): raise ValueError
                body = picture(frame)
                if not body: return self.send(b'{"error":"not drawn yet"}', 503, 0)
                return self.send(body, ttl=3600, ctype='image/jpeg' if frame == 'og' else 'image/webp')
            if u.path == '/api/stats': return self.send(cached('s', 15, api_stats))
            if u.path == '/api/status': return self.send(cached('st', 60, api_status), ttl=60)
        except ValueError:
            return self.send(b'{"error":"bad request"}', 400, 0)
        except Exception as e:
            return self.fail(e)
        self.send(b'{"error":"not found"}', 404, 0)

COLLECTOR = None

class Server(ThreadingHTTPServer):
    request_queue_size = 64   # (the default 5 is easily overrun by a burst)

if __name__ == '__main__':
    if '--pictures' in sys.argv: sys.exit(render_pictures())
    import admin, visitors
    col = COLLECTOR = Collector()
    threading.Thread(target=col.run, daemon=True).start()
    visitors.start()
    threading.Thread(target=picture_loop, daemon=True).start()
    admin.start_checks(broker_status, lambda: col.last_packet or q('select max(last_heard) from nodes')[0][0])
    Server(LISTEN, H).serve_forever()

#!/usr/bin/env python3
"""NC Mesh MQTT checker: mosquitto (through the mosquitto-go-auth plugin's HTTP backend) asks this service about every
login and every publish on mqtt.ncmesh.net. Run as its own unit (ncmesh-mqtt-auth) on 127.0.0.1:8089.

Rules:
  Login   the username and password must be a known account (meshdev / large4cats is public on purpose). The client
          id must look like a real Meshtastic radio or app: "!xxxxxxxx" (radio firmware) or
          Meshtastic{Android,Apple,Python}{MqttProxy,MqttProbe,TopicFinder}-..., or be on the allowlist. A radio
          whose id is banned can't log in. Local accounts (this server's own services) may use any client id.
  Publish only under msh/US/. A topic ending in a radio id (msh/US/2/e/<channel>/!xxxxxxxx, .../stat/!xxxxxxxx)
          must name the client's own radio: the one in its client id, or for a client id without one, the first id
          it published under. Meshtastic firmware always publishes under its own id, relayed packets too
          (src/mqtt/MQTT.cpp: topic = cryptTopic + channelId + "/" + nodeId), so a bridge relaying another broker's
          traffic is refused. Nothing may be published under a banned radio's id.
  Read    everything under msh/US/ (go-auth's files backend grants it before this service is asked).

Every refusal is logged in mqtt_auth.db (refusals), which the root guard (mqtt_guard.py) reads to firewall
addresses that keep at it, and the admin page's MQTT tab shows. Bans, the allowlist and firewall blocks live in the
same database; the guard posts each change to Discord's #mqtt-bans."""
import hmac, json, os, re, sqlite3, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DB = os.environ.get('NCMESH_MQTT_DB', '/var/lib/ncmesh/mqtt_auth.db')
CONF = os.environ.get('NCMESH_MQTT_CONF', '/etc/ncmesh/mqtt-auth.json')
LISTEN = ('127.0.0.1', int(os.environ.get('NCMESH_MQTT_AUTH_PORT', '8089')))
RADIO = re.compile(r'^![0-9a-f]{8}$')
APP = re.compile(r'^Meshtastic(?:Android|Apple|Python)(?:MqttProxy|MqttProbe|TopicFinder)-[A-Za-z0-9!_-]{1,100}$')
NODE = re.compile(r'!([0-9a-fA-F]{8})')
ID_SEG = re.compile(r'^![0-9a-f]{8}$')
KEEP = 30 * 86400   # refusals and old events kept
ROW_SPAN = 60        # a refusal row counts repeats for at most a minute (the guard sums rows over its 10 minutes)

RULES = {'login': 'wrong username or password', 'client-id': 'client id is not a Meshtastic radio or app',
         'banned': 'banned radio tried to log in', 'banned-topic': 'published under a banned radio id',
         'not-own-topic': "published under another radio's id (bridge)", 'outside': 'published outside msh/US/'}
STRIKE_RULES = ('login', 'client-id', 'banned', 'banned-topic', 'not-own-topic')   # toward a firewall block ('outside' is a radio set up with the wrong root topic, not abuse)

SCHEMA = '''
create table if not exists bans(node text primary key, reason text, created_ts real, created_by text);
create table if not exists allow(client text primary key, prefix integer default 0, note text, created_ts real);
create table if not exists refusals(id integer primary key, ts real, last_ts real, n integer default 1, rule text,
  client text, username text, topic text, ip text);
create index if not exists refusals_ts on refusals(last_ts);
create table if not exists blocks(ip text primary key, reason text, source text, created_ts real, expires_ts real,
  active integer default 1, applied integer default 0, removed_ts real);
create table if not exists events(id integer primary key, ts real, kind text, data text, posted integer default 0);
'''

_local = threading.local()

def db():
    c = getattr(_local, 'c', None)
    if c is None:
        # The guard opens this as root, in a folder the ncmesh account can write: never through a symlink (SQLite
        # itself refuses symlinked -wal and -shm files, and names the file it really opened, links resolved)
        if os.path.islink(DB): raise RuntimeError('%s is a symlink: not opening it' % DB)
        c = sqlite3.connect(DB, timeout=10, isolation_level=None)
        if c.execute('pragma database_list').fetchone()[2] != os.path.abspath(DB):
            c.close(); raise RuntimeError('%s resolved somewhere else: not using it' % DB)
        c.row_factory = sqlite3.Row
        c.execute('pragma journal_mode=wal'); c.execute('pragma synchronous=normal'); c.execute('pragma busy_timeout=10000')
        _local.c = c
    return c

def close_db():
    """Each request runs in its own thread: close its connection when the request ends. (A connection is in a reference
    cycle through its statement cache, so a dead thread's one waits for the garbage collector, and the open files ran out.)"""
    c = getattr(_local, 'c', None)
    if c is not None: _local.c = None; c.close()

def setup():
    db().executescript(SCHEMA)
    if 'removed_ts' not in {r[1] for r in db().execute('pragma table_info(blocks)')}:
        db().execute('alter table blocks add column removed_ts real')

def node_of(client):
    m = NODE.search(client or '')
    return '!' + m.group(1).lower() if m else None

def event(kind, **data):
    """A change worth telling Discord about (mqtt_guard.py posts these)."""
    db().execute('insert into events(ts, kind, data) values(?,?,?)', (time.time(), kind, json.dumps(data)))

# ---------------------------------------------------------------- lists (used by the admin page too)

def bans():
    return [dict(r) for r in db().execute('select * from bans order by created_ts desc')]

def ban(node, reason, by='admin page'):
    node = (node or '').strip().lower()
    if not node.startswith('!'): node = '!' + node
    if not ID_SEG.match(node): raise ValueError('a radio id looks like !a20a1010')
    db().execute('insert into bans(node, reason, created_ts, created_by) values(?,?,?,?) on conflict(node) do update set '
                 'reason=excluded.reason', (node, (reason or '')[:300], time.time(), by))
    event('ban', node=node, reason=reason, by=by)
    return node

def unban(node, by='admin page'):
    if db().execute('delete from bans where node=?', (node,)).rowcount:
        event('unban', node=node, by=by)

def allowlist():
    return [dict(r) for r in db().execute('select * from allow order by client')]

def allow_add(client, prefix, note):
    client = (client or '').strip()
    if not client or len(client) > 100: raise ValueError('client id needed')
    db().execute('insert into allow(client, prefix, note, created_ts) values(?,?,?,?) on conflict(client) do update set '
                 'prefix=excluded.prefix, note=excluded.note', (client, int(bool(prefix)), (note or '')[:200], time.time()))
    event('allow', client=client, prefix=bool(prefix), note=note)

def allow_remove(client):
    if db().execute('delete from allow where client=?', (client,)).rowcount:
        event('unallow', client=client)

def blocks(active_only=True):
    q = 'select * from blocks' + (' where active=1 and (expires_ts is null or expires_ts>?)' if active_only else '') + ' order by created_ts desc'
    return [dict(r) for r in db().execute(q, (time.time(),) if active_only else ())]

def block(ip, hours, reason, source='manual', **extra):
    import ipaddress
    a = ipaddress.ip_address((ip or '').strip())
    if a.is_private or a.is_loopback or a.is_link_local or a.is_multicast or a.is_unspecified or a.is_reserved:
        raise ValueError('%s is a local or special address: blocking it could cut off this server or the LAN' % a)
    ip = str(a)
    hours = float(hours) if hours not in (None, '') else 24
    if not 0 < hours <= 24 * 365: raise ValueError('hours must be between 0 and 8760')
    exp = time.time() + hours * 3600
    db().execute('insert into blocks(ip, reason, source, created_ts, expires_ts, active, applied) values(?,?,?,?,?,1,0) '
                 'on conflict(ip) do update set reason=excluded.reason, source=excluded.source, created_ts=excluded.created_ts, '
                 'expires_ts=excluded.expires_ts, active=1, applied=0', (ip, (reason or '')[:300], source, time.time(), exp))
    event('block', ip=ip, hours=hours, reason=reason, source=source, **extra)
    return ip

def unblock(ip, by='admin page'):
    if db().execute('update blocks set active=0, applied=0, removed_ts=? where ip=? and active=1', (time.time(), ip)).rowcount:
        event('unblock', ip=ip, by=by)

def explain(r):
    """A refusal row in plain words, with what the owner would change."""
    rule, topic, user = r.get('rule'), r.get('topic') or '', r.get('username') or ''
    if rule == 'login': return 'wrong username or password (username "%s")' % user[:40]
    if rule == 'client-id': return "client id isn't a Meshtastic radio (!xxxxxxxx) or app: a script, bridge or other MQTT program. Allow it if you know whose it is"
    if rule == 'banned': return 'this radio is banned'
    if rule == 'banned-topic': return 'published under a banned radio id'
    if rule == 'not-own-topic':
        return "published under %s but the client is %s: relaying another radio's uploads (a bridge)" % (topic.split('/')[-1], node_of(r.get('client')) or 'a different radio')
    if rule == 'outside':
        if topic.startswith('msh/UNSET/'): return "the radio's LoRa region isn't set, so it uploads to msh/UNSET/ (fix: set the region to US)"
        if topic.startswith('msh/') and not topic.startswith('msh/US'): return 'root topic is set to "msh" instead of "msh/US" (fix: MQTT root topic msh/US)'
        return 'topic outside msh/US/'
    return RULES.get(rule, rule)

def refusals(hours=24, limit=300):
    rows = [dict(r) for r in db().execute('select * from refusals where last_ts>? order by last_ts desc limit ?',
                                          (time.time() - hours * 3600, limit))]
    for r in rows: r['why'] = explain(r); r['strike'] = r['rule'] in STRIKE_RULES
    return rows

def tried_from(ip, limit=4):
    """What an address was refused for: the client ids and usernames behind its block."""
    rows = db().execute('select rule, client, username, topic, sum(n) n from refusals where ip=? group by rule, client, username '
                        'order by n desc limit ?', (ip, limit)).fetchall()
    return [dict(r, why=explain(dict(r))) for r in rows]

def counts(hours=24):
    return {r['rule']: r['n'] for r in db().execute('select rule, sum(n) n from refusals where last_ts>? group by rule',
                                                    (time.time() - hours * 3600,))}

# ---------------------------------------------------------------- the checker

class Checker:
    def __init__(self):
        self.conf = {}; self.conf_mtime = 0
        self.banned = set(); self.allow_exact = set(); self.allow_prefix = ()
        self.lists_ts = 0
        self.owner = {}          # client id without a radio id in it -> (the first radio id it published under, last seen)
        self.recent = {}         # (rule, client, topic) -> (refusal row id, when the row started): repeats within ROW_SPAN share it
        self.lock = threading.Lock()
        self.stats = {'logins': 0, 'publishes': 0, 'refused': 0, 'started': time.time()}

    def refresh(self):
        try:
            m = os.path.getmtime(CONF)
            if m != self.conf_mtime: self.conf, self.conf_mtime = json.load(open(CONF)), m
        except (OSError, ValueError) as e:
            print('mqtt-auth: config %s: %r%s' % (CONF, e, '' if self.conf.get('users') else ' (no accounts loaded: EVERY LOGIN IS REFUSED)'), flush=True)
        if time.time() - self.lists_ts > 5:
            self.banned = {r[0] for r in db().execute('select node from bans')}
            rows = db().execute('select client, prefix from allow').fetchall()
            self.allow_exact = {r[0] for r in rows if not r[1]}
            self.allow_prefix = tuple(r[0] for r in rows if r[1])
            self.lists_ts = time.time()

    def refuse(self, rule, client, username, topic=None):
        t = time.time(); key = (rule, client, topic)
        with self.lock:
            self.stats['refused'] += 1
            hit = self.recent.get(key)
            if hit and t - hit[1] < ROW_SPAN:
                db().execute('update refusals set n=n+1, last_ts=? where id=?', (t, hit[0]))
            else:
                i = db().execute('insert into refusals(ts, last_ts, rule, client, username, topic) values(?,?,?,?,?,?)',
                                 (t, t, rule, (client or '')[:120], (username or '')[:60], (topic or '')[:200])).lastrowid
                self.recent[key] = (i, t)
            if len(self.recent) > 20000:
                self.recent = {k: v for k, v in self.recent.items() if t - v[1] < ROW_SPAN}
        return False

    def user(self, username, password, client):
        self.refresh(); self.stats['logins'] += 1
        users = self.conf.get('users', {})
        if username not in users or not hmac.compare_digest(str(users[username]).encode(), (password or '').encode()):
            return self.refuse('login', client, username)
        if username in self.conf.get('local_users', []): return True
        ok = RADIO.match(client or '') or APP.match(client or '') or client in self.allow_exact or (client or '').startswith(self.allow_prefix or ('\0',))
        if not ok: return self.refuse('client-id', client, username)
        node = node_of(client)
        if node and node in self.banned: return self.refuse('banned', client, username)
        return True

    def acl(self, username, client, topic, acc):
        self.refresh()
        if username in self.conf.get('local_users', []): return True
        if topic == '/will': return False   # the iPhone app's last will: asked when its socket drops (it reconnects every minute); not worth a row
        if topic.startswith('$') or not topic.startswith('msh/US/'): return self.refuse('outside', client, username, topic)
        if acc in (1, 4): return True     # reading (normally granted by the files backend before we're asked)
        self.stats['publishes'] += 1
        segs = topic.split('/')
        for s in segs:
            if ID_SEG.match(s) and s in self.banned: return self.refuse('banned-topic', client, username, topic)
        last = segs[-1]
        if ID_SEG.match(last):
            own = node_of(client)
            if own is None:
                with self.lock:
                    o = self.owner.get(client)
                    if o is None or time.time() - o[1] > 86400: o = (last, 0)
                    self.owner[client] = (o[0], time.time())
                    if len(self.owner) > 50000: self.owner = {k: v for k, v in self.owner.items() if time.time() - v[1] < 86400}
                own = o[0]
            if last != own: return self.refuse('not-own-topic', client, username, topic)
        return True

CHECK = Checker()

class Server(ThreadingHTTPServer):
    request_queue_size = 64   # a broker restart sends every client's login at once (the default queue is 5)

class H(BaseHTTPRequestHandler):
    server_version = 'ncmesh-mqtt-auth'
    def log_message(self, *a): pass
    def finish(self):
        try: super().finish()
        finally: close_db()
    def answer(self, ok):
        body = b'ok' if ok else b'no'
        self.send_response(200 if ok else 403)
        self.send_header('Content-Type', 'text/plain'); self.send_header('Content-Length', str(len(body)))
        self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        if self.path == '/health':
            CHECK.refresh()
            ok = bool(CHECK.conf.get('users'))
            body = json.dumps(dict(CHECK.stats, config=ok)).encode()
            self.send_response(200 if ok else 503); self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
        else: self.answer(False)
    def do_POST(self):
        try:
            n = int(self.headers.get('Content-Length') or 0)
            p = json.loads(self.rfile.read(min(n, 65536)) or b'{}')
            if self.path == '/user': return self.answer(CHECK.user(p.get('username', ''), p.get('password', ''), p.get('clientid', '')))
            if self.path == '/acl': return self.answer(CHECK.acl(p.get('username', ''), p.get('clientid', ''), p.get('topic', ''), int(p.get('acc', 0))))
            return self.answer(False)   # /superuser and anything else: no
        except Exception as e:
            print('mqtt-auth: %s failed: %r' % (self.path, e), flush=True)
            self.send_response(500); self.end_headers()

def prune():
    while True:
        time.sleep(3600)
        try:
            db().execute('delete from refusals where last_ts<?', (time.time() - KEEP,))
            db().execute('delete from events where posted=1 and ts<?', (time.time() - KEEP,))
            db().execute('delete from blocks where active=0 and applied=1 and created_ts<?', (time.time() - KEEP,))
        except Exception as e:
            print('mqtt-auth: prune failed: %r' % e, flush=True)

if __name__ == '__main__':
    setup(); CHECK.refresh()
    threading.Thread(target=prune, daemon=True).start()
    print('mqtt-auth: listening on %s:%d' % LISTEN, flush=True)
    Server(LISTEN, H).serve_forever()

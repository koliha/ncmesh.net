"""The admin page's System tab: the machine, the site's processes, the database, the MQTT broker, the tile store, and
the outside services the site uses. nginx guards /admin/ with a password (server/nginx-ncmesh.conf); this module only
answers what the service is asked on 127.0.0.1."""
import json, os, shutil, socket, subprocess, threading, time, urllib.error, urllib.request

STARTED = time.time()
DB = os.environ.get('NCMESH_DB', '/var/lib/ncmesh/ncmesh.db')
LIVE = '/var/www/ncmesh'                      # the live checkout (pulled from GitHub by ncmesh_pull.sh)
TILES = '/var/tiles-ncmesh/tiles/dark'
TILE_LOG = '/var/log/ncmesh/tiles-esri.log'
UNITS = (('nginx', 'web server'), ('ncmesh-api', 'site data service'), ('mosquitto', 'MQTT broker'),
         ('ncmesh-mqtt-auth', 'MQTT checker'), ('ncmesh-mqtt-guard', 'MQTT guard (firewall, Discord)'),
         ('ncmesh-onair', 'On Air (Discord relay)'))
INVITE = 'AUjz5RGGVu'                         # the Discord invite the site links (build.py DISCORD)
REPO = os.environ.get('NCMESH_REPO', 'koliha/ncmesh.net')   # GitHub repo the live checkout pulls from
_cpu_last, _cache = {}, {}
_health = {'checks': {}, 'ts': 0}

def cached(key, ttl, fn):
    v = _cache.get(key)
    if v and v[0] > time.time(): return v[1]
    out = fn(); _cache[key] = (time.time() + ttl, out); return out

def get(url, timeout=10, headers=None):
    req = urllib.request.Request(url, headers=dict({'User-Agent': 'ncmesh.net admin'}, **(headers or {})))
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, dict(r.headers), r.read(1 << 20)

# ---------------------------------------------------------------- machine

def _unit(unit):
    """Main pid, state and start time of a systemd unit, plus CPU % (since the last look) and memory of its processes."""
    out = {'unit': unit, 'pid': None, 'state': 'unknown', 'cpu': None, 'rss_mb': None, 'since': None}
    try:
        kv = dict(l.split('=', 1) for l in subprocess.run(
            ['systemctl', 'show', unit, '-p', 'MainPID,ActiveState,ControlGroup,ActiveEnterTimestampMonotonic'],
            capture_output=True, text=True, timeout=5).stdout.split('\n') if '=' in l)
    except Exception:
        return out
    out['state'] = kv.get('ActiveState', 'unknown')
    pid = int(kv.get('MainPID') or 0) or None
    out['pid'] = pid
    if kv.get('ActiveEnterTimestampMonotonic', '0') != '0':
        out['since'] = round(time.clock_gettime(time.CLOCK_MONOTONIC) - int(kv['ActiveEnterTimestampMonotonic']) / 1e6)
    pids = []
    cg = kv.get('ControlGroup')
    if cg:
        try: pids = [int(x) for x in open('/sys/fs/cgroup%s/cgroup.procs' % cg).read().split()]
        except OSError: pids = [pid] if pid else []
    ticks = rss = 0
    for p in pids:
        try:
            st = open('/proc/%d/stat' % p).read().rsplit(')', 1)[1].split()
            ticks += int(st[11]) + int(st[12])
            for line in open('/proc/%d/status' % p):
                if line.startswith('VmRSS:'): rss += int(line.split()[1])
        except (OSError, IndexError, ValueError):
            pass
    if pids:
        t = time.time(); last = _cpu_last.get(unit)
        if last and t > last[0]: out['cpu'] = max(0, round(100 * (ticks - last[1]) / os.sysconf('SC_CLK_TCK') / (t - last[0])))
        _cpu_last[unit] = (t, ticks)
        out['rss_mb'] = round(rss / 1024)
        out['procs'] = len(pids)
    return out

def system():
    mem = {}
    try:
        for line in open('/proc/meminfo'):
            k, v = line.split(':'); mem[k] = int(v.split()[0]) // 1024
    except OSError: pass
    disk = shutil.disk_usage('/')
    try: up = float(open('/proc/uptime').read().split()[0])
    except OSError: up = None
    return {'host': socket.gethostname(), 'load': os.getloadavg(), 'cpus': os.cpu_count(), 'mem_total_mb': mem.get('MemTotal'), 'mem_avail_mb': mem.get('MemAvailable'),
            'disk_free_gb': round(disk.free / 1e9, 1), 'disk_used_pct': round(100 * disk.used / disk.total),
            'boot_uptime_sec': up, 'service_uptime_sec': round(time.time() - STARTED)}

def tile_store():
    """Tiles on disk (counted every 10 minutes: a walk over ~130,000 files) and Esri fetches this month."""
    def count():
        n = size = 0
        for root, _, files in os.walk(TILES):
            for f in files:
                n += 1
                try: size += os.path.getsize(os.path.join(root, f))
                except OSError: pass
        return {'tiles': n, 'bytes': size}
    out = dict(cached('tilecount', 600, count))
    month = time.strftime('%Y-%m'); fetched = errors = 0; last = None
    try:
        with open(TILE_LOG) as f:
            for line in f:
                p = line.split()
                if len(p) < 3 or not p[0].startswith(month): continue
                if p[1] == '200': fetched += 1
                elif p[1] not in ('404', '429'): errors += 1
                last = (p[0], p[1])
    except OSError: pass
    out.update(month=month, fetched=fetched, errors=errors, last=last)
    out['prefetch_running'] = bool(subprocess.run(['pgrep', '-f', 'tiles_prefetch.sh'], capture_output=True).stdout.strip())
    return out

def live_commit():
    """The live checkout's commit, read from .git (the service may not run git on root's checkout)."""
    try:
        head = open(os.path.join(LIVE, '.git/HEAD')).read().strip()
        if not head.startswith('ref: '): return head[:40]
        ref = head[5:]
        p = os.path.join(LIVE, '.git', ref)
        if os.path.exists(p): return open(p).read().strip()
        for line in open(os.path.join(LIVE, '.git/packed-refs')):
            if line.rstrip().endswith(' ' + ref): return line.split()[0]
    except OSError:
        return None

# ---------------------------------------------------------------- outside services

def _check(key, label, fn):
    t = time.time()
    try:
        ok, detail = fn()
        state = 'ok' if ok else 'down'
    except Exception as e:
        state, detail = 'down', '%s: %s' % (type(e).__name__, str(e)[:160])
    prev = _health['checks'].get(key, {})
    fails = 0 if state == 'ok' else prev.get('fails', 0) + 1
    _health['checks'][key] = {'key': key, 'label': label, 'state': state, 'detail': detail, 'checked': t,
                              'ok': t if state == 'ok' else prev.get('ok'), 'fails': fails}

def _checks(broker, last_packet):
    def mqtt():
        return broker['online'], 'mqtt.ncmesh.net: %s connections, up %s' % (broker['clients'], _dur(broker['uptime'])) if broker['online'] else 'mosquitto is not running'
    def collector():
        age = time.time() - (last_packet or 0)
        return age < 900, 'last packet %s ago' % _dur(age) if last_packet else 'no packets yet'
    def cloudflare():
        st, h, _ = get('https://ncmesh.net/api/stats')
        ray = {k.lower(): v for k, v in h.items()}.get('cf-ray')
        return st == 200 and bool(ray), 'ncmesh.net answered %s through Cloudflare (ray %s)' % (st, ray or 'missing')
    def esri():
        ts = tile_store()
        if not ts['last']: return True, 'no fetches this month yet; %s tiles stored' % format(ts['tiles'], ',')
        when, st = ts['last']
        return st in ('200', '404', '429'), 'last fetch %s answered %s; %s this month' % (when[:16].replace('T', ' '), st, format(ts['fetched'], ','))
    def github():
        st, _, body = get('https://api.github.com/repos/%s/commits/main' % REPO, headers={'Accept': 'application/vnd.github+json'})
        sha = json.loads(body)['sha']; mine = live_commit()
        return True, ('live site is on GitHub main (%s)' % sha[:7]) if mine == sha else 'GitHub main is %s, the live site %s (pulled every 8 h)' % (sha[:7], (mine or '?')[:7])
    def discord():
        st, _, body = get('https://discord.com/api/v10/invites/%s?with_counts=true' % INVITE)
        d = json.loads(body)
        return st == 200, 'invite works: %s members, %s online' % (format(d.get('approximate_member_count', 0), ','), format(d.get('approximate_presence_count', 0), ','))
    def geoip():
        import visitors
        age = visitors.geo_age()
        return age is not None and age < 40 * 86400, ('DB-IP Lite, %s old' % _dur(age)) if age is not None else 'not downloaded yet'
    def mqttexport():
        d = json.load(open('/var/lib/ncmesh/mqtt_clients.json'))
        age = time.time() - d.get('updated', 0)
        return age < 300, 'MQTT clients exported %s ago: %d connections' % (_dur(age), len(d.get('clients', [])))
    def checker():
        try:
            st, _, body = get('http://127.0.0.1:8089/health', timeout=3)
        except urllib.error.HTTPError as e:
            if e.code == 503: return False, 'its config (/etc/ncmesh/mqtt-auth.json) is not loaded: every login is refused'
            raise
        d = json.loads(body)
        return st == 200, '%s logins, %s publishes, %s refused since it started %s ago' % (
            format(d['logins'], ','), format(d['publishes'], ','), format(d['refused'], ','), _dur(time.time() - d['started']))
    def guard():
        u = _unit('ncmesh-mqtt-guard')
        import sqlite3
        c = sqlite3.connect('file:/var/lib/ncmesh/mqtt_auth.db?mode=ro', uri=True, timeout=5)
        try:
            waiting = c.execute('select count(*) from events where posted=0').fetchone()[0]
            nblocks = c.execute('select count(*) from blocks where active=1 and expires_ts>?', (time.time(),)).fetchone()[0]
        finally: c.close()
        return u['state'] == 'active' and waiting < 20, '%s · %d firewall blocks · %d Discord posts waiting' % (u['state'], nblocks, waiting)
    slow = {'github': 600, 'discord': 600}   # outside APIs with rate limits: every 10 minutes, not every 2
    for key, label, fn in (('mqtt', 'MQTT broker', mqtt), ('collector', 'Data collector', collector), ('cloudflare', 'Cloudflare', cloudflare),
                           ('esri', 'Esri tiles', esri), ('github', 'GitHub', github), ('discord', 'Discord invite', discord),
                           ('geoip', 'GeoIP', geoip), ('mqttexport', 'MQTT client export', mqttexport), ('checker', 'MQTT checker', checker),
                           ('guard', 'MQTT guard', guard)):
        prev = _health['checks'].get(key)
        if key in slow and prev and time.time() - prev['checked'] < slow[key]: continue
        _check(key, label, fn)
    _health['ts'] = time.time()

def start_checks(broker_fn, last_packet_fn):
    def loop():
        while True:
            try: _checks(broker_fn(), last_packet_fn())
            except Exception as e: print('admin checks failed: %r' % e, flush=True)
            time.sleep(120)
    threading.Thread(target=loop, daemon=True, name='admin-checks').start()

def health():
    return list(_health['checks'].values())

def _dur(s):
    if s is None: return '?'
    s = int(s)
    return '%dd %dh' % (s // 86400, s % 86400 // 3600) if s >= 86400 else '%dh %dm' % (s // 3600, s % 3600 // 60) if s >= 3600 else '%dm' % (s // 60) if s >= 60 else '%ds' % s

def processes():
    return [dict(_unit(u), role=r) for u, r in UNITS]

def db_info(q):
    size = sum(os.path.getsize(DB + s) for s in ('', '-wal', '-shm') if os.path.exists(DB + s))
    one = lambda sql: q(sql)[0][0]
    return {'bytes': size, 'nodes': one('select count(*) from nodes'), 'messages': one('select count(*) from messages'),
            'oldest_message': one('select min(rx) from messages'), 'links': one('select count(*) from links'),
            'telemetry': one('select count(*) from telem'), 'page_visits': one('select count(*) from page_visits')}


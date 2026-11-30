"""Who's on ncmesh.net, for the admin page's Online tab.

Each open page polls /api/seen every 30 seconds with a random browser id, the page it's on and whether its tab is in
the background. A row in page_visits is one stretch of one browser on one page (address, id, user agent, start, end),
kept PAGE_DAYS. LAN and loopback addresses aren't logged.

Addresses: the site comes through Cloudflare, so nginx's X-Real-IP is a Cloudflare edge; the visitor is in
CF-Connecting-IP, believed only when the connection really came from Cloudflare's published ranges. Display only:
the admin's LAN check never uses it.

Location: DB-IP's free "IP to City Lite" database (CC BY 4.0, https://db-ip.com), read locally so visitor addresses
never go to a lookup service; downloaded to /var/lib/ncmesh on first use and refreshed monthly. Reverse DNS and whois
(the system `whois` tool) run in the background and are kept in ip_info for a week.

MQTT: who is connected to our broker comes from /var/lib/ncmesh/mqtt_clients.json (root's minute export,
server/export_mqtt_clients.py: address, port, client id, connected since). The service samples it every minute into
mqtt_sessions (address, client id, the radio's node id when the client id has one, start, end), kept PAGE_DAYS, and the
addresses get the same location, whois and reverse DNS as web visitors."""
import functools, gzip, ipaddress, json, os, re, socket, sqlite3, subprocess, threading, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

DATA = os.path.dirname(os.environ.get('NCMESH_DB', '/var/lib/ncmesh/ncmesh.db'))
GEO_PATH = os.path.join(DATA, 'dbip-city-lite.mmdb')
GEO_URL = 'https://download.db-ip.com/free/dbip-city-lite-{:%Y-%m}.mmdb.gz'
GEO_MAX_AGE = 35 * 86400
GEO_MAX_GZ, GEO_MAX = 300 << 20, 1 << 30
WINDOW = 90              # a browser counts as here this long after its last poll
MAX = 5000               # browsers remembered at most
PAGE_DAYS = 30           # page time kept
LOOKUP_KEEP = 7 * 86400  # whois and reverse DNS redone after a week
REPORT_LOOKUPS = 40      # lookups one report may start
MQTT_FILE = os.path.join(DATA, 'mqtt_clients.json')
NODE_ID = re.compile(r'!([0-9a-f]{8})', re.I)
PAGES = {'home', 'start', 'map', 'messages', 'devices', 'meshcore', 'status', 'about'}

CLOUDFLARE = [ipaddress.ip_network(n) for n in (
    '173.245.48.0/20', '103.21.244.0/22', '103.22.200.0/22', '103.31.4.0/22', '141.101.64.0/18', '108.162.192.0/18',
    '190.93.240.0/20', '188.114.96.0/20', '197.234.240.0/22', '198.41.128.0/17', '162.158.0.0/15', '104.16.0.0/13',
    '104.24.0.0/14', '172.64.0.0/13', '131.0.72.0/22', '2400:cb00::/32', '2606:4700::/32', '2803:f800::/32',
    '2405:b500::/32', '2405:8100::/32', '2a06:98c0::/29', '2c0f:f248::/32')]

SCHEMA = '''
create table if not exists page_visits(id integer primary key, ip text, vid text, ua text, page text,
  background integer, start_ts real, end_ts real);
create index if not exists page_visits_end on page_visits(end_ts);
create index if not exists page_visits_ip on page_visits(ip, end_ts);
create table if not exists ip_info(ip text primary key, owner text, via text, owner_ts real, dns text, dns_ts real);
create table if not exists mqtt_sessions(id integer primary key, ip text, client text, node text, start_ts real, end_ts real);
create index if not exists mqtt_sessions_end on mqtt_sessions(end_ts);
create index if not exists mqtt_sessions_ip on mqtt_sessions(ip, end_ts);
'''

_lock = threading.Lock()
_browsers = {}   # browser id -> {ip, ua, ts}
_pages = {}      # browser id -> its open stretch {id, ip, vid, ua, page, bg, start, last, saved}
_closed = []     # stretches ended since the last flush
_rdns, _whois = {}, {}
_pool = ThreadPoolExecutor(3, thread_name_prefix='lookup')
_geo = {'reader': None, 'mtime': 0, 'loading': False}
_db_local = threading.local()

def db():
    c = getattr(_db_local, 'c', None)
    if c is None:
        c = sqlite3.connect(os.environ.get('NCMESH_DB', '/var/lib/ncmesh/ncmesh.db'), timeout=10, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute('pragma journal_mode=wal'); c.execute('pragma synchronous=normal')
        _db_local.c = c
    return c

def close_db():
    """The API's request threads call this when a request ends: a connection left to a dead thread waits for the garbage
    collector (it is in a reference cycle through its statement cache), and the open files run out."""
    c = getattr(_db_local, 'c', None)
    if c is not None: _db_local.c = None; c.close()

def _addr(s):
    try: return ipaddress.ip_address((s or '').strip())
    except ValueError: return None

def _public(ip):
    a = _addr(ip)
    return a is not None and not a.is_private and not a.is_loopback

def client_ip(headers, peer):
    """The visitor's address as best we can tell (display only): peer is nginx's X-Real-IP."""
    a = _addr(peer)
    if a and any(a in n for n in CLOUDFLARE):
        cf = _addr(headers.get('CF-Connecting-IP'))
        if cf: return str(cf)
    return peer or ''

# ---------------------------------------------------------------- tracking

def seen(headers, peer, v, page, hidden):
    """A browser polled from `page`: remember it, and extend its stretch there or start a new one."""
    v = (v or '')[:64]
    if not v or page not in PAGES: return
    ip = client_ip(headers, peer)
    if not _public(ip): return
    ua = (headers.get('User-Agent') or '')[:200]
    t, bg = time.time(), 1 if hidden else 0
    with _lock:
        if v in _browsers or len(_browsers) < MAX:
            _browsers[v] = {'ip': ip, 'ua': ua, 'ts': t}
        cur = _pages.get(v)
        live = cur is not None and t - cur['last'] <= WINDOW
        if live:
            cur['last'] = t
            if (cur['ip'], cur['page'], cur['bg']) == (ip, page, bg): return
        elif cur is None and len(_pages) >= MAX:
            return
        _pages[v] = {'id': None, 'ip': ip, 'vid': v, 'ua': ua, 'page': page, 'bg': bg, 'start': t, 'last': t, 'saved': None}
        if cur is not None and len(_closed) < MAX: _closed.append(cur)
    rdns(ip); whois(ip)   # look new addresses up while they're here

def flush():
    """Write the stretches ended or run on since the last flush; forget browsers gone longer than WINDOW."""
    t = time.time()
    with _lock:
        segs = _closed[:] + list(_pages.values()); _closed.clear()
        for v in [v for v, s in _pages.items() if t - s['last'] > WINDOW]: del _pages[v]
        for v in [v for v, b in _browsers.items() if t - b['ts'] > WINDOW]: del _browsers[v]
    c = db()
    c.execute('begin')
    try:
        for s in segs:
            if s['saved'] == s['last']: continue
            if s['id'] is None:
                s['id'] = c.execute('insert into page_visits(ip, vid, ua, page, background, start_ts, end_ts) values(?,?,?,?,?,?,?)',
                                    (s['ip'], s['vid'], s['ua'], s['page'], s['bg'], s['start'], s['last'])).lastrowid
            else:
                c.execute('update page_visits set end_ts=? where id=?', (s['last'], s['id']))
            s['saved'] = s['last']
        c.execute('commit')
    except Exception:
        c.execute('rollback'); raise

def prune():
    old = time.time() - LOOKUP_KEEP
    for cache in (_rdns, _whois):
        for ip in [ip for ip, v in list(cache.items()) if v[1] < old]: cache.pop(ip, None)
    c = db()
    c.execute('delete from page_visits where end_ts < ?', (time.time() - PAGE_DAYS * 86400,))
    c.execute('delete from mqtt_sessions where end_ts < ?', (time.time() - PAGE_DAYS * 86400,))
    c.execute('delete from ip_info where ip not in (select ip from page_visits union select ip from mqtt_sessions) and coalesce(owner_ts, dns_ts, 0) < ?',
              (time.time() - LOOKUP_KEEP,))

def start():
    db().executescript(SCHEMA)
    for r in db().execute('select * from ip_info'):
        if r['owner_ts']: _whois[r['ip']] = ({'owner': r['owner'] or '', 'via': r['via'] or ''}, r['owner_ts'])
        if r['dns_ts']: _rdns[r['ip']] = (r['dns'] or '', r['dns_ts'])
    for r in db().execute('select id, ip, client, end_ts from mqtt_sessions where end_ts > ?', (time.time() - 180,)):
        _mqtt_open[(r['ip'], r['client'] or '')] = {'id': r['id'], 'last': r['end_ts']}   # sessions still running across a restart
    def loop():
        n = 0
        while True:
            try: mqtt_sample()
            except Exception as e: print('visitors: mqtt sample failed: %r' % e, flush=True)
            time.sleep(60); n += 1
            try:
                flush()
                if n % 60 == 0: prune()
            except Exception as e:
                print('visitors: flush failed: %r' % e, flush=True)
    threading.Thread(target=loop, daemon=True, name='visitors').start()
    try: _reader()   # open the GeoIP database, or start its download, now rather than at the first lookup
    except Exception as e: print('GeoIP: %r' % e, flush=True)

# ---------------------------------------------------------------- MQTT

_mqtt_open = {}   # (ip, client) -> {id, last}: the session row being extended

def mqtt_now():
    """The broker's connections from outside right now: [{ip, client, node, since}] (empty if the export is stale)."""
    try: d = json.load(open(MQTT_FILE))
    except (OSError, ValueError): return []
    if time.time() - d.get('updated', 0) > 300: return []
    out = []
    for c in d.get('clients', []):
        if not _public(c.get('ip')): continue
        m = NODE_ID.search(c.get('client') or '')
        out.append({'ip': c['ip'], 'client': c.get('client'), 'node': '!' + m.group(1).lower() if m else None, 'since': c.get('since')})
    return out

def mqtt_sample():
    t = time.time(); now = mqtt_now(); seen = set()
    c = db(); c.execute('begin')
    try:
        for x in now:
            k = (x['ip'], x['client'] or ''); seen.add(k)
            s = _mqtt_open.get(k)
            if s and t - s['last'] <= 180:
                s['last'] = t; c.execute('update mqtt_sessions set end_ts=? where id=?', (t, s['id']))
            else:
                start = x['since'] if x['since'] and x['since'] < t else t
                i = c.execute('insert into mqtt_sessions(ip, client, node, start_ts, end_ts) values(?,?,?,?,?)',
                              (x['ip'], x['client'], x['node'], start, t)).lastrowid
                _mqtt_open[k] = {'id': i, 'last': t}
        c.execute('commit')
    except Exception:
        c.execute('rollback'); raise
    for k in [k for k in _mqtt_open if k not in seen]: del _mqtt_open[k]
    for ip in {x['ip'] for x in now}: rdns(ip); whois(ip)

def node_names(ids):
    """{'!a20a1010': ['ABCD', 'Some Radio']}: short and long names for the node ids we know."""
    ids = [i for i in set(ids) if i]
    if not ids: return {}
    nums = [int(i[1:], 16) for i in ids]
    return {'!%08x' % r['id']: [r['short_name'], r['long_name']] for r in
            db().execute('select id, short_name, long_name from nodes where id in (%s)' % ','.join('?' * len(nums)), nums)}

# ---------------------------------------------------------------- reports

def snapshot():
    """Who's here now, one row per address: browsers open, last seen, client, location, whois owner, reverse DNS."""
    t = time.time(); rows = {}
    with _lock:
        live = [(v, dict(b)) for v, b in _browsers.items() if t - b['ts'] <= WINDOW]
    for v, b in live:
        r = rows.setdefault(b['ip'], {'ip': b['ip'], 'browsers': 0, 'ua': b['ua'], 'ts': 0})
        r['browsers'] += 1; r['ts'] = max(r['ts'], b['ts'])
    with _lock:
        pages = {s['ip']: s['page'] for s in _pages.values() if t - s['last'] <= WINDOW}
    mq = mqtt_now(); names = node_names([x['node'] for x in mq])
    for x in mq:
        r = rows.setdefault(x['ip'], {'ip': x['ip'], 'browsers': 0, 'ua': '', 'ts': t})
        r['ts'] = t
        r.setdefault('mqtt', []).append({'client': x['client'], 'node': x['node'], 'name': names.get(x['node']), 'since': x['since']})
    out = []
    for r in rows.values():
        w = whois(r['ip'])
        out.append(dict(r, mqtt=r.get('mqtt', []), page=pages.get(r['ip']), geo=locate(r['ip']), dns=rdns(r['ip']),
                        owner=w['owner'] if w else None, via=w['via'] if w else None))
    out.sort(key=lambda r: -r['ts'])
    return {'visitors': out, 'web': len([r for r in out if r['browsers']]), 'mqtt': len([r for r in out if r['mqtt']]),
            'geo_ready': _geo['reader'] is not None, 'server_time': t,
            'attribution': 'IP geolocation by DB-IP (db-ip.com), CC BY 4.0'}

def page_report(hours=24, ip=None):
    """Page time per address over the last `hours` (seconds in front and in the background on each page, browsers seen);
    with `ip`, that address's stretches too, newest first."""
    left = [REPORT_LOOKUPS]
    def budget(fn, a):
        r = fn(a, lookup=left[0] > 0)
        if r is None and left[0] > 0: left[0] -= 1
        return r
    t = time.time()
    q, args = 'select * from page_visits where end_ts > ?', [t - hours * 3600]
    if ip: q, args = q + ' and ip=?', args + [ip]
    rows = [dict(r) for r in db().execute(q + ' order by start_ts desc', args)]
    with _lock:   # stretches still open and not flushed yet
        for s in _pages.values():
            if s['id'] is None and s['last'] > t - hours * 3600 and (not ip or s['ip'] == ip):
                rows.append({'ip': s['ip'], 'vid': s['vid'], 'ua': s['ua'], 'page': s['page'], 'background': s['bg'],
                             'start_ts': s['start'], 'end_ts': s['last']})
    by_ip, vids = {}, {}
    for r in rows:
        x = by_ip.setdefault(r['ip'], {'ip': r['ip'], 'pages': {}, 'first': r['start_ts'], 'last': r['end_ts'], 'ua': r['ua']})
        p = x['pages'].setdefault(r['page'], {'front': 0, 'background': 0})
        p['background' if r['background'] else 'front'] += r['end_ts'] - r['start_ts']
        x['first'], x['last'] = min(x['first'], r['start_ts']), max(x['last'], r['end_ts'])
        if r['vid']: vids.setdefault(r['ip'], set()).add(r['vid'])
    mq, args = 'select * from mqtt_sessions where end_ts > ?', [t - hours * 3600]
    if ip: mq, args = mq + ' and ip=?', args + [ip]
    sessions = [dict(r) for r in db().execute(mq + ' order by start_ts desc', args)]
    names = node_names([r['node'] for r in sessions])
    for r in sessions:
        r['name'] = names.get(r['node'])
        x = by_ip.setdefault(r['ip'], {'ip': r['ip'], 'pages': {}, 'first': r['start_ts'], 'last': r['end_ts'], 'ua': ''})
        x['first'], x['last'] = min(x['first'], r['start_ts']), max(x['last'], r['end_ts'])
        x['mqtt_secs'] = x.get('mqtt_secs', 0) + r['end_ts'] - max(r['start_ts'], t - hours * 3600)
        radios = x.setdefault('radios', [])
        if not any(y['client'] == r['client'] for y in radios):
            radios.append({'client': r['client'], 'node': r['node'], 'name': r['name']})
    for x in by_ip.values():
        x.setdefault('radios', []); x.setdefault('mqtt_secs', 0)
        x['browsers_seen'] = len(vids.get(x['ip'], ()))
        w = budget(whois, x['ip'])
        x['owner'] = w['owner'] if w else None
        x['geo'] = locate(x['ip']); x['place'] = (x['geo'] or {}).get('place')
        x['dns'] = budget(rdns, x['ip'])
    if ip: rows.sort(key=lambda r: -r['start_ts'])
    return {'ips': sorted(by_ip.values(), key=lambda x: -x['last']), 'stretches': rows[:500] if ip else [],
            'sessions': sessions[:200] if ip else [], 'hours': hours, 'server_time': t}

@functools.lru_cache(maxsize=8192)
def device_of(ua):
    """'phone', 'tablet', 'pc' or 'other' from a user agent."""
    u = ua or ''
    if not u: return 'other'
    if re.search(r'\biPad\b|\bTablet\b|\bKindle\b|\bSilk/|\bPlayBook\b', u) or (re.search(r'\bAndroid\b', u) and not re.search(r'\bMobile\b', u)):
        return 'tablet'
    if re.search(r'\biPhone\b|\biPod\b|\bAndroid\b.*\bMobile\b|\bMobile\b|\bwindows phone\b|\bBlackBerry\b', u, re.I): return 'phone'
    if re.search(r'\bWindows NT\b|\bMacintosh\b|\bX11\b|\bLinux\b|\bCrOS\b', u): return 'pc'
    return 'other'

def device_days(days=30):
    """One row per local day: distinct browsers by device. Today is the partial last row."""
    today = date.today(); first = today - timedelta(days=days - 1)
    since = datetime.combine(first, datetime.min.time()).timestamp()
    seen = {}
    for r in db().execute('select ip, vid, ua, start_ts, end_ts from page_visits where end_ts >= ?', (since,)):
        key, dev = r['vid'] or r['ip'], device_of(r['ua'])
        d = max(datetime.fromtimestamp(r['start_ts']).date(), first)
        while d <= min(datetime.fromtimestamp(r['end_ts']).date(), today):
            seen.setdefault(d, {}).setdefault(dev, set()).add(key); d += timedelta(days=1)
    out, d = [], first
    while d <= today:
        devs = seen.get(d, {})
        out.append(dict(day=d.isoformat(), **{k: len(devs.get(k, ())) for k in ('phone', 'tablet', 'pc', 'other')}))
        d += timedelta(days=1)
    return out

def online_count():
    t = time.time()
    with _lock:
        return len({b['ip'] for b in _browsers.values() if t - b['ts'] <= WINDOW})

def today_count():
    since = datetime.combine(date.today(), datetime.min.time()).timestamp()
    return db().execute('select count(distinct coalesce(vid, ip)) from page_visits where end_ts >= ?', (since,)).fetchone()[0]

# ---------------------------------------------------------------- GeoIP

def _download():
    try:
        for when in (datetime.now(), datetime.fromtimestamp(time.time() - 20 * 86400)):
            url, tmp = GEO_URL.format(when), GEO_PATH + '.tmp'
            try: r = urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'ncmesh.net'}), timeout=300)
            except Exception: continue
            n = 0
            with r, open(tmp + '.gz', 'wb') as f:
                while chunk := r.read(1 << 20):
                    n += len(chunk)
                    if n > GEO_MAX_GZ: raise ValueError('download too big')
                    f.write(chunk)
            n = 0
            with gzip.open(tmp + '.gz', 'rb') as src, open(tmp, 'wb') as dst:
                while chunk := src.read(1 << 20):
                    n += len(chunk)
                    if n > GEO_MAX: raise ValueError('unpacked too big')
                    dst.write(chunk)
            os.remove(tmp + '.gz'); os.replace(tmp, GEO_PATH)
            print('GeoIP database updated from %s' % url, flush=True)
            return
    except Exception as e:
        print('GeoIP download failed: %r' % e, flush=True)
        for x in (GEO_PATH + '.tmp', GEO_PATH + '.tmp.gz'):
            try: os.remove(x)
            except OSError: pass
    finally:
        _geo['loading'] = False

def _reader():
    try: mtime = os.path.getmtime(GEO_PATH)
    except OSError: mtime = 0
    if (not mtime or time.time() - mtime > GEO_MAX_AGE) and not _geo['loading']:
        _geo['loading'] = True
        threading.Thread(target=_download, daemon=True, name='geoip-download').start()
    if mtime and mtime != _geo['mtime']:
        import maxminddb
        _geo['reader'], _geo['mtime'] = maxminddb.open_database(GEO_PATH), mtime
    return _geo['reader']

def geo_age():
    try: return time.time() - os.path.getmtime(GEO_PATH)
    except OSError: return None

def locate(ip):
    a = _addr(ip)
    if not a: return None
    if a.is_private or a.is_loopback: return {'place': 'local network', 'lat': None, 'lon': None}
    try:
        r = _reader(); d = r.get(ip) if r else None
    except Exception:
        d = None
    if not d: return None
    name = lambda x: (x or {}).get('names', {}).get('en')
    loc = d.get('location') or {}
    place = ', '.join(x for x in (name(d.get('city')), name((d.get('subdivisions') or [{}])[0]), (d.get('country') or {}).get('iso_code')) if x)
    return {'place': place, 'lat': loc.get('latitude'), 'lon': loc.get('longitude')}

# ---------------------------------------------------------------- reverse DNS and whois

def _store(ip, **kv):
    now = time.time()
    if 'dns' in kv:
        db().execute('insert into ip_info(ip, dns, dns_ts) values(?,?,?) on conflict(ip) do update set dns=excluded.dns, dns_ts=excluded.dns_ts',
                     (ip, kv['dns'], now))
    else:
        db().execute('insert into ip_info(ip, owner, via, owner_ts) values(?,?,?,?) on conflict(ip) do update set owner=excluded.owner, '
                     'via=excluded.via, owner_ts=excluded.owner_ts', (ip, kv['owner'], kv['via'], now))

def _lookup_dns(ip):
    try: name = socket.gethostbyaddr(ip)[0]
    except Exception: name = ''
    _rdns[ip] = (name, time.time())
    try: _store(ip, dns=name)
    except Exception: pass

def rdns(ip, lookup=True):
    """The address's name if known; None while it's being looked up."""
    if not _public(ip): return ''
    hit = _rdns.get(ip)
    if hit and hit[0] is not None and time.time() - hit[1] < LOOKUP_KEEP: return hit[0]
    if lookup and not (hit and hit[0] is None and time.time() - hit[1] < 300):
        _rdns[ip] = (None, time.time()); _pool.submit(_lookup_dns, ip)
    return None

# Organization lines in ARIN, RIPE, APNIC, LACNIC and rwhois answers: the registry's allocation first (the ISP), then
# whoever it was reassigned to. The last is who has the address; the first, if different, is who they get it through.
_OWNER = re.compile(r'^(?:network:)?(?:org-?name|custname|organi[sz]ation|owner|descr)\s*:\s*(.+)$', re.I | re.M)

def _clean(name):
    return re.sub(r'\s{2,}', ' ', re.sub(r'\s*\([A-Z0-9-]+\)$', '', name.strip()))

def _lookup_whois(ip):
    try:
        out = subprocess.run(['whois', ip], capture_output=True, text=True, timeout=20).stdout
        names = list(dict.fromkeys(_clean(m) for m in _OWNER.findall(out)))
        owner = names[-1] if names else ''
        via = names[0] if len(names) > 1 and names[0] != names[-1] else ''
    except Exception:
        owner, via = '', ''
    _whois[ip] = ({'owner': owner, 'via': via}, time.time())
    try: _store(ip, owner=owner, via=via)
    except Exception: pass

def whois(ip, lookup=True):
    """{owner, via} the address is registered to; None while it's being looked up."""
    if not _public(ip): return {'owner': '', 'via': ''}
    hit = _whois.get(ip)
    if hit and hit[0] is not None and time.time() - hit[1] < LOOKUP_KEEP: return hit[0]
    if lookup and not (hit and hit[0] is None and time.time() - hit[1] < 300):
        _whois[ip] = (None, time.time()); _pool.submit(_lookup_whois, ip)
    return None

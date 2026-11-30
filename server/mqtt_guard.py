#!/usr/bin/env python3
"""NC Mesh MQTT guard (root; unit ncmesh-mqtt-guard, runs the copy in /usr/local/lib/ncmesh). Every 15 seconds:

  1. Reads new lines of mosquitto's log to learn each client's address: "New client connected from IP:port as ID",
     and for refused logins the "New connection from IP:port" line just before "Client ID disconnected, not
     authorised." Fills in the address on the checker's refusals (mqtt_auth.db).
  2. Firewalls an address that keeps breaking the rules (STRIKES refusals that count, in WINDOW): a block for
     AUTO_HOURS, set from the admin page's rules too. Blocks live in nftables (table inet ncmesh_mqtt, sets with
     timeouts, so they expire by themselves) and in mqtt_auth.db (re-applied after a reboot).
  3. Posts each ban, unban, block, unblock and allowlist change to Discord's #mqtt-bans with the reason, the address,
     and the address's owner and location, so moderators can see what happened and why."""
import ipaddress, json, os, re, stat, subprocess, sys, time, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mqtt_auth as A   # noqa: E402

LOG = '/var/log/mosquitto/mosquitto.log'
TOKEN_FILE = '/etc/ncmesh/discord.env'
CHANNEL = os.environ.get('NCMESH_BANS_CHANNEL', '1426644557919158363')   # #mqtt-bans
NC_DB = '/var/lib/ncmesh/ncmesh.db'
# 10 refusals in 30 minutes blocks an address for a day. A radio with a wrong password retries about every 2 minutes
# (15 in 30 minutes), so a misconfigured radio is blocked too until its owner fixes it.
STRIKES, WINDOW, AUTO_HOURS = 10, 1800, 24
TABLE = 'ncmesh_mqtt'
CONNECT = re.compile(r'^(\d+): New client connected from \[?([0-9a-fA-F.:]+?)\]?:(\d+) as (\S+) \(')
NEWCONN = re.compile(r'^(\d+): New connection from \[?([0-9a-fA-F.:]+?)\]?:(\d+) on port')
REFUSED = re.compile(r'^(\d+): Client (\S+) disconnected, not authorised\.')

client_ip = {}     # client id -> (ip, when we read it, the log line's time, 'connect' or 'refused')
pending = []       # [(time, ip)] connections not yet logged in

# ---------------------------------------------------------------- nftables

def nft(script):
    r = subprocess.run(['nft', '-f', '-'], input=script, text=True, capture_output=True)
    if r.returncode: raise RuntimeError(r.stderr.strip()[:300])

def ensure_table():
    if subprocess.run(['nft', 'list', 'table', 'inet', TABLE], capture_output=True).returncode == 0: return
    nft('''table inet %s {
  set block4 { type ipv4_addr; flags timeout; }
  set block6 { type ipv6_addr; flags timeout; }
  chain input {
    type filter hook input priority -10; policy accept;
    tcp dport { 1883, 8883 } ip saddr @block4 drop
    tcp dport { 1883, 8883 } ip6 saddr @block6 drop
  }
}''' % TABLE)

def set_of(ip):
    return 'block6' if ipaddress.ip_address(ip).version == 6 else 'block4'

def addr(ip):
    """The address in canonical form, or None. Values from the shared database are checked before this root process
    puts them into an nft command or a whois call: the database is writable by the service account."""
    try: return str(ipaddress.ip_address((ip or '').strip()))
    except ValueError: return None

def apply_blocks():
    t = time.time()
    for b in A.db().execute('select * from blocks where applied=0').fetchall():
        if addr(b['ip']) != b['ip']:
            print('guard: skipping malformed address %r' % b['ip'], flush=True)
            A.db().execute('update blocks set applied=1 where ip=?', (b['ip'],)); continue
        try:
            if b['active'] and (b['expires_ts'] or 0) > t:
                left = max(60, int(b['expires_ts'] - t))
                subprocess.run(['nft', 'delete', 'element', 'inet', TABLE, set_of(b['ip']), '{ %s }' % b['ip']], capture_output=True)
                nft('add element inet %s %s { %s timeout %ds }' % (TABLE, set_of(b['ip']), b['ip'], left))
            else:
                subprocess.run(['nft', 'delete', 'element', 'inet', TABLE, set_of(b['ip']), '{ %s }' % b['ip']], capture_output=True)
            A.db().execute('update blocks set applied=1 where ip=?', (b['ip'],))
        except Exception as e:
            print('guard: block %s: %r' % (b['ip'], e), flush=True)
    A.db().execute('update blocks set active=0 where active=1 and expires_ts<=?', (t,))   # (nftables drops them itself)

def reapply_all():
    """After a reboot the sets are empty: put every block still running back."""
    A.db().execute('update blocks set applied=0 where active=1 and expires_ts>?', (time.time(),))

# ---------------------------------------------------------------- the broker log

class Tail:
    def __init__(self, path):
        self.path, self.ino, self.pos = path, None, 0
    def lines(self):
        try: st = os.stat(self.path)
        except OSError: return []
        if st.st_ino != self.ino or st.st_size < self.pos:
            first = self.ino is None
            self.ino, self.pos = st.st_ino, (st.st_size if first else 0)   # (at start: only what comes next)
        with open(self.path, errors='replace') as f:
            f.seek(self.pos); data = f.read(); self.pos = f.tell()
        return data.splitlines()

def read_log(tail):
    t = time.time()
    for line in tail.lines():
        m = CONNECT.match(line)
        if m:
            client_ip[m.group(4)] = (m.group(2), t, int(m.group(1)), 'connect')
            ip = m.group(2)
            for i, p in enumerate(pending):
                if p[1] == ip: del pending[i]; break
            continue
        m = NEWCONN.match(line)
        if m:
            pending.append((int(m.group(1)), m.group(2)))
            continue
        m = REFUSED.match(line)
        if m:
            # The refused client's connection is one that opened in the last 2 seconds and never logged in. Only when
            # that's a single address do we know whose it is: with two (a busy moment, a restart) the refusal keeps no
            # address rather than risk blaming a bystander for it.
            ts = int(m.group(1))
            fits = [i for i, p in enumerate(pending) if 0 <= ts - p[0] <= 2]
            if fits and len({pending[i][1] for i in fits}) == 1:
                client_ip[m.group(2)] = (pending[fits[-1]][1], t, ts, 'refused')
            for i in reversed(fits[-1:]): del pending[i]
    del pending[:max(0, len(pending) - 200)]
    pending[:] = [p for p in pending if t - p[0] < 60]
    for k in [k for k, v in client_ip.items() if t - v[1] > 7 * 86400]: del client_ip[k]

LOGIN_RULES = ('login', 'client-id', 'banned')   # refused at login; the rest are publishes by a connected client

def fits(r, hit):
    """Whether a client id's last known address is this refusal's. A refused login only takes the address paired with
    a refusal at the same moment, never an older one: radio ids are public, and an address the id used earlier (up to a
    week) could be its owner's, not whoever just failed to log in as it."""
    ip, _, ts, how = hit
    if r['rule'] in LOGIN_RULES: return how == 'refused' and r['ts'] - 5 <= ts <= r['last_ts'] + 5
    return how == 'connect' and ts <= r['last_ts'] + 5

def fill_ips():
    for r in A.db().execute("select id, client, rule, ts, last_ts from refusals where ip is null and last_ts>?", (time.time() - 3600,)).fetchall():
        hit = client_ip.get(r['client'])
        if hit and fits(r, hit): A.db().execute('update refusals set ip=? where id=?', (hit[0], r['id']))

def strikes():
    """Block an address with STRIKES refusals that count in WINDOW (after a manual unblock, only the ones since)."""
    t = time.time()
    marks = ','.join('?' * len(A.STRIKE_RULES))
    active = {b['ip'] for b in A.blocks()}
    removed = {r['ip']: r['removed_ts'] for r in A.db().execute('select ip, removed_ts from blocks where active=0 and removed_ts>?', (t - WINDOW,))}
    rows = A.db().execute('select ip, ts, n, rule, client from refusals where ip is not null and last_ts>? and rule in (%s)' % marks,
                          (t - WINDOW,) + A.STRIKE_RULES).fetchall()
    by = {}
    for r in rows:
        if r['ip'] in active or r['ts'] <= removed.get(r['ip'], 0): continue
        by.setdefault(r['ip'], []).append(r)
    for ip, rs in by.items():
        a = ipaddress.ip_address(ip)
        if a.is_private or a.is_loopback: continue
        n = sum(r['n'] for r in rs if r['ts'] > t - WINDOW); mins = WINDOW // 60
        if n < STRIKES: continue
        why = '; '.join(A.RULES.get(x, x) for x in sorted({r['rule'] for r in rs}))
        clients = list(dict.fromkeys(r['client'] for r in rs))[:5]
        A.block(ip, AUTO_HOURS, '%d refusals in %d minutes: %s' % (n, mins, why), source='automatic', clients=clients)

# ---------------------------------------------------------------- Discord

def token():
    """The bot token, or None when there's no Discord set up (events are then marked done without posting)."""
    try:
        for line in open(TOKEN_FILE):
            if line.startswith('DISCORD_TOKEN='): return line.split('=', 1)[1].strip().strip('"') or None
    except OSError:
        return None

def who(ip):
    """'Owner, City, ST' for an address (whois and GeoIP, as the admin page shows them)."""
    out = []
    ip = addr(ip)
    if not ip: return ''
    try:
        w = subprocess.run(['whois', ip], capture_output=True, text=True, timeout=20).stdout
        names = re.findall(r'^(?:network:)?(?:org-?name|custname|organi[sz]ation|owner|descr)\s*:\s*(.+)$', w, re.I | re.M)
        if names: out.append(re.sub(r'\s*\([A-Z0-9-]+\)$', '', names[-1].strip()))
    except Exception: pass
    try:
        import maxminddb
        with maxminddb.open_database('/var/lib/ncmesh/dbip-city-lite.mmdb') as r: d = r.get(ip) or {}
        nm = lambda x: (x or {}).get('names', {}).get('en')
        place = ', '.join(x for x in (nm(d.get('city')), nm((d.get('subdivisions') or [{}])[0]), (d.get('country') or {}).get('iso_code')) if x)
        if place: out.append(place)
    except Exception: pass
    return ' · '.join(out)

def radio(node):
    """(name, [recent addresses]) for a radio id, from the site's database."""
    import sqlite3
    try:
        c = sqlite3.connect('file:%s?mode=ro' % NC_DB, uri=True, timeout=5)
        try:
            r = c.execute('select long_name, short_name from nodes where id=?', (int(node[1:], 16),)).fetchone()
            ips = [x[0] for x in c.execute('select ip from mqtt_sessions where node=? group by ip order by max(end_ts) desc limit 3', (node,))]
        finally: c.close()
        return ((r[0] or r[1]) if r else None), ips
    except Exception:
        return None, []

def code(s):
    """Something a radio or client chose (a name, a client id) as inline code: no formatting, links or mentions."""
    s = re.sub(r'[`\x00-\x1f]', '', str(s or ''))[:120]
    return '`%s`' % s if s else '``'

def text(kind, d):
    when = lambda ts: time.strftime('%b %-d %-I:%M %p', time.localtime(ts))
    if kind in ('ban', 'unban'):
        name, ips = radio(d['node'])
        lines = ['🚫 **Radio banned** %s%s' % (d['node'], ' (%s)' % code(name) if name else '') if kind == 'ban' else
                 '✅ **Radio unbanned** %s%s' % (d['node'], ' (%s)' % code(name) if name else '')]
        if kind == 'ban':
            lines.append('Reason: %s' % (d.get('reason') or 'none given'))
            if d.get('kicked'): lines.append('Disconnected: %d live connection%s' % (d['kicked'], '' if d['kicked'] == 1 else 's'))
        for ip in ips: lines.append('Seen from: %s (%s)' % (ip, who(ip) or 'unknown'))
        if kind == 'ban' and not ips: lines.append('Seen from: no MQTT connection on record')
        lines.append('By: %s' % d.get('by', 'admin page'))
        return '\n'.join(lines)
    if kind == 'block':
        lines = ['🧱 **Firewall block** (%s, %s) %s' % (d.get('source', 'manual'), '%g h' % d['hours'] if d.get('hours', 0) < 48 else '%g days' % (d['hours'] / 24), d['ip']),
                 'Who: %s' % (who(d['ip']) or 'unknown'), 'Reason: %s' % (d.get('reason') or 'none given')]
        if d.get('clients'): lines.append('Client ids: %s' % ', '.join(code(c) for c in d['clients']))
        lines.append('Expires: %s' % when(time.time() + d['hours'] * 3600))
        return '\n'.join(lines)
    if kind == 'unblock': return '✅ **Firewall block removed** %s\nBy: %s' % (d['ip'], d.get('by', 'admin page'))
    if kind == 'allow': return '➕ **Allowlisted client id** %s%s%s' % (code(d['client']), ' (prefix)' if d.get('prefix') else '', '\nNote: %s' % d['note'] if d.get('note') else '')
    if kind == 'unallow': return '➖ **Removed from the allowlist** %s' % code(d['client'])
    if kind == 'notice': return d.get('text', '')
    return None

MQTT_CLIENTS = '/var/lib/ncmesh/mqtt_clients.json'
EXPORT = '/usr/local/bin/ncmesh_export_mqtt_clients.py'

def kick(node):
    """Close a banned radio's connections to the broker (ss -K kills just those sockets; everything else on the address
    stays). It's refused when it reconnects. Returns how many were closed."""
    subprocess.run([EXPORT], capture_output=True, timeout=30)   # (the current list, not the last minute's)
    try: clients = json.load(open(MQTT_CLIENTS)).get('clients', [])
    except (OSError, ValueError): return 0
    n = 0
    for c in clients:
        if A.node_of(c.get('client')) != node: continue
        ip = ipaddress.ip_address(c['ip'])
        dst = ('[%s]' % ip) if ip.version == 6 else str(ip)
        r = subprocess.run(['ss', '-K', '-tn', 'state', 'established', '( sport = :1883 and dst %s and dport = :%d )' % (dst, int(c['port']))],
                           capture_output=True, text=True, timeout=10)
        n += max(0, len(r.stdout.strip().splitlines()) - 1)
    return n

def post_events():
    rows = A.db().execute('select * from events where posted=0 order by id limit 10').fetchall()
    if not rows: return
    tok = token()
    for r in rows:
        d = json.loads(r['data'])
        if r['kind'] == 'ban' and 'kicked' not in d:
            try: d['kicked'] = kick(d['node'])
            except Exception as e: print('guard: kick %s: %r' % (d['node'], e), flush=True); d['kicked'] = 0
            A.db().execute('update events set data=? where id=?', (json.dumps(d), r['id']))
        msg = text(r['kind'], d) if tok else None
        if msg:
            body = json.dumps({'content': msg[:1900], 'allowed_mentions': {'parse': []}}).encode()
            req = urllib.request.Request('https://discord.com/api/v10/channels/%s/messages' % CHANNEL, data=body, method='POST',
                                         headers={'Authorization': 'Bot ' + tok, 'Content-Type': 'application/json',
                                                  'User-Agent': 'DiscordBot (https://ncmesh.net, 1.0)'})
            try:
                urllib.request.urlopen(req, timeout=20).read()
            except Exception as e:
                print('guard: Discord post failed for event %d: %r' % (r['id'], e), flush=True)
                if time.time() - r['ts'] < 6 * 3600: return   # try again next round (given up after 6 hours)
        A.db().execute('update events set posted=1 where id=?', (r['id'],))
        time.sleep(1)

def fix_owner():
    """The checker runs as ncmesh: files of the shared database this root process created must stay its."""
    import pwd
    u = pwd.getpwnam('ncmesh')
    for suffix in ('', '-wal', '-shm'):
        try: fd = os.open(A.DB + suffix, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)   # never through a link the ncmesh account planted
        except OSError: continue
        try:
            st = os.fstat(fd)
            if stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_uid != u.pw_uid: os.fchown(fd, u.pw_uid, u.pw_gid)
        except OSError: pass
        finally: os.close(fd)

def main():
    A.setup(); fix_owner(); ensure_table(); reapply_all()
    tail = Tail(LOG)
    print('guard: running', flush=True)
    while True:
        for step in (lambda: read_log(tail), fill_ips, strikes, apply_blocks, post_events, fix_owner):
            try: step()
            except Exception as e: print('guard: %r' % e, flush=True)
        time.sleep(15)

if __name__ == '__main__':
    main()

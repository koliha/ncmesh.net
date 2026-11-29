#!/usr/bin/env python3
"""On Air: every message sent to everyone on LongFast, LongTurbo and NCMesh, posted to the matching Discord channel
under the On Air category (rob 11-29). One card per message: name · short name, the text, and a footer with the radio id,
hops, the gateways that heard it, and how far the farthest one is.

It waits a few seconds after the first copy so the other gateways' copies arrive, and edits the card for a few minutes
if more come in. A reaction sent from the app becomes the same emoji on the original card; a reply becomes a Discord
reply. Banned radios are never posted.

  onair.py                    run (unit ncmesh-onair, user ncmesh; the Discord token comes in as a systemd credential)
  onair.py --backfill HOURS   post the site's stored messages from the last HOURS first (they have no gateway list)
"""
import json, math, os, re, sqlite3, sys, threading, time, urllib.error, urllib.parse, urllib.request
import paho.mqtt.client as mqtt
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from meshtastic.protobuf import mesh_pb2, mqtt_pb2, portnums_pb2

NC_DB = '/var/lib/ncmesh/ncmesh.db'
AUTH_DB = '/var/lib/ncmesh/mqtt_auth.db'
DB = os.environ.get('NCMESH_ONAIR_DB', '/var/lib/ncmesh/onair.db')
CHANNELS = {'LongFast': '1576623988979802122', 'LongTurbo': '1576624019409739786', 'NCMesh': '1576624098635943996'}
KEY = bytes.fromhex('d4f1bb3a20290759f0bcffabcf4e6901')   # the default key ("AQ=="): all three channels use it
BROADCAST = 0xFFFFFFFF
WAIT = 20           # seconds after the first copy before posting
EDIT_FOR = 600      # keep counting gateways (and editing the card) this long
EDIT_GAP = 30       # at most one edit a card this often
PER_RADIO = 6       # posts a radio a minute; more are dropped (a stuck bot or a flood)
NEW_DAYS = 7        # "new radio": first heard this recently and never posted before
GREEN = 0x6fdc4b

nid = lambda n: '!%08x' % n
esc = lambda s: re.sub(r'([\\*_~`|>#\[\]()<@:-])', r'\\\1', s or '')   # radio text: no formatting, links or mentions

def token():
    path = os.path.join(os.environ.get('CREDENTIALS_DIRECTORY', ''), 'discord') if os.environ.get('CREDENTIALS_DIRECTORY') else '/etc/ncmesh/discord.env'
    for line in open(path):
        if line.startswith('DISCORD_TOKEN='): return line.split('=', 1)[1].strip().strip('"')

def discord(method, path, body=None):
    for _ in range(5):
        req = urllib.request.Request('https://discord.com/api/v10' + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={'Authorization': 'Bot ' + TOKEN, 'Content-Type': 'application/json',
                                              'User-Agent': 'DiscordBot (https://ncmesh.net, 1.0)'})
        try:
            r = urllib.request.urlopen(req, timeout=20).read()
            return json.loads(r) if r else None
        except urllib.error.HTTPError as e:
            if e.code != 429: raise
            time.sleep(float(json.loads(e.read() or b'{}').get('retry_after', 2)) + 0.5)
    raise RuntimeError('Discord kept rate limiting %s %s' % (method, path))

def ro(path): return sqlite3.connect('file:%s?mode=ro' % path, uri=True, timeout=10)

def db():
    c = sqlite3.connect(DB, timeout=10, isolation_level=None)
    c.execute('pragma journal_mode=wal')
    c.execute('create table if not exists posts(src integer, pkt integer, channel text, discord text, ts real, '
              'primary key(src, pkt))')
    c.execute('delete from posts where ts<?', (time.time() - 30 * 86400,))
    return c

def miles(a, b):
    la1, la2, dl = math.radians(a[0]), math.radians(b[0]), math.radians(b[1] - a[1])
    return 3958.8 * 2 * math.asin(math.sqrt(math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin(dl / 2) ** 2))

def plural(n, w): return '%d %s%s' % (n, w, '' if n == 1 else 's')

def card(m, nc):
    """The embed for a message: m has src, text, first, copies (gateway id -> (hops, via_mqtt)), self_up, backfill."""
    src = m['src']
    n = nc.execute('select long_name, short_name, lat, lon, first_heard from nodes where id=?', (src,)).fetchone() or (None,) * 5
    head = '**[%s](https://ncmesh.net/map/?node=%s)**' % (esc(n[0] or nid(src)), nid(src)) + (' · ' + esc(n[1]) if n[1] else '')
    earlier = nc.execute('select count(*) from messages where src=? and rx<?', (src, m['first'] - 60)).fetchone()[0]
    if not m.get('backfill') and not earlier and n[4] and n[4] > time.time() - NEW_DAYS * 86400: head += ' · 👋 *new radio*'
    foot = [nid(src)]
    hops = [h for h, _ in m['copies'].values() if h is not None]
    if m.get('backfill'): hops = [m['hops']] if m.get('hops') is not None else []
    if hops: foot.append('direct' if min(hops) == 0 else plural(min(hops), 'hop'))
    gws = list(m['copies'])
    if gws:
        names = []
        far = None
        for g in gws:
            r = nc.execute('select short_name, lat, lon from nodes where id=?', (int(g[1:], 16),)).fetchone()
            names.append((r and r[0]) or g)   # footers are plain text in Discord: no escaping
            if r and r[1] is not None and n[2] is not None:
                d = miles((n[2], n[3]), (r[1], r[2])); far = d if far is None else max(far, d)
        foot.append('heard by %s: %s' % (plural(len(gws), 'gateway'), ', '.join(names[:6]) + (' +%d' % (len(names) - 6) if len(names) > 6 else '')))
        if far is not None: foot.append('%.0f mi' % far if far >= 1 else 'under 1 mi')
    if m.get('self_up'): foot.append('sent from a gateway')
    if m['copies'] and all(v for _, v in m['copies'].values()): foot.append('via MQTT')
    # '-# ' + a zero-width space: an empty line of Discord's small subtext, about half a line between name and message,
    # and another under the message so the footer sits farther off (rob: at least 1.5x the gap above)
    return {'description': head + '\n-# \u200b\n' + esc(m['text']) + '\n-# \u200b', 'color': GREEN, 'footer': {'text': ' · '.join(foot)},
            'timestamp': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(m['first']))}

class Relay:
    def __init__(self):
        self.lock = threading.Lock()
        self.live = {}       # (src, pkt) -> message being collected or edited
        self.recent = {}     # src -> [post times] (flood limit)
        self.banned, self.banned_t = set(), 0

    def is_banned(self, src):
        if time.time() - self.banned_t > 60:
            try:
                c = ro(AUTH_DB); self.banned = {r[0] for r in c.execute('select node from bans')}; c.close()
            except sqlite3.Error: pass
            self.banned_t = time.time()
        return nid(src) in self.banned

    def on_message(self, client, userdata, msg):
        try:
            se = mqtt_pb2.ServiceEnvelope.FromString(msg.payload); p = se.packet
            if p.to != BROADCAST or se.channel_id not in CHANNELS: return
            if p.HasField('decoded'): data = p.decoded
            else:
                nonce = p.id.to_bytes(8, 'little') + getattr(p, 'from').to_bytes(8, 'little')
                d = Cipher(algorithms.AES(KEY), modes.CTR(nonce)).decryptor()
                data = mesh_pb2.Data.FromString(d.update(p.encrypted) + d.finalize())
            if data.portnum != portnums_pb2.TEXT_MESSAGE_APP: return
            text = re.sub(r'[\x00-\x08\x0b-\x1f\x7f]', '', data.payload.decode('utf-8', 'replace'))[:500]
        except Exception:
            return
        src = getattr(p, 'from'); gw = se.gateway_id
        # the gateway named in the envelope counts only when it matches the topic's radio id (the checker makes every
        # client publish under its own id), so nobody can claim to be someone else's gateway
        trusted = gw == msg.topic.rsplit('/', 1)[-1] and re.fullmatch(r'![0-9a-f]{8}', gw or '')
        hops = p.hop_start - p.hop_limit if p.hop_start and p.hop_start >= p.hop_limit else None
        with self.lock:
            k = (src, p.id)
            m = self.live.get(k)
            if m is None:
                if not text.strip() or self.is_banned(src): return
                m = self.live[k] = {'src': src, 'pkt': p.id, 'channel': se.channel_id, 'text': text, 'first': time.time(),
                                    'copies': {}, 'self_up': False, 'reply': data.reply_id, 'emoji': bool(data.emoji),
                                    'discord': None, 'dirty': False, 'edited': 0}
            if trusted and gw == nid(src): m['self_up'] = True
            elif trusted and gw not in m['copies']:
                m['copies'][gw] = (hops, p.via_mqtt); m['dirty'] = True

    def flood(self, src):
        t = time.time(); r = [x for x in self.recent.get(src, []) if t - x < 60]
        self.recent[src] = r + [t]
        return len(r) >= PER_RADIO

    def post(self, m, c, nc):
        ch = CHANNELS[m['channel']]
        if c.execute('select 1 from posts where src=? and pkt=?', (m['src'], m['pkt'])).fetchone(): return
        orig = c.execute('select discord from posts where pkt=? and channel=?', (m['reply'], m['channel'])).fetchone() if m['reply'] else None
        if m['emoji'] and m['reply']:   # a reaction: the same emoji on the original card, or nothing
            if orig:
                e = m['text'].strip()[:32]
                try: discord('PUT', '/channels/%s/messages/%s/reactions/%s/@me' % (ch, orig[0], urllib.parse.quote(e)))
                except urllib.error.HTTPError as ex: print('onair: reaction %r refused: %s' % (e, ex.code), flush=True)
            c.execute('insert or ignore into posts values(?,?,?,?,?)', (m['src'], m['pkt'], m['channel'], None, time.time()))
            return
        if self.flood(m['src']):
            print('onair: %s is over %d posts a minute, dropped one' % (nid(m['src']), PER_RADIO), flush=True); return
        body = {'embeds': [card(m, nc)], 'allowed_mentions': {'parse': []}}
        if orig: body['message_reference'] = {'message_id': orig[0], 'fail_if_not_exists': False}
        r = discord('POST', '/channels/%s/messages' % ch, body)
        m['discord'] = r['id']; m['dirty'] = False; m['edited'] = time.time()
        c.execute('insert or ignore into posts values(?,?,?,?,?)', (m['src'], m['pkt'], m['channel'], r['id'], time.time()))

    def work(self):
        c = db()
        while True:
            time.sleep(2)
            t = time.time()
            with self.lock:
                due = [m for m in self.live.values() if m['discord'] is None and t - m['first'] >= WAIT]
                edits = [m for m in self.live.values() if m['discord'] and m['dirty'] and t - m['edited'] >= EDIT_GAP]
                for k in [k for k, m in self.live.items() if t - m['first'] > EDIT_FOR]: del self.live[k]
            if not due and not edits: continue
            nc = ro(NC_DB)
            try:
                for m in sorted(due, key=lambda m: m['first']):
                    try: self.post(m, c, nc)
                    except Exception as e: print('onair: post failed: %r' % e, flush=True)
                    m['discord'] = m['discord'] or 'done'   # posted, a reaction, dropped or failed: never twice
                for m in edits:
                    if m['discord'] == 'done': continue
                    with self.lock: m['dirty'] = False; m['edited'] = time.time()
                    try: discord('PATCH', '/channels/%s/messages/%s' % (CHANNELS[m['channel']], m['discord']), {'embeds': [card(m, nc)]})
                    except Exception as e: print('onair: edit failed: %r' % e, flush=True)
            finally:
                nc.close()

def backfill(hours):
    """Post the site's stored messages from the last few hours (no per-message gateways were kept for those)."""
    c = db(); nc = ro(NC_DB); n = 0
    rows = nc.execute('select src, pkt, channel, text, rx, hops from messages where rx>? order by rx', (time.time() - hours * 3600,)).fetchall()
    banned = {r[0] for r in ro(AUTH_DB).execute('select node from bans')}
    for src, pkt, ch, text, rx, hops in rows:
        if ch not in CHANNELS or nid(src) in banned: continue
        if c.execute('select 1 from posts where src=? and pkt=?', (src, pkt)).fetchone(): continue
        gw = nc.execute('select gateway_time from nodes where id=?', (src,)).fetchone()
        own = bool(gw and gw[0] and gw[0] > rx - 86400)   # a gateway's own upload says 0 hops: not worth showing
        m = {'src': src, 'text': text, 'first': rx, 'copies': {}, 'hops': None if own else hops, 'self_up': own, 'backfill': True}
        r = discord('POST', '/channels/%s/messages' % CHANNELS[ch], {'embeds': [card(m, nc)], 'allowed_mentions': {'parse': []}})
        c.execute('insert or ignore into posts values(?,?,?,?,?)', (src, pkt, ch, r['id'], time.time()))
        n += 1; time.sleep(1.2)
    print('onair: backfilled %d messages from the last %g hours' % (n, hours), flush=True)

TOKEN = token()

if __name__ == '__main__':
    if '--backfill' in sys.argv:
        backfill(float(sys.argv[sys.argv.index('--backfill') + 1])); sys.exit()
    relay = Relay()
    threading.Thread(target=relay.work, daemon=True).start()
    cl = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id='ncmesh-onair')
    cl.username_pw_set(os.environ.get('NCMESH_MQTT_USER', 'meshdev'), os.environ.get('NCMESH_MQTT_PASS', 'large4cats'))
    cl.on_connect = lambda c, u, f, rc, props=None: [c.subscribe('msh/US/2/e/%s/+' % ch) for ch in CHANNELS]
    cl.on_message = relay.on_message
    cl.connect(os.environ.get('NCMESH_BROKER', '127.0.0.1'), 1883, 60)
    cl.loop_forever(retry_first_connection=True)

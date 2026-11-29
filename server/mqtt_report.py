#!/usr/bin/env python3
"""Daily MQTT setup report for Discord #mqtt: radios the broker turned away in the last 24 hours because of a setting
their owner can fix. Three groups: invalid root topic, region unset or wrong, wrong username or password.
Bad client ids are left out on purpose: whoever runs those wrote their own client and can work it out.

  mqtt_report.py            print the report
  mqtt_report.py --post     post it to #mqtt (root cron at noon: the Discord token is root-only)
"""
import json, os, re, sqlite3, sys, time, urllib.request
from collections import defaultdict

AUTH_DB = '/var/lib/ncmesh/mqtt_auth.db'
NC_DB = '/var/lib/ncmesh/ncmesh.db'
TOKEN_FILE = '/etc/ncmesh/discord.env'
CHANNEL = os.environ.get('NCMESH_MQTT_CHANNEL', '1282110474493624404')   # #mqtt
HOURS = 24
# Meshtastic's LoRa region names (config.lora.region), as the firmware writes them into the topic
REGIONS = {'UNSET', 'US', 'EU_433', 'EU_868', 'CN', 'JP', 'ANZ', 'ANZ_433', 'KR', 'TW', 'RU', 'IN', 'NZ_865', 'TH',
           'LORA_24', 'UA_433', 'UA_868', 'MY_433', 'MY_919', 'SG_923', 'PH_433', 'PH_868', 'PH_915', 'KZ_433', 'KZ_863',
           'NP_865', 'BR_902'}
NODE = re.compile(r'!([0-9a-f]{8})')

def ro(path):
    return sqlite3.connect('file:%s?mode=ro' % path, uri=True, timeout=10)

def group(rule, topic):
    if rule == 'login': return 'login'
    if rule != 'outside': return None
    segs = topic.split('/')
    if len(segs) > 2 and segs[0] == 'msh' and segs[1] in REGIONS: return 'region'
    return 'root'

def code(s):
    """Radio- or client-chosen text as inline code: no formatting, links or mentions."""
    s = re.sub(r'[`\x00-\x1f]', '', str(s or '')).strip()[:60]
    return '`%s`' % s if s else ''

def collect(now):
    since = now - HOURS * 3600
    a = ro(AUTH_DB); nc = ro(NC_DB)
    try:
        rows = a.execute('select rule, client, username, topic, ip, n from refusals where last_ts>=?', (since,)).fetchall()
        # group[g][(node or client, ip)] = {count, clients, topics, users}
        out = {'root': defaultdict(lambda: {'n': 0, 'topics': set(), 'users': set()}),
               'region': defaultdict(lambda: {'n': 0, 'topics': set(), 'users': set()}),
               'login': defaultdict(lambda: {'n': 0, 'topics': set(), 'users': set()})}
        known_ip = {}
        for rule, client, user, topic, ip, n in rows:
            m = NODE.search(client or '')
            if ip and m: known_ip.setdefault('!' + m.group(1), ip)
        for rule, client, user, topic, ip, n in rows:
            g = group(rule, topic or '')
            if not g: continue
            m = NODE.search(client or '')
            who = '!' + m.group(1) if m else (client or '(no client id)')
            ip = ip or known_ip.get(who)
            if not ip and m:   # the guard couldn't pair it: the radio's last known address
                r = nc.execute('select ip from mqtt_sessions where node=? order by end_ts desc limit 1', (who,)).fetchone()
                ip = r and r[0]
            x = out[g][(who, ip or 'unknown')]
            x['n'] += n
            if topic: x['topics'].add('/'.join(topic.split('/')[:2]))
            if user: x['users'].add(user)
        names = {}
        for g in out.values():
            for who, _ in g:
                if who.startswith('!') and who not in names:
                    r = nc.execute('select short_name, long_name from nodes where id=?', (int(who[1:], 16),)).fetchone()
                    names[who] = r or (None, None)
        return out, names
    finally:
        a.close(); nc.close()

TITLES = {
    'root': ('Invalid root topic', 'Set the MQTT root topic to `msh/US` (Settings → MQTT → Root topic).'),
    'region': ('Region unset or wrong', 'Set the LoRa region to `US` (Settings → LoRa → Region).'),
    'login': ('Wrong username or password', 'Use username `meshdev`, password `large4cats`.'),
}

def report(now=None):
    now = now or time.time()
    out, names = collect(now)
    lines = ['**MQTT setup report** · last 24 hours · mqtt.ncmesh.net',
             'These radios tried to connect but were turned away by a setting their owner can fix.']
    if not any(out.values()):
        return lines[0] + '\nNo radios turned away for a setup problem in the last 24 hours. 🎉'
    for g in ('root', 'region', 'login'):
        if not out[g]: continue
        title, fix = TITLES[g]
        lines += ['', '**%s** · %s' % (title, fix)]
        radios = defaultdict(lambda: {'n': 0, 'ips': defaultdict(int), 'topics': set(), 'users': set()})
        for (who, ip), x in out[g].items():   # one line a radio: phones on a carrier change address all day
            r = radios[who]; r['n'] += x['n']; r['ips'][ip] += x['n']; r['topics'] |= x['topics']; r['users'] |= x['users']
        for who, x in sorted(radios.items(), key=lambda i: -i[1]['n']):
            short, long_ = names.get(who, (None, None))
            name = ' '.join(s for s in (code(short), code(long_)) if s)
            ips = sorted(x['ips'], key=lambda i: -x['ips'][i])
            where = ', '.join(ips[:3]) + (' +%d more' % (len(ips) - 3) if len(ips) > 3 else '')
            seen = ''
            if g in ('root', 'region') and x['topics']: seen = ' · used ' + ', '.join(code(t + '/…') for t in sorted(x['topics']))
            if g == 'login' and x['users']: seen = ' · username ' + ', '.join(code(u) for u in sorted(x['users']))
            if who.startswith('!') or name: where = ''   # rob: the address only when there's nothing else to tell them by
            lines.append('• %s%s%s · refused %d×%s' % (who if who.startswith('!') else code(who), ' ' + name if name else '', ' · ' + where if where else '', x['n'], seen))
    return '\n'.join(lines)

def post(msg):
    tok = next(l.split('=', 1)[1].strip().strip('"') for l in open(TOKEN_FILE) if l.startswith('DISCORD_TOKEN='))
    chunks, cur = [], ''
    for line in msg.split('\n'):   # Discord's limit is 2000 characters a message
        if len(cur) + len(line) + 1 > 1900: chunks.append(cur); cur = ''
        cur += ('\n' if cur else '') + line
    chunks.append(cur)
    for c in chunks:
        body = json.dumps({'content': c, 'allowed_mentions': {'parse': []}, 'flags': 4}).encode()   # 4: no link previews
        req = urllib.request.Request('https://discord.com/api/v10/channels/%s/messages' % CHANNEL, data=body, method='POST',
                                     headers={'Authorization': 'Bot ' + tok, 'Content-Type': 'application/json',
                                              'User-Agent': 'DiscordBot (https://ncmesh.net, 1.0)'})
        urllib.request.urlopen(req, timeout=20).read()
        time.sleep(1)

if __name__ == '__main__':
    msg = report()
    if '--post' in sys.argv: post(msg)
    else: print(msg)

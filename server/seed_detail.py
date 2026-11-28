#!/usr/bin/env python3
"""One-time seed of the detail tables from the old map's MySQL database.

Run as root (it reads the old map's MySQL password):
  python3 server/seed_detail.py dump | runuser -u ncmesh -- /opt/ncmesh-venv/bin/python server/seed_detail.py load
The dump step prints JSON lines of the last 7 days; the load step writes them
through the collector's own code, filling only what is missing or older.
"""
import json, os, re, subprocess, sys

def dump():
    url = open('/usr/local/bin/NC-Mesh-Map/.env').read()
    user, pw = re.search(r'mysql://([^:]+):([^@]+)@', url).groups()
    queries = {
        'node': "select json_object('id', node_id, 'region', region, 'preset', modem_preset, 'defch', has_default_channel, "
                "'temp', temperature, 'hum', relative_humidity, 'press', barometric_pressure) from nodes "
                "where updated_at > now() - interval 7 day",
        'dev': "select json_object('id', node_id, 't', unix_timestamp(created_at), 'batt', battery_level, 'volt', voltage, "
               "'chutil', channel_utilization, 'airutil', air_util_tx) from device_metrics where created_at > now() - interval 7 day",
        'env': "select json_object('id', node_id, 'pkt', packet_id, 't', unix_timestamp(created_at), 'temp', temperature, "
               "'hum', relative_humidity, 'press', barometric_pressure) from environment_metrics where created_at > now() - interval 7 day",
        'nb': "select json_object('id', node_id, 't', unix_timestamp(created_at), 'nb', neighbours) from neighbour_infos "
              "where created_at > now() - interval 7 day",
        'tr': "select json_object('src', `from`, 'to', `to`, 'pkt', packet_id, 'want', want_response, 't', unix_timestamp(created_at), "
              "'route', route, 'st', snr_towards, 'rb', route_back, 'sb', snr_back) from traceroutes "
              "where created_at > now() - interval 7 day order by created_at",
    }
    for kind, sql in queries.items():
        out = subprocess.run(['mysql', '-u', user, '-N', '-B', '--raw', 'meshtastic-map', '-e', "set time_zone='+00:00'; " + sql],
                             env=dict(os.environ, MYSQL_PWD=pw), capture_output=True, text=True, check=True).stdout
        for line in out.splitlines():
            print(json.dumps([kind, json.loads(line)]))

def load():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import ncmesh_api as A
    c = A.Collector(); n = {}
    rnd = lambda v, d: None if v is None else round(v, d)
    with c.c:
        for line in sys.stdin:
            kind, r = json.loads(line); n[kind] = n.get(kind, 0) + 1
            if kind == 'node':
                region = A.REGION.Name(r['region']) if r['region'] in A.REGION.values() else None
                preset = A.PRESET.Name(r['preset']) if r['preset'] in A.PRESET.values() else None
                c.c.execute('update nodes set region=coalesce(region, ?), preset=coalesce(preset, ?), defch=coalesce(defch, ?), '
                            'temp=coalesce(temp, ?), hum=coalesce(hum, ?), press=coalesce(press, ?) where id=?',
                            (region, preset, r['defch'], rnd(r['temp'], 1), rnd(r['hum'], 0), rnd(r['press'], 1), r['id']))
            elif kind == 'dev':   # the old map did not keep packet ids here: use the time instead
                c.c.execute('insert or ignore into telem(node, pkt, t, batt, volt, chutil, airutil) values(?,?,?,?,?,?,?)',
                            (r['id'], -int(r['t']), int(r['t']), r['batt'], rnd(r['volt'], 2), rnd(r['chutil'], 1), rnd(r['airutil'], 1)))
            elif kind == 'env':
                c.c.execute('insert or ignore into telem(node, pkt, t, temp, hum, press) values(?,?,?,?,?,?)',
                            (r['id'], r['pkt'], int(r['t']), rnd(r['temp'], 1), rnd(r['hum'], 0), rnd(r['press'], 1)))
            elif kind == 'nb':
                for x in r['nb'] or []:
                    c.link(x['node_id'], r['id'], rnd(x['snr'], 2), A.NEIGHBOUR, int(r['t']))
            elif kind == 'tr':
                c.trace(r['src'], r['to'], r['pkt'], r['want'], r['route'] or [], r['st'] or [], r['rb'] or [], r['sb'] or [], int(r['t']))
    print('loaded', n)

if __name__ == '__main__':
    {'dump': dump, 'load': load}[sys.argv[1]]()

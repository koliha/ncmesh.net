#!/usr/bin/env python3
"""One-time seed of the nodes table from the old map's API (liamcottle fork), so the
new map is not empty while radios re-announce themselves. Fills only what is missing."""
import json, sys, time, urllib.request
from datetime import datetime
sys.path.insert(0, __import__('os').path.dirname(__file__))
import ncmesh_api as A

def ts(s): return int(datetime.fromisoformat(s.replace('Z', '+00:00')).timestamp()) if s else None

col = A.Collector()
nodes = json.load(urllib.request.urlopen(sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:8080/api/v1/nodes', timeout=60))
nodes = nodes['nodes'] if isinstance(nodes, dict) else nodes
cut, n = time.time() - A.NODE_DAYS * 86400, 0
with col.c:
    for d in nodes:
        last = ts(d.get('updated_at'))
        if not last or last < cut: continue
        i = int(d['node_id'])
        col.c.execute('insert or ignore into nodes(id, first_heard, last_heard) values(?,?,?)', (i, ts(d.get('created_at')) or last, last))
        col.c.execute('update nodes set long_name=coalesce(long_name,?), short_name=coalesce(short_name,?), hw=coalesce(hw,?), '
                      'role=coalesce(role,?), fw=coalesce(fw,?), local_nodes=coalesce(local_nodes,?) where id=?',
                      (A.clean(d.get('long_name'), 40), A.clean(d.get('short_name'), 8), d.get('hardware_model_name'),
                       d.get('role_name'), A.clean(d.get('firmware_version'), 24), d.get('num_online_local_nodes'), i))
        if d.get('latitude') and not col.c.execute('select lat from nodes where id=?', (i,)).fetchone()[0]:
            col.position(i, d['latitude'], d['longitude'], d.get('altitude'), d.get('position_precision') or 0,
                         ts(d.get('position_updated_at')) or last)
        n += 1
print('seeded', n)

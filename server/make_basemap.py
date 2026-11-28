#!/usr/bin/env python3
"""Make server/nc_outline.json, North Carolina's border for the home page picture (drawn over the Esri tiles).

Input: us-atlas counties-10m.json (https://cdn.jsdelivr.net/npm/us-atlas@3.0.1/counties-10m.json, ISC licence,
from public-domain US Census boundaries). Run once; the output is committed:
  python3 server/make_basemap.py counties-10m.json > server/nc_outline.json
"""
import json, sys

def main(path):
    t = json.load(open(path))
    sx, sy = t['transform']['scale']; tx, ty = t['transform']['translate']
    arcs = []
    for a in t['arcs']:
        x = y = 0; pts = []
        for dx, dy in a:
            x += dx; y += dy; pts.append((x * sx + tx, y * sy + ty))
        arcs.append(pts)
    nc = next(g for g in t['objects']['states']['geometries'] if g['id'] == '37')
    polys = [nc['arcs']] if nc['type'] == 'Polygon' else nc['arcs']
    rings = []
    for poly in polys:
        for ring in poly:
            pts = []
            for i in ring: pts.extend(arcs[i] if i >= 0 else arcs[~i][::-1])
            out, last = [], None
            for lon, lat in pts:   # drop points closer than about 300 m
                if last and abs(lon - last[0]) < 0.003 and abs(lat - last[1]) < 0.003: continue
                out.append([round(lon, 4), round(lat, 4)]); last = (lon, lat)
            if len(out) > 3: rings.append(out)
    print(json.dumps(rings, separators=(',', ':')))

if __name__ == '__main__':
    main(sys.argv[1])

#!/usr/bin/env python3
"""Map tiles for NC Mesh, the same way radiogreensboro.com does them.

The browser asks /tiles/dark/z/y/x.png. nginx serves a stored tile from /var/tiles-ncmesh, or fetches it once from
Esri's current dark-gray basemap (512 px tiles; the key is rob's ArcGIS key in /etc/nginx/snippets/arcgis_key.conf,
root-only, shared with RG by rob's OK on 11-28) and stores it for good, so Esri's allowance counts unique tiles, not
visitors, and the map keeps working if the key lapses. Only tiles over North Carolina (the BOX below, which is also
the map's maxBounds in site.js) at tile zooms ZMIN..ZMAX may be fetched.

  python3 server/tilebox.py nginx  > /etc/nginx/snippets/ncmesh-tilebox.conf   (then nginx -t, reload)
  python3 server/tilebox.py list   lists every tile in the box, for server/tiles_prefetch.sh
"""
import math, sys

BOX = (33.3, -85.0, 37.1, -74.8)   # south, west, north, east: NC with a margin (keep in step with site.js NC_BOX)
WIDE = (31.5, -87.5, 39.5, -72.5)  # zoomed out, a wider box: big screens see past NC
REGION = (25.5, -101.0, 43.5, -64.0)   # tile zooms 5-6: the home page's desktop picture reaches Texas and the Atlantic
WORLD = (-85.0, -180.0, 85.0, 179.999)   # the admin page's visitor map sees the whole world, zoomed out
ZMIN, ZWORLD, ZWIDE, ZMAX = 0, 4, 8, 14   # tile zooms (512 px, so map zooms 1 to 15): WORLD to ZWORLD, WIDE to ZWIDE, BOX above

def tile(lat, lon, z):
    k = 2 ** z
    return (int((lon + 180) / 360 * k),
            int((1 - math.log(math.tan(math.radians(lat)) + 1 / math.cos(math.radians(lat))) / math.pi) / 2 * k))

def ranges():
    for z in range(ZMIN, ZMAX + 1):
        s, w, n, e = WORLD if z <= ZWORLD else REGION if z <= 6 else WIDE if z <= ZWIDE else BOX
        (x0, y0), (x1, y1) = tile(n, w, z), tile(s, e, z)
        yield z, x0, x1, y0, y1

def nginx():
    print('# made by server/tilebox.py: tiles over North Carolina that may be fetched from Esri')
    print('map $uri $nc_tile_path {\n\tdefault "";\n\t"~^/tiles/dark/(?<tz>[0-9]|1[0-9])/(?<ty>[0-9]{1,6})/(?<tx>[0-9]{1,6})\\.png$" "$tz/$ty/$tx";\n}')
    print('map $nc_tile_path $nc_tile_ok {\n\tdefault "";')
    for z, x0, x1, y0, y1 in ranges():
        alt = lambda a, b: '|'.join(str(i) for i in range(a, b + 1))
        print('\t"~^%d/(?:%s)/(?:%s)$" 1;' % (z, alt(y0, y1), alt(x0, x1)))
    print('}')

def listing():
    for z, x0, x1, y0, y1 in ranges():
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                print('%d/%d/%d' % (z, y, x))

if __name__ == '__main__':
    {'nginx': nginx, 'list': listing}[sys.argv[1]]()

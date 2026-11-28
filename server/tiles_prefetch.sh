#!/bin/bash
# tiles_prefetch.sh [PARALLEL]: fetch every map tile in the NC box (server/tilebox.py) through nginx, which stores each
# one for good in /var/tiles-ncmesh, so the map keeps working if the ArcGIS key lapses. Tiles already stored are skipped;
# each fetch counts once against Esri's monthly allowance (the whole box, tile zooms 3-14, is about 132,600).
#   nohup bash server/tiles_prefetch.sh 2 > /var/log/ncmesh/tiles_prefetch.log 2>&1 &
set -u
PAR=${1:-2}; STORE=/var/tiles-ncmesh/tiles/dark   # 2 at a time with a short pause stays under nginx's 20 a second
LIST=$(mktemp /tmp/nctiles.XXXXXX)
python3 "$(dirname "$0")/tilebox.py" list | while read -r t; do [ -f "$STORE/$t.png" ] || echo "$t"; done > "$LIST"
N=$(wc -l < "$LIST")
echo "$(date '+%F %T') fetching $N tiles, $PAR at a time"
fetch() { sleep 0.15; curl -s -o /dev/null -H "Host: ncmesh.net" -w "%{http_code} $1\n" "http://127.0.0.1/tiles/dark/$1.png"; }
export -f fetch
xargs -a "$LIST" -P "$PAR" -I{} bash -c 'fetch {}' | awk -v n="$N" '{c[$1]++; i++; if (i % 2000 == 0) printf "%s %d/%d (200: %d)\n", strftime("%T"), i, n, c["200"]; fflush()} END {for (k in c) printf "status %s: %d\n", k, c[k]}'
rm -f "$LIST"
echo "$(date '+%F %T') done: $(find $STORE -type f | wc -l) tiles stored, $(du -sh $STORE | cut -f1) on disk"

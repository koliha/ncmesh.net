# ncmesh.net

The NC Mesh website, live at https://ncmesh.net/ from branch `main`. The live checkout /var/www/ncmesh is
pulled every 8 hours by `ncmesh_pull.sh` (run it by hand to publish sooner).

## Layout

- `src/*.html` page content; `build.py` wraps it in the shared head, header and footer and writes
  `index.html`, `start/`, `map/`, `messages/`, `devices/`, `status/`, `about/`. Run `python3 build.py` after editing and commit both.
- `assets/site.css`, `assets/site.js` shared style and script (map, messages, numbers). Radio content is only
  ever inserted as text.
- `server/ncmesh_api.py` the data service: an MQTT client of mqtt.ncmesh.net that keeps nodes (latest only),
  LongFast/LongTurbo/NCMesh messages (30 days), hourly counts, and 7 days of heard-by, radio links, telemetry
  and traceroutes in SQLite. It answers `/api/nodes`, `/api/messages`, `/api/stats`, `/api/status`,
  `/api/links`, `/api/node` on 127.0.0.1:8088 (systemd unit `server/ncmesh-api.service`, which runs the live
  checkout; restart it after pulling server changes).
- `server/export_bans.sh` (root cron) publishes the ban list for the status page.
- `server/seed_from_map.py`, `server/seed_detail.py` one-time seeds from the old map (already run).
- `admin/` the admin page (https://ncmesh.net/admin/, password in /etc/nginx/ncmesh-admin.htpasswd): Online (who's on
  the site, page time, from `server/visitors.py`) and System (web01, processes, broker, tiles, outside services, from
  `server/admin.py`), after radiogreensboro.com's admin page. Each public page reports itself to `/api/seen` every 30 s.
- `server/nginx-ncmesh.conf` copy of the live nginx site; `server/tilebox.py` and `server/tiles_prefetch.sh` the Esri
  tile store (see their headers).

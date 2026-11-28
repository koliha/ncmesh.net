# ncmesh.net

The NC Mesh website. Branch `rewrite` is the new site, staged at https://ncmesh.net/dev/ ; `main` is the site
currently live. All paths are relative so the site works both under /dev/ and at the root.

`assets/preview.js` is a placeholder data layer (sample messages, fixed status numbers) until the site's own
service replaces it.

## Layout

- `src/*.html` page content; `build.py` wraps it in the shared head, header and footer and writes
  `index.html`, `start/`, `map/`, `messages/`, `devices/`, `status/`, `about/`. Run `python3 build.py` after editing and commit both.
- `assets/site.css`, `assets/site.js` shared style and script (map, messages, numbers). Radio content is only
  ever inserted as text.
- `server/ncmesh_api.py` the data service: an MQTT client of mqtt.ncmesh.net that keeps nodes (latest only),
  LongFast/NCMesh messages (30 days) and hourly counts in SQLite, and answers `/api/nodes`, `/api/messages`,
  `/api/stats`, `/api/status` on 127.0.0.1:8088 (systemd unit `server/ncmesh-api.service`).
- `server/export_bans.sh` (root cron) publishes the ban list for the status page.
- `server/seed_from_map.py` one-time seed of nodes from the old map.

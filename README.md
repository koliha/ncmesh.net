# ncmesh.net

The NC Mesh website. `main` is live at https://ncmesh.net/ (pulled every 8 hours by `ncmesh_pull.sh`);
branch `rewrite` is staged at https://ncmesh.net/dev/ (`ncmesh_dev_pull.sh`). Work on `rewrite`, check it on
/dev/, then fast-forward `main`. All paths are relative, so the same files work under /dev/ and at the root;
site.js adds the staging banner only under /dev/.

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

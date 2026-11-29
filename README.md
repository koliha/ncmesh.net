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
- `admin/` the admin page (https://ncmesh.net/admin/, password in /etc/nginx/ncmesh-admin.htpasswd): Online (who's on
  the site, page time, from `server/visitors.py`) and System (web01, processes, broker, tiles, outside services, from
  `server/admin.py`), after radiogreensboro.com's admin page. Each public page reports itself to `/api/seen` every 30 s.
- `server/nginx-ncmesh.conf` copy of the live nginx site; `server/tilebox.py` and `server/tiles_prefetch.sh` the Esri
  tile store (see their headers).
- MQTT rules (rob 11-28): mosquitto (config copy in `server/mosquitto/`) loads mosquitto-go-auth
  (/usr/lib/mosquitto-go-auth/go-auth.so, built from github.com/iegomez/mosquitto-go-auth 3.0.0, archived upstream),
  which asks `server/mqtt_auth.py` (unit ncmesh-mqtt-auth, 127.0.0.1:8089) about every login and publish:
  Meshtastic radio/app client ids only (or allowlisted), each radio publishes only under its own id, bans by radio
  id. `server/mqtt_guard.py` (root, unit ncmesh-mqtt-guard) pairs refusals with addresses from mosquitto's log,
  firewalls repeat offenders for a day (nftables table inet ncmesh_mqtt) and posts every ban and block to Discord
  #mqtt-bans. Managed on the admin page's MQTT tab. `server/mqtt_report.py` (root cron, noon) posts a daily setup
  report to #mqtt: radios refused for a wrong root topic, region or login (bad client ids left out on purpose).
  After editing the guard, checker, report or units: `server/install_mqtt.sh`.
- On Air (rob 11-29): `server/onair.py` (unit ncmesh-onair, user ncmesh, bot token as a systemd credential) posts every
  LongFast, LongTurbo and NCMesh message to the matching Discord channel under the On Air category (read-only: only the
  bot posts). Card: name · short name, the text, footer with radio id, hops, gateways that heard it, distance. App
  reactions become reactions on the card, replies become Discord replies; banned radios are skipped. After editing:
  `systemctl restart ncmesh-onair`.

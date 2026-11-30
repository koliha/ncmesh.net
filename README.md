# ncmesh.net

The website and server software for [NC Mesh](https://ncmesh.net/), a statewide Meshtastic community in North Carolina.

It is three things in one repository:

- **The website.** Static pages: a setup guide, a live map of the radios, recent messages, radio recommendations, a
  MeshCore guide, server status and an About page.
- **A small data service.** It listens to the community MQTT server and keeps a SQLite database of radios,
  messages, links between radios, telemetry and traceroutes. It answers the site's JSON API and draws the home page map
  pictures.
- **The MQTT server rules.** These cover mqtt.ncmesh.net, the shared broker the radios upload to:
  - a checker that decides every login and publish
  - a guard that firewalls repeat offenders and posts bans to Discord
  - a daily setup report
  - **On Air**, a relay that posts the mesh's public messages to Discord

Everything is plain Python 3 (standard library plus a few packages), nginx, mosquitto and vanilla JavaScript. The site
has no build tooling beyond one Python script, and no frameworks.

## Repository layout

```
src/*.html          page content (one file per page)
build.py            wraps src/ in the shared head, header and footer -> index.html, start/, map/, ...
assets/site.css     the site's styles (phone first)
assets/site.js      menu, live map, message feeds, numbers, status page
admin/              the password-protected admin page (Online, MQTT, System)
images/, favicon.ico
server/
  ncmesh_api.py           data service: MQTT collector + JSON API + map pictures   (unit ncmesh-api)
  visitors.py, admin.py   the admin page's Online and System tabs (imported by ncmesh_api.py)
  mqtt_auth.py            MQTT checker for mosquitto-go-auth                      (unit ncmesh-mqtt-auth)
  mqtt_guard.py           firewall blocks and Discord #mqtt-bans posts, as root    (unit ncmesh-mqtt-guard)
  export_mqtt_clients.py  who is connected to the broker, every minute, as root    (cron)
  mqtt_report.py          daily MQTT setup report to Discord #mqtt, as root        (cron, noon)
  onair.py                On Air: mesh messages to Discord                         (unit ncmesh-onair)
  tilebox.py, tiles_prefetch.sh   the Esri map tile store
  make_basemap.py, nc_outline.json   North Carolina's outline for the map pictures
  nginx-ncmesh.conf       copy of the live nginx site
  mosquitto/              copies of the live mosquitto config, go-auth ACL and AppArmor addition
  *.service               systemd units
  install_mqtt.sh         installs the root-owned copies, cron jobs and units
  requirements.txt        Python packages for the server pieces
docs/
  server-setup.md         setting up a server from scratch
  adapting.md             running this for a different mesh or region
```

## Editing the site

Page content lives in `src/`. Each file is split into parts by marker comments on a line of their own: `<!-- main -->`,
plus `<!-- toc -->` for pages with a contents box and `<!-- hero -->` on the home page. `build.py` adds the shared head,
header, navigation and footer. It also writes `sitemap.xml` and stamps the CSS and JS links with a content hash
(`site.css?v=1a2b3c4d`) so browsers pick up changes straight away.

```
python3 build.py
```

Commit `src/` and the built pages together: the live server serves the built files straight from the git checkout.

Anything that came over the radio (names, messages) is put on the page with `textContent`, never as HTML. Keep it
that way. The admin page builds tables as HTML strings, and everything from outside goes through its `esc()` function.

## Publishing

The live site is a git checkout of `main` at `/var/www/ncmesh`. It pulls from GitHub every 8 hours, or on demand with
`/usr/local/bin/ncmesh_pull.sh`. So publishing is:

1. Edit, run `python3 build.py`, commit, push.
2. Run `ncmesh_pull.sh` on the server, or wait for the next pull.
3. Server code changed? Restart what runs it:
   - `ncmesh_api.py`, `visitors.py`, `admin.py`: `systemctl restart ncmesh-api`
   - `onair.py`: `systemctl restart ncmesh-onair`
   - `mqtt_auth.py`, `mqtt_guard.py`, `export_mqtt_clients.py`, `mqtt_report.py`, any unit file: `server/install_mqtt.sh`

   The checker and the guard run from root-owned copies, so `install_mqtt.sh` must reinstall them. It never restarts
   mosquitto.

## How it works

### The data service (`server/ncmesh_api.py`)

An ordinary MQTT client of the broker, subscribed to `msh/US/#`. Packets on the public default key (`AQ==`) are
decrypted. It keeps:

| table | what | kept |
|---|---|---|
| `nodes` | latest name, hardware, role, firmware, position, battery, telemetry per radio (no position history) | 30 days after last heard |
| `messages` | broadcast text on LongFast, LongTurbo and NCMesh, with reply and reaction links | 30 days |
| `msg_gw` | which gateways uploaded each message | with the message |
| `hourly` | packet and message counts per hour | 8 days |
| `heard` | which MQTT gateways uploaded each radio's packets, with hops and signal | 7 days |
| `links` | radio-to-radio links seen directly, in neighbour reports and in traceroutes | 7 days |
| `telem` | battery, airtime and weather readings | 7 days |
| `traces` | traceroute replies | 7 days |

A gateway is only believed when the gateway id inside the upload matches the radio id at the end of its MQTT topic,
which the checker makes every client publish under. So nobody can claim to be someone else's gateway.

Positions are stored at the precision the owner chose (centred in its box), never more precise.

The API, on 127.0.0.1:8088 behind nginx:

| endpoint | returns |
|---|---|
| `/api/nodes?days=7` | radios heard in the last 1-30 days |
| `/api/node?id=!a1b2c3d4` | one radio: details, who heard it, links, telemetry, traceroutes |
| `/api/links?days=7` | radio-to-radio links |
| `/api/messages?ch=&before=&limit=` | messages, newest first, with reactions, gateways and distance |
| `/api/stats` | the home page numbers |
| `/api/status` | the status page: hourly packets, hardware, roles, firmware, the public ban list |
| `/api/map.webp?f=hero\|phone`, `/og.jpg` | the home page map pictures and the link preview |
| `/api/seen` | each open page reports itself every 30 s (admin Online tab) |
| `/admin/api/...` | the admin page's data (nginx adds the header that unlocks it, behind the password) |

The map pictures are drawn every 6 hours by a child process (`ncmesh_api.py --pictures`) into
`/var/lib/ncmesh/pics/`. Requests only read the files. Drawing takes a couple of hundred MB for a few seconds, and in a
child process that memory is given back when it exits.

### The MQTT rules (`server/mqtt_auth.py`, `server/mqtt_guard.py`)

mosquitto loads the [mosquitto-go-auth](https://github.com/iegomez/mosquitto-go-auth) plugin. Its files backend lets
every logged-in client read `msh/US/#`. Its HTTP backend asks the checker about everything else:

- **Logins.** The username and password must be a known account. The public one, `meshdev` / `large4cats`, is public on
  purpose. The client id must look like a Meshtastic radio (`!a1b2c3d4`) or a Meshtastic app, or be on the allowlist.
  Banned radios can't log in.
- **Publishes.** Only under `msh/US/`. A topic ending in a radio id must be the client's own radio. Meshtastic firmware
  always publishes under its own id, so a bridge relaying another broker's traffic is refused. Nothing may be
  published under a banned radio's id.

Every refusal is logged. The guard (root) reads mosquitto's log to pair refusals with addresses. An address with 10
refusals in 30 minutes is firewalled for a day (nftables table `inet ncmesh_mqtt`, entries expire by themselves).
Every ban, block and allowlist change is posted to Discord #mqtt-bans. Moderators manage all of it on the admin
page's MQTT tab.

`mqtt_report.py` posts a daily report to #mqtt at noon. It lists radios refused for a setting their owner can fix
(root topic, region, login), so people can find out why they aren't connecting. Refusals for a bad client id are
left out on purpose.

### On Air (`server/onair.py`)

Every broadcast message on LongFast, LongTurbo and NCMesh is posted to the matching Discord channel under the On Air
category. Those channels are read-only: only the bot posts there. Each card shows:
- the radio's long and short name, linked to the radio on the map
- the message text
- a footer with the radio id, hops, the gateways that heard it and how far away the farthest one is

The relay waits 20 seconds after the first copy so other gateways' copies arrive, then edits the card for 10 minutes
as more come in. App reactions are listed under the card's footer with counts. Replies become Discord replies. Banned
radios are never posted.

`onair.py --backfill HOURS` posts the last few hours of stored messages, for a fresh channel.

### Map tiles (`server/tilebox.py`)

The maps use Esri's dark-gray basemap through nginx. Each tile is fetched from Esri once with the ArcGIS key and
stored on disk for good. That way Esri's allowance counts unique tiles rather than visitors, and the map keeps working
if the key lapses. Only tiles over North Carolina (with a margin) can be fetched. `tiles_prefetch.sh` can fill the
whole box in advance, about 130,000 tiles.

### The admin page (`admin/`)

At `/admin/`, behind one shared password (nginx basic auth). It has three tabs:
- **Online:** web visitors and MQTT clients, with location from the DB-IP Lite database, whois and reverse DNS.
- **MQTT:** bans, firewall blocks, the allowlist and refusals, with buttons to act on them.
- **System:** the machine, processes, database, broker, tile store and checks on the outside services.

Each public page reports which page it is and a random browser id every 30 seconds. Nothing else about the visitor is
sent.

## Running your own

See [docs/server-setup.md](docs/server-setup.md) to set up a server, and [docs/adapting.md](docs/adapting.md) for
what to change for a different mesh or region.

## Credits

- Map tiles: [Esri](https://www.esri.com) dark-gray basemap; data © OpenStreetMap contributors and others.
- IP locations: [DB-IP](https://db-ip.com) IP to City Lite (CC BY 4.0).
- North Carolina's outline: [us-atlas](https://github.com/topojson/us-atlas), from US Census boundaries.
- Map library: [Leaflet](https://leafletjs.com).
- MQTT auth plugin: [mosquitto-go-auth](https://github.com/iegomez/mosquitto-go-auth).

## License

The code is under the [MIT License](LICENSE). The page text in `src/` is the NC Mesh community's; if you fork the
site, write your own.

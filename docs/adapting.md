# Adapting it for another mesh

The code was written for one community in one state, so names and places are constants in the files rather than a
config file. This page lists them, grouped by what you're changing. Most forks need the first three sections.

After any change to `src/`, `build.py` or `assets/`, run `python3 build.py`.

## Your site's name, address and links

| where | what |
|---|---|
| `build.py` | `SITE` (your address), `DISCORD` (invite link), `NAV` (menu), `PAGES` (titles and descriptions) |
| `src/*.html` | all page text: the setup guide, radio advice, About, contact address, nearby meshes |
| `images/ncmesh.jpg`, `favicon.ico` | logo and icon |
| `assets/site.css` | colours are CSS variables at the top (`:root`) |
| `server/onair.py` | the card link (`https://ncmesh.net/map/?node=`) |
| `server/admin.py` | `INVITE` (the Discord invite the System tab checks), `REPO` or `NCMESH_REPO` (the GitHub repo it compares the live checkout with), and the Cloudflare check's address |
| `assets/site.js`, `admin/admin.js`, `server/mqtt_report.py` | the MQTT server's name shown to people (`mqtt.ncmesh.net`) |
| `server/nginx-ncmesh.conf` | `server_name`, and the `Host: ncmesh.net` that `ncmesh_api.py` and `tiles_prefetch.sh` use to fetch tiles from nginx |

## Your area on the map

The map, the tile store and the home page pictures all use boxes around North Carolina. Keep them in step.

| where | what |
|---|---|
| `server/tilebox.py` | `BOX` (tiles at full zoom), `WIDE` (zoomed out), `REGION` (the desktop home picture's zooms). Regenerate the nginx snippet after changing them: `python3 server/tilebox.py nginx > /etc/nginx/snippets/ncmesh-tilebox.conf` |
| `assets/site.js` | `NC_BOX` (how far the map can pan: the same as `tilebox.BOX`), `NC_FIT` (what the map opens on), and the tile layer's `bounds` (`tilebox.WIDE`) |
| `server/ncmesh_api.py` | `FRAMES` (each home picture's zoom, edges, centre and shape) and `NC_BOX` |
| `assets/site.css` | the hero placement numbers (`.2606`, `.4612`, `.3413`): print new ones with `ncmesh_api.hero_geometry()` after changing `FRAMES['hero']` or `NC_BOX` |
| `server/make_basemap.py` | the state's FIPS code (`'37'` is North Carolina). Then `python3 server/make_basemap.py counties-10m.json > server/nc_outline.json` |

## Your channels and region

| where | what |
|---|---|
| `server/ncmesh_api.py` | `CHANNELS`: the channels whose messages are kept and shown. All must use the default key (`AQ==`) |
| `server/onair.py` | `CHANNELS`: channel name to Discord channel id |
| `src/messages.html`, `src/index.html` | the channel filter buttons |
| `msh/US` everywhere | the MQTT root topic: `ncmesh_api.py`, `onair.py`, `mqtt_auth.py`, `mqtt_report.py`, `server/mosquitto/go-auth-acl` |

## Your MQTT server's rules

| where | what |
|---|---|
| `/etc/ncmesh/mqtt-auth.json` | the accounts (see [server-setup.md](server-setup.md)) |
| `server/mqtt_auth.py` | `APP` (which app client ids are allowed), the topic rules in `Checker.acl` |
| `server/mqtt_guard.py` | `STRIKES`, `WINDOW`, `AUTO_HOURS` (when an address gets firewalled, and for how long), `CHANNEL` or `NCMESH_BANS_CHANNEL` |
| `server/mqtt_report.py` | `CHANNEL` or `NCMESH_MQTT_CHANNEL`, `TITLES` (the fix for each problem, including the public login) |

## Paths and services

The unit files name `/var/www/ncmesh`, `/opt/ncmesh-venv` and `/var/lib/ncmesh`. A few constants do too:
- `TILES` in `ncmesh_api.py` and `admin.py`
- `LIVE` in `admin.py`
- `NC_DB` and `AUTH_DB` in `onair.py`
- `LOG`, `NC_DB` and `EXPORT` in `mqtt_guard.py`

Database paths follow `NCMESH_DB`, `NCMESH_MQTT_DB` and `NCMESH_ONAIR_DB` where those are read.

Environment variables:

| variable | used by | default |
|---|---|---|
| `NCMESH_DB` | data service, admin, visitors | `/var/lib/ncmesh/ncmesh.db` |
| `NCMESH_PORT` | data service | `8088` |
| `NCMESH_BROKER` | data service, On Air | `127.0.0.1` |
| `NCMESH_MQTT_USER`, `NCMESH_MQTT_PASS` | data service, On Air | the public `meshdev` login |
| `NCMESH_MQTT_DB` | checker, guard | `/var/lib/ncmesh/mqtt_auth.db` |
| `NCMESH_MQTT_CONF` | checker | `/etc/ncmesh/mqtt-auth.json` |
| `NCMESH_MQTT_AUTH_PORT` | checker | `8089` |
| `NCMESH_ONAIR_DB` | On Air | `/var/lib/ncmesh/onair.db` |
| `NCMESH_BANS_CHANNEL` | guard | the #mqtt-bans channel id |
| `NCMESH_MQTT_CHANNEL` | daily report | the #mqtt channel id |
| `NCMESH_REPO` | admin System tab | `koliha/ncmesh.net` |

## Things you might not need

- **Cloudflare.** Without it, `visitors.client_ip` falls back to nginx's `X-Real-IP`, so visitor addresses are right
  as they are. Remove the Cloudflare check from `admin.py`. If you do use Cloudflare, its address ranges are listed
  in `visitors.py` (`CLOUDFLARE`); check them against https://www.cloudflare.com/ips/ now and then.
- **Discord.** Take `ncmesh-onair` and the report's cron job out of `install_mqtt.sh`, and skip the `discord.env` file. Without the token file the
  guard still bans, blocks and logs, and skips the Discord posts.
- **The MQTT server.** If your community uses someone else's broker, run only the data service. Point it at that
  broker with `NCMESH_BROKER`, `NCMESH_MQTT_USER` and `NCMESH_MQTT_PASS`. Without the checker, gateway ids are only
  trusted as far as that broker enforces topics.
- **Esri tiles.** Any XYZ tile source works in `site.js`. The home pictures (`ncmesh_api.tile_image`) read the same
  store, so keep them on the same tiles or turn the pictures off.

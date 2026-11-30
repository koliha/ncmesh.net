# Setting up a server

This is how the live server is put together, step by step, on Ubuntu (26.04 at the time of writing). Paths match the
live server. If you change them, change them in the unit files and the few constants that name them as well (see
[adapting.md](adapting.md)).

You can stop after any part: the website and the data service work without On Air, the guard or the admin page.

## 1. Packages and accounts

```
apt install nginx mosquitto python3-venv git whois nftables iproute2
useradd --system --home /var/lib/ncmesh --shell /usr/sbin/nologin ncmesh
install -d -o ncmesh -g ncmesh -m 755 /var/lib/ncmesh        # databases, map pictures, GeoIP file
install -d -o root -g ncmesh -m 750 /etc/ncmesh              # secrets and settings
install -d -o www-data -g www-data /var/tiles-ncmesh/tiles /var/tiles-ncmesh/tmp
install -d -o www-data -g adm /var/log/ncmesh
```

The services run as `ncmesh`. Only the guard, the client export and the daily report run as root: they need
nftables, mosquitto's log (root-only) and the Discord token.

## 2. The code

```
git clone https://github.com/koliha/ncmesh.net.git /var/www/ncmesh
python3 -m venv /opt/ncmesh-venv
/opt/ncmesh-venv/bin/pip install -r /var/www/ncmesh/server/requirements.txt
```

The live server pulls every 8 hours. `/usr/local/bin/ncmesh_pull.sh` is just `cd /var/www/ncmesh && git pull`, and
`/etc/crontab` has:

```
0 */8 * * * root /usr/local/bin/ncmesh_pull.sh
```

## 3. Settings and secrets (`/etc/ncmesh`)

| file | owner, mode | contents |
|---|---|---|
| `mqtt-auth.json` | root:ncmesh 640 | the MQTT accounts the checker accepts |
| `mqtt-local.env` | root:ncmesh 640 | the account this server's own services log in with |
| `discord.env` | root:root 600 | the Discord bot token |

`mqtt-auth.json`:

```json
{
  "users": {"meshdev": "large4cats", "ncmesh-local": "a long random password"},
  "local_users": ["ncmesh-local"]
}
```

`meshdev` / `large4cats` is the public login every radio uses. Accounts listed in `local_users` skip the client id
and topic rules. Give that kind of account only to this server's own services.

`mqtt-local.env`:

```
NCMESH_MQTT_USER=ncmesh-local
NCMESH_MQTT_PASS=the same long random password
```

`discord.env`:

```
DISCORD_TOKEN=your bot token
```

On Air never reads `discord.env` directly. systemd hands it a private copy (`LoadCredential` in
`ncmesh-onair.service`), so the token stays root-only on disk.

## 4. mosquitto

The checker needs the [mosquitto-go-auth](https://github.com/iegomez/mosquitto-go-auth) plugin. The live server runs
3.0.0 built from source (`make` with Go and the mosquitto development headers), installed as
`/usr/lib/mosquitto-go-auth/go-auth.so`. The project is archived upstream but works with mosquitto 2.0.

```
cp server/mosquitto/mosquitto.conf /etc/mosquitto/mosquitto.conf
install -o mosquitto -g root -m 640 server/mosquitto/go-auth-acl /etc/mosquitto/go-auth-acl
install -o mosquitto -g root -m 640 /dev/null /etc/mosquitto/go-auth-pw      # empty: the checker does logins
cat server/mosquitto/apparmor-local-mosquitto >> /etc/apparmor.d/local/mosquitto
apparmor_parser -r /etc/apparmor.d/mosquitto                               # if AppArmor confines mosquitto
```

go-auth's own cache is off on purpose. It caches logins by username and password only, so after one good `meshdev`
login it would let any client id in.

Start the checker before mosquitto (step 7 installs it). Without it, every login is refused.

## 5. nginx

```
cp server/nginx-ncmesh.conf /etc/nginx/sites-available/ncmesh.conf
ln -s ../sites-available/ncmesh.conf /etc/nginx/sites-enabled/ncmesh.conf
python3 server/tilebox.py nginx > /etc/nginx/snippets/ncmesh-tilebox.conf
htpasswd -c /etc/nginx/ncmesh-admin.htpasswd admin          # the admin page password (apache2-utils)
chown root:www-data /etc/nginx/ncmesh-admin.htpasswd; chmod 640 /etc/nginx/ncmesh-admin.htpasswd
```

The map tiles need an ArcGIS key with access to the basemap styles service. Put it in
`/etc/nginx/snippets/arcgis_key.conf` (root:root 600, nginx reads it as root at start):

```
set $arcgis_key "your key";
```

Then `nginx -t && systemctl reload nginx`.

The live site sits behind Cloudflare. nginx listens on port 80 and reads the visitor's address from
`CF-Connecting-IP`, and only when the connection comes from Cloudflare's published ranges (`server/visitors.py`).
The MQTT host name must not be proxied by Cloudflare (a grey cloud, DNS only): radios connect straight to port 1883.

Optional: fetch every map tile in the box once, so the map never depends on the key again:

```
nohup bash server/tiles_prefetch.sh 2 > /var/log/ncmesh/tiles_prefetch.log 2>&1 &
```

## 6. Discord (optional)

One bot is used for everything. In the server where it should post, it needs:

| channel | permissions |
|---|---|
| the On Air channels | View Channel, Send Messages, Embed Links, Read Message History |
| #mqtt-bans and #mqtt | View Channel, Send Messages |

The channel ids are constants near the top of `onair.py` (`CHANNELS`), `mqtt_guard.py` (`CHANNEL`) and
`mqtt_report.py` (`CHANNEL`). The last two can also be set with `NCMESH_BANS_CHANNEL` and `NCMESH_MQTT_CHANNEL`.

To make the On Air channels read-only for everyone but the bot, deny Send Messages, Send Messages in Threads, Create
Threads and Add Reactions to @everyone on those channels.

## 7. Services and cron jobs

```
bash server/install_mqtt.sh            # root copies, cron jobs, all four units; starts checker, guard, On Air
systemctl restart mosquitto            # once, now that the checker is running
systemctl start ncmesh-api
```

Check them:

```
systemctl status ncmesh-api ncmesh-mqtt-auth ncmesh-mqtt-guard ncmesh-onair
curl -s http://127.0.0.1:8089/health          # the checker: {"config": true, ...}
curl -s http://127.0.0.1:8088/api/stats       # the data service
```

The data service downloads the DB-IP Lite database (about 130 MB) the first time it starts and refreshes it monthly.
The map pictures appear a few seconds after the first start.

## Where things live

| path | what |
|---|---|
| `/var/www/ncmesh` | the live checkout, served by nginx |
| `/var/lib/ncmesh/ncmesh.db` | the data service's database (and the admin page's visitor log) |
| `/var/lib/ncmesh/mqtt_auth.db` | bans, allowlist, refusals, firewall blocks, Discord events |
| `/var/lib/ncmesh/onair.db` | On Air's posted cards and reactions |
| `/var/lib/ncmesh/pics/` | the home page map pictures |
| `/var/lib/ncmesh/mqtt_clients.json` | who is connected to the broker (written every minute by root) |
| `/var/tiles-ncmesh/tiles/dark/` | stored map tiles |
| `/var/log/ncmesh/tiles-esri.log` | every tile fetched from Esri |
| `/usr/local/lib/ncmesh/` | root-owned copies of the guard, checker module and report |
| `/etc/cron.d/ncmesh-mqtt-clients`, `/etc/cron.d/ncmesh-mqtt-report` | the root cron jobs |

Service logs are in the journal: `journalctl -u ncmesh-api` and so on.

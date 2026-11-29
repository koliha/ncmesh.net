/* NC Mesh site script: menu, live map, message feed, numbers, status.
   Everything that came over the radio (names, messages) is put on the page with
   textContent only, never as HTML. */
(function () {
  "use strict";
  var me = document.currentScript.src;
  var BASE = me.slice(0, me.indexOf("assets/site.js"));  // works with ?v= stamps too
  var API = BASE + "api/";
  var HW = {
    RAK4631: "RAK WisBlock 4631", HELTEC_V3: "Heltec V3", HELTEC_V4: "Heltec V4", HELTEC_WSL_V3: "Heltec Wireless Stick Lite V3",
    T_ECHO: "LILYGO T-Echo", TRACKER_T1000_E: "Seeed T1000-E", STATION_G2: "Station G2", T_DECK: "LILYGO T-Deck",
    TBEAM: "LILYGO T-Beam", LILYGO_TBEAM_S3_CORE: "LILYGO T-Beam Supreme", SEEED_XIAO_S3: "Seeed XIAO ESP32-S3",
    XIAO_NRF52_KIT: "Seeed XIAO nRF52 kit", HELTEC_MESH_NODE_T114: "Heltec Mesh Node T114",
    HELTEC_MESH_POCKET: "Heltec MeshPocket", WISMESH_TAP: "RAK WisMesh Tap", THINKNODE_M1: "Elecrow ThinkNode M1",
    THINKNODE_M2: "Elecrow ThinkNode M2", HELTEC_VISION_MASTER_E213: "Heltec Vision Master E213",
    HELTEC_VISION_MASTER_E290: "Heltec Vision Master E290", HELTEC_WIRELESS_PAPER: "Heltec Wireless Paper",
    HELTEC_WIRELESS_TRACKER: "Heltec Wireless Tracker", NANO_G2_ULTRA: "Nano G2 Ultra", PORTDUINO: "Linux (Meshtasticd)",
    RAK11310: "RAK WisBlock 11310", TLORA_V2_1_1P6: "LILYGO T-LoRa V2.1", T_LORA_PAGER: "LILYGO T-LoRa Pager",
    SENSECAP_INDICATOR: "SenseCAP Indicator", WIO_E5: "Seeed Wio-E5", MUZI_BASE: "Muzi Base", PRIVATE_HW: "Home-built",
    HELTEC_V4_R8: "Heltec V4 (R8)", HELTEC_V2_1: "Heltec V2.1", HELTEC_MESH_NODE_T096: "Heltec Mesh Node T096", HELTEC_MESH_SOLAR: "Heltec MeshSolar",
    HELTEC_WIRELESS_TRACKER_V2: "Heltec Wireless Tracker V2", HELTEC_VISION_MASTER_T190: "Heltec Vision Master T190",
    SEEED_SOLAR_NODE: "Seeed SenseCAP Solar Node", SEEED_WIO_TRACKER_L1: "Seeed Wio Tracker L1", SEEED_WIO_TRACKER_L1_EINK: "Seeed Wio Tracker L1 E-Ink",
    SEEED_WIO_TRACKER_L2: "Seeed Wio Tracker L2", TRACKER_T1000_E_PRO: "Seeed T1000-E Pro",
    WISMESH_TAG: "RAK WisMesh Tag", WISMESH_TAP_V2: "RAK WisMesh Tap V2", RAK3401: "RAK WisMesh 1W Booster", RAK3312: "RAK WisBlock 3312",
    RAK11200: "RAK WisBlock 11200", RAK6421: "RAK WisMesh Pi HAT", THINKNODE_M3: "Elecrow ThinkNode M3", THINKNODE_M4: "Elecrow ThinkNode M4",
    THINKNODE_M5: "Elecrow ThinkNode M5", THINKNODE_M6: "Elecrow ThinkNode M6", THINKNODE_M7: "Elecrow ThinkNode M7",
    THINKNODE_M8: "Elecrow ThinkNode M8", THINKNODE_M9: "Elecrow ThinkNode M9", CROWPANEL: "Elecrow CrowPanel", MESHSTICK_1262: "Elecrow Meshstick",
    T_DECK_PRO: "LILYGO T-Deck Pro", T_ECHO_PLUS: "LILYGO T-Echo Plus", T_ECHO_LITE: "LILYGO T-Echo Lite", T_ECHO_CARD: "LILYGO T-Echo Card",
    TBEAM_1_WATT: "LILYGO T-Beam 1W", STATION_G3: "Station G3", NANO_G1: "Nano G1", M5STACK_C6L: "M5Stack Unit C6L",
    RADIOMASTER_900_BANDIT_NANO: "RadioMaster Bandit Nano"
  };
  var ROLE = {
    CLIENT: "Client", CLIENT_MUTE: "Client Mute", CLIENT_BASE: "Client Base", CLIENT_HIDDEN: "Client Hidden",
    ROUTER: "Router", ROUTER_LATE: "Router Late", REPEATER: "Repeater", ROUTER_CLIENT: "Router Client",
    TRACKER: "Tracker", SENSOR: "Sensor", TAK: "TAK", TAK_TRACKER: "TAK Tracker", LOST_AND_FOUND: "Lost and Found"
  };
  var ROUTERS = { ROUTER: 1, ROUTER_LATE: 1, REPEATER: 1, ROUTER_CLIENT: 1 };
  function hwName(h) { return HW[h] || (h ? h.replace(/_/g, " ").toLowerCase().replace(/\b\w/g, function (c) { return c.toUpperCase(); }) : "Unknown"); }
  function roleName(r) { return ROLE[r] || r || ""; }
  function $(s, el) { return (el || document).querySelector(s); }
  function $$(s, el) { return Array.prototype.slice.call((el || document).querySelectorAll(s)); }
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function get(path) { return fetch(API + path, { cache: "no-cache" }).then(function (r) { if (!r.ok) throw r.status; return r.json(); }); }
  function ago(ts, now) {
    var s = Math.max(0, (now || Date.now() / 1000) - ts);
    if (s < 60) return "just now";
    if (s < 3600) return Math.floor(s / 60) + " min ago";
    if (s < 86400) return Math.floor(s / 3600) + " h ago";
    return Math.floor(s / 86400) + " d ago";
  }
  function span(s) {
    if (s == null) return "–";
    var d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600);
    return d ? d + (d === 1 ? " day" : " days") : h ? h + " h" : Math.max(1, Math.floor(s / 60)) + " min";
  }
  function num(n) { return n == null ? "–" : n.toLocaleString("en-US"); }

  /* visits, for the admin page's Online tab (server/visitors.py): every 30 s each open page says which page it is,
     whether its tab is in front, and a random id for this browser. Nothing else about the visitor is sent. */
  (function () {
    var page = location.href.slice(BASE.length).split(/[\/?#]/)[0] || "home", vid;
    try { vid = localStorage.getItem("ncmesh-vid"); } catch (e) { /* storage blocked */ }
    if (!vid) {
      vid = Math.random().toString(36).slice(2, 10) + Date.now().toString(36);
      try { localStorage.setItem("ncmesh-vid", vid); } catch (e) { /* storage blocked: one id per page load */ }
    }
    function ping() {
      fetch(API + "seen?v=" + encodeURIComponent(vid) + "&p=" + encodeURIComponent(page) + "&h=" + (document.hidden ? 1 : 0),
        { cache: "no-store", keepalive: true }).catch(function () {});
    }
    ping(); setInterval(ping, 30000);
    document.addEventListener("visibilitychange", ping);
  })();

  /* menu */
  $$(".menu").forEach(function (b) {
    var nav = document.getElementById(b.getAttribute("aria-controls"));
    b.addEventListener("click", function () {
      var open = b.getAttribute("aria-expanded") !== "true";
      b.setAttribute("aria-expanded", open); nav.classList.toggle("open", open);
    });
  });
  /* contents box: open on wide screens, folded on phones */
  $$("details.toc").forEach(function (d) {
    if (window.innerWidth > 1000) d.open = true;
    $$("a", d).forEach(function (a) { a.addEventListener("click", function () { if (window.innerWidth <= 1000) d.open = false; }); });
  });

  /* numbers */
  function stats() {
    if (!$("[data-stat]")) return;
    get("stats").then(function (s) {
      var b = s.broker || {};
      var v = {
        nodes24: num(s.nodes24), nodes7: num(s.nodes7), mapped: num(s.mapped), routers: num(s.routers),
        gateways: num(s.gateways), msgs24: num(s.msgs24), clients: num(b.clients), uptime: span(b.uptime),
        lastpacket: s.last_packet ? ago(s.last_packet, s.now) : "–"
      };
      $$("[data-stat]").forEach(function (e) { var k = e.getAttribute("data-stat"); if (k in v) e.textContent = v[k]; });
      $$("[data-online]").forEach(function (e) {
        e.textContent = b.online ? "● mqtt.ncmesh.net online" : "● mqtt.ncmesh.net not answering";
        e.className = b.online ? "ok" : "bad";
      });
    }).catch(function () {});
  }
  stats(); setInterval(stats, 60000);

  /* message feeds */
  /* app reactions sit under the message they react to: one chip per emoji, with a count past one */
  function setReacts(row, list) {
    var box = $(".reacts", row), key = JSON.stringify(list || []);
    if (box && box.getAttribute("data-k") === key) return;
    if (box) box.remove();
    if (!list || !list.length) return;
    box = el("div", "reacts"); box.setAttribute("data-k", key);
    list.forEach(function (r) { box.appendChild(el("span", null, r[0] + (r[1] > 1 ? " " + r[1] : ""))); });
    var body = $(".body", row), info = $(".info", body);
    body.insertBefore(box, info || null);
  }
  /* a message like its Discord card: long · short name (to the map) · new radio, then the text, reactions, and a small
     line with the radio id, hops, the gateways that heard it and the farthest one's distance */
  function msgEl(m, now) {
    var row = el("div", "msg"); row.setAttribute("data-id", m.id);
    row.appendChild(el("div", "av", m.short || m.from.slice(-4)));
    var body = el("div", "body");
    var meta = el("div", "meta");
    var who = el("a", "who", m.long || m.from); who.href = BASE + "map/?node=" + m.from; meta.appendChild(who);
    if (m.short && m.long) meta.appendChild(el("span", "sep", m.short));
    if (m.new) meta.appendChild(el("span", "sep newr", "👋 new radio"));
    var right = el("span", "when");
    right.appendChild(el("span", "ch", m.ch));
    var t = el("span", null, ago(m.rx, now)); t.setAttribute("data-ts", m.rx); right.appendChild(t);
    meta.appendChild(right);
    body.appendChild(meta);
    body.appendChild(el("div", "txt", m.text));
    row.appendChild(body);
    setReacts(row, m.reacts);
    var info = [m.from];
    if (m.hops != null && m.hops < 99) info.push(m.hops === 0 ? "direct" : m.hops + (m.hops === 1 ? " hop" : " hops"));
    if (m.gw) info.push("heard by " + m.gw + (m.gw === 1 ? " gateway" : " gateways") +
      (m.gws && m.gws.length ? ": " + m.gws.slice(0, 6).join(", ") + (m.gws.length > 6 ? " +" + (m.gws.length - 6) : "") : ""));
    if (m.far != null) info.push(m.far >= 1 ? Math.round(m.far) + " mi" : "under 1 mi");
    if (m.own) info.push("sent from a gateway");
    if (m.mqtt) info.push("via MQTT");
    body.appendChild(el("div", "info", info.join(" · ")));
    return row;
  }
  $$("[data-feed]").forEach(function (feed) {
    var box = feed.closest(".air") || document;
    var limit = +(feed.getAttribute("data-limit") || 40);
    var ch = "", newest = 0, oldest = 0, lastRx = 0;
    var live = $(".live", box);
    /* "live" only when the newest message is under half an hour old; otherwise say when it was */
    function liveLabel(now) {
      if (!live) return;
      var quiet = !lastRx || now - lastRx > 1800;
      live.classList.toggle("quiet", quiet);
      live.textContent = !quiet ? "live" : lastRx ? "last message " + ago(lastRx, now) : "no messages yet";
    }
    var more = $("[data-more]", box.parentNode || document);
    function load(reset) {
      get("messages?limit=" + limit + (ch ? "&ch=" + ch : "")).then(function (d) {
        var list = d.messages;
        if (reset) {
          feed.textContent = ""; newest = 0; oldest = 0;
          if (!list.length) feed.appendChild(el("div", "empty", "No messages yet on this channel in the last 30 days."));
        }
        var fresh = list.filter(function (m) { return m.id > newest; });
        /* messages already shown: new reactions and gateway counts arrive after them */
        if (!reset) list.forEach(function (m) {
          if (m.id > newest) return;
          var row = $('.msg[data-id="' + m.id + '"]', feed);
          if (row) row.parentNode.replaceChild(msgEl(m, d.now), row);
        });
        if (!reset && fresh.length) { var e = $(".empty", feed); if (e) e.remove(); }
        /* newest on top: the list comes newest first; new arrivals go in above, oldest of them first */
        if (reset) fresh.forEach(function (m) { feed.appendChild(msgEl(m, d.now)); });
        else for (var i = fresh.length - 1; i >= 0; i--) feed.insertBefore(msgEl(fresh[i], d.now), feed.firstChild);
        if (list.length) { newest = Math.max(newest, list[0].id); if (!oldest || reset) oldest = list[list.length - 1].id; }
        if (reset) lastRx = 0;
        if (list.length) lastRx = Math.max(lastRx, list[0].rx);
        liveLabel(d.now);
        if (more) more.hidden = list.length < limit && reset;
        $$("[data-ts]", feed).forEach(function (t) { t.textContent = ago(+t.getAttribute("data-ts"), d.now); });
      }).catch(function () {
        if (reset) { feed.textContent = ""; feed.appendChild(el("div", "empty", "Messages are not available right now.")); }
      });
    }
    $$("[data-chbtn]", box).forEach(function (b) {
      b.addEventListener("click", function () {
        $$("[data-chbtn]", box).forEach(function (x) { x.classList.toggle("on", x === b); });
        ch = b.getAttribute("data-chbtn"); if (ch === "all") ch = ""; load(true);
      });
    });
    if (more) more.addEventListener("click", function () {
      get("messages?limit=100&before=" + oldest + (ch ? "&ch=" + ch : "")).then(function (d) {
        d.messages.forEach(function (m) { feed.appendChild(msgEl(m, d.now)); });
        if (d.messages.length) oldest = d.messages[d.messages.length - 1].id;
        if (d.messages.length < 100) more.hidden = true;
      });
    });
    load(true); setInterval(function () { if (!document.hidden) load(false); }, 20000);
  });

  /* map */
  function kind(n, now) {
    if (ROUTERS[n.role]) return "router";
    if (n.gw && now - n.gw < 86400) return "gateway";
    return "node";
  }
  var COLOR = { router: "#ffb547", gateway: "#5cc8ff", node: "#8ff06d" };
  function title(s) { return s ? s.replace(/_/g, " ").toLowerCase().replace(/\b\w/g, function (c) { return c.toUpperCase(); }) : ""; }
  function decId(id) { return String(parseInt(id.slice(1), 16)); }
  function fahr(c) { return Math.round(c * 9 / 5 + 32) + "°F"; }
  function shareUrl(id) { return location.origin + BASE.replace(location.origin, "") + "map/?node=" + id; }
  function snrClass(s) { return s == null ? "unk" : s >= 3 ? "good" : s >= -7 ? "fair" : "weak"; }
  var SNR_COLOR = { good: "#8ff06d", fair: "#ffd25c", weak: "#ff7b6b", unk: "#9fb3bb" };
  function snrText(s) { return s == null ? "" : "SNR " + (Math.round(s * 4) / 4) + " dB"; }
  var HOW = [[1, "heard directly by a linked radio"], [2, "neighbour reports"], [4, "traceroutes"]];
  function how(k) { return HOW.filter(function (h) { return k & h[0]; }).map(function (h) { return h[1]; }).join(", "); }
  function badge(n, now, cls) {
    var b = el("span", "badge" + (cls ? " " + cls : ""), n.short || (n.id || "").slice(-4));
    b.style.background = COLOR[kind(n, now)];
    return b;
  }
  /* the facts we show for a node, in order; empty ones are skipped */
  function facts(n, now) {
    var setup = null;
    if (n.region || n.preset) {
      setup = [n.region, title(n.preset)].filter(Boolean).join(" · ");
    }
    var weather = [n.temp != null ? fahr(n.temp) + " (" + Math.round(n.temp) + "°C)" : null,
      n.hum != null ? Math.round(n.hum) + "% humidity" : null, n.press != null ? Math.round(n.press) + " hPa" : null].filter(Boolean).join(" · ");
    return [
      ["Radio", hwName(n.hw)], ["Role", roleName(n.role)], ["Last heard", n.last ? ago(n.last, now) : null],
      ["Firmware", n.fw], ["Setup", setup],
      ["Default channel", n.defch == null ? null : n.defch ? "yes" : "no"],
      ["Battery", n.batt == null ? null : n.batt > 100 ? "plugged in" : n.batt + "%"],
      ["Voltage", n.volt == null ? null : n.volt.toFixed(2) + " V"],
      ["Channel busy", n.chutil == null ? null : n.chutil + "%"],
      ["Own airtime", n.airutil == null ? null : n.airutil + "% of the last hour"],
      ["Uptime", n.uptime == null ? null : span(n.uptime)],
      ["Altitude", n.alt == null || n.alt > 42949000 ? null : num(Math.round(n.alt * 3.281)) + " ft (" + num(n.alt) + " m)"],
      ["Weather", weather || null], ["Nodes nearby", n.near],
      ["Server link", n.gw && now - n.gw < 86400 ? "connected to our MQTT server" : null],
      ["Position updated", n.pos ? ago(n.pos, now) : null], ["First heard", n.first ? ago(n.first, now) : null]
    ].filter(function (l) { return l[1] != null && l[1] !== ""; });
  }
  function factList(n, now, into) {
    facts(n, now).forEach(function (l) {
      var d = el("div"); d.appendChild(el("span", "muted", l[0] + ": ")); d.appendChild(document.createTextNode(l[1])); into.appendChild(d);
    });
    if (n.prec && n.prec < 20) into.appendChild(el("div", "muted", "Position is approximate, as the owner chose."));
  }
  function copy(text, btn) {
    var done = function () { var t = btn.textContent; btn.textContent = "Copied"; setTimeout(function () { btn.textContent = t; }, 1500); };
    if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(text).then(done, function () { window.prompt("Copy this link:", text); });
    else window.prompt("Copy this link:", text);
  }
  function nodeHead(n, now) {
    var h = el("div", "nhead");
    h.appendChild(badge(n, now));
    var t = el("div", "body");
    t.appendChild(el("b", null, n.long || n.id));
    t.appendChild(el("div", "muted", n.id + " · " + decId(n.id)));
    h.appendChild(t);
    return h;
  }
  function popup(n, now, details) {
    var p = el("div", "pop");
    p.appendChild(nodeHead(n, now));
    factList(n, now, p);
    var row = el("div", "btns");
    if (details) {
      var d = el("button", "on", "Full details"); d.type = "button";
      d.addEventListener("click", function () { details(n.id); }); row.appendChild(d);
    } else {
      var a = el("a", "on", "Full details"); a.href = BASE + "map/?node=" + n.id; row.appendChild(a);
    }
    var c = el("button", null, "Copy link"); c.type = "button";
    c.addEventListener("click", function () { copy(shareUrl(n.id), c); }); row.appendChild(c);
    p.appendChild(row);
    return p;
  }
  /* a small line chart of [time, value] pairs across the last 7 days */
  function chart(label, pts, fmt, now) {
    pts = pts.filter(function (p) { return p[1] != null; });
    if (pts.length < 2) return null;
    var W = 320, H = 70, t0 = now - 7 * 86400, lo = Infinity, hi = -Infinity;
    pts.forEach(function (p) { lo = Math.min(lo, p[1]); hi = Math.max(hi, p[1]); });
    if (hi === lo) { hi += 1; lo -= 1; }
    var pad = (hi - lo) * .1; lo -= pad; hi += pad;
    var line = pts.map(function (p) {
      return (W * (p[0] - t0) / (now - t0)).toFixed(1) + "," + (H - H * (p[1] - lo) / (hi - lo)).toFixed(1);
    }).join(" ");
    var box = el("div", "chart");
    var cap = el("div", "cap");
    cap.appendChild(el("span", null, label));
    cap.appendChild(el("b", null, fmt(pts[pts.length - 1][1])));
    box.appendChild(cap);
    var NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", "0 0 " + W + " " + H); svg.setAttribute("preserveAspectRatio", "none");
    var pl = document.createElementNS(NS, "polyline"); pl.setAttribute("points", line); svg.appendChild(pl);
    box.appendChild(svg);
    box.appendChild(el("div", "axis", "7 days ago · low " + fmt(lo + pad) + " · high " + fmt(hi - pad) + " · now"));
    return box;
  }
  function section(into, name, note) {
    var s = el("section"); s.appendChild(el("h3", null, name));
    if (note) s.appendChild(el("p", "muted", note));
    into.appendChild(s); return s;
  }

  /* map credits (the map page and the home page picture). Esri's rules: "Powered by Esri" on the map and every data
     source named, which may fold behind a toggle on small screens; OpenStreetMap's credit always shows. The sources
     are the tile service's own copyrightText (read 11-28; it can change). */
  var MAP_ATTR = '<span class="attr-short">Powered by <a href="https://www.esri.com" target="_blank" rel="noopener">Esri</a> | &copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> | <a href="#" class="attr-more">Sources&hellip;</a></span><span class="attr-full">Powered by <a href="https://www.esri.com" target="_blank" rel="noopener">Esri</a> | Sources: Esri, TomTom, Garmin, FAO, NOAA, USGS, &copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors, and the GIS User Community</span>';
  document.addEventListener("click", function (ev) {
    var more = ev.target.closest && ev.target.closest(".attr-more");
    if (!more) return;
    ev.preventDefault();
    var box = more.closest(".credit, .leaflet-control-attribution");
    if (box) box.classList.toggle("open");
  });
  /* North Carolina with a margin: the map stays inside it, and our server only fetches tiles inside it (server/tilebox.py) */
  var NC_BOX = [[33.3, -85.0], [37.1, -74.8]], NC_FIT = [[33.84, -84.32], [36.59, -75.46]];

  $$("[data-map]").forEach(function (box) {
    if (!window.L) return;
    var full = box.hasAttribute("data-full");
    var map = L.map(box, { zoomControl: true, scrollWheelZoom: full, attributionControl: true, zoomSnap: 0.25, zoomDelta: 0.5,
      minZoom: 5, maxZoom: 15, maxBounds: NC_BOX, maxBoundsViscosity: 0.8 });
    var ctlBox = full ? $(".mapctl") : null, keyBox = full ? $(".maplegend") : null;
    /* fit NC between the control bar across the top and the legend at the bottom */
    map.fitBounds(NC_FIT, { animate: false, paddingTopLeft: [0, ctlBox ? ctlBox.offsetHeight + 12 : 0],
      paddingBottomRight: [0, keyBox ? keyBox.offsetHeight + 8 : 0] });
    map.zoomControl.setPosition("bottomright");
    var moved = false;   // the visitor has touched the map: no more fitting it for them
    ["touchstart", "wheel", "mousedown"].forEach(function (ev) { box.addEventListener(ev, function () { moved = true; }, { passive: true }); });
    /* Esri's current dark-gray basemap through our own server: each tile is fetched from Esri once and kept on disk
       (nginx /tiles/dark/, server/tilebox.py), like radiogreensboro.com */
    L.tileLayer(BASE + "tiles/dark/{z}/{y}/{x}.png", {
      tileSize: 512, zoomOffset: -1, minZoom: 5, maxZoom: 15, maxNativeZoom: 15, attribution: MAP_ATTR,
      bounds: [[31.5, -87.5], [39.5, -72.5]]   // the widest box our server fetches (tilebox.py WIDE)
    }).addTo(map);
    map.attributionControl.setPrefix(false);
    map.createPane("links").style.zIndex = 390;   // under the node dots
    map.createPane("focus").style.zIndex = 395;
    var layer = L.layerGroup().addTo(map), linkLayer = L.layerGroup().addTo(map), focus = L.layerGroup().addTo(map);
    var all = [], byId = {}, markers = {}, links = [], days = +(box.getAttribute("data-days") || 7), now = Date.now() / 1000;
    var ctl = full ? $(".mapctl") : null, panel = full ? $("[data-detail]") : null;
    var linkBox = ctl ? $("[data-links]", ctl) : null, linkKey = $("[data-linkkey]");
    var pad = function () { return L.point(12, ctl ? ctl.offsetHeight + 24 : 12); };
    var qs = new URLSearchParams(location.search);
    var wanted = full ? qs.get("node") : null;
    if (full && !wanted && /^\d+$/.test(qs.get("node_id") || "")) {   // links to the old map used ?node_id=<decimal>
      wanted = "!" + ("0000000" + (+qs.get("node_id")).toString(16)).slice(-8);
    }
    if (full && !wanted && qs.get("lat") && qs.get("lng")) {   // and ?lat=&lng=&zoom=
      var lat = +qs.get("lat"), lng = ((+qs.get("lng") + 180) % 360 + 360) % 360 - 180;
      if (isFinite(lat) && isFinite(lng)) moved = true, map.setView([lat, lng], Math.min(17, Math.max(3, +qs.get("zoom") || 10)));
    }
    function name(id) { var n = byId[id]; return n ? n.long || n.short || id : id; }
    function where(id) { var n = byId[id]; return n && n.lat != null ? [n.lat, n.lon] : null; }
    var narrow = function () { return window.innerWidth <= 1000; };
    function goTo(id, openPanel) {
      var m = markers[id];
      if (m) {
        map.setView(m.getLatLng(), Math.max(map.getZoom(), 11));
        if (!(openPanel && narrow())) m.openPopup();   // on phones the panel takes the popup's place
      }
      if (openPanel && panel) details(id);
    }
    function draw() {
      layer.clearLayers(); markers = {};
      var q = ctl ? $("input", ctl).value.trim().toLowerCase() : "";
      var shown = 0, res = ctl ? $(".results", ctl) : null;
      if (res) res.textContent = "";
      all.forEach(function (n) {
        if (n.lat == null) return;
        if (q && (n.long || "").toLowerCase().indexOf(q) < 0 && (n.short || "").toLowerCase().indexOf(q) < 0 && n.id.indexOf(q) < 0) return;
        var k = kind(n, now);
        var m = L.circleMarker([n.lat, n.lon], {
          radius: k === "router" ? 7 : 5.5, color: "#081318", weight: 1.5, fillColor: COLOR[k], fillOpacity: .95
        });
        m.bindPopup(function () { return popup(n, now, panel ? details : null); }, { autoPanPaddingTopLeft: pad(), maxWidth: 320 });
        m.addTo(layer); markers[n.id] = m; shown++;
        if (res && q && shown <= 30) {
          var b = el("button", null, (n.long || n.id) + (n.short ? " (" + n.short + ")" : ""));
          b.addEventListener("click", function () {
            res.textContent = ""; $("input", ctl).blur();
            map.setView([n.lat, n.lon], 12); m.openPopup();
          });
          res.appendChild(b);
        }
      });
      if (ctl) $(".count", ctl).textContent = shown + " on the map · " + all.length + " heard";
      drawLinks();
    }
    function drawLinks() {
      linkLayer.clearLayers();
      if (!linkBox || !linkBox.checked) { if (ctl) $(".lcount", ctl).textContent = ""; return; }
      var n = 0;
      links.forEach(function (l) {
        if (!markers[l[0]] || !markers[l[1]]) return;   // both ends must be on the map (and match a search)
        var c = snrClass(l[2]);
        var line = L.polyline([where(l[0]), where(l[1])], { pane: "links", color: SNR_COLOR[c], weight: 2, opacity: .75 });
        line.bindPopup(function () {
          var p = el("div", "pop");
          p.appendChild(el("b", null, name(l[0]) + " ↔ " + name(l[1])));
          p.appendChild(el("div", null, (l[2] != null ? snrText(l[2]) + " · " : "") + "last seen " + ago(l[3], now)));
          p.appendChild(el("div", "muted", "Seen in " + how(l[4]) + "."));
          return p;
        }, { autoPanPaddingTopLeft: pad() });
        line.addTo(linkLayer); n++;
      });
      if (ctl) $(".lcount", ctl).textContent = " · " + n + " links" + (days > 7 ? " (last 7 days)" : "");
    }
    function loadLinks() {
      if (!linkBox || !linkBox.checked) return drawLinks();
      get("links?days=" + Math.min(days, 7)).then(function (d) { links = d.links; drawLinks(); }).catch(function () {});
    }
    function load() {
      return get("nodes?days=" + days).then(function (d) {
        all = d.nodes; now = d.now; byId = {};
        all.forEach(function (n) { byId[n.id] = n; });
        draw(); loadLinks();
      }).catch(function () {});
    }

    /* detail panel (map page) */
    function details(id) {
      if (!panel) return;
      if (narrow()) map.closePopup();
      panel.hidden = false; panel.textContent = ""; panel.appendChild(el("p", "muted", "Loading…"));
      if (history.replaceState) history.replaceState(null, "", "?node=" + id);
      get("node?id=" + encodeURIComponent(id)).then(function (d) { render(d); })
        .catch(function () { panel.textContent = ""; panel.appendChild(closeBtn()); panel.appendChild(el("p", "muted", "That node has not been heard in the last 30 days.")); });
    }
    function closeBtn() {
      var x = el("button", "x", "✕"); x.type = "button"; x.setAttribute("aria-label", "Close details");
      x.addEventListener("click", function () {
        panel.hidden = true; focus.clearLayers();
        if (history.replaceState) history.replaceState(null, "", location.pathname);
      });
      return x;
    }
    function nodeLink(id, names) {
      var nm = names && names[id], label = byId[id] ? name(id) : nm ? nm[1] || nm[0] || id : id;
      if (id === "!ffffffff") return el("span", "muted", "unknown relay");
      var a = el("a", null, label); a.href = "?node=" + id;
      a.addEventListener("click", function (e) { e.preventDefault(); goTo(id, true); });
      return a;
    }
    function render(d) {
      var n = d.node, t = d.now;
      panel.textContent = "";
      panel.appendChild(closeBtn());
      panel.appendChild(nodeHead(n, t));
      var row = el("div", "btns");
      if (markers[n.id]) { var s = el("button", null, "Show on map"); s.type = "button"; s.addEventListener("click", function () { goTo(n.id); }); row.appendChild(s); }
      var c = el("button", null, "Copy link"); c.type = "button"; c.addEventListener("click", function () { copy(shareUrl(n.id), c); }); row.appendChild(c);
      panel.appendChild(row);
      factList(n, t, section(panel, "Overview"));

      /* focus: this node's links, drawn whether or not the links layer is on */
      focus.clearLayers();
      var here = where(n.id);
      var merged = {}, order = [];
      d.links.forEach(function (l) {
        var m = merged[l.id];
        if (!m) { m = merged[l.id] = { id: l.id, short: l.short, long: l.long, last: 0, kinds: 0 }; order.push(m); }
        if (l.heard_us) m.theyHear = l.snr; else m.weHear = l.snr;
        m.last = Math.max(m.last, l.last); m.kinds |= l.kinds;
      });
      order.forEach(function (m) {
        var o = where(m.id);
        if (here && o) L.polyline([here, o], { pane: "focus", color: "#ffffff", weight: 3, opacity: .85 }).addTo(focus);
      });

      var tel = d.telem;   // [t, batt, volt, chutil, airutil, temp, hum, press]
      var col = function (i, f) { return tel.map(function (r) { return [r[0], r[i] == null ? null : f ? f(r[i]) : r[i]]; }); };
      var charts = [
        chart("Battery", col(1, function (v) { return v > 100 ? null : v; }), function (v) { return Math.round(v) + "%"; }, t),
        chart("Voltage", col(2), function (v) { return v.toFixed(2) + " V"; }, t),
        chart("Channel busy", col(3), function (v) { return v.toFixed(1) + "%"; }, t),
        chart("Own airtime", col(4), function (v) { return v.toFixed(1) + "%"; }, t)
      ].filter(Boolean);
      if (charts.length) { var s1 = section(panel, "Power and airtime", "Last 7 days."); charts.forEach(function (x) { s1.appendChild(x); }); }
      var wx = [
        chart("Temperature", col(5), fahr, t),
        chart("Humidity", col(6), function (v) { return Math.round(v) + "%"; }, t),
        chart("Pressure", col(7), function (v) { return Math.round(v) + " hPa"; }, t)
      ].filter(Boolean);
      if (wx.length) { var s2 = section(panel, "Weather", "From this node's sensors, last 7 days."); wx.forEach(function (x) { s2.appendChild(x); }); }

      var s3 = section(panel, "Heard by", "Radios linked to our server that passed this node's packets along, last 7 days.");
      if (!d.heard.length) s3.appendChild(el("p", "muted", "None in the last 7 days" + (n.gw ? ". This node uploads to the server itself." : ".")));
      d.heard.forEach(function (h) {
        var r = el("div", "item"); r.appendChild(nodeLink(h.id, d.names));
        var bits = [ago(h.last, t), h.n + (h.n === 1 ? " packet" : " packets")];
        if (h.hops === 0) bits.push("direct" + (h.snr != null ? ", " + snrText(h.snr) + (h.rssi ? ", RSSI " + h.rssi : "") : ""));
        else if (h.hops != null) bits.push(h.hops + (h.hops === 1 ? " hop" : " hops"));
        r.appendChild(el("div", "muted", bits.join(" · "))); s3.appendChild(r);
      });

      var s4 = section(panel, "Radio links", "Radios this node hears or is heard by over the air, last 7 days. Drawn in white on the map.");
      if (!order.length) s4.appendChild(el("p", "muted", "No links seen in the last 7 days."));
      order.forEach(function (m) {
        var r = el("div", "item"); r.appendChild(nodeLink(m.id, d.names));
        var bits = [];
        if (m.theyHear !== undefined) bits.push("hears this node" + (m.theyHear != null ? " (" + snrText(m.theyHear) + ")" : ""));
        if (m.weHear !== undefined) bits.push("heard by this node" + (m.weHear != null ? " (" + snrText(m.weHear) + ")" : ""));
        r.appendChild(el("div", "muted", bits.join(" · ") + " · " + ago(m.last, t) + " · from " + how(m.kinds)));
        s4.appendChild(r);
      });

      var s5 = section(panel, "Traceroutes", "The latest 5 traceroutes through this node.");
      if (!d.traces.length) s5.appendChild(el("p", "muted", "None in the last 7 days."));
      d.traces.forEach(function (tr) {
        var r = el("div", "item trace");
        var hd = el("div"); hd.appendChild(nodeLink(tr.from, d.names)); hd.appendChild(document.createTextNode(" to ")); hd.appendChild(nodeLink(tr.to, d.names));
        r.appendChild(hd);
        r.appendChild(el("div", "muted", ago(tr.rx, t) + " · " + (tr.fwd[0].length - 2) + (tr.fwd[0].length === 3 ? " relay" : " relays")));
        [["Out", tr.fwd], ["Back", tr.back]].forEach(function (leg) {
          var path = leg[1][0], snr = leg[1][1];
          if (path.length < 2) return;
          var p = el("div", "path"); p.appendChild(el("span", "muted", leg[0] + ": "));
          path.forEach(function (id, i) {
            var h = snr[i - 1], hs;
            if (i && typeof h === "string") {   // crossed MQTT ("mqtt?": probably; an old relay keeps the uploader's reading)
              hs = el("span", "hop unk", " → " + (h === "mqtt" ? "MQTT" : "MQTT?") + " → ");
              hs.title = h === "mqtt" ? "This hop went over the internet (MQTT), not the air."
                : "Probably MQTT: this relay's firmware (before 2.6) keeps the uploading gateway's signal reading on packets it gets over MQTT, and it has never heard the previous radio directly.";
              p.appendChild(hs);
            } else if (i) p.appendChild(el("span", "hop " + snrClass(h), h != null ? " → " + Math.round(h) + " dB → " : " → "));
            p.appendChild(nodeLink(id, d.names));
          });
          r.appendChild(p);
        });
        var pts = tr.fwd[0].map(where).filter(Boolean);
        if (pts.length >= 2) {   // only when at least two radios on the route have positions
          var b = el("button", "small", "Show route on map"); b.type = "button";
          b.addEventListener("click", function () {
            focus.clearLayers();
            var pl = L.polyline(pts, { pane: "focus", color: "#ffffff", weight: 3, dashArray: "6 6" }).addTo(focus);
            map.fitBounds(pl.getBounds(), { padding: [40, 40] });
            if (narrow()) panel.hidden = true;
          });
          r.appendChild(b);
        }
        s5.appendChild(r);
      });
      panel.scrollTop = 0;
    }

    if (ctl) {
      $("input", ctl).addEventListener("input", draw);
      var period = $("[data-period]", ctl);
      period.addEventListener("change", function () { days = +period.value; load(); });
    }
    if (linkBox) {
      linkBox.checked = true;   // on unless this browser turned it off
      try { if (localStorage.getItem("ncmesh-links") === "0") linkBox.checked = false; } catch (e) { /* storage blocked */ }
      if (linkKey) linkKey.hidden = !linkBox.checked;
      linkBox.addEventListener("change", function () {
        try { localStorage.setItem("ncmesh-links", linkBox.checked ? "1" : "0"); } catch (e) { /* storage blocked */ }
        if (linkKey) linkKey.hidden = !linkBox.checked;
        loadLinks();
      });
    }
    load().then(function () {
      /* phones: open on where the radios are (the middle 80% of them inside NC), not the state's whole width */
      if (full && !wanted && window.innerWidth <= 1000 && !moved) {
        var la = [], lo = [];
        all.forEach(function (n) {
          if (n.lat != null && n.lat > NC_BOX[0][0] && n.lat < NC_BOX[1][0] && n.lon > NC_BOX[0][1] && n.lon < NC_BOX[1][1]) { la.push(n.lat); lo.push(n.lon); }
        });
        if (la.length > 10) {
          la.sort(function (a, b) { return a - b; }); lo.sort(function (a, b) { return a - b; });
          var q = function (a, f) { return a[Math.floor((a.length - 1) * f)]; };
          map.fitBounds([[q(la, .1), q(lo, .1)], [q(la, .9), q(lo, .9)]], { animate: false, maxZoom: 9,
            paddingTopLeft: [8, ctlBox ? ctlBox.offsetHeight + 16 : 8], paddingBottomRight: [8, keyBox ? keyBox.offsetHeight + 12 : 8] });
        }
      }
      if (wanted && /^![0-9a-f]{8}$/i.test(wanted)) {
        wanted = wanted.toLowerCase();
        if (!byId[wanted] && days < 30) {   // older than this window: widen to 30 days, then look again
          var per = ctl && $("[data-period]", ctl);
          if (per) { per.value = "30"; days = 30; load().then(function () { goTo(wanted, true); }); return; }
        }
        goTo(wanted, true);
      }
    });
    setInterval(function () { if (!document.hidden) load(); }, 120000);
  });

  /* status page */
  function rows(ul, list, name) {
    ul.textContent = "";
    var max = list.length ? list[0][1] : 1;
    list.forEach(function (r) {
      var li = el("li");
      var bar = el("span", "bar"), i = el("i"); i.style.width = Math.round(100 * r[1] / max) + "%"; bar.appendChild(i);
      li.appendChild(bar); li.appendChild(el("span", null, name(r[0]))); li.appendChild(el("b", null, num(r[1])));
      ul.appendChild(li);
    });
    if (!list.length) ul.appendChild(el("li", "muted", "Nothing heard yet."));
  }
  if ($("[data-status]") || $("[data-list]")) {
    get("status").then(function (s) {
      var b = $("[data-bars]");
      if (b) {
        b.textContent = "";
        var hours = {}, max = 1;
        s.hours.forEach(function (h) { hours[h[0]] = h; max = Math.max(max, h[1]); });
        var start = Math.floor(s.now / 3600) * 3600 - 47 * 3600;
        for (var t = start; t <= s.now; t += 3600) {
          var h = hours[t] || [t, 0, 0], sp = el("span");
          sp.style.height = Math.max(1, Math.round(100 * h[1] / max)) + "%";
          sp.title = new Date(t * 1000).toLocaleString("en-US", { weekday: "short", hour: "numeric" }) + ": " + h[1] + " packets, " + h[2] + " messages";
          b.appendChild(sp);
        }
      }
      var l;
      if ((l = $("[data-list=hardware]"))) rows(l, s.hardware.slice(0, +(l.getAttribute("data-max") || 15)), hwName);
      if ((l = $("[data-list=roles]"))) rows(l, s.roles, roleName);
      if ((l = $("[data-list=firmware]"))) rows(l, s.firmware, function (f) { return f; });
      var bans = $("[data-bans]");
      if (bans) {
        bans.textContent = "";
        var x = s.bans;
        if (!x) { bans.appendChild(el("p", "muted", "The ban list is not available right now.")); return; }
        var p = el("p");
        p.textContent = (x.radios.length ? x.radios.length + (x.radios.length === 1 ? " radio is" : " radios are") + " banned: " : "No radios are banned. ") +
          (x.bridges ? x.bridges + " internet " + (x.bridges === 1 ? "address is" : "addresses are") + " blocked for now for breaking the rules; blocks expire." : "No addresses are blocked right now.");
        bans.appendChild(p);
        if (x.radios.length) {
          var ul = el("ul", "rows");
          x.radios.forEach(function (r) { ul.appendChild(el("li", null, r)); });
          bans.appendChild(ul);
        }
        bans.appendChild(el("p", "muted", "Updated " + ago(x.updated, s.now) + "."));
      }
    }).catch(function () {});
  }
})();

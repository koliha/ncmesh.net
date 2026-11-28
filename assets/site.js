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
    XIAO_NRF52_KIT: "Seeed XIAO nRF52 kit", HELTEC_MESH_NODE_T114: "Heltec Mesh Node T114", SEEED_SOLAR_NODE: "Seeed Solar Node",
    HELTEC_MESH_POCKET: "Heltec MeshPocket", WISMESH_TAP: "RAK WisMesh Tap", THINKNODE_M1: "Elecrow ThinkNode M1",
    THINKNODE_M2: "Elecrow ThinkNode M2", HELTEC_VISION_MASTER_E213: "Heltec Vision Master E213",
    HELTEC_VISION_MASTER_E290: "Heltec Vision Master E290", HELTEC_WIRELESS_PAPER: "Heltec Wireless Paper",
    HELTEC_WIRELESS_TRACKER: "Heltec Wireless Tracker", NANO_G2_ULTRA: "Nano G2 Ultra", PORTDUINO: "Linux (Meshtasticd)",
    RAK11310: "RAK WisBlock 11310", TLORA_V2_1_1P6: "LILYGO T-LoRa V2.1", T_LORA_PAGER: "LILYGO T-LoRa Pager",
    SENSECAP_INDICATOR: "SenseCAP Indicator", WIO_E5: "Seeed Wio-E5", MUZI_BASE: "Muzi Base", PRIVATE_HW: "Home-built"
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
  function msgEl(m, now) {
    var row = el("div", "msg");
    row.appendChild(el("div", "av", m.short || m.from.slice(-4)));
    var body = el("div", "body");
    var meta = el("div", "meta");
    meta.appendChild(el("span", "who", m.long || m.from));
    meta.appendChild(el("span", "ch", m.ch));
    var t = el("span", null, ago(m.rx, now)); t.setAttribute("data-ts", m.rx); meta.appendChild(t);
    if (m.hops != null && m.hops < 99) meta.appendChild(el("span", null, m.hops === 0 ? "direct" : m.hops + (m.hops === 1 ? " hop" : " hops")));
    body.appendChild(meta);
    body.appendChild(el("div", "txt", m.text));
    row.appendChild(body);
    return row;
  }
  $$("[data-feed]").forEach(function (feed) {
    var box = feed.closest(".air") || document;
    var limit = +(feed.getAttribute("data-limit") || 40);
    var ch = "", newest = 0, oldest = 0;
    var more = $("[data-more]", box.parentNode || document);
    function load(reset) {
      get("messages?limit=" + limit + (ch ? "&ch=" + ch : "")).then(function (d) {
        var list = d.messages;
        if (reset) {
          feed.textContent = ""; newest = 0; oldest = 0;
          if (!list.length) feed.appendChild(el("div", "empty", "No messages yet on this channel in the last 30 days."));
        }
        var fresh = list.filter(function (m) { return m.id > newest; });
        if (!reset && fresh.length) { var e = $(".empty", feed); if (e) e.remove(); }
        for (var i = fresh.length - 1; i >= 0; i--) {
          var row = msgEl(fresh[i], d.now);
          if (reset) feed.appendChild(row); else feed.insertBefore(row, feed.firstChild);
        }
        if (list.length) { newest = Math.max(newest, list[0].id); if (!oldest || reset) oldest = list[list.length - 1].id; }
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
  function popup(n, now) {
    var p = el("div", "pop");
    p.appendChild(el("b", null, n.long || n.id));
    p.appendChild(el("div", "muted", (n.short ? n.short + " · " : "") + n.id));
    var lines = [
      ["Radio", hwName(n.hw)], ["Role", roleName(n.role)], ["Last heard", ago(n.last, now)],
      ["Firmware", n.fw], ["Battery", n.batt == null ? null : n.batt > 100 ? "plugged in" : n.batt + "%"],
      ["Nodes nearby", n.near], ["Channel busy", n.chutil == null ? null : n.chutil + "%"]
    ];
    if (n.gw && now - n.gw < 86400) lines.push(["Server link", "connected to our MQTT server"]);
    lines.forEach(function (l) { if (l[1] != null && l[1] !== "") { var d = el("div"); d.appendChild(el("span", "muted", l[0] + ": ")); d.appendChild(document.createTextNode(l[1])); p.appendChild(d); } });
    if (n.prec && n.prec < 20) p.appendChild(el("div", "muted", "Position is approximate, as the owner chose."));
    return p;
  }
  $$("[data-map]").forEach(function (box) {
    if (!window.L) return;
    var full = box.hasAttribute("data-full");
    var map = L.map(box, { zoomControl: true, scrollWheelZoom: full, attributionControl: true, worldCopyJump: true })
      .setView([35.45, -79.6], full ? 7 : 7);
    if (!full && window.innerWidth > 1000) map.panBy([-260, 0], { animate: false });
    map.zoomControl.setPosition(full ? "bottomright" : "bottomright");
    var tl = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 17, className: "tiles-dark",
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
    }).addTo(map);
    void tl;
    var layer = L.layerGroup().addTo(map), all = [], days = +(box.getAttribute("data-days") || 7), now = Date.now() / 1000;
    var ctl = full ? $(".mapctl") : null;
    function draw() {
      layer.clearLayers();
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
        m.bindPopup(function () { return popup(n, now); }, { autoPanPaddingTopLeft: L.point(12, ctl ? ctl.offsetHeight + 24 : 12) });
        m.addTo(layer); shown++;
        if (res && q && shown <= 30) {
          var b = el("button", null, (n.long || n.id) + (n.short ? " (" + n.short + ")" : ""));
          b.addEventListener("click", function () {
            res.textContent = ""; $("input", ctl).blur();
            map.setView([n.lat, n.lon], 12); m.openPopup();
          });
          res.appendChild(b);
        }
      });
      if (ctl) $(".count", ctl).textContent = shown + " on the map · " + all.length + " heard in " + (days === 1 ? "24 hours" : days + " days");
    }
    function load() {
      get("nodes?days=" + days).then(function (d) { all = d.nodes; now = d.now; draw(); }).catch(function () {});
    }
    if (ctl) {
      $("input", ctl).addEventListener("input", draw);
      $$("[data-days]", ctl).forEach(function (b) {
        b.addEventListener("click", function () {
          $$("[data-days]", ctl).forEach(function (x) { x.classList.toggle("on", x === b); });
          days = +b.getAttribute("data-days"); load();
        });
      });
    }
    load(); setInterval(function () { if (!document.hidden) load(); }, 120000);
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
        p.textContent = (x.radios.length ? x.radios.length + (x.radios.length === 1 ? " radio is" : " radios are") + " blocked from posting: " : "No radios are blocked. ") +
          (x.bridges ? x.bridges + " internet " + (x.bridges === 1 ? "address is" : "addresses are") + " blocked for trying to bridge another server into ours." : "No addresses are blocked for bridging.");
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

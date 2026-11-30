/* NC Mesh admin page: Online (who's on the site and the broker, page time), MQTT (bans, blocks, allowlist, refusals) and
   System (the machine, processes, broker, tiles, outside services). Everything from visitors and radios (owners, names,
   user agents, client ids) goes through esc(). */
(function () {
  "use strict";
  var API = "api/";
  var $ = function (s, e) { return (e || document).querySelector(s); };
  var esc = function (s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]; }); };
  var num = function (n) { return n == null ? "–" : Number(n).toLocaleString("en-US"); };
  var get = function (p) { return fetch(API + p, {cache: "no-store"}).then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); }); };
  var dur = function (s) {
    if (s == null) return "–"; s = Math.max(0, Math.round(s));
    return s >= 86400 ? Math.floor(s / 86400) + "d " + Math.floor(s % 86400 / 3600) + "h" : s >= 3600 ? Math.floor(s / 3600) + "h " + Math.floor(s % 3600 / 60) + "m" : s >= 60 ? Math.floor(s / 60) + "m" : s + "s";
  };
  var ago = function (ts) { return ts ? dur(Date.now() / 1000 - ts) + " ago" : "never"; };
  var hm = function (s) { return s < 60 ? Math.round(s) + "s" : s < 3600 ? Math.round(s / 60) + "m" : Math.floor(s / 3600) + "h " + Math.round(s % 3600 / 60) + "m"; };
  var when = function (ts) { return new Date(ts * 1000).toLocaleString([], {month: "short", day: "numeric", hour: "numeric", minute: "2-digit"}); };
  var mb = function (n) { return n == null ? "–" : n >= 1024 ? (n / 1024).toFixed(1) + " GB" : n + " MB"; };
  var pill = function (cls, t) { return '<span class="pill ' + cls + '">' + esc(t) + "</span>"; };
  var kv = function (rows) { return '<dl class="kv">' + rows.filter(Boolean).map(function (r) { return "<dt>" + r[0] + "</dt><dd>" + r[1] + "</dd>"; }).join("") + "</dl>"; };
  var bar = function (pct, color) { return '<div class="meter"><i style="width:' + Math.min(100, Math.max(0, pct || 0)) + "%" + (color ? ";background:" + color : "") + '"></i></div>'; };
  var PAGE = {home: "Home", start: "Get started", map: "Map", messages: "Messages", devices: "Radios", meshcore: "MeshCore", status: "Status", about: "About"};
  var client = function (ua) {
    return /iPhone|iPad/i.test(ua) ? "iPhone/iPad" : /Android/i.test(ua) ? "Android" : /Edg\//.test(ua) ? "Edge" : /Chrome\//.test(ua) ? "Chrome" :
      /Firefox\//.test(ua) ? "Firefox" : /Safari\//.test(ua) ? "Safari" : ua ? ua.split(/[ /]/)[0] : "–";
  };

  /* tabs */
  var views = {};
  function route() {
    var t = location.hash.slice(1); if (!views[t]) t = "online";
    Array.prototype.forEach.call(document.querySelectorAll("[data-view]"), function (s) { s.hidden = s.getAttribute("data-view") !== t; });
    Array.prototype.forEach.call(document.querySelectorAll("[data-tab]"), function (a) { a.classList.toggle("on", a.getAttribute("data-tab") === t); });
    Object.keys(views).forEach(function (k) { if (k === t) views[k].show(); else views[k].hide(); });
  }
  window.addEventListener("hashchange", route);

  /* ---------------------------------------------------------------- Online */
  views.online = (function () {
    var PERIODS = [[1, "Last hour"], [6, "Last 6 hours"], [12, "Last 12 hours"], [24, "Last 24 hours"], [48, "Last 2 days"], [168, "Last week"], [336, "Last 2 weeks"], [720, "Last 30 days"]];
    var GREY = 600, PER = 25;
    var vdata = [], pt = {ips: {}}, ptIp = null, ptDet = null, sortK = null, sortDir = 1, vpage = 1, vmap, vlayer, fitted = false, timer, ptimer;
    var sel = $("#ol-hours");
    sel.innerHTML = PERIODS.map(function (p) { return '<option value="' + p[0] + '"' + (p[0] === 24 ? " selected" : "") + ">" + p[1] + "</option>"; }).join("");
    var hours = function () { return sel.value; };
    var radiosOf = function (x) { return (x.mqtt && x.mqtt.length ? x.mqtt : (pt.ips[x.ip] || {}).radios) || []; };
    var isWeb = function (x) { return !!(x.browsers || ((pt.ips[x.ip] || {}).browsers_seen) || Object.keys((pt.ips[x.ip] || {pages: {}}).pages).length); };
    var isMqtt = function (x) { return radiosOf(x).length > 0; };
    var radioName = function (r) { return r.name ? (r.name[1] || r.name[0]) + (r.name[0] && r.name[1] ? " (" + r.name[0] + ")" : "") : r.node || (r.client || "unknown client"); };
    var match = function (x) {
      var kind = $("#ol-kind").value;
      if (kind === "web" && !isWeb(x)) return false;
      if (kind === "mqtt" && !isMqtt(x)) return false;
      var q = ($("#ol-q").value || "").trim().toLowerCase();
      if (!q) return true;
      var hay = [x.ip, x.dns, x.owner, x.via, x.geo && x.geo.place].concat(radiosOf(x).map(function (r) { return radioName(r) + " " + (r.client || ""); })).filter(Boolean).join(" ").toLowerCase();
      return q.split(/\s+/).every(function (w) { return hay.indexOf(w) >= 0; });
    };
    var total = function (p) { return p ? Object.keys(p.pages).reduce(function (a, k) { return a + p.pages[k].front; }, 0) : 0; };
    function rows() {
      var here = {}, t = Date.now() / 1000;
      vdata.forEach(function (x) { here[x.ip] = 1; });
      var away = Object.keys(pt.ips).filter(function (ip) { return !here[ip]; }).map(function (ip) {
        var x = pt.ips[ip];
        return {ip: ip, dns: x.dns, owner: x.owner, via: null, geo: x.geo, browsers: 0, mqtt: [], ua: x.ua || "", ts: x.last, away: t - x.last > GREY};
      });
      return vdata.concat(away).filter(match);
    }
    var COLS = [["ip", "IP <span class=\"muted\">/ DNS</span>"], ["owner", "Owner (whois)"], ["place", "Location"], ["browsers", "Web"],
      ["mqtt", "MQTT"], ["time", "On site"], ["pages", "Pages"], ["client", "Client"], ["ts", "Seen"]];
    var sortVal = {ip: function (x) { return x.ip; }, owner: function (x) { return (x.owner || "").toLowerCase(); },
      place: function (x) { return (x.geo && x.geo.place || "").toLowerCase(); }, browsers: function (x) { return x.browsers || (pt.ips[x.ip] || {}).browsers_seen || 0; },
      time: function (x) { return total(pt.ips[x.ip]); }, mqtt: function (x) { return radiosOf(x).length; }, pages: function (x) { return Object.keys((pt.ips[x.ip] || {pages: {}}).pages).length; },
      client: function (x) { return client(x.ua).toLowerCase(); }, ts: function (x) { return x.ts; }};
    function pagesOf(ip) {
      var p = pt.ips[ip]; if (!p) return "";
      return Object.keys(p.pages).sort(function (a, b) { return p.pages[b].front - p.pages[a].front; })
        .map(function (k) { return (PAGE[k] || k) + " " + hm(p.pages[k].front); }).join(", ");
    }
    function detailRow() {
      if (!ptDet) return '<tr class="vi-detail"><td colspan="' + COLS.length + '" class="muted">Loading…</td></tr>';
      var p = ptDet.ips[0];
      if (!p) return '<tr class="vi-detail"><td colspan="' + COLS.length + '" class="muted">Nothing logged for this address in this period.</td></tr>';
      var chips = Object.keys(p.pages).map(function (k) {
        var x = p.pages[k];
        return "<span><b>" + esc(PAGE[k] || k) + "</b> " + hm(x.front) + (x.background ? ' <span class="muted">+' + hm(x.background) + " bg</span>" : "") + "</span>";
      }).join("");
      var tl = ptDet.stretches.slice(0, 200).map(function (r) {
        return "<tr" + (r.background ? ' class="muted"' : "") + '><td class="mono">' + esc(when(r.start_ts)) + '</td><td class="mono">' + hm(r.end_ts - r.start_ts) +
          "</td><td>" + esc(PAGE[r.page] || r.page) + (r.background ? " (background)" : "") + "</td><td>" + esc(client(r.ua)) + '</td><td class="muted">' + esc((r.vid || "").slice(0, 8)) + "</td></tr>";
      }).join("");
      var ss = (ptDet.sessions || []).map(function (r) {
        return '<tr><td class="mono">' + esc(when(r.start_ts)) + '</td><td class="mono">' + hm(r.end_ts - r.start_ts) + "</td><td>" + esc(radioName(r)) +
          '</td><td class="muted" style="overflow-wrap:anywhere">' + esc(r.client || "") + "</td></tr>";
      }).join("");
      return '<tr class="vi-detail"><td colspan="' + COLS.length + '"><div class="vi-chips">' + chips + "</div>" +
        (tl ? '<table class="tbl vi-timeline"><tr><th>From</th><th>For</th><th>Page</th><th>Client</th><th>Browser</th></tr>' + tl + "</table>" : "") +
        (ss ? '<table class="tbl vi-timeline" style="margin-top:8px"><tr><th>MQTT from</th><th>For</th><th>Radio</th><th>Client id</th></tr>' + ss + "</table>" : "") + "</td></tr>";
    }
    function render() {
      var all = rows();
      if (sortK) all.sort(function (a, b) { var x = sortVal[sortK](a), y = sortVal[sortK](b); return (x < y ? -1 : x > y ? 1 : 0) * sortDir; });
      else all.sort(function (a, b) { return (isWeb(b) - isWeb(a)) || (a.away - b.away) || (b.ts - a.ts); });   // web visitors first, then MQTT-only
      var pages = Math.max(1, Math.ceil(all.length / PER)); vpage = Math.min(vpage, pages);
      var show = all.slice((vpage - 1) * PER, vpage * PER);
      var head = "<thead><tr>" + COLS.map(function (c) { return '<th data-k="' + c[0] + '"' + (sortK === c[0] ? ' class="sorted"' : "") + ">" + c[1] + (sortK === c[0] ? (sortDir > 0 ? " ▲" : " ▼") : "") + "</th>"; }).join("") + "</tr></thead>";
      var body = show.map(function (x) {
        var p = pt.ips[x.ip], b = x.browsers || (p ? p.browsers_seen : 0);
        var row = '<tr data-ip="' + esc(x.ip) + '"' + (x.away ? ' class="away"' : "") + ">" +
          '<td data-l="IP" class="mono">' + esc(x.ip) + (x.dns ? "<small>" + esc(x.dns) + "</small>" : x.dns === null ? '<small class="muted">looking up…</small>' : "") + "</td>" +
          '<td data-l="Owner">' + (x.owner ? esc(x.owner) + (x.via ? "<small>via " + esc(x.via) + "</small>" : "") : x.owner === null ? '<span class="muted">looking up…</span>' : "–") + "</td>" +
          '<td data-l="Location">' + esc(x.geo && x.geo.place || "–") + "</td>" +
          '<td data-l="Web" class="mono">' + (b ? num(b) + (b === 1 ? " browser" : " browsers") : "–") + (x.page ? "<small>now on " + esc(PAGE[x.page] || x.page) + "</small>" : "") + "</td>" +
          '<td data-l="MQTT">' + (radiosOf(x).length ? radiosOf(x).slice(0, 4).map(function (r) { return esc(radioName(r)); }).join("<br>") + (radiosOf(x).length > 4 ? '<small>+' + (radiosOf(x).length - 4) + " more</small>" : "") +
            (p && p.mqtt_secs ? "<small>" + hm(p.mqtt_secs) + " connected</small>" : "") : "–") + "</td>" +
          '<td data-l="On site" class="mono">' + (p ? hm(total(p)) : "–") + "</td>" +
          '<td data-l="Pages"><small style="opacity:.85">' + esc(pagesOf(x.ip) || "–") + "</small></td>" +
          '<td data-l="Client">' + esc(client(x.ua)) + "</td>" +
          '<td data-l="Seen" class="mono">' + (x.browsers || (x.mqtt && x.mqtt.length) ? "now" : esc(ago(x.ts))) + "</td></tr>";
        return row + (ptIp === x.ip ? detailRow() : "");
      }).join("");
      var tbl = $("#vi-tbl"); tbl.className = "tbl rsp"; tbl.innerHTML = head + "<tbody>" + (body || '<tr><td colspan="' + COLS.length + '" class="muted">Nobody in this period.</td></tr>') + "</tbody>";
      var pg = $("#vi-pager"); pg.hidden = pages < 2;
      pg.innerHTML = '<button type="button" data-p="-1"' + (vpage < 2 ? " disabled" : "") + '>‹ Newer</button><span class="muted">' + vpage + " of " + pages + '</span><button type="button" data-p="1"' + (vpage >= pages ? " disabled" : "") + ">Older ›</button>";
      drawMap(all);
    }
    function drawMap(all) {
      if (!window.L || $("[data-view=online]").hidden) return;
      if (!vmap) {
        vmap = L.map($("#vi-map"), {worldCopyJump: true, minZoom: 1, maxZoom: 12}).setView([37, -90], 4);
        L.tileLayer("../tiles/dark/{z}/{y}/{x}.png", {tileSize: 512, zoomOffset: -1, minZoom: 1, maxZoom: 12,
          attribution: 'Powered by <a href="https://www.esri.com">Esri</a> | Sources: Esri, TomTom, Garmin, FAO, NOAA, USGS, &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors, and the GIS User Community'}).addTo(vmap);
        vmap.attributionControl.setPrefix(false);
        vlayer = L.layerGroup().addTo(vmap);
      }
      vmap.invalidateSize(); vlayer.clearLayers();
      var pts = [];
      (all || rows()).forEach(function (x) {
        var g = x.geo; if (!g || g.lat == null) return;
        pts.push([g.lat, g.lon]);
        var web = isWeb(x), mq = isMqtt(x), n = (x.browsers || 0) + ((x.mqtt || []).length);
        L.circleMarker([g.lat, g.lon], {radius: x.away ? 4 : 5 + Math.min(8, n), weight: 1, color: "#fff",
          fillColor: x.away ? "#8794a3" : web && mq ? "#b98cff" : mq ? "#5cc8ff" : "#8ff06d", fillOpacity: x.away ? .5 : .85})
          .bindTooltip(esc(x.owner || x.ip) + "<br>" + esc(x.ip) + (x.dns ? "<br>" + esc(x.dns) : "") + "<br>" + esc(g.place || "") +
            (mq ? "<br>MQTT: " + radiosOf(x).slice(0, 6).map(function (r) { return esc(radioName(r)); }).join(", ") : ""))
          .on("click", function () { ptIp = x.ip; loadDetail(); }).addTo(vlayer);
      });
      if (pts.length && !fitted) { vmap.fitBounds(pts, {maxZoom: 6, padding: [20, 20]}); fitted = true; }
    }
    function loadVisitors() {
      return get("visitors").then(function (d) {
        vdata = d.visitors;
        $("#vi-count").textContent = vdata.length + " here now (" + d.web + " web · " + d.mqtt + " MQTT) · as of " + new Date(d.server_time * 1000).toLocaleTimeString([], {hour: "numeric", minute: "2-digit", second: "2-digit"});
        $("#vi-note").textContent = (d.geo_ready ? "" : "GeoIP database loading… ") + d.attribution;
        render();
      }).catch(function (e) { $("#vi-count").textContent = "unavailable (" + e.message + ")"; });
    }
    function loadPages() {
      return get("pages?hours=" + hours()).then(function (d) {
        pt = {ips: {}}; d.ips.forEach(function (x) { pt.ips[x.ip] = x; }); render();
      }).catch(function () {});
    }
    function loadDetail() {
      ptDet = null; render();
      if (!ptIp) return;
      var ip = ptIp;
      get("pages?hours=" + hours() + "&ip=" + encodeURIComponent(ip)).then(function (d) { if (ip === ptIp) { ptDet = d; render(); } }).catch(function () {});
    }
    function loadDevices() {
      get("devices?days=30").then(function (days) {
        var S = [["phone", "phones", "#4ea1ff"], ["tablet", "tablets", "#5eead4"], ["pc", "computers", "#b98cff"], ["other", "other", "#8794a3"]];
        var max = Math.max(1, Math.max.apply(null, days.map(function (x) { return x.phone + x.tablet + x.pc + x.other; })));
        var W = 900, H = 150, bw = W / days.length, svg = '<svg viewBox="0 0 ' + W + " " + (H + 18) + '">';
        days.forEach(function (x, i) {
          var y = H, tot = x.phone + x.tablet + x.pc + x.other;
          S.forEach(function (s) {
            var h = H * x[s[0]] / max; if (!h) return;
            y -= h; svg += '<rect x="' + (i * bw + 2).toFixed(1) + '" y="' + y.toFixed(1) + '" width="' + (bw - 4).toFixed(1) + '" height="' + h.toFixed(1) + '" fill="' + s[2] + '"><title>' + esc(x.day) + ": " + tot + " visitors · " + S.map(function (z) { return x[z[0]] + " " + z[1]; }).join(", ") + "</title></rect>";
          });
          if (i % 3 === 0 || i === days.length - 1) svg += '<text x="' + (i * bw + bw / 2).toFixed(1) + '" y="' + (H + 14) + '" fill="#e9f1f4" fill-opacity=".55" font-size="11" text-anchor="middle">' + esc(x.day.slice(5).replace("-", "/")) + "</text>";
        });
        svg += "</svg>";
        var el = $("#dv-chart"); el.className = "chart";
        el.innerHTML = svg + '<div class="legend" style="margin-top:6px">' + S.map(function (s) { return '<span><i style="background:' + s[2] + '"></i>' + s[1] + "</span>"; }).join("") +
          '<span class="muted">most in a day: ' + num(max) + ' · distinct browsers a day · today is partial</span></div>';
      }).catch(function (e) { $("#dv-chart").textContent = "Unavailable (" + e.message + ")"; });
    }
    $("#vi-tbl").addEventListener("click", function (ev) {
      var th = ev.target.closest("th[data-k]");
      if (th) { var k = th.getAttribute("data-k"); if (sortK === k) sortDir = -sortDir; else { sortK = k; sortDir = k === "ts" || k === "time" || k === "browsers" ? -1 : 1; } render(); return; }
      var tr = ev.target.closest("tr[data-ip]");
      if (tr) { ptIp = ptIp === tr.getAttribute("data-ip") ? null : tr.getAttribute("data-ip"); loadDetail(); }
    });
    $("#vi-pager").addEventListener("click", function (ev) { var b = ev.target.closest("button[data-p]"); if (b) { vpage += +b.getAttribute("data-p"); render(); } });
    $("#vi-refresh").addEventListener("click", function () { loadVisitors(); loadPages(); loadDevices(); });
    sel.addEventListener("change", function () { vpage = 1; fitted = false; loadPages(); loadDetail(); });
    $("#ol-kind").addEventListener("change", function () { vpage = 1; render(); });
    var qT; $("#ol-q").addEventListener("input", function () { clearTimeout(qT); qT = setTimeout(function () { vpage = 1; render(); }, 200); });
    return {
      show: function () {
        clearInterval(timer); clearInterval(ptimer);
        loadVisitors(); loadPages(); loadDevices();
        timer = setInterval(function () { if (!document.hidden) loadVisitors(); }, 15000);
        ptimer = setInterval(function () { if (!document.hidden) loadPages(); }, 60000);
        setTimeout(function () { if (vmap) vmap.invalidateSize(); }, 50);
      },
      hide: function () { clearInterval(timer); clearInterval(ptimer); }
    };
  })();

  /* ---------------------------------------------------------------- MQTT: bans, firewall blocks, allowlist, refusals */
  views.mqtt = (function () {
    var timer, data;
    var post = function (act, body) {
      return fetch(API + "mqtt/" + act, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)})
        .then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || ("HTTP " + r.status)); return j; }); });
    };
    var when = function (ts) { return ts ? new Date(ts * 1000).toLocaleString([], {month: "short", day: "numeric", hour: "numeric", minute: "2-digit"}) : "–"; };
    var btn = function (act, key, val, label) { return '<button class="btn small" type="button" data-act="' + act + '" data-' + key + '="' + esc(val) + '">' + label + "</button>"; };
    function table(sel, heads, rows, empty) {
      $(sel).innerHTML = "<thead><tr>" + heads.map(function (h) { return "<th>" + h + "</th>"; }).join("") + "</tr></thead><tbody>" +
        (rows.length ? rows.map(function (r) { return "<tr>" + r.map(function (c, i) { return '<td data-l="' + esc(heads[i].replace(/<[^>]+>/g, "")) + '"><div>' + c + "</div></td>"; }).join("") + "</tr>"; }).join("")
          : '<tr><td colspan="' + heads.length + '" class="muted">' + empty + "</td></tr>") + "</tbody>";
    }
    function render(d) {
      data = d;
      var ck = d.checker || {};
      $("#mq-chips").innerHTML = (ck.error ? '<div class="hl hl-down"><i></i>checker not answering</div>' :
        '<div class="hl hl-ok" title="since it started"><i></i>checker · ' + num(ck.logins) + " logins · " + num(ck.publishes) + " publishes · " + num(ck.refused) + " refused</div>") +
        Object.keys(d.rules).map(function (k) { return '<div class="hl" title="' + esc(k) + ' (last 24 h / 7 days)">' + esc(d.rules[k]) + ' <span class="hl-n">' + num(d.counts[k] || 0) + " / " + num(d.counts7[k] || 0) + "</span></div>"; }).join("");
      $("#mq-time").textContent = "updated " + new Date(d.server_time * 1000).toLocaleTimeString([], {hour: "numeric", minute: "2-digit", second: "2-digit"});
      table("#mq-bans", ["Radio", "Reason", "Since", ""], d.bans.map(function (b) {
        return ['<span class="mono">' + esc(b.node) + "</span>" + (b.name ? "<small>" + esc(b.name[1] || b.name[0]) + "</small>" : ""), esc(b.reason), esc(when(b.created_ts)) + "<small>" + esc(b.created_by || "") + "</small>", btn("unban", "node", b.node, "Unban")];
      }), "No radios banned.");
      table("#mq-blocks", ["Address", "Reason", "Until", ""], d.blocks.map(function (b) {
        return ['<span class="mono">' + esc(b.ip) + "</span>" + (b.owner || b.place ? "<small>" + esc([b.owner, b.place].filter(Boolean).join(" · ")) + "</small>" : ""),
          esc(b.reason) + (b.tried || []).map(function (t) { return "<small>as " + esc(t.client || "(no client id)") + (t.rule === "login" ? ' with username "' + esc(t.username) + '"' : "") + " · " + num(t.n) + "×</small>"; }).join("") +
            "<small>" + esc(b.source) + " · " + esc(when(b.created_ts)) + "</small>", esc(when(b.expires_ts)), btn("unblock", "ip", b.ip, "Remove")];
      }), "No addresses blocked.");
      table("#mq-allow", ["Client id", "Note", "Added", ""], d.allow.map(function (a) {
        return ['<span class="mono">' + esc(a.client) + "</span>" + (a.prefix ? "<small>prefix</small>" : ""), esc(a.note || ""), esc(when(a.created_ts)), btn("unallow", "client", a.client, "Remove")];
      }), "Nothing allowlisted.");
      table("#mq-ref", ["Last", "Why", "Client", "Topic", "Address", "Times", ""], d.refusals.map(function (r) {
        var node = (r.client || "").match(/![0-9a-f]{8}/i);
        return ['<span class="mono">' + esc(when(r.last_ts)) + "</span>", esc(r.why || d.rules[r.rule] || r.rule) +
          "<small>" + esc(r.rule) + " · " + (r.strike ? "counts toward a block" : "doesn't count toward a block") + "</small>",
          '<span style="overflow-wrap:anywhere">' + esc(r.client) + "</span>" + (r.name ? "<small>" + esc(r.name[1] || r.name[0]) + "</small>" : ""),
          '<small style="opacity:.85;overflow-wrap:anywhere">' + esc(r.topic || "") + "</small>", '<span class="mono">' + esc(r.ip || "–") + "</span>", '<span class="mono">' + num(r.n) + "</span>",
          (node ? btn("ban", "node", node[0].toLowerCase(), "Ban radio") : "") + (r.ip ? btn("block", "ip", r.ip, "Block") : "") + (r.rule === "client-id" ? btn("allow", "client", r.client, "Allow") : "")];
      }), "Nothing refused in the last 24 hours.");
    }
    function load() { get("mqtt").then(render).catch(function (e) { $("#mq-time").textContent = "unavailable: " + e.message; }); }
    function act(name, body, ask) {
      if (ask && !window.confirm(ask)) return;
      post(name, body).then(load).catch(function (e) { window.alert(name + " failed: " + e.message); });
    }
    Array.prototype.forEach.call(document.querySelectorAll(".mq-form"), function (f) {
      f.addEventListener("submit", function (ev) {
        ev.preventDefault();
        var a = f.getAttribute("data-act"), b = {};
        Array.prototype.forEach.call(f.elements, function (x) { if (x.name) b[x.name] = x.type === "checkbox" ? x.checked : x.value; });
        post(a, b).then(function () { f.reset(); load(); }).catch(function (e) { window.alert(a + " failed: " + e.message); });
      });
    });
    $("[data-view=mqtt]").addEventListener("click", function (ev) {
      var b = ev.target.closest("button[data-act]"); if (!b) return;
      var a = b.getAttribute("data-act"), node = b.getAttribute("data-node"), ip = b.getAttribute("data-ip"), client = b.getAttribute("data-client"), why;
      if (a === "unban") return act("unban", {node: node}, "Unban " + node + "? (posted to #mqtt-bans)");
      if (a === "unblock") return act("unblock", {ip: ip}, "Remove the block on " + ip + "?");
      if (a === "unallow") return act("unallow", {client: client}, "Take " + client + " off the allowlist?");
      if (a === "ban") { why = window.prompt("Ban radio " + node + ". Reason (posted to #mqtt-bans):"); if (why) act("ban", {node: node, reason: why}); return; }
      if (a === "block") { why = window.prompt("Block " + ip + " for a day. Reason:"); if (why) act("block", {ip: ip, hours: 24, reason: why}); return; }
      if (a === "allow") { why = window.prompt("Allow client id " + client + ". Note (whose is it?):"); if (why !== null) act("allow", {client: client, prefix: false, note: why}); }
    });
    $("#mq-refresh").addEventListener("click", load);
    return {
      show: function () { clearInterval(timer); load(); timer = setInterval(function () { if (!document.hidden) load(); }, 20000); },
      hide: function () { clearInterval(timer); }
    };
  })();

  /* ---------------------------------------------------------------- System */
  views.system = (function () {
    var timer;
    var lvl = function (pct) { return pct >= 90 ? "var(--bad)" : pct >= 80 ? "var(--warn)" : null; };
    function render(s) {
      $("#sy-health").innerHTML = (s.health || []).map(function (h) {
        var tip = h.state === "ok" ? h.detail + " · checked " + ago(h.checked) : (h.fails + " failed check" + (h.fails > 1 ? "s" : "") + " in a row: " + h.detail + (h.ok ? " · last worked " + ago(h.ok) : ""));
        return '<div class="hl hl-' + esc(h.state) + '" title="' + esc(tip) + '"><i></i>' + esc(h.label) + "</div>";
      }).join("") || '<span class="muted">Checking the outside services…</span>';
      var hr = s.hero, b = s.broker, sy = s.system, t = s.tiles, d = s.db;
      var stat = function (n, label, sub, cls) { return '<div class="stat g ' + (cls || "") + '"><b>' + n + "</b><span>" + label + "</span>" + (sub ? "<small>" + sub + "</small>" : "") + "</div>"; };
      $("#sy-hero").innerHTML = [
        stat(num(hr.online), "on the site now", "addresses with a page open"),
        stat(num(hr.visitors_today), "visitors today", "distinct browsers"),
        stat(num(hr.nodes24), "radios today", "heard in 24 hours"),
        stat(num(hr.packets_hour), "packets this hour", s.collector.last_packet ? "last " + ago(s.collector.last_packet) : ""),
        stat(num(hr.msgs24), "messages today", "LongFast, LongTurbo, NCMesh"),
        stat(num(b.clients), "MQTT connections", b.online ? "broker up " + dur(b.uptime) : '<span class="bad">broker down</span>', b.online ? "" : "bad")].join("");

      var memPct = Math.round(100 * (sy.mem_total_mb - sy.mem_avail_mb) / sy.mem_total_mb);
      var procs = '<table class="tbl rsp"><thead><tr><th>unit</th><th>role</th><th>state</th><th>CPU</th><th>memory</th><th>up</th></tr></thead><tbody>' +
        s.processes.map(function (p) {
          return '<tr><td data-l="unit">' + esc(p.unit) + '</td><td data-l="role">' + esc(p.role) + '</td><td data-l="state">' + (p.state === "active" ? pill("good", "running") : pill("bad", p.state)) +
            '</td><td data-l="CPU" class="mono">' + (p.cpu == null ? "–" : p.cpu + "%") + '</td><td data-l="memory" class="mono">' + mb(p.rss_mb) + (p.procs > 1 ? ' <span class="muted">(' + p.procs + " procs)</span>" : "") +
            '</td><td data-l="up" class="mono">' + dur(p.since) + "</td></tr>";
        }).join("") + "</tbody></table>";
      var maxH = Math.max(1, Math.max.apply(null, s.hours.map(function (h) { return h[1]; })));
      var start = Math.floor(s.server_time / 3600) * 3600 - 47 * 3600, byH = {};
      s.hours.forEach(function (h) { byH[h[0]] = h; });
      var bars = "";
      for (var h = start; h <= s.server_time; h += 3600) {
        var x = byH[h] || [h, 0, 0];
        bars += '<span style="height:' + Math.max(1, Math.round(100 * x[1] / maxH)) + '%" title="' + esc(new Date(h * 1000).toLocaleString([], {weekday: "short", hour: "numeric"})) + ": " + x[1] + " packets, " + x[2] + ' messages"></span>';
      }
      var services = '<table class="tbl rsp"><thead><tr><th>service</th><th>state</th><th>detail</th><th>checked</th></tr></thead><tbody>' +
        (s.health || []).map(function (h) {
          return '<tr><td data-l="service">' + esc(h.label) + '</td><td data-l="state">' + (h.state === "ok" ? pill("good", "ok") : pill("bad", h.fails > 1 ? "down ×" + h.fails : "down")) +
            '</td><td data-l="detail">' + esc(h.detail) + (h.state !== "ok" && h.ok ? ' <span class="muted">· last worked ' + esc(ago(h.ok)) + "</span>" : "") + '</td><td data-l="checked" class="mono">' + esc(ago(h.checked)) + "</td></tr>";
        }).join("") + "</tbody></table>";
      var panel = function (title, body, note) { return '<div class="pnl g"><h3>' + title + (note ? ' <span class="muted">' + note + "</span>" : "") + "</h3>" + body + "</div>"; };
      $("#sy-body").innerHTML =
        '<section class="sec"><h2><i>🖥️</i>Machine <span class="muted" style="font-size:13px">' + esc(sy.host) + ' · load ' + sy.load[0].toFixed(2) + " on " + sy.cpus + " CPUs</span></h2>" +
        '<div class="grid v3">' +
          panel(esc(sy.host), kv([
            ["load", '<span class="' + (sy.load[0] > sy.cpus * 0.9 ? "bad" : "") + '">' + sy.load.map(function (x) { return x.toFixed(2); }).join(" · ") + "</span> (" + sy.cpus + " CPUs)"],
            ["memory", mb(sy.mem_total_mb - sy.mem_avail_mb) + " of " + mb(sy.mem_total_mb)],
            ["disk", '<span class="' + (sy.disk_used_pct > 90 ? "bad" : sy.disk_used_pct > 80 ? "warn" : "") + '">' + sy.disk_used_pct + "% used</span> · " + sy.disk_free_gb + " GB free"],
            ["machine up", dur(sy.boot_uptime_sec)], ["data service up", dur(sy.service_uptime_sec)]]) + bar(memPct, lvl(memPct)) + bar(sy.disk_used_pct, lvl(sy.disk_used_pct))) +
          panel("Database", kv([
            ["size", mb(Math.round(d.bytes / 1048576))], ["radios", num(d.nodes)], ["messages", num(d.messages) + (d.oldest_message ? ' <span class="muted">since ' + esc(ago(d.oldest_message)) + "</span>" : "")],
            ["radio links", num(d.links)], ["telemetry readings", num(d.telemetry)], ["page visits", num(d.page_visits)]]), "SQLite, /var/lib/ncmesh") +
          panel("Map tiles", kv([
            ["stored", num(t.tiles) + " tiles · " + mb(Math.round(t.bytes / 1048576))],
            ["from Esri", num(t.fetched) + " this month" + (t.errors ? ' · <span class="warn">' + num(t.errors) + " errors</span>" : "")],
            ["last fetch", t.last ? esc(t.last[0].slice(0, 16).replace("T", " ")) + " · " + esc(t.last[1]) : "none this month"],
            ["prefetch", t.prefetch_running ? pill("warn", "running") : pill("good", "idle")]]), "Esri dark gray, our own store") +
        "</div>" +
        '<div class="grid v2" style="margin-top:12px">' + panel("Processes", procs, "systemd units") +
          panel("MQTT broker", kv([
            ["mqtt.ncmesh.net", b.online ? pill("good", "online") : pill("bad", "not answering")],
            ["connections", num(b.clients)], ["up", dur(b.uptime)],
            ["last packet", s.collector.last_packet ? esc(ago(s.collector.last_packet)) : "none yet"],
            ["undecodable packets", num(s.collector.errors) + ' <span class="muted">since the service started</span>']]) +
            '<div class="hbars" title="packets per hour, last 48 hours">' + bars + '</div><div class="muted" style="font-size:12px;margin-top:3px">packets per hour, last 48 hours</div>') +
        "</div></section>" +
        '<section class="sec"><h2><i>☁️</i>Outside services</h2>' + panel("Checks", services, "every 2 minutes") + "</section>";
      $("#sy-time").textContent = "updated " + new Date(s.server_time * 1000).toLocaleTimeString([], {hour: "numeric", minute: "2-digit", second: "2-digit"});
    }
    function load() {
      get("status").then(render).catch(function (e) { $("#sy-time").textContent = "status unavailable: " + e.message; });
    }
    return {
      show: function () { clearInterval(timer); load(); timer = setInterval(function () { if (!document.hidden) load(); }, 10000); },
      hide: function () { clearInterval(timer); }
    };
  })();

  route();
})();

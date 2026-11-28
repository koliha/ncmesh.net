/* STAGING PLACEHOLDER: real nodes from the current map API, sample (invented) messages and
   fixed status numbers, until the site's own service exists. All radio-supplied text is set with textContent,
   never innerHTML, so markup sent over the air shows as plain text. */
(function () {
  var MSGS = [
    ["LongFast", "Battleground", "BTLG", "Morning mesh. 31 nodes on my list from Greensboro today.", 3],
    ["NCMesh", "Pilot Mtn Solar", "PMS1", "Solar node back to 100% after two cloudy days.", 9],
    ["LongFast", "KudzuNode", "KDZU", "Anyone copy from Durham? Testing a new antenna in the attic.", 14],
    ["LongFast", "Bull City Base", "BULL", "Copy you fine KDZU, 2 hops.", 15],
    ["NCMesh", "Outer Banks 1", "OBX1", "Wind is 30+ out here but the node is holding.", 31],
    ["NCMesh", "definitely-a-node", "H4X0", "<script>alert('hi')</script> <img src=x onerror=alert(1)>", 44],
    ["LongFast", "Uwharrie Hiker", "UWH2", "No cell service on the trail. Mesh works. Love it.", 58],
    ["NCMesh", "Asheville Ridge", "AVLR", "Heard Raleigh through the bridge, 2 hops. Nice.", 77],
    ["LongFast", "Cary Rooftop", "CARY", "New here! Set up with the guide on ncmesh.net, took 10 minutes.", 95],
    ["NCMesh", "Wilmington Pier", "ILM3", "Meetup idea: Saturday coffee, bring your nodes?", 130],
    ["LongFast", "Boone Tower", "BOON", "Snow flurries at 3,300 ft. Battery 87%.", 185],
    ["NCMesh", "Triad Relay", "TRI5", "Reminder: keep hop counts sane, the airwaves are shared.", 260],
    ["LongFast", "Lake Norman", "LKN1", "Good night mesh.", 610],
    ["NCMesh", "Charlotte Uptown", "CLT9", "Rooftop node install went great. Photos in Discord.", 900]
  ];
  var OSM = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
  var DARK = "invert(1) hue-rotate(180deg) brightness(.85) contrast(.9) saturate(.35)";
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function ago(min) { return min < 1 ? "now" : min < 60 ? Math.round(min) + "m" : min < 1440 ? Math.round(min / 60) + "h" : Math.round(min / 1440) + "d"; }
  function each(sel, fn) { Array.prototype.forEach.call(document.querySelectorAll(sel), fn); }

  function feed(box, ch) {
    box.textContent = "";
    var lim = +(box.dataset.limit || 99), n = 0;
    MSGS.forEach(function (m) {
      if (ch && ch !== "all" && m[0] !== ch) return;
      if (n++ >= lim) return;
      var row = el("div", "msg ch-" + m[0]);
      row.appendChild(el("span", "av", m[2]));
      var b = el("div", "body"), meta = el("div", "meta");
      meta.appendChild(el("span", "who", m[1]));
      meta.appendChild(el("span", "ch", m[0]));
      meta.appendChild(el("span", "t", ago(m[4])));
      b.appendChild(meta); b.appendChild(el("div", "txt", m[3]));
      row.appendChild(b); box.appendChild(row);
    });
  }
  function feeds() {
    each("[data-feed]", function (b) { feed(b, b.dataset.ch); });
    each("[data-chbtn]", function (btn) {
      btn.addEventListener("click", function () {
        each("[data-chbtn]", function (x) { x.classList.toggle("on", x === btn); });
        each("[data-feed]", function (b) { if (!b.dataset.ch) feed(b, btn.dataset.chbtn); });
      });
    });
  }
  function maps(nodes) {
    if (!window.L) return;
    each("[data-map]", function (box) {
      var d = box.dataset, map = L.map(box, { preferCanvas: true, zoomControl: d.zoomctl !== "off", scrollWheelZoom: d.wheel === "on", attributionControl: true })
        .setView([35.45, -79.7], +(d.zoom || 7));
      L.tileLayer(OSM, { maxZoom: 14, attribution: "&copy; OpenStreetMap contributors" }).addTo(map);
      var tp = map.getPane("tilePane");
      tp.style.filter = (d.tiles || "dark") === "dark" ? DARK : "saturate(.55)";
      nodes.forEach(function (n) {
        if (!n.latitude) return;
        var router = /ROUTER|REPEATER/.test(n.role_name || "");
        var m = L.circleMarker([n.latitude / 1e7, n.longitude / 1e7], {
          radius: router ? 6 : 4, weight: 1, color: d.stroke || "#0b1210",
          fillColor: router ? (d.color2 || "#ffffff") : (d.color || "#6fdc4b"), fillOpacity: .9
        }).addTo(map);
        var p = el("div"); p.appendChild(el("b", null, n.long_name || n.node_id_hex));
        p.appendChild(el("div", null, (n.hardware_model_name || "") + " · " + (n.role_name || "")));
        m.bindPopup(p);
      });
      if (d.zoompos) map.zoomControl.setPosition(d.zoompos);
      setTimeout(function () { map.invalidateSize(); }, 300);
    });
  }
  function stats(nodes) {
    var now = Date.now(), d1 = 0, pos = 0, rt = 0, hw = {};
    nodes.forEach(function (n) {
      if (now - new Date(n.updated_at) < 864e5) d1++;
      if (n.latitude) pos++;
      if (/ROUTER|REPEATER/.test(n.role_name || "")) rt++;
      var h = n.hardware_model_name || "UNKNOWN"; hw[h] = (hw[h] || 0) + 1;
    });
    var S = { nodes7: nodes.length, nodes24: d1, mapped: pos, routers: rt, clients: 109, msgs24: 212, uptime: "41 days", banned: 3 };
    each("[data-stat]", function (e) { e.textContent = S[e.dataset.stat]; });
    each("[data-list=recent]", function (ul) {
      nodes.slice().sort(function (a, b) { return new Date(b.updated_at) - new Date(a.updated_at); })
        .slice(0, +(ul.dataset.limit || 8)).forEach(function (n) {
          var li = el("li"); li.appendChild(el("span", "nm", n.long_name || n.node_id_hex));
          li.appendChild(el("span", "t", ago((now - new Date(n.updated_at)) / 6e4))); ul.appendChild(li);
        });
    });
    each("[data-list=hardware]", function (ul) {
      Object.keys(hw).sort(function (a, b) { return hw[b] - hw[a]; }).slice(0, +(ul.dataset.limit || 6)).forEach(function (h) {
        var li = el("li"); li.appendChild(el("span", "nm", h.replace(/_/g, " "))); li.appendChild(el("span", "t", hw[h])); ul.appendChild(li);
      });
    });
  }
  document.addEventListener("DOMContentLoaded", function () {
    feeds();
    fetch("/api/v1/nodes").then(function (r) { return r.json(); }).then(function (j) { stats(j.nodes); maps(j.nodes); })
      .catch(function () { maps([]); });
  });
})();

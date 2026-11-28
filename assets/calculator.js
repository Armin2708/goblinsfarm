/* Upgrade cost calculator. The build has already done the arithmetic: every
   item carries a running total per Town Hall ([gold, elixir, dark, seconds],
   and for hero equipment three more: shiny, glowy and starry ore).
   This only subtracts one Town Hall from the next and adds up what is ticked. */
(function () {
  var holder = document.getElementById("calc-data");
  var form = document.getElementById("calc");
  if (!holder || !form) return;
  var data;
  try { data = JSON.parse(holder.textContent); } catch (e) { return; }

  var rel = (document.querySelector(".searchbox") || {}).dataset
    ? document.querySelector(".searchbox").dataset.rel || "" : "";
  var groupLabel = {}, groupQueue = {};
  data.groups.forEach(function (g) { groupLabel[g.key] = g.label; groupQueue[g.key] = g.queue; });

  function num(n) { return n ? n.toLocaleString("en-US") : "—"; }

  // Same rounding as calculator.fmt_days in the build.
  function days(seconds) {
    if (seconds <= 0) return "—";
    var d = Math.floor(seconds / 86400);
    var h = Math.round((seconds - d * 86400) / 3600);
    if (h === 24) { d += 1; h = 0; }
    if (d && h) return d.toLocaleString("en-US") + " d " + h + " h";
    if (d) return d.toLocaleString("en-US") + " d";
    return Math.max(h, 1) + " h";
  }

  // An item's running total at a Town Hall, always seven long.
  function at(item, th) {
    var row = th >= 1 ? item.c[th - 1] : [], out = [0, 0, 0, 0, 0, 0, 0];
    for (var i = 0; i < row.length; i++) out[i] = row[i];
    return out;
  }
  // Same weighting as calculator.weight in the build.
  function weight(d) { return d[0] + d[1] + d[2] * 100 + d[4] + d[5] * 10 + d[6] * 100; }
  var ORE = ["Shiny", "Glowy", "Starry"];
  function ore(d) {
    var parts = [];
    for (var i = 0; i < 3; i++) if (d[4 + i]) parts.push(d[4 + i].toLocaleString("en-US") + " " + ORE[i]);
    return parts.length ? parts.join(" \u00b7 ") : "\u2014";
  }
  function put(id, text) { var el = document.getElementById(id); if (el) el.textContent = text; }

  function compute() {
    var th = parseInt(document.getElementById("calc-th").value, 10);
    var scratch = document.getElementById("calc-mode").value === "scratch";
    var builders = parseInt(document.getElementById("calc-builders").value, 10) || 1;
    var on = {};
    form.querySelectorAll('input[name="g"]:checked').forEach(function (b) { on[b.value] = true; });

    var total = [0, 0, 0, 0, 0, 0, 0], time = { builder: 0, lab: 0, pets: 0 }, rows = [];
    data.items.forEach(function (item) {
      if (!on[item.g]) return;
      var now = at(item, th), before = scratch || th < 2 ? at(item, 0) : at(item, th - 1);
      var d = now.map(function (v, i) { return v - before[i]; });
      if (!d.some(Boolean)) return;
      d.forEach(function (v, i) { if (i !== 3) total[i] += v; });
      var queue = groupQueue[item.g];
      if (queue in time) time[queue] += d[3];
      rows.push({ item: item, d: d });
    });
    rows.sort(function (a, b) { return weight(b.d) - weight(a.d) || b.d[3] - a.d[3]; });
    var builder = time.builder, lab = time.lab;

    document.getElementById("o-gold").textContent = num(total[0]);
    document.getElementById("o-elixir").textContent = num(total[1]);
    document.getElementById("o-dark").textContent = num(total[2]);
    document.getElementById("o-builder").textContent = days(builder);
    document.getElementById("o-lab").textContent = days(lab);
    put("o-pets", days(time.pets));
    put("o-shiny", num(total[4])); put("o-glowy", num(total[5])); put("o-starry", num(total[6]));
    document.getElementById("o-crew").textContent = days(Math.ceil(builder / builders));
    document.getElementById("o-crew-label").textContent =
      "With " + builders + " builder" + (builders === 1 ? "" : "s") + ", at least";

    var what = scratch ? "Everything from Town Hall 1 up to Town Hall " + th
      : "Everything new at Town Hall " + th + ", starting from a maxed Town Hall " + (th - 1);
    document.getElementById("calc-scope").textContent = what + ". " + rows.length + " upgrades counted.";
    document.getElementById("calc-caption").textContent = what + ", largest first";

    // Built as nodes, not markup, so a name can never be read as HTML.
    var body = document.querySelector("#calc-table tbody");
    var fresh = document.createDocumentFragment();
    function cell(tr, text) {
      var td = document.createElement("td");
      td.textContent = text;
      tr.appendChild(td);
      return td;
    }
    rows.forEach(function (r) {
      var tr = document.createElement("tr");
      var first = document.createElement("td");
      var link = document.createElement("a");
      link.href = rel + r.item.u;
      link.textContent = r.item.n;
      first.appendChild(link);
      tr.appendChild(first);
      cell(tr, groupLabel[r.item.g]);
      cell(tr, num(r.d[0])); cell(tr, num(r.d[1])); cell(tr, num(r.d[2]));
      cell(tr, ore(r.d));
      cell(tr, days(r.d[3]));
      fresh.appendChild(tr);
    });
    if (!rows.length) {
      var empty = document.createElement("tr");
      cell(empty, "Nothing is ticked.").colSpan = 7;
      fresh.appendChild(empty);
    }
    body.replaceChildren(fresh);

    return { th: th, mode: scratch ? "scratch" : "level" };
  }

  var used = false;
  form.addEventListener("change", function () {
    var state = compute();
    // One event per visit is enough to know the tool is being used.
    if (!used && window.posthog && posthog.capture) {
      used = true;
      posthog.capture("calculator_used", { town_hall: state.th, mode: state.mode });
    }
  });
  compute();
})();

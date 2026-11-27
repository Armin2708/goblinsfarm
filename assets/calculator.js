/* Upgrade cost calculator. The build has already done the arithmetic: every
   item carries a running total per Town Hall ([gold, elixir, dark, seconds]).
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

  function compute() {
    var th = parseInt(document.getElementById("calc-th").value, 10);
    var scratch = document.getElementById("calc-mode").value === "scratch";
    var builders = parseInt(document.getElementById("calc-builders").value, 10) || 1;
    var on = {};
    form.querySelectorAll('input[name="g"]:checked').forEach(function (b) { on[b.value] = true; });

    var total = [0, 0, 0], builder = 0, lab = 0, rows = [];
    data.items.forEach(function (item) {
      if (!on[item.g]) return;
      var now = item.c[th - 1];
      var before = scratch || th < 2 ? [0, 0, 0, 0] : item.c[th - 2];
      var d = [now[0] - before[0], now[1] - before[1], now[2] - before[2], now[3] - before[3]];
      if (!d[0] && !d[1] && !d[2] && !d[3]) return;
      total[0] += d[0]; total[1] += d[1]; total[2] += d[2];
      if (groupQueue[item.g] === "lab") lab += d[3]; else builder += d[3];
      rows.push({ item: item, d: d });
    });
    rows.sort(function (a, b) {
      return (b.d[0] + b.d[1] + b.d[2] * 100) - (a.d[0] + a.d[1] + a.d[2] * 100) || b.d[3] - a.d[3];
    });

    document.getElementById("o-gold").textContent = num(total[0]);
    document.getElementById("o-elixir").textContent = num(total[1]);
    document.getElementById("o-dark").textContent = num(total[2]);
    document.getElementById("o-builder").textContent = days(builder);
    document.getElementById("o-lab").textContent = days(lab);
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
      cell(tr, days(r.d[3]));
      fresh.appendChild(tr);
    });
    if (!rows.length) {
      var empty = document.createElement("tr");
      cell(empty, "Nothing is ticked.").colSpan = 6;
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

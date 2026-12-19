"use strict";
const $ = s => document.querySelector(s);
const pages = ["Overview", "Temperatures", "Storage", "Cooling", "Power", "Events"];
const units = {
  temp: "°C",
  delta: "°C",
  loaded: "°C",
  rpm: "rpm",
  watts: "W",
  clock: "MHz",
  load: "%"
};
const esc = s => String(s)
                     .replaceAll("&", "&amp;")
                     .replaceAll("<", "&lt;")
                     .replaceAll(">", "&gt;")
                     .replaceAll('"', "&quot;");
const num = (v, u = "") =>
    v == null ? "—" : v.toLocaleString(undefined, {maximumFractionDigits: 1}) + " " + u;
const stamp = t =>
    t ? new Date(t * 1000).toLocaleString(undefined, {dateStyle: "medium", timeStyle: "long"}) : "—";
const inputTime = t =>
    new Date(t * 1000 - new Date(t * 1000).getTimezoneOffset() * 60000).toISOString().slice(0, 16);
const tile = (title, value, note) =>
    '<div class="tile">' + title + '<b>' + value + '</b><small>' + note + '</small></div>';
const grid = cells => '<div class="grid">' + cells.join("") + '</div>';
const table = (heads, rows) => '<table><thead><tr>' + heads.map(h => '<th>' + h + '</th>').join("") +
    '</tr></thead><tbody>' +
    rows.map(row => '<tr>' + row.map(x => '<td>' + x + '</td>').join("") + '</tr>').join("") +
    '</tbody></table>';
const pill = (text, level = "") => '<span class="pill ' + level + '">' + esc(text) + '</span>';
const select = (id, values, current) => '<select aria-label="' + id + '" id="' + id + '">' +
    values
        .map(
            ([k, v]) => '<option value="' + esc(k) + '" ' + (k == current ? "selected" : "") + '>' + esc(v) +
                '</option>')
        .join("") +
    '</select>';
let page, statusData, generation = 0, metric, device, band, severity, before;
let start, end, prior;
function lastDay() {
  end = Math.floor(Date.now() / 60000) * 60 + 60;
  start = end - 86400;
  prior = start - 86400;
  for (const [id, t] of Object.entries({start, end, prior})) $("#" + id).value = inputTime(t);
}
async function api(name, params = {}, post = false) {
  const res = await fetch(
      "/api/" + name + "?" + new URLSearchParams(params),
      post ? {method: "POST", headers: {"X-Pulse": "1"}} : {});
  const obj = await res.json();
  if (!res.ok) throw Error(obj.error);
  return obj;
}
function liveLine(s) {
  const loadName = ["GPU", "VRAM", "Hotspot"].includes(device) ? "GPU" : "CPU";
  if (Math.abs(Date.now() / 1000 - s.last) > 5) return "Readings stale";
  return "Now " + num(s.current[metric + " " + device], units[metric]) + " · " +
      num(s.current["load " + loadName], "% " + loadName);
}
function status(s) {
  statusData = s;
  const stale = Math.abs(Date.now() / 1000 - s.last) > 5;
  $("#live").textContent =
      stale ? "● Readings stale" : "● Live · " + new Date(s.last * 1000).toLocaleTimeString();
  $("#live").style.color = stale ? "#ffbb85" : "";
  $("footer").textContent = "Local time · " + Intl.DateTimeFormat().resolvedOptions().timeZone +
      "    /    History " + s.database + "    /    SMART " + s.smart + "    /    Journal " + s.journal +
      (s.lost ? "    /    Data lost · " + s.lost : "");
  if ($("#trend-live")) $("#trend-live").textContent = liveLine(s);
  if (page !== 0) return;
  const devices = Object.keys(s.current).filter(k => k.startsWith("temp ")).map(k => k.slice(5));
  const live = k => stale ? null : s.current[k];
  $("#view").innerHTML =
      s.active
          .map(a => '<p>' + pill(a.label + " · " + a.summary, a.severity) + " " + esc(a.suggestion) + '</p>')
          .join("") +
      grid([
        tile(
            "Health",
            stale               ? "Stale" :
                s.active.length ? "Check now" :
                s.unread.length ? "Review" :
                s.smart !== "current" || s.database !== "current" || ["unavailable","kernel access unverified"].includes(s.journal) || s.lost ?
                                  "Partial" :
                                  "No alerts",
            s.unread.length ? esc(s.unread.join(", ")) + " · see Events" :
                              "SMART " + s.smart + " · History " + s.database),
        ...["CPU", "GPU"].map(
            d => tile(d + " temperature", num(live("temp " + d), "°C"), num(live("load " + d), "% load"))),
        tile("Hotspot − edge", num(live("delta GPU"), "°C"), num(live("watts GPU"), "W GPU"))
      ]) +
      '<section><div class="row"><h2>Session peaks</h2><small>Since ' + stamp(s.start) + '</small></div>' +
      table(["Sensor", "Now", "Peak", "Local time at peak", "Load at peak"], devices.map(d => {
        const p = s.peaks[d], gpu = ["GPU", "Hotspot", "VRAM"].includes(d);
        return [
          esc(d), num(live("temp " + d), "°C"), num(p?.value, "°C"), stamp(p?.ts),
          num(p?.load, gpu ? "% GPU" : "% CPU")
        ];
      })) +
      '</section>';
}
const sum = (rows, fn) => rows.reduce((a, r) => a + fn(r), 0);
const average = rows => rows.length ? sum(rows, r => r.mean * r.n) / sum(rows, r => r.n) : null;
const hottest = rows => rows.reduce((a, b) => a && a.high >= b.high ? a : b, null);
function chart(rows, old, loads, stride, unit, loadName) {
  const peak = hottest(rows);
  const ceiling = Math.max(10, ...rows.map(r => r.high), ...old.map(r => r.high));
  const top = Math.ceil(ceiling / 10) * 10;
  const x = t => 52 + 992 * (t - start) / (end - start), y = v => 244 - 220 * v / top;
  const colors = ["#078479", "#de7433", "#7664c4", "#8faac0"];
  const series = [
    [rows, "mean", "Mean"], [rows, "high", "Peak"], [old, "mean", "Comparison mean"],
    [loads, "mean", loadName + " load %"]
  ];
  const legend = series
                     .map(
                         ([data, key, name], i) =>
                             data.length ? '<span style="--line:' + colors[i] + '">' + name + '</span>' : "")
                     .join("");
  let svg = "";
  for (let i = 0; i <= 4; i++) {
    const py = 244 - i * 55;
    svg += '<path d="M52 ' + py + 'h992" stroke="#e1e9ef"/><text x="43" y="' + (py + 4) +
        '" text-anchor="end">' + top * i / 4 + '</text>';
    if (loads.length) svg += '<text x="1053" y="' + (py + 4) + '">' + i * 25 + '%</text>';
  }
  for (let i = 0; i <= 6; i++) {
    const t = start + (end - start) * i / 6;
    const label = new Date(t * 1000).toLocaleString(
        undefined,
        end - start <= 86400 ? {hour: "2-digit", minute: "2-digit"} : {month: "short", day: "numeric"});
    svg += '<text x="' + x(t) + '" y="270" text-anchor="middle">' + esc(label) + '</text>';
  }
  for (let i = 3; i >= 0; i--) {
    const [data, key] = series[i];
    let path = "", last;
    for (const r of data) {
      const t = r.bucket + (i === 2 ? start - prior : 0);
      const px = x(Math.max(start, t)), py = y(r[key] * (i === 3 ? top / 100 : 1));
      const gap = !last || r.bucket - last.bucket > Math.max(stride, last.resolution);
      path += (gap ? "M" : "L") + px.toFixed(2) + " " + py.toFixed(2) + (gap ? "h0.5" : "");
      last = r;
    }
    svg += '<path d="' + path + '" stroke="' + colors[i] + '" stroke-width="' + (i === 0 ? 2.5 : 1.6) +
        '" fill="none" stroke-linecap="round" ' + (i === 2 ? 'stroke-dasharray="6 4"' : '') + '/>';
  }
  if (peak)
    svg += '<circle cx="' + x(peak.peak) + '" cy="' + y(peak.high) +
        '" r="5" stroke="white" stroke-width="2" fill="#de7433"/>';
  return '<div class="legend">' + legend +
      '</div><figure><svg viewBox="0 0 1100 285" role="img" aria-label="Trend in ' + unit + '">' + svg +
      '</svg><output hidden></output></figure>';
}
function inspect(rows, stride, unit) {
  const figure = $("figure"), out = $("output");
  figure.onpointerleave = () => out.hidden = true;
  figure.onpointermove = e => {
    const f = (e.clientX - figure.getBoundingClientRect().left) / figure.clientWidth;
    const t = start + (1100 * f - 52) / 992 * (end - start);
    const r = rows.find(p => p.bucket <= t && t < p.bucket + Math.max(stride, p.resolution));
    out.hidden = false;
    out.style.left = Math.max(0, Math.min(f * 100, 68)) + "%";
    out.textContent = r ? stamp(r.peak) + "\nPeak " + num(r.high, unit) + " · Load " + num(r.load, "%") +
            "\nMean " + num(r.mean, unit) + " · Min " + num(r.low, unit) + "\n" + r.n + " samples" :
                          "No readings";
  };
}
async function trends(token) {
  const s = statusData, unit = units[metric], power = page === 4;
  const choices = page === 1 ? [["temp", "Temperature"]] :
      power ? [["watts", "GPU watts"], ["clock", "Memory clock"]] :
              [["delta", "Hotspot − edge"], ["loaded", "Sustained load Δ"], ["rpm", "Fan speed"]];
  const devices = Object.keys(s.current)
                      .filter(k => k.startsWith(metric + " "))
                      .map(k => k.slice(metric.length + 1))
                      .filter(d => !power || d === "GPU");
  if (!devices.length) throw Error("Waiting for the first sample.");
  if (!devices.includes(device)) device = devices[0];
  const loadName = ["GPU", "VRAM", "Hotspot"].includes(device) ? "GPU" : "CPU";
  const request = {metric, device, band};
  const [a, b, l] = await Promise.all([
    api("trends", {start, end, ...request}),
    api("trends", {start: prior, end: prior + end - start, ...request}),
    band == -1 ? api("trends", {start, end, metric: "load", device: loadName}) : {rows: []}
  ]);
  if (token !== generation) return;
  const peak = hottest(a.rows), earlier = average(b.rows);
  const controls = select("metric", choices, metric) + select("device", devices.map(d => [d, d]), device) +
      (power ?
           "" :
           select(
               "band",
               [
                 [-1, "All loads"],
                 ...Array.from(
                     {length: 10},
                     (_, i) => [i * 10, loadName + " " + i * 10 + "–" + (i === 9 ? 100 : i * 10 + 9) + "%"])
               ],
               band));
  const idle = (title, v) => tile(
      title, v.median == null ? "Insufficient data" : num(v.median, "W"),
      num(v.seconds / 60, "idle minutes"));
  const cards = power ?
      [
        idle("Median idle GPU", a.idle), idle("Earlier idle GPU", b.idle),
        tile("GPU load", num(average(l.rows), "%"), "Selected period"),
        tile(
            "Mean " + choices.find(c => c[0] === metric)[1], num(average(a.rows), unit), "GPU telemetry only")
      ] :
      [
        tile("Period mean", num(average(a.rows), unit), num(sum(a.rows, r => r.n), "samples")),
        tile("Comparison mean", num(earlier, unit), stamp(prior)),
        tile("Highest reading", num(peak?.high, unit), stamp(peak?.peak)),
        tile("Load at peak", num(peak?.load, "%"), loadName + " utilization")
      ];
  const steps = [...new Set([...a.rows, ...b.rows].map(r => r.resolution / 60))].sort((a, b) => a - b);
  $("#view").innerHTML = grid(cards) + '<section><div class="row"><h2>' + esc(device) + " · " + unit +
      '</h2><small id="trend-live">' + liveLine(s) + '</small><div class="tools">' + controls +
      '</div></div>' +
      (a.rows.length || b.rows.length ? chart(a.rows, b.rows, l.rows, a.stride, unit, loadName) :
                                        '<p>No samples in these ranges.</p>') +
      '<small>Source intervals ' + (steps.join(" / ") || "—") + ' min · Display bins ≥ ' + a.stride / 60 +
      ' min · Gaps indicate missing or excluded bins. Hover for sample counts and peak times.</small></section>' +
      '<p class="muted">Comparison runs from ' + stamp(prior) + ' to ' + stamp(prior + end - start) + '. ' +
      (power ?
           "Idle includes only sustained low CPU and GPU load. Reported watts exclude other components and displays." :
           page === 3 ?
           "Use sustained load Δ to compare cooling at similar GPU utilization. A wider gap alone cannot identify a fault." :
           "Board and drive readings use CPU load as context.") +
      '</p>';
  if ($("figure")) inspect(a.rows, a.stride, unit);
  $("#metric").onchange = e => {
    metric = e.target.value;
    device = metric === "rpm" ? "fan2" : "GPU";
    render()
  };
  $("#device").onchange = e => {
    device = e.target.value;
    render()
  };
  if ($("#band"))
    $("#band").onchange = e => {
      band = e.target.value;
      render()
    };
}
const fields = {
  critical: "Critical warnings",
  failing: "Failing",
  failed: "Failed attributes",
  past_failed: "Previously failed",
  bad_sectors: "Bad sectors",
  media_errors: "Media errors",
  avail_spare: "Spare %",
  spare_thresh: "Spare threshold %",
  percent_used: "Endurance used %",
  total_data_written: "Written GB",
  unsafe_shutdowns: "Unsafe shutdowns",
  num_err_log_entries: "Error log entries"
};
function storage(records) {
  const drives = statusData.drives;
  const keys = new Set([...Object.keys(drives), ...Object.keys(records)]);
  const missing =
      Object.keys(statusData.current)
          .filter(
              k => k.startsWith("temp ") && !["CPU", "GPU", "Board", "Hotspot", "VRAM"].includes(k.slice(5)))
          .map(k => k.slice(5))
          .filter(label => !Object.values(drives).some(d => d.label === label));
  return '<p class="muted">Latest cached SMART values alongside changes between daily snapshots in the selected range. Separate cards identify replacements.</p>' +
      missing.map(d => '<section>' + esc(d) + ' · SMART unavailable</section>').join("") +
      [...keys]
          .map(id => {
            const d = drives[id], r = records[id], data = d?.data || r?.data || {};
            const bad = data.failing || data.critical?.length || data.failed;
            const keys = d?.kind === "SATA" ? ["failing", "failed", "past_failed", "bad_sectors"] :
                d ? Object.keys(fields).filter(
                        k => !["failing", "failed", "past_failed", "bad_sectors"].includes(k)) :
                    Object.keys(data);
            return '<section><div class="row"><h2>' + esc((d || r).label) + ' · ' +
                esc(d?.kind || "Historical") + '</h2>' +
                pill((bad ? "Warning · " : "") + (d?.status || "Disconnected"),
                     bad ? "critical" :
                         d?.status === "current" ? "" :
                                                   "warning") +
                '</div>' +
                '<small>Last update ' + stamp(d?.updated || r?.updated) + ' · Observed range ' +
                stamp(r?.first) + ' – ' + stamp(r?.updated) + '</small>' +
                table(["SMART", "Latest value", "Last in range", "Change in range"], keys.map(k => {
                     const div = k === "total_data_written" ? 1e9 : 1;
                     const value = val => Array.isArray(val) ? esc(val.join(", ") || "None") :
                         typeof val === "boolean"            ? val ? "Yes" : "No" :
                         val == null                         ? "—" :
                                                               num(val / div);
                     const change = r?.changes[k];
                     return [
                       fields[k], value(data[k]), value(r?.data[k]),
                       r?.reset.includes(k) ? "Counter reset" :
                           change == null   ? typeof data[k] === "number" ? "No baseline" : "—" :
                                              num(change / div)
                     ];
                   })) +
                '</section>';
          })
          .join("");
}
async function events(token) {
  const rows = await api("events", {severity, device, ...(before || {})});
  if (token !== generation) return;
  $("#view").innerHTML = '<div class="tools">' +
      select("level", ["", "critical", "warning", "info"].map(k => [k, k || "All severities"]), severity) +
      '<input aria-label="Device" id="filter" placeholder="Exact device name" value="' + esc(device) +
      '"><button id="find">Filter</button></div>' +
      statusData.active
          .map(
              a => '<p>' + pill("Active · " + a.label + " · " + a.summary, a.severity) + " " +
                  esc(a.suggestion) + '</p>')
          .join("") +
      '<section>' +
      (rows.length ?
           table(
               ["Device", "Incident", "First / last", "Count", "Next check", "Review"],
               rows.map(
                   r =>
                       [esc(r.label) + "<br><small>" + esc(r.source) + "</small>",
                        pill(r.severity, r.severity) + "<br>" + esc(r.summary),
                        stamp(r.first) + "<br>" + stamp(r.last), r.count, esc(r.suggestion),
                        r.ack ? stamp(r.ack) : '<button data-ack="' + r.id + '">Acknowledge</button>'])) :
           "No matching incidents.") +
      '</section>' + (rows.length === 100 ? '<button id="older">Older groups</button>' : "");
  $("#level").onchange = $("#find").onclick = () => {
    severity = $("#level").value;
    device = $("#filter").value;
    before = null;
    render()
  };
  if ($("#older"))
    $("#older").onclick = () => {
      before = {before: rows.at(-1).id, until: rows.at(-1).last};
      render()
    };
  document.querySelectorAll("[data-ack]").forEach(b => b.onclick = () => action("ack", {id: b.dataset.ack}));
}
function fail(e) { $("#error").textContent = e.message }
async function action(name, params) {
  try {
    await api(name, params, true);
    await render()
  } catch (e) {
    fail(e)
  }
}
async function render() {
  const token = ++generation;
  $("#error").textContent = "";
  $("#view").textContent = "Loading…";
  try {
    const s = await api("status");
    if (token !== generation) return;
    status(s);
    if (page === 5)
      await events(token);
    else if (page === 2) {
      const records = await api("storage", {start, end});
      if (token === generation) $("#view").innerHTML = storage(records);
    } else if (page)
      await trends(token);
  } catch (e) {
    if (token === generation) {
      $("#view").textContent = "";
      fail(e)
    }
  }
}
function openPage(i) {
  page = i;
  metric = i === 1 ? "temp" : i === 3 ? "delta" : "watts";
  device = i === 5 ? "" : i === 1 ? "CPU" : "GPU";
  band = -1;
  severity = "";
  before = null;
  $("h1").textContent = pages[i];
  $("form").hidden = !i || i === 5;
  $("#compare").hidden = i === 2;
  $("#actions").innerHTML = i ? "" : '<button id="reset">Reset session</button>';
  if (!i)
    $("#reset").onclick = () => {
      if (confirm("Clear session peaks? Stored history stays intact.")) action("reset")
    };
  document.querySelectorAll("nav button").forEach((b, j) => b.classList.toggle("on", i === j));
  render();
}
$("form").onsubmit = e => {
  e.preventDefault();
  const [a, b, c] = ["start", "end", "prior"].map(id => new Date($("#" + id).value).getTime() / 1000);
  if (!(b > a && b - a <= 731 * 86400)) return fail(Error("Choose a positive range up to 731 days."));
  start = a;
  end = b;
  prior = c || a - (b - a);
  $("#prior").value = inputTime(prior);
  render();
};
$("#day").onclick = () => {
  lastDay();
  render()
};
pages.forEach((name, i) => {
  const button = document.createElement("button");
  button.textContent = name;
  button.onclick = () => openPage(i);
  $("nav").append(button);
});
lastDay();
openPage(0);
setInterval(async () => {
  try {
    status(await api("status"))
  } catch {
    if (page === 0) $("#view").textContent = "Collector disconnected";
    $("#live").textContent = "● Disconnected";
    $("#live").style.color = "#ffbb85"
  }
}, 3000);

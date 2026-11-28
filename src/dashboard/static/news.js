/* News: /api/news (classified events from src/news/watcher.py, source heartbeats, EDGAR lag).
   Read-only: this page never trades. */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const human = (s) => { const t = String(s).replace(/_/g, " "); return t.charAt(0).toUpperCase() + t.slice(1); };
const MINOR = new Set(["restructuring", "impairment", "ceo_appointment", "cfo_departure", "merger_acquirer", "guidance_raise"]);
const SRC = { edgar: "SEC 8-K", prn: "PR Newswire", alpaca: "Alpaca" };
const state = { filter: "major", data: null };

const secs = (s) => (s == null ? "–" : s < 90 ? `${Math.round(s)} s` : s < 5400 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`);
const when = (ts) => new Date(ts * 1000).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit" });

function renderKpis(d) {
  const src = (k) => {
    const b = d.sources[k];
    const ok = b && b.age_s < 120 && !String(b.info || "").startsWith("error");
    return `<div class="kpi"><div class="k">${SRC[k]}</div><div class="v ${ok ? "up" : "down"}">${ok ? "Live" : b ? "Stale" : "Off"}</div>
      <div class="s">${(d.items_24h[k] || 0).toLocaleString()} items in 24 h${b ? ` · beat ${secs(b.age_s)} ago` : ""}</div></div>`;
  };
  const lag = d.edgar_lag;
  $("#kpis").innerHTML = `
    <div class="kpi lead"><div class="k">SEC filing → seen</div><div class="v">${lag.median_s == null ? "–" : secs(lag.median_s)}</div>
      <div class="s">median over ${lag.n} 8-Ks today${lag.p90_s != null ? `, 90% within ${secs(lag.p90_s)}` : ""}</div></div>
    ${src("edgar")}${src("prn")}${src("alpaca")}`;
  const allOk = ["edgar", "prn", "alpaca"].every((k) => d.sources[k] && d.sources[k].age_s < 120);
  $("#live").className = `live ${allOk ? "ok" : "err"}`;
  $("#live-text").textContent = allOk ? "All sources live" : "Source down";
}

function renderEvents() {
  const d = state.data;
  let ev = d.events;
  if (state.filter === "major") ev = ev.filter((e) => !MINOR.has(e.type));
  if (state.filter === "tradable") ev = ev.filter((e) => e.tradable);
  $("#ev-count").textContent = ev.length;
  $("#ev-body").innerHTML = ev.length ? ev.map((e) => {
    const tags = [e.tradable ? '<span class="tag trade">tradable</span>' : "", e.traded ? '<span class="tag done">traded</span>' : "",
      e.abrupt ? '<span class="tag hot">abrupt</span>' : "", e.rumor ? '<span class="tag">rumour</span>' : ""].join("");
    return `<tr>
      <td class="l nowrap">${when(e.seen_at)}</td>
      <td class="l"><b>${esc(e.symbol)}</b></td>
      <td class="l">${esc(human(e.type))} ${tags}</td>
      <td class="l">${esc(SRC[e.source] || e.source)}</td>
      <td>${e.published ? secs(e.seen_at - e.published) : "–"}</td>
      <td class="l hide-sm headline"><a href="${esc(e.url)}" target="_blank" rel="noopener">${esc(e.title)}</a></td></tr>`;
  }).join("") : `<tr><td class="l" colspan="6">No events yet.</td></tr>`;
}

async function load() {
  try {
    const r = await fetch("/api/news?limit=400");
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
    state.data = await r.json();
    renderKpis(state.data);
    renderEvents();
    $("#updated").textContent = `Updated ${new Date(state.data.generated * 1000).toLocaleTimeString("en-GB")}`;
  } catch (err) {
    $("#updated").textContent = "Could not load news";
    $("#live-text").textContent = "Offline";
    $("#ev-body").innerHTML = `<tr><td class="l" colspan="6">${esc(err.message)}</td></tr>`;
  }
}

$("#filter").addEventListener("click", (ev) => {
  const b = ev.target.closest("button");
  if (!b) return;
  for (const x of $("#filter").querySelectorAll("button")) x.classList.toggle("on", x === b);
  state.filter = b.dataset.v;
  if (state.data) renderEvents();
});

load();
setInterval(() => { if (!document.hidden) load(); }, 10000);

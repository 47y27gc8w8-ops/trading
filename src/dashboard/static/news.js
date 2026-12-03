/* News: /api/news (classified events from src/news/watcher.py, source heartbeats, EDGAR lag).
   Read-only: the paper trades shown are booked by src/news/trader.py, never by this page. */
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

const chf = (v, d = 2) => (v == null ? "–" : Number(v).toLocaleString("en-GB", { minimumFractionDigits: d, maximumFractionDigits: d }));
const sgn = (v) => (v == null ? "–" : `${v > 0 ? "+" : ""}${chf(v)}`);
const cls = (v) => (v > 0 ? "up" : v < 0 ? "down" : "");
const ACTION = { buy: "Buy", sell: "Sell" };

function renderTrades(b) {
  if (!b) {
    $("#tr-account").textContent = "news-events bot not registered yet";
    $("#tr-body").innerHTML = `<tr><td class="l" colspan="7">No bot.</td></tr>`;
    return;
  }
  const ret = b.equity / b.start - 1;
  const c = b.closed || {};
  $("#tr-account").innerHTML = `Equity <b>${chf(b.equity)} CHF</b> <span class="${cls(ret)}">${ret >= 0 ? "+" : ""}${(ret * 100).toFixed(2)}%</span>
    · cash ${chf(b.cash)} · ${c.n || 0} closed, ${c.wins || 0} won, realised <span class="${cls(c.pnl)}">${sgn(c.pnl)}</span> · ${esc(b.status)}`;
  $("#tr-pos").innerHTML = b.positions.length ? `<p class="muted">Open: ${b.positions.map((p) =>
    `<span class="tag ${p.side === "short" ? "hot" : "done"}">${esc(p.side)} <b>${esc(p.symbol)}</b> ${chf(p.value_chf, 0)} CHF <span class="${cls(p.pnl_chf)}">${sgn(p.pnl_chf)}</span></span>`).join(" ")}</p>` : "";
  $("#tr-count").textContent = b.trades.length;
  $("#tr-body").innerHTML = b.trades.length ? b.trades.map((t) => {
    const opening = t.pnl == null;
    const act = opening ? (t.side === "buy" ? "Buy" : "Short") : (t.side === "sell" ? "Sell" : "Cover");
    const unproven = /UNPROVEN/.test(t.reason || "") ? '<span class="tag hot">unproven</span>' : "";
    return `<tr>
      <td class="l nowrap">${when(Date.parse(t.ts) / 1000)}</td>
      <td class="l"><b>${esc(t.symbol)}</b></td>
      <td class="l">${act}${unproven}</td>
      <td>${Number(t.price_usd).toFixed(2)}</td>
      <td>${chf(t.notional, 0)}</td>
      <td class="${cls(t.pnl)}">${opening ? "" : sgn(t.pnl)}</td>
      <td class="l hide-sm headline" title="${esc(t.reason)}">${esc(t.reason)}</td></tr>`;
  }).join("") : `<tr><td class="l" colspan="7">No paper trades yet. The bot trades when a filing's first reaction passes a rule.</td></tr>`;
}

function renderShadow(b) {
  const rows = (b && b.shadow) || [];
  const done = rows.filter((r) => r.status === "closed");
  const wins = done.filter((r) => r.net_pct > 0).length;
  const avg = done.length ? done.reduce((a, r) => a + r.net_pct, 0) / done.length : null;
  $("#sh-count").textContent = rows.length;
  $("#sh-summary").innerHTML = `What rules in shadow mode would have traded. Not booked, no money moves.${done.length
    ? ` · ${done.length} closed, ${wins} won, average <span class="${cls(avg)}">${avg >= 0 ? "+" : ""}${avg.toFixed(2)}%</span> after costs` : ""}`;
  $("#sh-body").innerHTML = rows.length ? rows.map((r) => `<tr>
      <td class="l nowrap">${r.entry_ts ? when(Date.parse(r.entry_ts) / 1000) : "–"}</td>
      <td class="l"><b>${esc(r.symbol)}</b></td>
      <td class="l">${esc(human(r.side || ""))}${r.status === "open" ? '<span class="tag trade">open</span>' : ""}</td>
      <td class="l hide-sm">${esc(r.rule)}</td>
      <td>${r.entry != null ? Number(r.entry).toFixed(2) : "–"}</td>
      <td>${r.exit != null ? Number(r.exit).toFixed(2) : "–"}</td>
      <td class="${cls(r.net_pct)}">${r.net_pct != null ? `${r.net_pct > 0 ? "+" : ""}${Number(r.net_pct).toFixed(2)}%` : ""}</td>
      <td class="l hide-sm headline" title="${esc(r.label)}">${esc(r.label || human(r.type || ""))}</td></tr>`).join("")
    : `<tr><td class="l" colspan="8">No shadow trades yet.</td></tr>`;
}

async function load() {
  try {
    const r = await fetch("/api/news?limit=400");
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
    state.data = await r.json();
    renderKpis(state.data);
    renderEvents();
    renderTrades(state.data.bot);
    renderShadow(state.data.bot);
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

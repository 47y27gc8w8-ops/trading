/* Paper brokers: /api/brokers (bots), /api/brokers/equity (curves), /api/brokers/trades and
   /api/system (psutil, every 5 s). Read-only: this page never trades. */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const SVGNS = "http://www.w3.org/2000/svg";
const SYS_MS = 5000, BOTS_MS = 30000, CURVES_MS = 300000;
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const chf = (v, d = 2) => (v == null ? "–" : v.toLocaleString("de-CH", { minimumFractionDigits: d, maximumFractionDigits: d }));
const sgn = (v, d = 2) => (v == null ? "–" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${chf(Math.abs(v), d)}`);
const pct = (v, d = 2) => (v == null ? "–" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(d)}%`);
const cls = (v) => (v > 0 ? "up" : v < 0 ? "down" : "");
const human = (s) => { const t = String(s).replace(/_/g, " "); return t.charAt(0).toUpperCase() + t.slice(1); };
const bytes = (b) => { const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0; while (b >= 1024 && i < 4) { b /= 1024; i++; } return `${b.toFixed(b >= 100 || i < 2 ? 0 : 1)} ${u[i]}`; };
const ago = (iso) => {
  if (!iso) return "–";
  const s = (Date.now() - Date.parse(iso)) / 1000;
  if (s < 90) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400 * 2) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} days ago`;
};
const when = (iso) => new Date(iso).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const symShort = (s) => s.replace(/USDT$/, "");

const state = { bots: [], range: "all", cpuHist: [] };

/* -------------------------------------------------------------- system --- */
function meter(k, right, v, unit, frac, sub, extra = "") {
  const lvl = frac >= 0.9 ? "crit" : frac >= 0.75 ? "hot" : "";
  return `<div class="meter"><div class="k"><span>${k}</span><span>${right}</span></div>
    <div class="v">${v}<small>${unit}</small></div>
    <div class="bar" role="meter" aria-label="${k}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(frac * 100)}"><i class="${lvl}" style="width:${(frac * 100).toFixed(1)}%"></i></div>
    <div class="s">${sub}</div>${extra}</div>`;
}

function spark(vals) {
  if (vals.length < 2) return "";
  const w = 300, h = 34, n = vals.length;
  const pts = vals.map((v, i) => `${((i / (n - 1)) * w).toFixed(1)},${(h - (Math.min(100, v) / 100) * h).toFixed(1)}`);
  return `<svg class="spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true">
    <path class="area" d="M0,${h} L${pts.join(" L")} L${w},${h} Z"/><path d="M${pts.join(" L")}"/></svg>`;
}

async function loadSystem() {
  try {
    const r = await fetch("/api/system");
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
    const s = await r.json();
    state.cpuHist.push(s.cpu_pct);
    if (state.cpuHist.length > 60) state.cpuHist.shift();
    const up = s.uptime_s, days = Math.floor(up / 86400), hrs = Math.floor((up % 86400) / 3600);
    $("#meters").innerHTML =
      meter("CPU", `${s.cpu_count} cores`, s.cpu_pct.toFixed(0), "%", s.cpu_pct / 100,
        `Load ${s.load.map((x) => x.toFixed(2)).join(" · ")}`, spark(state.cpuHist)) +
      meter("Memory", bytes(s.mem_total), s.mem_pct.toFixed(0), "%", s.mem_pct / 100,
        `${bytes(s.mem_used)} used${s.swap_total ? ` · swap ${bytes(s.swap_used)}` : ""}`) +
      meter("Disk", bytes(s.disk_total), s.disk_pct.toFixed(0), "%", s.disk_pct / 100,
        `${bytes(s.disk_used)} used · ${bytes(s.disk_total - s.disk_used)} free`) +
      `<div class="meter facts"><div class="k"><span>Host</span><span>h0melab</span></div><dl>
        <dt>Uptime</dt><dd>${days} d ${hrs} h</dd>
        <dt>Temperature</dt><dd>${s.temp_c != null ? `${s.temp_c.toFixed(0)} °C` : "–"}</dd>
        <dt>Bots running</dt><dd>${state.bots.filter((b) => b.status === "running" || b.status === "idle").length} / ${state.bots.length || "–"}</dd>
        <dt>Updated</dt><dd>${new Date(s.ts).toLocaleTimeString("en-GB")}</dd></dl></div>`;
    $("#sys-sub").textContent = "CPU, memory and disk, refreshed every 5 seconds.";
  } catch (err) {
    $("#sys-sub").textContent = `System stats unavailable: ${err.message}`;
  }
}

/* ---------------------------------------------------------------- bots --- */
function renderKpis(bots) {
  const eq = bots.reduce((a, b) => a + b.equity, 0);
  const start = bots.reduce((a, b) => a + b.start_balance, 0);
  const day = bots.reduce((a, b) => a + b.pnl_day, 0);
  const ok = bots.filter((b) => b.status === "running" || b.status === "idle").length;
  const trades = bots.reduce((a, b) => a + b.trades, 0);
  const best = [...bots].sort((a, b) => b.pnl_total_pct - a.pnl_total_pct)[0];
  $("#kpis").innerHTML = `
    <div class="kpi lead"><div class="k">All bots · equity</div><div class="v">${chf(eq, 0)}<span class="per">CHF</span></div>
      <div class="s">from ${chf(start, 0)} CHF paper money</div></div>
    <div class="kpi"><div class="k">Since start</div><div class="v ${cls(eq - start)}">${pct(start ? (eq / start - 1) * 100 : 0)}</div><div class="s">${sgn(eq - start)} CHF</div></div>
    <div class="kpi"><div class="k">Last 24 h</div><div class="v ${cls(day)}">${sgn(day, 0)}</div><div class="s">CHF across all bots</div></div>
    <div class="kpi"><div class="k">Bots up</div><div class="v">${ok}<span style="font-size:.5em;color:var(--muted)"> / ${bots.length}</span></div><div class="s">${bots.filter((b) => b.status === "idle").length} idle (market closed)</div></div>
    <div class="kpi"><div class="k">Paper trades</div><div class="v">${trades}</div><div class="s">${best ? `best: ${esc(best.id)} ${pct(best.pnl_total_pct)}` : ""}</div></div>`;
}

function renderBots(bots) {
  $("#bots-count").textContent = bots.length;
  $("#bots-body").innerHTML = bots.map((b) => {
    const pos = b.positions.length
      ? `<div class="pos">${b.positions.slice(0, 6).map((p) => `<span class="chip" title="${esc(p.symbol)}: ${chf(p.value)} CHF, ${sgn(p.pnl)} CHF"><b>${esc(symShort(p.symbol))}</b> ${chf(p.value, 0)}</span>`).join("")}${b.positions.length > 6 ? `<span class="chip">+${b.positions.length - 6}</span>` : ""}</div>`
      : '<span class="muted">Flat</span>';
    const t = b.last_trade;
    const lt = t ? `<div class="lt"><span class="${t.side}">${t.side === "buy" ? "Bought" : "Sold"}</span> <b>${esc(symShort(t.symbol))}</b> · ${chf(t.notional, 0)} CHF${t.pnl != null ? ` · <span class="${cls(t.pnl)}">${sgn(t.pnl)}</span>` : ""}<br>${ago(t.ts)}</div>` : '<span class="muted">No trades yet</span>';
    const set = b.symbols.length <= 3 ? b.symbols.map(symShort).join(", ") : `${b.symbols.length} ${b.asset_class === "crypto" ? "coins" : "ETFs"}`;
    return `<tr class="openable" data-bot="${esc(b.id)}" tabindex="0" title="Double-click for details">
      <td class="l"><span class="nm">${esc(b.id)}</span><small class="p">${esc(human(b.strategy))} · ${esc(set)} · ${esc(b.timeframe)}</small></td>
      <td class="l"><span class="st ${esc(b.status)}"><i></i>${esc(b.status)}</span><span class="st-msg" title="${esc(b.message)}">${b.status === "down" ? `no heartbeat ${ago(b.heartbeat)}` : esc(b.message || "")}</span></td>
      <td><b>${chf(b.equity)}</b></td>
      <td><span class="${cls(b.pnl_day)}">${sgn(b.pnl_day)}</span><small class="p">${pct(b.pnl_day_pct)}</small></td>
      <td><span class="${cls(b.pnl_total)}">${sgn(b.pnl_total)}</span><small class="p">${pct(b.pnl_total_pct)}</small></td>
      <td class="hide-sm"><span class="${b.max_dd_pct < 0 ? "down" : ""}">${b.max_dd_pct.toFixed(2)}%</span>${b.errors_24h ? `<small class="p down">${b.errors_24h} errors 24 h</small>` : ""}</td>
      <td class="l hide-md">${pos}</td>
      <td class="l hide-sm">${lt}</td></tr>`;
  }).join("") || '<tr><td class="l" colspan="8">No bots in the database yet.</td></tr>';
}

/* -------------------------------------------------------------- curves --- */
/* Scales for one equity curve in a w×h viewBox; the right `padR` px hold the axis labels. */
function curveGeom(pts, start, w = 300, h = 120, padR = 40) {
  const vals = pts.map((p) => p[1]);
  let lo = Math.min(start, ...vals), hi = Math.max(start, ...vals);
  if (hi - lo < start * 0.002) { lo -= start * 0.001; hi += start * 0.001; }
  const t0 = pts[0][0], t1 = pts[pts.length - 1][0] || t0 + 1;
  const x = (t) => ((t - t0) / Math.max(1, t1 - t0)) * (w - padR);
  const y = (v) => 6 + (1 - (v - lo) / (hi - lo)) * (h - 18);
  return { w, h, padR, lo, hi, t0, t1, x, y };
}

function curveSvg(pts, start, g = curveGeom(pts, start), marks = "") {
  const { w, h, padR, lo, hi, t1, x, y } = g;
  const vals = pts.map((p) => p[1]);
  const last = vals[vals.length - 1];
  const dir = last >= start ? "up" : "down";
  const line = pts.map((p) => `${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join(" L");
  const yb = y(start).toFixed(1);
  return `<svg viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" role="img" aria-label="Equity from ${chf(vals[0], 0)} to ${chf(last, 0)} CHF">
    <line class="base" x1="0" x2="${w - padR}" y1="${yb}" y2="${yb}"/>
    <path class="ar ${dir}" d="M${x(pts[0][0]).toFixed(1)},${yb} L${line} L${x(t1).toFixed(1)},${yb} Z"/>
    <path class="ln ${dir}" d="M${line}"/>
    <text x="${w - padR + 4}" y="${(+yb + 3).toFixed(1)}">${chf(start, 0)}</text>
    <text x="${w - padR + 4}" y="10">${chf(hi, 0)}</text>
    <text x="${w - padR + 4}" y="${h - 4}">${chf(lo, 0)}</text>
    ${marks}
    <line class="hl" x1="0" x2="0" y1="0" y2="${h - 12}" visibility="hidden"/><circle class="hd-dot" r="3" visibility="hidden"/>
  </svg>`;
}

function attachHover(card, pts, start, g = curveGeom(pts, start)) {
  const svg = card.querySelector("svg");
  if (!svg) return;
  const read = card.querySelector(".read");
  const hl = svg.querySelector(".hl"), dot = svg.querySelector(".hd-dot");
  const move = (ev) => {
    const r = svg.getBoundingClientRect();
    const fx = Math.max(0, Math.min(1, (ev.clientX - r.left) / (r.width * (g.w - g.padR) / g.w)));
    const t = g.t0 + fx * (g.t1 - g.t0);
    let i = 0; while (i < pts.length - 1 && pts[i + 1][0] <= t) i++;
    const p = pts[i];
    const px = g.x(p[0]), py = g.y(p[1]);
    hl.setAttribute("x1", px); hl.setAttribute("x2", px); hl.setAttribute("visibility", "visible");
    dot.setAttribute("cx", px); dot.setAttribute("cy", py); dot.setAttribute("visibility", "visible");
    read.textContent = `${when(p[0] * 1000)} · ${chf(p[1])} CHF (${pct((p[1] / start - 1) * 100)})`;
  };
  svg.addEventListener("pointermove", move);
  svg.addEventListener("pointerleave", () => { hl.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden"); read.textContent = ""; });
}

async function loadCurves() {
  try {
    const r = await fetch(`/api/brokers/equity?range=${state.range}`);
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
    const { curves } = await r.json();
    const box = $("#curves");
    box.innerHTML = "";
    for (const b of state.bots) {
      const pts = curves[b.id] || [];
      const card = document.createElement("article");
      card.className = "curve openable";
      card.dataset.bot = b.id;
      card.tabIndex = 0;
      card.title = "Double-click for details";
      const first = pts.length ? pts[0][1] : b.start_balance;
      card.innerHTML = `<div class="hd"><span class="nm">${esc(b.id)}</span><span class="eq">${chf(b.equity, 0)}<small>CHF</small></span></div>
        <div class="sub2"><span>${esc(human(b.strategy))}</span><span class="${cls(b.equity - first)}">${pct(first ? (b.equity / first - 1) * 100 : 0)} in range</span></div>
        ${pts.length >= 2 ? curveSvg(pts, b.start_balance) : '<div class="empty">Not enough history yet</div>'}
        <div class="read" aria-live="polite"></div>`;
      box.appendChild(card);
      if (pts.length >= 2) attachHover(card, pts, b.start_balance);
    }
  } catch (err) {
    $("#curves").innerHTML = `<p class="muted">Could not load equity curves: ${esc(err.message)}</p>`;
  }
}

/* ---------------------------------------------------------- bot detail --- */
/* Double-click (or Enter on) a bot row or curve card: its curve with the highest and lowest
   equity and the biggest win and loss in the chosen range, from /api/brokers/{id}/detail. */
const detail = { bot: null, range: "all" };
const DLG_W = 760, DLG_H = 260, DLG_PADR = 56;

function tradeReturnPct(t) {
  const cost = t.notional - t.fee - t.pnl;   // pnl = notional − fee − cost (src/brokers/base.py)
  return cost > 0 ? (t.pnl / cost) * 100 : null;
}

function nearestPoint(pts, epoch) {
  let best = pts[0];
  for (const p of pts) if (Math.abs(p[0] - epoch) < Math.abs(best[0] - epoch)) best = p;
  return best;
}

function detailMarks(d, g) {
  const out = [];
  const clampT = (epoch) => Math.min(g.t1, Math.max(g.t0, epoch));   // a raw extreme can sit inside the first or last bucket
  const dd = d.max_drawdown;
  if (dd && dd.pct < 0) {   // shade peak → trough of the max drawdown
    const x0 = g.x(clampT(Date.parse(dd.peak.ts) / 1000)), x1 = g.x(clampT(Date.parse(dd.trough.ts) / 1000));
    out.push(`<rect class="dd-band" x="${x0.toFixed(1)}" y="0" width="${Math.max(1, x1 - x0).toFixed(1)}" height="${g.h - 12}"/>`);
  }
  for (const [pt, kind, label] of [[d.high, "hi", "High"], [d.low, "lo", "Low"]]) {
    if (!pt) continue;
    const e = clampT(Date.parse(pt.ts) / 1000);
    const cx = g.x(e), cy = g.y(pt.equity);
    const ty = kind === "hi" ? Math.max(10, cy - 8) : Math.min(g.h - 14, cy + 16);
    const anchor = cx > (g.w - g.padR) * 0.85 ? "end" : cx < 30 ? "start" : "middle";
    out.push(`<circle class="mk ${kind}" cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="4.5"/>
      <text class="mk-t ${kind}" x="${cx.toFixed(1)}" y="${ty.toFixed(1)}" text-anchor="${anchor}">${label} ${chf(pt.equity, 0)}</text>`);
  }
  for (const [t, kind] of [[d.best_trade, "win"], [d.worst_trade, "loss"]]) {
    if (!t) continue;
    const e = clampT(Date.parse(t.ts) / 1000);
    const cx = g.x(e), cy = g.y(nearestPoint(d.curve, e)[1]);
    const tri = kind === "win" ? `${cx - 5},${cy + 13} ${cx + 5},${cy + 13} ${cx},${cy + 5}` : `${cx - 5},${cy - 13} ${cx + 5},${cy - 13} ${cx},${cy - 5}`;
    out.push(`<polygon class="mk ${kind}" points="${tri}"/>`);
  }
  return out.join("");
}

function statCard(label, cls_, value, unit, lines) {
  return `<div class="dstat ${cls_}"><div class="k">${label}</div><div class="v">${value}<small>${unit}</small></div>${lines.map((l) => `<div class="s">${l}</div>`).join("")}</div>`;
}

function renderDetailStats(d) {
  const start = d.start_balance;
  const point = (pt, label, c) => pt
    ? statCard(label, c, chf(pt.equity), "CHF", [`${pct((pt.equity / start - 1) * 100)} vs. start`, when(pt.ts)])
    : statCard(label, c, "–", "", ["No equity in this range"]);
  const trade = (t, label, c, none) => {
    if (!t) return statCard(label, c, "–", "", [none]);
    const r = tradeReturnPct(t);
    return statCard(label, c, sgn(t.pnl), "CHF", [`<b>${esc(symShort(t.symbol))}</b>${r == null ? "" : ` · ${pct(r)}`} · ${when(t.ts)}`,
      `<span class="why" title="${esc(t.reason)}">${esc(t.reason || "")}</span>`]);
  };
  const dd = d.max_drawdown;
  const drawdown = !dd ? statCard("Max drawdown", "dd", "–", "", ["No equity in this range"])
    : dd.pct === 0 ? statCard("Max drawdown", "dd", pct(0), "", ["Equity never fell below a previous high"])
    : statCard("Max drawdown", "dd", pct(dd.pct), "", [`${sgn(dd.chf)} CHF from ${chf(dd.peak.equity, 0)}`,
      `${when(dd.peak.ts)} → ${when(dd.trough.ts)}`, dd.recovered_at ? `Recovered ${when(dd.recovered_at)}` : "Not recovered yet"]);
  return point(d.high, "Highest point", "hi") + point(d.low, "Lowest point", "lo") + drawdown
    + trade(d.best_trade, "Biggest win", "win", d.closed_trades ? "No winning trade in this range" : "No closed trades in this range")
    + trade(d.worst_trade, "Biggest loss", "loss", d.closed_trades ? "No losing trade in this range" : "No closed trades in this range");
}

async function loadDetail() {
  const dlg = $("#bot-detail"), bid = detail.bot;
  $("#dlg-stats").innerHTML = "";
  $("#dlg-chart").innerHTML = '<div class="empty">Loading…</div>';
  try {
    const r = await fetch(`/api/brokers/${encodeURIComponent(bid)}/detail?range=${detail.range}`);
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
    const d = await r.json();
    if (detail.bot !== bid || !dlg.open) return;   // closed or switched bot while loading
    const pts = d.curve;
    $("#dlg-sub").textContent = `${human(d.strategy)} · ${d.closed_trades} closed trade${d.closed_trades === 1 ? "" : "s"} in range`;
    $("#dlg-stats").innerHTML = renderDetailStats(d);
    if (pts.length < 2) { $("#dlg-chart").innerHTML = '<div class="empty">Not enough history in this range</div>'; return; }
    const g = curveGeom(pts, d.start_balance, DLG_W, DLG_H, DLG_PADR);
    $("#dlg-chart").innerHTML = curveSvg(pts, d.start_balance, g, detailMarks(d, g)) + '<div class="read" aria-live="polite"></div>';
    attachHover($("#dlg-chart"), pts, d.start_balance, g);
  } catch (err) {
    $("#dlg-chart").innerHTML = `<div class="empty">Could not load ${esc(bid)}: ${esc(err.message)}</div>`;
  }
}

function openDetail(botId) {
  const dlg = $("#bot-detail");
  detail.bot = botId;
  detail.range = state.range;
  for (const x of $("#dlg-range").querySelectorAll("button")) x.classList.toggle("on", x.dataset.v === detail.range);
  const b = state.bots.find((x) => x.id === botId);
  $("#dlg-title").textContent = botId;
  $("#dlg-eq").innerHTML = b ? `${chf(b.equity, 0)}<small>CHF</small>` : "";
  $("#dlg-sub").textContent = b ? human(b.strategy) : "";
  if (!dlg.open) dlg.showModal();
  loadDetail();
}

function onOpenable(ev) {
  const el = ev.target.closest(".openable[data-bot]");
  if (!el || (ev.type === "keydown" && (ev.key !== "Enter" || ev.target !== el))) return;
  ev.preventDefault();
  window.getSelection()?.removeAllRanges();   // a double-click also selects a word
  openDetail(el.dataset.bot);
}

for (const box of [$("#bots-body"), $("#curves")]) {
  box.addEventListener("dblclick", onOpenable);
  box.addEventListener("keydown", onOpenable);
}
$("#dlg-range").addEventListener("click", (ev) => {
  const b = ev.target.closest("button");
  if (!b) return;
  for (const x of $("#dlg-range").querySelectorAll("button")) x.classList.toggle("on", x === b);
  detail.range = b.dataset.v;
  loadDetail();
});
$("#dlg-close").addEventListener("click", () => $("#bot-detail").close());
$("#bot-detail").addEventListener("click", (ev) => { if (ev.target === ev.currentTarget) ev.currentTarget.close(); });   // backdrop
$("#bot-detail").addEventListener("close", () => { detail.bot = null; });

async function loadTrades() {
  try {
    const r = await fetch("/api/brokers/trades?limit=25");
    if (!r.ok) throw new Error(r.statusText);
    const { trades } = await r.json();
    $("#trades-body").innerHTML = trades.map((t) => `<tr>
      <td class="l">${when(t.ts)}</td><td class="l">${esc(t.bot_id)}</td>
      <td class="l"><span class="${t.side === "buy" ? "up" : "down"}"><b>${t.side === "buy" ? "Buy" : "Sell"}</b></span> ${Number(t.qty.toPrecision(6))} ${esc(symShort(t.symbol))}</td>
      <td>${t.price_usd.toPrecision(6)}</td><td>${chf(t.notional)}</td><td class="hide-sm">${chf(t.fee)}</td>
      <td>${t.pnl == null ? '<span class="muted">–</span>' : `<span class="${cls(t.pnl)}">${sgn(t.pnl)}</span>`}</td>
      <td class="l hide-md"><div class="why" title="${esc(t.reason)}">${esc(t.reason)}</div></td></tr>`).join("")
      || '<tr><td class="l" colspan="8">No paper trades yet.</td></tr>';
  } catch (err) {
    $("#trades-body").innerHTML = `<tr><td class="l" colspan="8">${esc(err.message)}</td></tr>`;
  }
}

async function loadBots() {
  try {
    const r = await fetch("/api/brokers");
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
    const data = await r.json();
    state.bots = data.bots;
    renderKpis(data.bots);
    renderBots(data.bots);
    const up = data.bots.filter((b) => b.status === "running" || b.status === "idle").length;
    $("#live").className = `live ${up === data.bots.length ? "ok" : "err"}`;
    $("#live-text").textContent = `${up}/${data.bots.length} bots up`;
    $("#updated").textContent = `Updated ${new Date(data.generated).toLocaleTimeString("en-GB")}`;
    if (!state.curvesAt || Date.now() - state.curvesAt > CURVES_MS) { state.curvesAt = Date.now(); loadCurves(); }
    await loadTrades();
  } catch (err) {
    $("#updated").textContent = "Could not load the bots";
    $("#live-text").textContent = "Offline";
    $("#bots-body").innerHTML = `<tr><td class="l" colspan="8">${esc(err.message)}</td></tr>`;
  }
}

$("#range").addEventListener("click", (ev) => {
  const b = ev.target.closest("button");
  if (!b) return;
  for (const x of $("#range").querySelectorAll("button")) x.classList.toggle("on", x === b);
  state.range = b.dataset.v;
  loadCurves();
});

loadBots().then(loadSystem);
setInterval(loadSystem, SYS_MS);
setInterval(() => { if (!document.hidden) loadBots(); }, BOTS_MS);

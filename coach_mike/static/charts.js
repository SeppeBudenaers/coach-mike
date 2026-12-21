/* Training charts: fitness/fatigue, form with zones, weekly load by sport. Plain SVG, drawn at the box's width. */
window.CoachCharts = (() => {
  const NS = "http://www.w3.org/2000/svg";
  const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const SPORTS = [["run", "Run", "var(--s1)"], ["ride", "Ride", "var(--s2)"], ["swim", "Swim", "var(--s3)"], ["strength", "Strength", "var(--s4)"]];
  const sportColor = s => (SPORTS.find(x => x[0] === s) || [0, 0, "var(--ink2)"])[2];
  const sportName = s => (SPORTS.find(x => x[0] === s) || [0, s])[1];
  const fmtDate = (iso, o) => new Date(iso + "T12:00:00").toLocaleDateString(undefined, o || {day: "numeric", month: "short"});
  const hm = m => m >= 60 ? `${Math.floor(m / 60)}h${String(Math.round(m % 60)).padStart(2, "0")}` : `${Math.round(m)} min`;
  const M = {l: 36, r: 12, t: 10, b: 24};

  function el(name, attrs, parent) {
    const e = document.createElementNS(NS, name);
    for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, v);
    if (parent) parent.append(e);
    return e;
  }
  function niceMax(v) {
    if (v <= 0) return 10;
    const p = 10 ** Math.floor(Math.log10(v)), n = v / p;
    return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10) * p;
  }
  function ticks(lo, hi, n = 4) {
    const step = niceMax((hi - lo) / n);
    const out = [];
    for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(Math.round(v * 10) / 10);
    return out;
  }
  function frame(svg) {
    svg.innerHTML = "";
    const w = svg.clientWidth || 600, h = svg.clientHeight || 200;
    svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
    return {w, h, iw: w - M.l - M.r, ih: h - M.t - M.b};
  }
  function xLabels(g, dates, x, h) {
    const n = dates.length, every = Math.max(1, Math.ceil(n / Math.max(2, Math.floor((x(n - 1) - x(0)) / 80))));
    for (let i = 0; i < n; i += every) {
      el("text", {x: x(i), y: h - 6, "text-anchor": i === 0 ? "start" : "middle"}, g).textContent = fmtDate(dates[i]);
    }
  }

  /* ---- shared hover for the two daily charts ---- */
  const tip = () => document.getElementById("tip");
  function showTip(evt, html) {
    const t = tip(); t.innerHTML = html; t.hidden = false;
    const r = t.getBoundingClientRect();
    let x = evt.clientX + 14, y = evt.clientY + 14;
    if (x + r.width > innerWidth - 8) x = evt.clientX - r.width - 14;
    if (y + r.height > innerHeight - 8) y = evt.clientY - r.height - 14;
    t.style.left = x + "px"; t.style.top = y + "px";
  }
  const hideTip = () => { tip().hidden = true; };

  let daily = [], hoverIdx = null;
  const cursors = [];
  function setHover(i, evt) {
    hoverIdx = i;
    cursors.forEach(c => c(i));
    if (i == null) return hideTip();
    const d = daily[i];
    showTip(evt, `<b>${esc(fmtDate(d.date, {weekday: "short", day: "numeric", month: "short", year: "numeric"}))}</b>
      <div class="r"><span><i style="background:var(--s1)"></i>Fitness</span><span>${esc(d.fitness)}</span></div>
      <div class="r"><span><i style="background:var(--s2)"></i>Fatigue</span><span>${esc(d.fatigue)}</span></div>
      <div class="r"><span><i style="background:var(--ink)"></i>Form</span><span>${d.form > 0 ? "+" : ""}${esc(d.form)}</span></div>
      ${d.weight ? `<div class="r"><span>Weight</span><span>${esc(d.weight)} kg</span></div>` : ""}`);
  }
  function hoverLayer(svg, g, x, f) {
    const line = el("line", {y1: M.t, y2: f.h - M.b, stroke: "var(--ink2)", "stroke-width": 1, "stroke-dasharray": "3 3", visibility: "hidden"}, g);
    const hit = el("rect", {x: M.l, y: 0, width: f.iw, height: f.h, fill: "transparent"}, svg);
    const idx = evt => {
      const r = svg.getBoundingClientRect();
      const px = (evt.clientX - r.left) * (f.w / r.width);
      const step = daily.length > 1 ? (x(1) - x(0)) : 1;
      return Math.max(0, Math.min(daily.length - 1, Math.round((px - M.l) / step)));
    };
    hit.addEventListener("pointermove", e => setHover(idx(e), e));
    hit.addEventListener("pointerleave", () => setHover(null));
    return i => {
      if (i == null) return line.setAttribute("visibility", "hidden");
      line.setAttribute("x1", x(i)); line.setAttribute("x2", x(i)); line.setAttribute("visibility", "visible");
    };
  }

  function fitness(svg, data) {
    daily = data;
    const f = frame(svg);
    if (!data.length) { el("text", {x: f.w / 2, y: f.h / 2, "text-anchor": "middle"}, svg).textContent = "No fitness data in this range yet."; return null; }
    const top = niceMax(Math.max(...data.map(d => Math.max(d.fitness, d.fatigue))) * 1.05);
    const x = i => M.l + (data.length > 1 ? i * f.iw / (data.length - 1) : f.iw / 2);
    const y = v => M.t + f.ih - v / top * f.ih;
    const g = el("g", {}, svg);
    for (const t of ticks(0, top)) {
      el("line", {class: t === 0 ? "base" : "grid", x1: M.l, x2: f.w - M.r, y1: y(t), y2: y(t)}, g);
      el("text", {x: M.l - 6, y: y(t) + 4, "text-anchor": "end"}, g).textContent = t;
    }
    xLabels(g, data.map(d => d.date), x, f.h);
    const path = key => data.map((d, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(d[key]).toFixed(1)}`).join("");
    el("path", {d: path("fatigue"), fill: "none", stroke: "var(--s2)", "stroke-width": 2, "stroke-linejoin": "round"}, g);
    el("path", {d: path("fitness"), fill: "none", stroke: "var(--s1)", "stroke-width": 2.5, "stroke-linejoin": "round"}, g);
    const dots = [["fitness", "var(--s1)"], ["fatigue", "var(--s2)"]].map(([k, c]) =>
      [k, el("circle", {r: 5, fill: c, stroke: "var(--card)", "stroke-width": 2, visibility: "hidden"}, g)]);
    const move = hoverLayer(svg, g, x, f);
    cursors.push(i => {
      move(i);
      dots.forEach(([k, c]) => {
        if (i == null) return c.setAttribute("visibility", "hidden");
        c.setAttribute("cx", x(i)); c.setAttribute("cy", y(data[i][k])); c.setAttribute("visibility", "visible");
      });
    });
    return data[data.length - 1];
  }

  const ZONES = [[5, 999, "Fresh", "var(--s1)"], [-10, 5, "Neutral", "var(--ink2)"], [-30, -10, "Building", "var(--good)"], [-999, -30, "Risk", "var(--crit)"]];
  function form(svg, data) {
    const f = frame(svg);
    if (!data.length) return;
    const lo = Math.min(-35, Math.floor(Math.min(...data.map(d => d.form)) / 5) * 5 - 5);
    const hi = Math.max(20, Math.ceil(Math.max(...data.map(d => d.form)) / 5) * 5 + 5);
    const x = i => M.l + (data.length > 1 ? i * f.iw / (data.length - 1) : f.iw / 2);
    const y = v => M.t + (hi - v) / (hi - lo) * f.ih;
    const g = el("g", {}, svg);
    for (const [a, b, name, c] of ZONES) {
      const y1 = y(Math.min(b, hi)), y2 = y(Math.max(a, lo));
      if (y2 <= y1) continue;
      el("rect", {x: M.l, y: y1, width: f.iw, height: y2 - y1, fill: c, opacity: 0.09}, g);
      el("text", {x: f.w - M.r - 4, y: y1 + 14, "text-anchor": "end"}, g).textContent = name;
    }
    let lastY = -99;
    for (const t of [hi - (hi % 10), 5, 0, -10, -30, lo - (lo % 10)].filter((t, i, a) => t > lo && t < hi && a.indexOf(t) === i)) {
      el("line", {class: t === 0 ? "base" : "grid", x1: M.l, x2: f.w - M.r, y1: y(t), y2: y(t)}, g);
      if (y(t) - lastY >= 14) {  // skip a label that would touch the one above
        el("text", {x: M.l - 6, y: y(t) + 4, "text-anchor": "end"}, g).textContent = t > 0 ? "+" + t : t;
        lastY = y(t);
      }
    }
    xLabels(g, data.map(d => d.date), x, f.h);
    el("path", {d: data.map((d, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(d.form).toFixed(1)}`).join(""), fill: "none", stroke: "var(--ink)", "stroke-width": 2, "stroke-linejoin": "round"}, g);
    const dot = el("circle", {r: 5, fill: "var(--ink)", stroke: "var(--card)", "stroke-width": 2, visibility: "hidden"}, g);
    const move = hoverLayer(svg, g, x, f);
    cursors.push(i => {
      move(i);
      if (i == null) return dot.setAttribute("visibility", "hidden");
      dot.setAttribute("cx", x(i)); dot.setAttribute("cy", y(data[i].form)); dot.setAttribute("visibility", "visible");
    });
  }

  function roundedTop(x, y, w, h, r) {
    r = Math.min(r, w / 2, h);
    return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
  }
  function load(svg, weeks, mode) {
    const f = frame(svg);
    const val = (w, s) => (w[mode][s] || 0) / (mode === "minutes" ? 60 : 1);
    const used = SPORTS.filter(([s]) => weeks.some(w => w[mode][s]));
    const totals = weeks.map(w => used.reduce((a, [s]) => a + val(w, s), 0));
    const top = niceMax(Math.max(1, ...totals) * 1.05);
    const n = weeks.length, slot = f.iw / Math.max(1, n), bw = Math.max(4, Math.min(36, slot * 0.62));
    const y = v => M.t + f.ih - v / top * f.ih;
    const g = el("g", {}, svg);
    for (const t of ticks(0, top)) {
      el("line", {class: t === 0 ? "base" : "grid", x1: M.l, x2: f.w - M.r, y1: y(t), y2: y(t)}, g);
      el("text", {x: M.l - 6, y: y(t) + 4, "text-anchor": "end"}, g).textContent = mode === "minutes" ? t + "h" : t;
    }
    const every = Math.max(1, Math.ceil(n / Math.floor(f.iw / 70)));
    weeks.forEach((w, i) => {
      const cx = M.l + slot * (i + 0.5);
      if (i % every === 0) el("text", {x: cx, y: f.h - 6, "text-anchor": "middle"}, g).textContent = fmtDate(w.start);
      let base = 0;
      const segs = used.filter(([s]) => val(w, s) > 0);
      segs.forEach(([s, , c], k) => {
        const v = val(w, s), y0 = y(base), y1 = y(base + v), gap = k ? 2 : 0;  // 2px surface gap between stacked fills
        const h = Math.max(0, y0 - y1 - gap);
        if (k === segs.length - 1) el("path", {d: roundedTop(cx - bw / 2, y1, bw, h, 4), fill: c}, g);
        else el("rect", {x: cx - bw / 2, y: y1, width: bw, height: h, fill: c}, g);
        base += v;
      });
      const hit = el("rect", {x: cx - slot / 2, y: M.t, width: slot, height: f.ih, fill: "transparent"}, g);
      hit.addEventListener("pointermove", e => showTip(e, `<b>Week of ${esc(fmtDate(w.start))}</b>` +
        (segs.length ? segs.map(([s, name, c]) => `<div class="r"><span><i style="background:${c}"></i>${esc(name)}</span><span>${mode === "minutes" ? esc(hm(w.minutes[s])) : Math.round(w.load[s])}</span></div>`).join("") +
          `<div class="r"><span>Total</span><span>${mode === "minutes" ? esc(hm(totals[i] * 60)) : Math.round(totals[i])}</span></div>` : "Rest week")));
      hit.addEventListener("pointerleave", hideTip);
    });
    return used;
  }

  function reset() { cursors.length = 0; hoverIdx = null; }
  return {fitness, form, load, reset, showTip, hideTip, SPORTS, sportColor, sportName, hm, fmtDate};
})();

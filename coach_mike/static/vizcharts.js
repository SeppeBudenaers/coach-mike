/* Small SVG charts with hover: lines over dates or categories, and stacked bars. */
window.VC = (() => {
  const NS = "http://www.w3.org/2000/svg";
  const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const el = (name, attrs, parent) => {
    const e = document.createElementNS(NS, name);
    for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, v);
    if (parent) parent.append(e);
    return e;
  };
  const step = span => { const p = 10 ** Math.floor(Math.log10(span / 4)), n = span / 4 / p; return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p; };
  function tip(evt, html) {
    const t = document.getElementById("tip");
    if (!html) { t.hidden = true; return; }
    t.innerHTML = html; t.hidden = false;
    const r = t.getBoundingClientRect();
    t.style.left = Math.max(4, evt.clientX + 14 + r.width > innerWidth ? evt.clientX - r.width - 14 : evt.clientX + 14) + "px";
    t.style.top = Math.max(4, evt.clientY + 14 + r.height > innerHeight ? evt.clientY - r.height - 14 : evt.clientY + 14) + "px";
  }
  const row = (color, name, value) => `<div class="r"><span><i style="background:${color}"></i>${esc(name)}</span><span>${esc(value)}</span></div>`;

  /* o: {labels, series:[{name,color,values,dots,line:false}], height, yfmt, zero, invert, bands:[[lo,hi]], marks:[{i,label}], tipTitle(i), stacked bars: bars:true} */
  function draw(box, o) {
    const n = o.labels.length, H = o.height || 220;
    const all = o.series.flatMap(s => s.values).filter(v => v != null);
    box.innerHTML = "";
    if (!n || !all.length) { box.innerHTML = `<p class="mute">No data for this yet.</p>`; return; }
    const legend = o.series.filter(s => s.name && s.values.some(v => o.bars ? v : v != null));
    if (legend.length > 1) box.insertAdjacentHTML("beforeend", `<div class="legend">${legend.map(s => `<span style="--c:${s.color}">${esc(s.name)}</span>`).join("")}</div>`);
    const W = box.clientWidth || 600, M = {l: 44, r: 10, t: 14, b: 22}, iw = W - M.l - M.r, ih = H - M.t - M.b;
    const svg = el("svg", {class: "vchart", viewBox: `0 0 ${W} ${H}`, height: H, role: "img"}, null);
    box.append(svg);
    const fmt = o.yfmt || (v => Math.round(v * 100) / 100);
    const totals = o.bars ? o.labels.map((_, i) => o.series.reduce((a, s) => a + (s.values[i] || 0), 0)) : all;
    let hi = Math.max(...totals), lo = o.zero || o.bars ? Math.min(0, ...totals) : Math.min(...all);
    if (o.bands) { hi = Math.max(hi, ...o.bands.map(b => b[1])); lo = Math.min(lo, ...o.bands.map(b => b[0])); }
    if (hi === lo) hi = lo + 1;
    const s = step(hi - lo);
    lo = Math.floor(lo / s) * s; hi = Math.ceil(hi / s) * s;
    const slot = iw / n;
    const x = i => o.bars ? M.l + slot * (i + 0.5) : M.l + (n > 1 ? i * iw / (n - 1) : iw / 2);
    const y = v => o.invert ? M.t + (v - lo) / (hi - lo) * ih : M.t + ih - (v - lo) / (hi - lo) * ih;
    for (const [a, b] of o.bands || []) el("rect", {x: M.l, y: Math.min(y(a), y(b)), width: iw, height: Math.abs(y(a) - y(b)), fill: "var(--good)", opacity: .12}, svg);
    for (let v = lo; v <= hi + s / 2; v += s) {
      el("line", {class: Math.abs(v) < s / 1000 ? "base" : "grid", x1: M.l, x2: W - M.r, y1: y(v), y2: y(v)}, svg);
      el("text", {x: M.l - 6, y: y(v) + 4, "text-anchor": "end"}, svg).textContent = fmt(Math.round(v * 1000) / 1000);
    }
    const every = Math.max(1, Math.ceil(n / Math.max(2, Math.floor(iw / (o.labelWidth || 70)))));
    for (let i = 0; i < n; i += every)
      el("text", {x: x(i), y: H - 6, "text-anchor": !o.bars && i === 0 ? "start" : "middle"}, svg).textContent = o.labels[i];
    for (const m of o.marks || []) {
      el("line", {x1: x(m.i), x2: x(m.i), y1: M.t, y2: M.t + ih, stroke: "var(--ink2)", "stroke-dasharray": "3 4"}, svg);
      el("text", {x: x(m.i) + (m.i > n * .7 ? -4 : 4), y: M.t - 3, "text-anchor": m.i > n * .7 ? "end" : "start"}, svg).textContent = m.label;
    }
    if (o.bars) {
      const bw = Math.max(1, Math.min(34, slot * .66));
      o.labels.forEach((_, i) => {
        let base = 0;
        o.series.forEach(se => {
          const v = se.values[i] || 0;
          if (!v) return;
          el("rect", {x: x(i) - bw / 2, y: y(base + v), width: bw, height: Math.max(1, y(base) - y(base + v) - 1), fill: se.color, rx: 2}, svg);
          base += v;
        });
      });
    } else {
      for (const se of o.series) {
        if (se.line !== false) {
          let d = "", pen = false;
          se.values.forEach((v, i) => { if (v == null) { if (!se.join) pen = false; return; } d += `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`; pen = true; });
          el("path", {d, fill: "none", stroke: se.color, "stroke-width": 2, "stroke-linejoin": "round"}, svg);
        }
        if (se.dots) se.values.forEach((v, i) => { if (v != null) el("circle", {cx: x(i), cy: y(v), r: 4, fill: se.color, stroke: "var(--card)", "stroke-width": 1.5}, svg); });
      }
    }
    const cur = el("line", {y1: M.t, y2: M.t + ih, stroke: "var(--ink2)", visibility: "hidden"}, svg);
    const hit = el("rect", {x: M.l, y: 0, width: iw, height: H, fill: "transparent"}, svg);
    hit.addEventListener("pointermove", e => {
      const r = svg.getBoundingClientRect(), px = (e.clientX - r.left) * W / r.width - M.l;
      const i = Math.max(0, Math.min(n - 1, o.bars ? Math.floor(px / slot) : Math.round(px / (iw / Math.max(1, n - 1)))));
      cur.setAttribute("x1", x(i)); cur.setAttribute("x2", x(i)); cur.setAttribute("visibility", "visible");
      const rows = o.series.map(se => {
        let v = se.values[i];
        if (v == null && se.join) for (let k = i; k >= 0 && v == null; k--) v = se.values[k];
        return v == null || (o.bars && !v) ? "" : row(se.color, se.name || "", (o.tipfmt || fmt)(v));
      }).join("");
      tip(e, `<b>${esc(o.tipTitle ? o.tipTitle(i) : o.labels[i])}</b>${rows || "Nothing"}`);
    });
    hit.addEventListener("pointerleave", () => { cur.setAttribute("visibility", "hidden"); tip(); });
  }
  return {draw, esc, tip};
})();

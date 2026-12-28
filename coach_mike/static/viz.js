{
const $ = id => document.getElementById(id);
const {esc} = VC;
const SPORT = {swim: {l: "Swim", c: "var(--s3)"}, ride: {l: "Bike", c: "var(--s2)"}, run: {l: "Run", c: "var(--s1)"}, strength: {l: "Strength", c: "var(--s4)"}};
const sport = s => SPORT[s] || {l: s[0].toUpperCase() + s.slice(1), c: "var(--ink2)"};
const RACES = {sprint: {l: "Sprint", swim: 750, ride: 20, run: 5, t: 6, hours: "5 to 7"}, olympic: {l: "Olympic", swim: 1500, ride: 40, run: 10, t: 6, hours: "7 to 10"},
  half: {l: "70.3", swim: 1900, ride: 90, run: 21.1, t: 9, hours: "10 to 14"}, full: {l: "Full", swim: 3800, ride: 180, run: 42.2, t: 14, hours: "14 to 20"}};
const ZONE_NAMES = ["Recovery", "Endurance", "Tempo", "Threshold", "VO2 max", "Anaerobic", "Sprint"];
const PROFILE = [["Sprint, 5 s", 5, 10, 25], ["1 minute", 60, 5.5, 11.5], ["5 minutes", 300, 2.3, 7.6], ["FTP", 0, 1.9, 6.4]];
let D = null, page = "", sel = {};
try { sel = JSON.parse(localStorage.getItem("cm-viz") || "{}"); } catch {}
const pref = (k, d) => sel[k] ?? d;
const setPref = (k, v) => { sel[k] = v; try { localStorage.setItem("cm-viz", JSON.stringify(sel)); } catch {} };

/* ---------- helpers ---------- */
async function api(method, url, body) {
  const r = await fetch(url, {method, headers: {"Content-Type": "application/json"}, body: body ? JSON.stringify(body) : undefined});
  const j = await r.json().catch(() => ({error: "Bad response from Coach Mike"}));
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
const day = iso => new Date(iso.slice(0, 10) + "T12:00:00");
const isoOf = d => d.toLocaleDateString("sv-SE");
const addDays = (iso, n) => { const d = day(iso); d.setDate(d.getDate() + n); return isoOf(d); };
const fmtD = (iso, o) => day(iso).toLocaleDateString("en-GB", o || {day: "numeric", month: "short"});
const fmtFull = iso => fmtD(iso, {weekday: "short", day: "numeric", month: "short", year: "numeric"});
const num = (v, d = 0) => v == null ? "–" : v.toLocaleString("en-GB", {maximumFractionDigits: d, minimumFractionDigits: d});
const dur = s => { s = Math.round(s); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60); return h ? `${h}h${String(m).padStart(2, "0")}` : `${m}:${String(s % 60).padStart(2, "0")}`; };
const mmss = s => s == null ? "–" : `${Math.floor(Math.round(s) / 60)}:${String(Math.round(s) % 60).padStart(2, "0")}`;
const dlab = s => s < 60 ? s + " s" : s < 3600 ? s / 60 + " min" : s / 3600 + " h";
const total = (list, f) => list.reduce((a, x) => a + (f(x) || 0), 0);
const median = v => { if (!v.length) return null; const s = [...v].sort((a, b) => a - b); return s[Math.floor(s.length / 2)]; };
const of = s => D.activities.filter(a => a.sport === s);
const since = (list, days) => list.filter(a => a.start.slice(0, 10) > addDays(D.today, -days));
const runPace = a => a.km > 0.2 ? a.seconds / a.km : null;          // s per km
const swimPace = a => a.km > 0.05 ? a.seconds / (a.km * 10) : null;  // s per 100 m
const speed = a => a.seconds && a.km ? a.km / a.seconds * 3600 : null;
const seg = (key, opts, value) => `<div class="seg" data-seg="${key}" role="group">${opts.map(([v, l]) => `<button data-v="${v}" aria-pressed="${String(v) === String(value)}">${l}</button>`).join("")}</div>`;
const RANGES = [[42, "6 weeks"], [91, "3 months"], [365, "1 year"], [9999, "All"]];
const tile = (value, label, note = "") => `<div class="tile"><b>${esc(value)}</b><span>${esc(label)}</span><small>${esc(note)}</small></div>`;
const card = (title, note, id, extra = "") => `<div class="vcard"><h3>${esc(title)}</h3>${note ? `<p class="small mute">${esc(note)}</p>` : ""}${extra}<div class="chartbox" id="${id}"></div></div>`;
const table = (head, rows, empty = "Nothing here yet.") => `<div class="scroll"><table class="stack"><thead><tr>${head.map(h => `<th class="${h[1] || ""}">${h[0]}</th>`).join("")}</tr></thead><tbody>${rows || `<tr><td colspan="${head.length}" class="mute">${empty}</td></tr>`}</tbody></table></div>`;
const draw = (id, o) => VC.draw($(id), o);

/* weeks (Monday) covering the chosen range */
function weeks(days) {
  const first = D.activities.length ? D.activities[0].start.slice(0, 10) : D.today;
  let from = addDays(D.today, -Math.min(days, 3000) + 1);
  if (from < first) from = first;
  let w = addDays(from, -((day(from).getDay() + 6) % 7));
  const out = [];
  for (; w <= D.today; w = addDays(w, 7)) out.push(w);
  return out;
}
const inWeek = (list, w) => { const end = addDays(w, 7); return list.filter(a => a.start >= w && a.start < end); };
function weekly(id, days, series, yfmt, tipfmt) {
  const ws = weeks(days);
  draw(id, {bars: true, labels: ws.map(w => fmtD(w)), tipTitle: i => "Week of " + fmtD(ws[i]), yfmt, tipfmt,
    series: series.map(s => ({name: s.name, color: s.color, values: ws.map(w => s.of(inWeek(s.list, w)))}))});
}
const marksFor = dates => D.markers.map(m => ({i: dates.findIndex(d => d >= m.date), label: m.label})).filter(m => m.i > 0);
function dailySlice(days) {
  const n = D.days.load.length, from = Math.max(0, n - days);
  const dates = D.days.load.slice(from).map((_, i) => addDays(D.days.start, from + i));
  return {dates, labels: dates.map(d => fmtD(d, days > 200 ? {month: "short", year: "2-digit"} : undefined)), cut: a => a.slice(from)};
}
/* weight swings from day to day, so use the average of the 7 days up to a date */
const weighIns = () => Object.entries(D.weights).sort();
const weightAt = iso => { const w = weighIns().filter(([d]) => d <= iso && d > addDays(iso, -7)).map(x => x[1]); return w.length ? Math.round(total(w, x => x) / w.length * 10) / 10 : null; };
const weightNow = () => { const last = weighIns().at(-1); return last ? weightAt(last[0]) : D.numbers.weight_kg; };
const override = k => D.numbers[k] !== D.intervals_numbers[k] ? D.numbers[k] : null;  // filled in under Settings
const ftpNow = () => override("indoor_ftp_w") || override("ftp_w") || [...of("ride")].reverse().find(a => a.ftp)?.ftp || D.numbers.ftp_w;
const bestOf = (list, seconds) => { const i = D.durations.indexOf(seconds); return list.reduce((b, a) => (a.best?.[i] || 0) > b.w ? {w: a.best[i], a} : b, {w: 0, a: null}); };

/* ---------- overview ---------- */
const weightGoal = () => D.goals.find(g => g.type === "body_weight" && g.target_kg)?.target_kg;
function weightText() {
  const last = weighIns().at(-1), goal = weightGoal();
  if (!last) return "No weigh-ins on Intervals.icu yet.";
  const now = weightNow(), before = weightAt(addDays(last[0], -28));
  return esc(`${num(now, 1)} kg on average in the 7 days up to ${fmtD(last[0])}`
    + (before ? `, ${num(Math.abs(now - before), 1)} kg ${now <= before ? "less" : "more"} than 4 weeks earlier` : "")
    + (goal ? `. Goal: ${num(goal, 1)} kg, ${now > goal ? num(now - goal, 1) + " kg to go" : "reached"}.` : "."));
}
function drawWeight(id, range) {
  const seen = weighIns().filter(([d]) => d > addDays(D.today, -range));
  const dates = [];
  if (seen.length) for (let d = seen[0][0]; d <= D.today; d = addDays(d, 1)) dates.push(d);
  const goal = weightGoal();
  draw(id, {labels: dates.map(d => fmtD(d)), tipTitle: i => fmtFull(dates[i]), tipfmt: v => num(v, 1) + " kg",
    series: [{name: "Weigh-in", color: "var(--ink2)", dots: true, line: false, values: dates.map(d => D.weights[d] ?? null)},
      {name: "7-day average", color: "var(--s1)", values: dates.map(weightAt)},
      ...(goal ? [{name: "Goal", color: "var(--s3)", values: dates.map(() => goal)}] : [])]});
}
/* what Coach Mike says about your form */
function coachSays(form, acwr) {
  const last = D.activities.at(-1)?.start.slice(0, 10), idle = last ? Math.round((day(D.today) - day(last)) / 864e5) : 0;
  if (form == null) return ["happy", "Let's build a monster engine.", "A few weeks of training and I can tell you how you're doing."];
  if (idle >= 7) return ["asleep", "It's gone quiet around here.", `Your last session was ${idle} days ago. Start easy: even monsters warm up.`];
  if (form < -30) return ["tired", "Even monsters need sleep.", "You're carrying a lot of fatigue. Rest or ride easy today."];
  if (acwr > 1.5) return ["careful", "Easy, you beast.", "This week is much bigger than your last four. Keep the next few days light."];
  if (form < -10) return ["focus", "Fur's flying. Good.", "You're building fitness. Eat well, sleep well, keep going."];
  if (form <= 5) return ["happy", "Nice and steady.", "Training and rest are in balance. A good day for a solid session."];
  return ["fresh", "You're fresh. Go cause some trouble.", "Your legs are rested: a good time for a race or a hard session."];
}
/* the banner on each sport page, with Coach Mike dressed for it */
function sportSays(s) {
  const last = of(s).at(-1)?.start.slice(0, 10), days = last ? Math.round((day(D.today) - day(last)) / 864e5) : null;
  const ago = days == null ? "" : days === 0 ? "today" : days === 1 ? "yesterday" : `${days} days ago`;
  const lines = {
    swim: ["The pool is still there. Time to go back.", "Technique fades quickly. Get back in this week.", "Good rhythm. Stay long in the water."],
    ride: ["The bike has rested long enough.", "Time for a ride. Start with an easy hour.", "The work is adding up. Keep it consistent."],
    run: ["Start short and easy. Your legs need time to adapt.", "An easy run this week keeps you in it.", "Relaxed shoulders, quick feet. Keep building."]}[s];
  return [days == null || days > 21 ? lines[0] : days > 5 ? lines[1] : lines[2], days == null ? "Nothing here yet." : `Your last ${{swim: "swim", ride: "ride", run: "run"}[s]} was ${ago}.`];
}
const sportBanner = (title, [line, note], art, controls, cls = "") => `<section class="coach sport ${cls}"><div><h1>${title}</h1><p><b>${esc(line)}</b><br>${esc(note)}</p>${controls}</div><div class="mike">${art}</div></section>`;
const ICONS = {swim: '<path d="M2 9q3-4 6 0t6 0 6 0M2 16q3-4 6 0t6 0 6 0"/>', ride: '<circle cx="5.5" cy="15.500" r="4"/><circle cx="17.500" cy="15.500" r="4"/><path d="M5.500 15.500 9 8h6l2.500 7.500M9 8l3 7.500L15 8l-1-3h3M7 8h3"/>',
  run: '<path d="M2 17V8l4 2 3-3 4 6 7 2q2 1 1 4H3q-1 0-1-2zM10 9l-2 2M12 12l-2 2"/>'};
const icon = s => ICONS[s] ? `<svg class="ico" viewBox="0 0 23 23" aria-hidden="true">${ICONS[s]}</svg>` : "";
/* ---------- swim and run share a shape ---------- */
function perSession(id, list, value, name, color, opts) {
  const l = list.filter(a => value(a) != null);
  draw(id, {labels: l.map(a => fmtD(a.start)), tipTitle: i => `${fmtFull(l[i].start)} · ${l[i].name || ""}`, series: [{name, color, values: l.map(value), dots: true}], ...opts});
}
/* ---------- bike ---------- */
function periods() {
  const months = [...new Set(of("ride").filter(a => a.best).map(a => a.start.slice(0, 7)))].reverse();
  return [["42", "Last 6 weeks"], ["91", "Last 3 months"], ["365", "Last year"], ["all", "All time"],
    ...months.map(m => [m, fmtD(m + "-01", {month: "long", year: "numeric"})])];
}
const inPeriod = p => { const r = of("ride"); return p === "all" ? r : p.includes("-") ? r.filter(a => a.start.startsWith(p)) : since(r, +p); };
/* ---------- widgets: every block on Overview, Swim, Bike, Run and Triathlon ----------
   html(id, range) gives the content, draw(id, range) fills its chart afterwards.
   ranged / raced: the widget follows the page's period or race distance. */
const SIZES = [["fifth", "1/5", .2], ["quarter", "1/4", .25], ["third", "1/3", 1 / 3], ["half", "1/2", .5], ["wide", "2/3", 2 / 3], ["full", "Full", 1]];
const SHELVES = {overview: "Overview", swim: "Swim", bike: "Bike", run: "Run", triathlon: "Triathlon"};
const W = {};
const widget = (id, name, size, w) => { W[id] = {name, size, min: "third", ...w}; };
const figure = (id, name, size, get, opts = {}) => widget(id, name, size, {min: "fifth", html: (_, range) => { const [v, label, note] = get(range); return tile(v, label, note); }, ...opts});
const graph = (id, name, size, note, fn, extra) => widget(id, name, size, {ranged: true, html: c => card(name, note, c, extra ? extra() : ""), draw: fn});
const block = (title, body, note = "") => `<div class="vcard"><h3>${title}</h3>${note ? `<p class="small mute">${note}</p>` : ""}${body}</div>`;
const longDate = iso => fmtD(iso, {day: "numeric", month: "short", year: "numeric"});
const inRange = (s, range) => since(of(s), range);
const formNow = () => { const n = D.days.load.length - 1, fit = D.days.fitness[n], fat = D.days.fatigue[n]; return {fit, fat, form: fit == null ? null : Math.round(fit - fat), acwr: D.days.acwr[n]}; };

/* overview */
for (const s of ["swim", "ride", "run"]) widget("overview." + s, sport(s).l + ", last 4 weeks", "third", {min: "quarter", html: () => {
  const all = of(s), now = since(all, 28), before = since(all, 56).filter(a => !now.includes(a));
  const h = total(now, a => a.seconds) / 3600, p = total(before, a => a.seconds) / 3600, km = total(now, a => a.km), last = all.at(-1);
  return `<div class="vcard topline" style="--c:${sport(s).c}"><h3>${icon(s)}${sport(s).l}</h3>
    <div class="big">${num(h, 1)} h</div>
    <p class="small mute">last 4 weeks · ${now.length} session${now.length === 1 ? "" : "s"} · ${s === "swim" ? num(km * 1000) + " m" : num(km) + " km"}<br>
    ${p ? `${h >= p ? "▲" : "▼"} ${num(Math.abs(h - p), 1)} h against the 4 weeks before` : "Nothing in the 4 weeks before"}<br>
    ${last ? `Last one ${fmtD(last.start)}` : "None yet"}</p></div>`;
}});
figure("overview.fitness", "Fitness", "quarter", () => [num(formNow().fit), "Fitness", "42-day training load"]);
figure("overview.fatigue", "Fatigue", "quarter", () => [num(formNow().fat), "Fatigue", "7-day training load"]);
figure("overview.form", "Form", "quarter", () => { const {form} = formNow(); return [form > 0 ? "+" + form : num(form), "Form", form == null ? "" : form < -30 ? "Very tired" : form < -10 ? "Building" : form <= 5 ? "Balanced" : "Fresh"]; });
figure("overview.ratio", "ACWR", "quarter", () => { const {acwr} = formNow(); return [num(acwr, 2), "ACWR", acwr == null ? "Needs 4 weeks" : acwr > 1.5 ? "Big jump: ease off" : acwr > 1.3 ? "Ramping fast" : acwr >= .8 ? "Steady build range" : "Lighter than usual"]; });
figure("overview.week", "This week", "quarter", () => { const l = inWeek(D.activities, addDays(D.today, -((day(D.today).getDay() + 6) % 7))); return [num(total(l, a => a.seconds) / 3600, 1) + " h", "This week", `${l.length} session${l.length === 1 ? "" : "s"} since Monday`]; });
figure("overview.weightnow", "Weight now", "quarter", () => { const kg = weightNow(), goal = weightGoal(); return [kg ? num(kg, 1) + " kg" : "–", "Weight", goal ? `goal ${num(goal, 1)} kg` : "7-day average"]; });
widget("overview.goals", "Goals", "full", {html: () => `<div class="vcard"><div class="head"><h3>Goals</h3><a class="small" href="#goals">What they take</a></div>${goalRows()}</div>`});
graph("overview.hours", "Hours each week", "full", "", (id, range) => weekly(id, range, ["swim", "ride", "run", "strength"].map(s => ({name: sport(s).l, color: sport(s).c, list: of(s), of: l => Math.round(total(l, a => a.seconds) / 360) / 10})), v => v + " h"));
graph("overview.load", "Fitness and fatigue", "half", "All three sports together.", (id, range) => { const d = dailySlice(range);
  draw(id, {labels: d.labels, tipTitle: i => fmtFull(d.dates[i]), zero: true, marks: marksFor(d.dates),
    series: [{name: "Fitness", color: "var(--s1)", values: d.cut(D.days.fitness)}, {name: "Fatigue", color: "var(--s2)", values: d.cut(D.days.fatigue)}]}); });
graph("overview.acwr", "Acute to chronic workload ratio", "half", "Last 7 days against the last 28. Shaded: 0.8 to 1.3.", (id, range) => { const d = dailySlice(range);
  draw(id, {labels: d.labels, tipTitle: i => fmtFull(d.dates[i]), zero: true, bands: [[.8, 1.3]], series: [{name: "ACWR", color: "var(--s1)", values: d.cut(D.days.acwr)}]}); });
widget("overview.weight", "Weight", "full", {ranged: true, html: c => block("Weight", `<div class="chartbox" id="${c}"></div>`, weightText()), draw: drawWeight});
widget("overview.balance", "Sport balance", "half", {html: () => {
  const hours = ["swim", "ride", "run"].map(s => total(inRange(s, 56), a => a.seconds)), sum = hours.reduce((a, b) => a + b, 0) || 1, ideal = [15, 55, 30];
  return block("Sport balance", ["swim", "ride", "run"].map((s, i) => `<div style="--c:${sport(s).c}"><b class="small">${sport(s).l} ${Math.round(hours[i] / sum * 100)}%</b> <span class="small mute">typical ${ideal[i]}%</span><div class="meter"><i style="width:${hours[i] / sum * 100}%"></i></div></div>`).join(""),
    "Share of your training time in the last 8 weeks, next to a common middle-distance mix.");
}});
widget("overview.latest", "Latest activities", "half", {html: () => block("Latest activities", table([["Date"], ["Activity"], ["Time", "n"], ["Load", "n"]], D.activities.slice(-8).reverse().map(a =>
  `<tr data-id="${a.id}"><td>${fmtD(a.start)}</td><td><span class="dot" style="display:inline-block;background:${sport(a.sport).c};margin-right:6px"></span>${esc(a.name || sport(a.sport).l)}</td><td class="n">${dur(a.seconds)}</td><td class="n">${num(a.load)}</td></tr>`).join("")))});

/* swim */
const ranged = {ranged: true};
figure("swim.count", "Number of swims", "fifth", r => [inRange("swim", r).length, "Swims"], ranged);
figure("swim.total", "Swim distance", "fifth", r => [num(total(inRange("swim", r), a => a.km) * 1000) + " m", "Swim distance"], ranged);
figure("swim.time", "Time in the water", "fifth", r => [dur(total(inRange("swim", r), a => a.seconds)), "Time in the water"], ranged);
figure("swim.typical", "Typical swim pace", "fifth", r => [mmss(median(inRange("swim", r).map(swimPace).filter(Boolean))), "Typical swim pace", "per 100 m, rests included"], ranged);
figure("swim.longest", "Longest swim", "fifth", () => [num(Math.max(0, ...of("swim").map(a => a.km * 1000))) + " m", "Longest swim", "all time"]);
graph("swim.weekly", "Metres swum each week", "full", "", (id, r) => weekly(id, r, [{name: "Metres", color: SPORT.swim.c, list: of("swim"), of: x => Math.round(total(x, a => a.km) * 1000)}]));
graph("swim.pace", "Swim pace per 100 m", "half", "Higher is faster.", (id, r) => perSession(id, inRange("swim", r), swimPace, "Pace", SPORT.swim.c, {invert: true, yfmt: mmss}));
graph("swim.each", "Distance per swim", "half", "", (id, r) => perSession(id, inRange("swim", r), a => Math.round(a.km * 1000), "Metres", SPORT.swim.c, {zero: true}));
widget("swim.sessions", "Swim sessions", "full", {ranged: true, html: (_, r) => block("Swim sessions", table([["Date"], ["Swim"], ["Distance", "n"], ["Time", "n"], ["Per 100 m", "n"], ["Heart rate", "n"]], inRange("swim", r).reverse().map(a =>
  `<tr data-id="${a.id}"><td>${fmtD(a.start)}</td><td>${esc(a.name || "Swim")}</td><td class="n">${num(a.km * 1000)} m</td><td class="n">${dur(a.seconds)}</td><td class="n">${mmss(swimPace(a))}</td><td class="n">${num(a.hr)}</td></tr>`).join("")))});

/* run */
figure("run.count", "Number of runs", "fifth", r => [inRange("run", r).length, "Runs"], ranged);
figure("run.total", "Run distance", "fifth", r => [num(total(inRange("run", r), a => a.km), 1) + " km", "Run distance"], ranged);
figure("run.time", "Running time", "fifth", r => [dur(total(inRange("run", r), a => a.seconds)), "Running time"], ranged);
figure("run.typical", "Typical run pace", "fifth", r => [mmss(median(inRange("run", r).map(runPace).filter(Boolean))), "Typical run pace", "per km"], ranged);
figure("run.longest", "Longest run", "fifth", () => [num(Math.max(0, ...of("run").map(a => a.km)), 1) + " km", "Longest run", "all time"]);
graph("run.weekly", "Kilometres run each week", "full", "Build running volume gently: about 10% a week.", (id, r) => weekly(id, r, [{name: "km", color: SPORT.run.c, list: of("run"), of: x => Math.round(total(x, a => a.km) * 10) / 10}]));
graph("run.pace", "Pace per run", "half", "Higher is faster.", (id, r) => perSession(id, inRange("run", r), runPace, "Pace", SPORT.run.c, {invert: true, yfmt: mmss}));
graph("run.beat", "Metres per heartbeat", "half", "Speed for your effort. Rising means you're getting fitter.", (id, r) => perSession(id, inRange("run", r), a => a.hr && runPace(a) ? Math.round(a.km * 1000 / (a.hr * a.seconds / 60) * 100) / 100 : null, "m per beat", SPORT.run.c, {}));
widget("run.best", "Best run efforts", "half", {html: () => block("Best run efforts", table([["Distance"], ["Time", "n"], ["Pace", "n"], ["When"]], [[400, "400 m"], [1000, "1 km"], [5000, "5 km"], [10000, "10 km"], [21097, "Half marathon"], [42195, "Marathon"]].map(([m, name]) => {
  const b = of("run").filter(a => a.run_best?.[m]).sort((x, y) => x.run_best[m] - y.run_best[m])[0];
  return b ? `<tr data-id="${b.id}"><td>${name}</td><td class="n">${dur(b.run_best[m])}</td><td class="n">${mmss(b.run_best[m] / m * 1000)} /km</td><td>${longDate(b.start)}</td></tr>` : "";
}).join(""), "No run files with distance yet."))});
widget("run.sessions", "Run sessions", "half", {ranged: true, html: (_, r) => block("Run sessions", table([["Date"], ["Run"], ["km", "n"], ["Pace", "n"], ["HR", "n"]], inRange("run", r).reverse().map(a =>
  `<tr data-id="${a.id}"><td>${fmtD(a.start)}</td><td>${esc(a.name || "Run")}</td><td class="n">${num(a.km, 1)}</td><td class="n">${mmss(runPace(a))}</td><td class="n">${num(a.hr)}</td></tr>`).join("")))});

/* bike */
const curves = () => { const opts = periods(); return [["c1", "42", "var(--s1)"], ["c2", "91", "var(--s2)"], ["c3", "all", "var(--s3)"]].map(([k, d, c]) => {
  const v = opts.some(o => o[0] === pref(k, d)) ? pref(k, d) : d;
  return {k, v, c, opts, name: opts.find(o => o[0] === v)[1]};
}); };
figure("bike.count", "Number of rides", "fifth", r => [inRange("ride", r).length, "Rides"], ranged);
figure("bike.total", "Ride distance", "fifth", r => [num(total(inRange("ride", r), a => a.km)) + " km", "Ride distance"], ranged);
figure("bike.time", "Riding time", "fifth", r => [dur(total(inRange("ride", r), a => a.seconds)), "Riding time"], ranged);
figure("bike.climb", "Climbing", "fifth", r => [num(total(inRange("ride", r), a => a.climb)) + " m", "Climbing"], ranged);
figure("bike.ftpnow", "FTP now", "fifth", () => { const ftp = ftpNow(), kg = weightNow(); return [ftp ? ftp + " W" : "–", "FTP", ftp && kg ? num(ftp / kg, 2) + " W/kg" : ""]; });
widget("bike.curve", "Power curve", "full", {min: "half", html: c => block("Power curve", `<div class="pick">${curves().map(c => `<select data-pick="${c.k}" style="--c:${c.c}" aria-label="Period">${c.opts.map(([v, n]) => `<option value="${v}" ${v === c.v ? "selected" : ""}>${n}</option>`).join("")}</select>`).join("")}</div>
    <div class="chartbox" id="${c}" style="margin-top:12px"></div>`, "The best power you held for each duration. Compare any three periods."),
  draw: id => { const ds = D.durations;
    draw(id, {height: 300, labels: ds.map(dlab), labelWidth: 56, zero: true, tipTitle: i => dlab(ds[i]), yfmt: v => v, tipfmt: v => v + " W",
      series: curves().map(c => { const l = inPeriod(c.v); return {name: c.name, color: c.c, values: ds.map((_, i) => Math.max(0, ...l.map(a => a.best?.[i] || 0)) || null)}; })}); }});
widget("bike.profile", "Rider profile", "half", {html: () => { const recent = inRange("ride", 91), kg = weightNow();
  return block("Rider profile", PROFILE.map(([name, s, lo, hi]) => {
    const w = s ? bestOf(recent, s).w : ftpNow(), wkg = w && kg ? w / kg : null;
    return `<div style="--c:${SPORT.ride.c}"><b class="small">${name}: ${wkg ? num(wkg, 1) + " W/kg" : "–"}</b> <span class="small mute">${w ? num(w) + " W" : ""}</span>
      <div class="meter"><i style="width:${wkg ? Math.max(2, Math.min(100, (wkg - lo) / (hi - lo) * 100)) : 0}%"></i></div></div>`;
  }).join(""), "Last 3 months, between an untrained rider (empty) and world class (full). Approximate, after Coggan's table."); }});
widget("bike.records", "Power records", "half", {html: () => { const rides = of("ride"), recent = since(rides, 91), kg = weightNow();
  return block("Power records", table([["Duration"], ["Best", "n"], ["W/kg", "n"], ["When"], ["Last 3 months", "n"]], [1, 5, 15, 30, 60, 300, 1200, 3600].map(s => {
    const all = bestOf(rides, s), r = bestOf(recent, s);
    return all.a ? `<tr data-id="${all.a.id}"><td>${dlab(s)}</td><td class="n">${all.w} W</td><td class="n">${kg ? num(all.w / kg, 1) : "–"}</td><td>${longDate(all.a.start)}</td><td class="n">${r.w ? r.w + " W" : "–"}</td></tr>` : "";
  }).join(""), "No rides with power yet.")); }});
graph("bike.ftp", "FTP over time", "half", "What was set at the time, and an estimate from your best 20 minutes of the 90 days before.", (id, r) => {
  const l = inRange("ride", r).filter(a => a.best), dates = l.map(a => a.start.slice(0, 10));
  draw(id, {labels: dates.map(d => fmtD(d)), marks: marksFor(dates), tipTitle: i => fmtFull(dates[i]), tipfmt: v => v + " W",
    series: [{name: "Set FTP", color: "var(--s2)", values: l.map(a => a.ftp_known ? a.ftp : null)}, {name: "Estimate", color: "var(--s1)", values: l.map(a => a.estimate)}]}); });
graph("bike.hr", "Heart rate at the same power", "half", "Lower is fitter. Heat, tiredness and a different trainer move it too.", (id, r) => {
  const l = inRange("ride", r), band = pref("band", "150"), months = [...new Set(l.map(a => a.start.slice(0, 7)))];
  draw(id, {labels: months.map(m => fmtD(m + "-01", {month: "short", year: "2-digit"})), marks: marksFor(months.map(m => m + "-31")), tipfmt: v => v + " bpm",
    series: [{name: "Heart rate", color: "var(--s2)", dots: true, values: months.map(m => {
      const h = l.filter(a => a.start.startsWith(m) && a.hr_at?.[band]).map(a => a.hr_at[band]), secs = total(h, x => x[1]);
      return secs >= 300 ? Math.round(total(h, x => x[0] * x[1]) / secs) : null;
    })}]}); },
  () => `<div class="pick"><select data-pick="band" aria-label="Power band">${[100, 125, 150, 175, 200, 225, 250].map(b => `<option value="${b}" ${String(b) === pref("band", "150") ? "selected" : ""}>${b} to ${b + 25} W</option>`).join("")}</select></div>`);
graph("bike.zones", "Time in power zones each week", "half", "", (id, r) => weekly(id, r, ["var(--s1)", "var(--s3)", "var(--s4)", "var(--s2)"].map((c, i) => ({name: ["Easy (Z1–2)", "Tempo (Z3)", "Threshold (Z4)", "Hard (Z5+)"][i], color: c, list: of("ride"),
  of: x => Math.round(total(x, a => a.zones && total([[0, 1], [2], [3], [4, 5, 6]][i], z => a.zones[z])) / 360) / 10})), v => v + " h"));
graph("bike.drift", "Aerobic drift", "half", "Power per heartbeat lost in the second half of steady rides over 40 minutes. Under 5% is a good sign.", (id, r) =>
  perSession(id, inRange("ride", r), a => a.np / a.power <= 1.1 ? a.drift ?? null : null, "Drift", SPORT.ride.c, {bands: [[0, 5]], yfmt: v => v + "%"}));

/* triathlon: your usual pace over the chosen race distance */
const raceNow = () => RACES[pref("race", "sprint")];
function legs() {
  const r = raceNow(), outside = inRange("ride", 180).filter(a => !a.indoor && a.km > 15);
  const sp = median(inRange("swim", 180).map(swimPace).filter(Boolean)), rp = median(inRange("run", 180).map(runPace).filter(Boolean));
  const kmh = median(outside.map(speed).filter(Boolean)) || median(inRange("ride", 180).map(speed).filter(Boolean));
  return {swim: [r.swim / 1000, sp && r.swim / 100 * sp, sp && mmss(sp) + " per 100 m"], ride: [r.ride, kmh && r.ride / kmh * 3600, kmh && num(kmh, 1) + " km/h"], run: [r.run, rp && r.run * rp, rp && mmss(rp) + " per km"]};
}
for (const s of ["swim", "ride", "run"]) widget("triathlon." + s, sport(s).l + " readiness", "third", {min: "quarter", raced: true, html: () => {
  const [km, t, pace] = legs()[s], longest = Math.max(0, ...inRange(s, 90).map(a => a.km)), share = Math.min(1, longest / km);
  const show = x => s === "swim" ? num(x * 1000) + " m" : num(x, x < 100 ? 1 : 0) + " km";
  return `<div class="vcard topline" style="--c:${sport(s).c}"><h3>${sport(s).l} ${show(km)}</h3><div class="big">${Math.round(share * 100)}%</div>
    <p class="small mute">of the distance in your longest session of the last 90 days (${show(longest)})</p><div class="meter"><i style="width:${share * 100}%"></i></div>
    <p class="small">${t ? `About <b>${dur(t)}</b> at ${pace}` : "No recent sessions to estimate from"}</p></div>`;
}});
const raced = {raced: true};
figure("triathlon.finish", "Estimated finish", "third", () => { const l = Object.values(legs()), all = l.every(x => x[1]), r = raceNow(); return [all ? dur(total(l, x => x[1]) + r.t * 60) : "–", "Estimated finish", all ? `includes ${r.t} min for transitions` : "needs all three sports"]; }, raced);
figure("triathlon.week", "Your usual week", "third", () => [num(total(since(D.activities, 56), a => a.seconds) / 8 / 3600, 1) + " h", "Your week", "average of the last 8 weeks"]);
figure("triathlon.hours", "Common training week", "third", () => [raceNow().hours + " h", "Common training week", `for ${raceNow().l === "Full" ? "a full distance" : raceNow().l === "70.3" ? "a 70.3" : raceNow().l === "Olympic" ? "an Olympic distance" : "a sprint"}`], raced);

/* ---------- the board: your own layout for each page ---------- */
const EXTRA = ["overview.week", "overview.weightnow"];  // not on a page until you add them
const standard = p => Object.keys(W).filter(id => id.startsWith(p + ".") && !EXTRA.includes(id)).map(id => [id, W[id].size]);
const boardOf = p => (D.layout[p] || standard(p)).filter(([id]) => W[id]);
const sizesFor = id => SIZES.slice(SIZES.findIndex(s => s[0] === W[id].min));
let arranging = false, picking = false, undo = [], saving = Promise.resolve();
function setBoard(items, remember = true) {
  if (remember) undo.push(D.layout[page] || null);
  if (items) D.layout[page] = items; else delete D.layout[page];
  const body = {page, items};
  saving = saving.then(() => api("PUT", "/api/layout", body)).catch(e => alertLine("Your layout isn't saved: " + e.message));
  render(true);
}
const move = (id, to) => { const l = boardOf(page), from = l.findIndex(x => x[0] === id), [it] = l.splice(from, 1); l.splice(to > from ? to - 1 : to, 0, it); if (to !== from && to !== from + 1) setBoard(l); };
function frame([id, size], i, n) {
  const w = W[id], body = w.html("w_" + id, pref("range", page === "overview" ? 91 : 365));
  if (!arranging) return `<div class="w ${size}">${body}</div>`;
  return `<div class="w ${size}" data-w="${id}"><div class="wbar"><span class="grip" data-grip title="Drag to move"><i aria-hidden="true">⠿</i>${esc(w.name)}</span>
    <span class="wtools"><button data-shift="-1" aria-label="Move ${esc(w.name)} earlier" ${i ? "" : "disabled"}>←</button><button data-shift="1" aria-label="Move ${esc(w.name)} later" ${i < n - 1 ? "" : "disabled"}>→</button>
    <select data-size aria-label="Width of ${esc(w.name)}">${sizesFor(id).map(([k, l]) => `<option value="${k}" ${k === size ? "selected" : ""}>${l}</option>`).join("")}</select>
    <button data-drop aria-label="Remove ${esc(w.name)}">✕</button></span></div><div class="wbody" inert>${body}</div><span class="stretch" data-stretch title="Drag to make wider or narrower"></span></div>`;
}
function picker(items) {
  const on = new Set(items.map(x => x[0]));
  const groups = Object.entries(SHELVES).sort((a, b) => (b[0] === page) - (a[0] === page)).map(([p, name]) => {
    const free = Object.keys(W).filter(id => id.startsWith(p + ".") && !on.has(id));
    return free.length ? `<h4>${name}</h4><div class="shelf">${free.map(id => `<button data-add="${id}">+ ${esc(W[id].name)}</button>`).join("")}</div>` : "";
  }).join("");
  return `<div class="vcard picker"><h3>Add a widget</h3>${groups || '<p class="mute">Everything is already on this page.</p>'}</div>`;
}
function board(banner) {
  const items = boardOf(page), range = pref("range", page === "overview" ? 91 : 365), has = k => items.some(([id]) => W[id][k]);
  const controls = `<div class="controls">${has("raced") ? seg("race", Object.entries(RACES).map(([k, v]) => [k, v.l]), pref("race", "sprint")) : ""}${has("ranged") ? seg("range", RANGES, range) : ""}${arranging ? "" : '<button class="btn quiet" id="arrange">Edit layout</button>'}</div>`;
  $("view").innerHTML = `${banner(controls)}
    ${arranging ? `<div class="arrange"><b>Editing this page</b><span class="small">Drag a widget by its name to move it. Changes are saved straight away.</span>
      <span class="row"><button class="btn" id="arrangeAdd" aria-expanded="${picking}">${picking ? "Close list" : "Add widget"}</button><button class="btn quiet" id="arrangeUndo" ${undo.length ? "" : "disabled"}>Undo</button><button class="btn quiet" id="arrangeReset" ${D.layout[page] ? "" : "disabled"}>Standard layout</button><button class="btn quiet" id="arrangeDone">Done</button></span></div>${picking ? picker(items) : ""}` : ""}
    <div class="board ${arranging ? "arranging" : ""}">${items.map((x, i) => frame(x, i, items.length)).join("") || `<div class="empty">This page is empty. ${arranging ? "Choose Add widget to fill it." : "Choose Edit layout to add widgets."}</div>`}</div>
    ${has("raced") ? '<p class="small mute" style="margin-top:14px">Race estimates use your usual training pace, not a race plan: expect to be slower on tired legs off the bike.</p>' : ""}`;
  for (const [id] of items) W[id].draw?.("w_" + id, range);
}
function overview() {
  const {form, acwr} = formNow(), [mood, title, text] = coachSays(form, acwr);
  board(controls => `<section class="coach"><div><p class="date">${D.athlete ? esc(D.athlete) + " · " : ""}${fmtFull(D.today)}</p><h1>${title}</h1><p>${text}</p></div><a class="mike" href="#monsters" title="See every Coach Mike">${mascot(mood)}</a></section>
    <div class="head" style="margin-bottom:16px"><h2>Your training</h2>${controls}</div>`);
}
const swim = () => board(c => sportBanner("Swim", sportSays("swim"), mascot.sport("swim"), c));
const bike = () => board(c => sportBanner("Bike", sportSays("ride"), mascot.sport("ride"), c));
const run = () => board(c => sportBanner("Run", sportSays("run"), mascot.sport("run"), c));
const race = () => board(c => sportBanner("Triathlon", ["Three sports. One engine.", "Pick a distance to see how ready you are."], mascot.trio(), c, "trio"));

/* buttons and menus while editing */
function arrangeClick(b) {
  if (b.id === "arrange") { arranging = true; undo = []; return render(true); }
  if (b.id === "arrangeDone") { arranging = picking = false; return render(true); }
  if (b.id === "arrangeAdd") { picking = !picking; return render(true); }
  if (b.id === "arrangeUndo") return setBoard(undo.pop(), false);
  if (b.id === "arrangeReset") return setBoard(null);
  const id = b.closest("[data-w]")?.dataset.w, find = i => document.querySelector(`[data-w="${CSS.escape(i)}"]`);
  if (b.dataset.add) {
    setBoard([...boardOf(page), [b.dataset.add, W[b.dataset.add].size]]);
    find(b.dataset.add).classList.add("new");
    find(b.dataset.add).scrollIntoView({block: "center", behavior: "smooth"});
  }
  if (b.dataset.drop != null) setBoard(boardOf(page).filter(x => x[0] !== id));
  if (b.dataset.shift) {
    const at = boardOf(page).findIndex(x => x[0] === id);
    move(id, b.dataset.shift === "1" ? at + 2 : at - 1);
    const again = find(id).querySelector(`[data-shift="${b.dataset.shift}"]`);
    (again.disabled ? find(id).querySelector("[data-shift]:not(:disabled)") : again)?.focus();
  }
}
const resizeTo = (id, size) => setBoard(boardOf(page).map(x => x[0] === id ? [id, size] : x));

/* dragging, with a mouse, pen or finger: the page only changes when you let go */
$("view").addEventListener("pointerdown", e => {
  const grip = e.target.closest("[data-grip]"), edge = e.target.closest("[data-stretch]");
  if (!grip && !edge || e.button) return;
  e.preventDefault();
  const box = e.target.closest("[data-w]"), id = box.dataset.w, full = box.parentElement.getBoundingClientRect().width;
  let at = {x: e.clientX, y: e.clientY}, target = null, size = null, frameId = 0, ghost = null, moved = false;
  const clear = () => document.querySelectorAll(".before,.after").forEach(n => n.classList.remove("before", "after"));
  const aim = () => {
    if (edge) {
      const want = (at.x - box.getBoundingClientRect().left) / full;
      size = sizesFor(id).reduce((a, b) => Math.abs(b[2] - want) < Math.abs(a[2] - want) ? b : a)[0];
      box.className = `w ${size} sizing`;
      return;
    }
    ghost.style.transform = `translate(${at.x + 12}px,${at.y + 12}px)`;
    clear(); target = null;
    const over = document.elementFromPoint(at.x, at.y)?.closest("[data-w]");
    if (!over || over === box) return;
    const r = over.getBoundingClientRect(), wide = r.width > full * .9;
    target = {id: over.dataset.w, after: wide ? at.y > r.top + r.height / 2 : at.x > r.left + r.width / 2};
    over.classList.add(target.after ? "after" : "before");
  };
  const roll = () => {  // scroll along when you reach the top or bottom of the screen
    const by = at.y < 170 ? -14 : at.y > innerHeight - 70 ? 14 : 0;
    if (by && moved && grip) { scrollBy(0, by); aim(); }
    frameId = requestAnimationFrame(roll);
  };
  const go = ev => {
    at = {x: ev.clientX, y: ev.clientY};
    if (!moved) {
      if (Math.hypot(at.x - e.clientX, at.y - e.clientY) < 5) return;
      moved = true; box.classList.add("dragging");
      if (grip) { ghost = document.createElement("div"); ghost.className = "ghost"; ghost.textContent = W[id].name; document.body.append(ghost); }
    }
    aim();
  };
  const stop = keep => {
    cancelAnimationFrame(frameId); ghost?.remove(); clear(); box.classList.remove("dragging", "sizing");
    removeEventListener("pointermove", go); removeEventListener("pointerup", up); removeEventListener("pointercancel", off); removeEventListener("keydown", esc_);
    if (keep && moved && edge && size) resizeTo(id, size);
    else if (keep && target) move(id, boardOf(page).findIndex(x => x[0] === target.id) + (target.after ? 1 : 0));
    else if (moved) render(true);
  };
  const up = () => stop(true), off = () => stop(false), esc_ = ev => { if (ev.key === "Escape") stop(false); };
  addEventListener("pointermove", go); addEventListener("pointerup", up); addEventListener("pointercancel", off); addEventListener("keydown", esc_);
  frameId = requestAnimationFrame(roll);
});

/* ---------- activities ---------- */
function log() {
  const f = pref("filter", "all"), list = D.activities.filter(a => f === "all" || a.sport === f).reverse();
  $("view").innerHTML = `<div class="head"><h1>Activities</h1>${seg("filter", [["all", "All"], ["swim", "Swim"], ["ride", "Bike"], ["run", "Run"]], f)}</div>
    <div class="vcard">${table([["Date"], ["Activity"], ["Sport"], ["Time", "n"], ["km", "n"], ["Power", "n"], ["HR", "n"], ["Load", "n"]], list.map(a =>
      `<tr data-id="${a.id}"><td>${fmtD(a.start, {day: "numeric", month: "short", year: "2-digit"})}</td><td>${esc(a.name || (a.indoor ? "Indoor " : "") + sport(a.sport).l)}</td><td>${sport(a.sport).l}</td><td class="n">${dur(a.seconds)}</td><td class="n">${a.km ? num(a.km, 1) : "–"}</td><td class="n">${a.power ? a.power + " W" : "–"}</td><td class="n">${num(a.hr)}</td><td class="n">${num(a.load)}</td></tr>`).join(""))}</div>`;
}
async function detail(id) {
  const s = D.activities.find(a => a.id === id);
  if (!s) return log();
  let a = s;
  if (!id.startsWith("iv-")) { try { const file = await api("GET", "/api/activity?id=" + encodeURIComponent(id)); a = {...file, ...s, trace: file.trace}; } catch (e) { a = s; } }
  if (location.hash !== "#log/" + id) return;
  const t = a.trace || {}, pace = a.sport === "run" ? runPace(a) : a.sport === "swim" ? swimPace(a) : null;
  const tiles = [[dur(a.seconds), "Time"], a.km && [a.sport === "swim" ? num(a.km * 1000) + " m" : num(a.km, 2) + " km", "Distance"],
    pace && [mmss(pace), a.sport === "swim" ? "per 100 m" : "per km"], a.sport === "ride" && speed(a) && [num(speed(a), 1) + " km/h", "Speed"],
    a.power && [a.power + " W", "Average power"], a.np && [a.np + " W", "Normalised power"], a.hr && [num(a.hr), "Average heart rate"], a.max_hr && [a.max_hr, "Max heart rate"],
    a.cadence && [a.cadence, "Cadence"], a.climb && [num(a.climb) + " m", "Climbing"], a.kj && [num(a.kj) + " kJ", "Work"], [num(a.load), "Load"],
    a.drift != null && [a.drift + "%", "Aerobic drift"]].filter(Boolean);
  const traces = [["power", "Power", "var(--s2)", "W"], ["hr", "Heart rate", "var(--s2)", "bpm"], ["cadence", "Cadence", "var(--s1)", "rpm"], ["altitude", "Altitude", "var(--s3)", "m"]]
    .filter(([k]) => t[k]?.some(v => v != null));
  const zones = a.zones ? a.zones.map((z, i) => `<div style="--c:${SPORT.ride.c}"><b class="small">Z${i + 1} ${ZONE_NAMES[i]}</b> <span class="small mute">${dur(z)}</span><div class="meter"><i style="width:${z / (total(a.zones, x => x) || 1) * 100}%"></i></div></div>`).join("") : "";
  const efforts = a.best ? [5, 30, 60, 300, 1200, 3600].map(x => { const w = a.best[D.durations.indexOf(x)]; return w ? `<tr><td>${dlab(x)}</td><td class="n">${w} W</td><td class="n">${Math.round(w / (bestOf(of("ride"), x).w || w) * 100)}%</td></tr>` : ""; }).join("") : "";
  $("view").innerHTML = `<p><a href="#log">← All activities</a></p><h1>${esc(a.name || sport(a.sport).l)}</h1><p class="mute">${fmtFull(a.start)} at ${esc(a.start.slice(11, 16))} · ${sport(a.sport).l}${a.indoor ? " · indoor" : ""}</p>
    <div class="tiles">${tiles.map(([v, label]) => tile(v, label)).join("")}</div>
    ${traces.map(([k, name]) => card(name, "", "t_" + k)).join("") || `<div class="vcard"><p class="mute">Only a summary is available for this activity, so there's no second-by-second chart.</p></div>`}
    <div class="cols">${zones ? `<div class="vcard"><h3>Power zones</h3><p class="small mute">At an FTP of ${a.ftp} W.</p>${zones}</div>` : ""}
    ${efforts ? `<div class="vcard"><h3>Best efforts</h3>${table([["Duration"], ["Power", "n"], ["Of your record", "n"]], efforts)}</div>` : ""}</div>`;
  for (const [k, name, color, unit] of traces)
    draw("t_" + k, {height: 170, labels: t[k].map((_, i) => dur(i * (a.step || 5))), labelWidth: 60, tipfmt: v => Math.round(v) + " " + unit, series: [{name, color, values: t[k]}]});
}

/* ---------- settings ---------- */
const SECTIONS = {user: "You", connections: "Connections", discord: "Discord", equipment: "Equipment", files: "Activity files"};
const NUMBERS = [["height_cm", "Height", "cm"], ["ftp_w", "Cycling FTP", "W"], ["indoor_ftp_w", "Indoor FTP (Zwift)", "W"], ["lthr_bpm", "Threshold heart rate", "bpm"],
  ["max_hr_bpm", "Max heart rate", "bpm"], ["resting_hr_bpm", "Resting heart rate", "bpm"], ["run_threshold_pace", "Run threshold pace", "min/km"], ["swim_threshold_pace", "Swim threshold pace", "min/100 m"]];
let P = null, CONN = null, editing = null;  // profile, connections, goal being edited (index, or "new")

function field(id, label, value, {type = "text", hint = "", placeholder = "", attrs = ""} = {}) {
  return `<label class="field" for="${id}">${esc(label)}${hint ? ` <small>${esc(hint)}</small>` : ""}<input type="${type}" id="${id}" value="${esc(value ?? "")}" placeholder="${esc(placeholder)}" ${attrs}></label>`;
}
const options = (list, now) => Object.entries(list).map(([v, l]) => `<option value="${esc(v)}" ${v === (now || "") ? "selected" : ""}>${esc(l)}</option>`).join("");
const status = (on, yes, no) => `<span class="status ${on ? "on" : "off"}">${esc(on ? yes : no)}</span>`;

const SETTINGS = {
  user() {
    const a = P.athlete, last = weighIns().at(-1);
    return `<div class="card"><div class="head"><h3>About you</h3><span class="small mute" id="saved" role="status"></span></div>
        <div class="grid2">${field("u_name", "Name", a.name, {attrs: 'autocomplete="given-name"'})}${field("u_birth_year", "Birth year", a.birth_year, {type: "number", hint: "Optional", attrs: 'min="1920" max="2020"'})}</div></div>
      <div class="card"><h3>Weight</h3><p class="mute" style="margin:0">${last ? `${num(last[1], 1)} kg on ${fmtD(last[0])}, from Intervals.icu. It updates when your scale syncs.` : "No weigh-ins on Intervals.icu yet. Fill it in here for now."}</p>
        ${last ? "" : `<div class="grid2">${field("u_weight_kg", "Weight (kg)", a.weight_kg, {type: "number", attrs: 'step="0.1" min="0"'})}</div>`}</div>
      <div class="card"><h3>Zwift racing</h3><p class="mute">Zwift doesn't share this with other apps, so update it after a race. It's on <a href="https://zwift.com/racing/me" target="_blank" rel="noopener">your Zwift racing profile</a>.</p>
        <div class="grid2">${field("u_zwift_score", "Racing Score", a.zwift_score, {type: "number", attrs: 'min="0" max="1000" step="1"'})}</div></div>
      <div class="card"><h3>Your numbers</h3><p class="mute">These come from Intervals.icu. Fill one in only to override it, and clear it to go back.</p>
        <div class="grid2">${NUMBERS.map(([k, label, unit]) => { const iv = D.intervals_numbers[k];
          return field("u_" + k, `${label} (${unit})`, a[k], {type: k.endsWith("pace") ? "text" : "number", hint: iv != null ? `Intervals.icu: ${iv}` : "Not set in Intervals.icu", placeholder: iv ?? "", attrs: k.endsWith("pace") ? "" : 'min="0" step="any"'}); }).join("")}</div></div>`;
  },
  connections() {
    const iv = CONN.intervals, cl = CONN.claude;
    return `<div class="card"><div class="head"><h3>Intervals.icu</h3>${status(iv.key_set, "Key saved " + (iv.key_hint || ""), "Not connected")}</div>
        <p class="mute">Brings in your activities, weight and FTP. Find your key on intervals.icu under Settings → Developer Settings. The dashboard only reads from it.</p>
        <div class="grid2">${field("ivKey", "API key", "", {type: "password", placeholder: iv.key_set ? "Paste a new key to replace it" : "Paste your key", attrs: 'autocomplete="off"'})}${field("ivAthlete", "Athlete ID", iv.athlete_id, {hint: "0 means the owner of the key"})}</div>
        <div class="row" style="margin-top:14px">${iv.key_set ? `<button class="btn" id="syncBtn">Sync now</button><button class="btn quiet" data-test="intervals">Test connection</button><button class="btn danger" data-clear="intervals">Remove key</button>` : ""}</div>
        <p class="small mute" style="margin:12px 0 0">${D.synced_at ? `Last sync ${fmtFull(D.synced_at)} at ${D.synced_at.slice(11, 16)}. ` : ""}It syncs when the app starts and every 15 minutes.</p></div>
      <div class="card"><div class="head"><h3>Claude</h3>${status(cl.key_set || CONN.claude_code, cl.key_set ? "Key saved " + (cl.key_hint || "") : "Claude Code found", "Not connected")}</div>
        <p class="mute">Not used by the dashboard. It's for <a href="#settings/discord">Coach Mike on Discord</a>, when you want to really talk with him. He can use Claude Code with your subscription, or an API key from platform.claude.com, which is billed separately.</p>
        <div class="grid2">${field("clKey", "API key", "", {type: "password", hint: "Optional", placeholder: "sk-ant-…", attrs: 'autocomplete="off"'})}</div>
        ${cl.key_set ? `<div class="row" style="margin-top:14px"><button class="btn quiet" data-test="claude">Test connection</button><button class="btn danger" data-clear="claude">Remove key</button></div>` : ""}</div>
      <div class="card"><h3>Zwift, Strava and your scale</h3><p class="mute" style="margin:0">These connect to Intervals.icu, not to the dashboard. Zwift rides and weight then arrive here by themselves. Activities that come through Strava don't, because Strava doesn't allow it: import those under <a href="#settings/files">Activity files</a>.</p></div>
      <p class="small mute">Keys are stored only on this computer and are never shown in full.</p>`;
  },
  discord() {
    const d = CONN.discord, ok = d?.state === "online";
    if (!d) return `<div class="card"><h3>Coach Mike on Discord</h3><p class="mute">Restart Coach Mike to use this.</p></div>`;
    const step = (n, text) => `<li class="${n}">${text}</li>`;
    const engines = {rules: "Fixed answers: no AI, free", claude_code: "Claude Code: uses your Claude subscription", api: "Claude API key: pay per use"};
    const can = {rules: true, claude_code: CONN.claude_code, api: CONN.claude.key_set};
    const dead = D.demo ? `<p class="mute">Connect Intervals.icu or import your files first. Coach Mike doesn't send reviews of made-up training.</p>` : "";
    const add = d.invite && `<a href="${esc(d.invite)}" target="_blank" rel="noopener">Add him to a Discord server</a> you're in. A new one with only you in it is fine.`;
    const send = d.code && `In that server, click his name, choose <b>Message</b>, and send him this code: <b class="code">${esc(d.code)}</b> <button class="btn quiet" data-copy="${esc(d.code)}">Copy</button>`;
    const sharedBot = `${d.linked ? "" : `<ol class="steps">${step("", add || "Add him to a Discord server you're in. The link shows up here in a moment.")}${step("", send || "Send him the code that shows up here.")}</ol>`}
        <div class="row" style="margin-top:14px"><button class="btn danger" data-dc="disconnect">Disconnect</button></div>`;
    const ownBot = `${d.linked ? "" : `<ol class="steps">
          ${step(d.key_set ? "done" : "", `Open the <a href="https://discord.com/developers/applications" target="_blank" rel="noopener">Discord Developer Portal</a>, press <b>New Application</b> and call it Coach Mike.`)}
          ${step(d.key_set ? "done" : "", "Go to <b>Bot</b>, press <b>Reset Token</b>, copy the long code it shows and paste it here. It's not the Application ID. You don't need any of the switches on that page.")}
          ${step("", add || "Add him to a Discord server you're in. The link shows up here when the token works.")}
          ${step("", send || "Send him the code that shows up here.")}</ol>`}
        <div class="grid2">${field("dcKey", "Bot token", "", {type: "password", hint: d.key_set ? "Saved " + (d.key_hint || "") : "", placeholder: d.key_set ? "Paste a new token to replace it" : "Paste the token", attrs: 'autocomplete="off"'})}</div>
        ${d.key_set ? `<div class="row" style="margin-top:14px">${d.linked ? `<button class="btn quiet" data-unlink="1">Link someone else</button>` : ""}<button class="btn danger" data-clear="discord">Remove token</button></div>` : ""}`;
    return `<div class="card" id="discordCard"><div class="head"><h3>Coach Mike on Discord</h3>${status(ok && d.linked, d.linked === "you" ? "Connected" : "Chatting with " + d.linked, {connecting: "Connecting…", error: "Not working", online: "Waiting for your code"}[d.state] || "Not connected")}</div>
        <p class="mute">You get a review after every session. Text him a goal and he makes it measurable. It's a private chat: he only answers you.</p>${dead}
        ${d.error ? `<p class="small" role="alert"><b>${esc(d.error)}</b></p>` : ""}
        ${d.shared ? sharedBot : d.can_share && !d.key_set ? `<button class="btn" data-dc="connect">Connect Discord</button>
          <p class="small mute" style="margin:12px 0 0">Your training stays here. Messages go through the Coach Mike server, which passes them on and doesn't keep them. <a href="${esc(d.shared_url)}/privacy" target="_blank" rel="noopener">What it does with your data</a></p>
          <details style="margin-top:14px"><summary>Use a bot of your own instead</summary>${ownBot}</details>` : ownBot}</div>
      <div class="card"><h3>What he sends by himself</h3>
        ${[["reviews", "A review after every session", "Within 15 minutes of it arriving on Intervals.icu"], ["weekly", "A recap of your week", "Sunday evening"],
           ["checkins", "A check-in when you could use a hand", "After 5 days without training, or when your load jumps"]].map(([k, l, h]) =>
          `<label class="tick"><input type="checkbox" data-discord="${k}" ${d[k] ? "checked" : ""}><span>${l} <small class="mute">${h}</small></span></label>`).join("")}</div>
      <div class="card"><h3>Who writes the answers</h3><p class="mute">With fixed answers you get reviews, goals, recaps and answers to common questions. To really talk with him, pick Claude: your training summary, goals and messages are then sent to Claude.</p>
        <label class="field" for="dcEngine">Coach<select id="dcEngine">${Object.entries(engines).map(([k, l]) => `<option value="${k}" ${k === (d.ai ? CONN.engine : "rules") ? "selected" : ""} ${can[k] ? "" : "disabled"}>${l}${can[k] ? "" : " (not set up)"}</option>`).join("")}</select></label>
        <p class="small mute" style="margin:12px 0 0">What you write and what he answers goes through Discord, like any other chat there.</p></div>`;
  },
  equipment() {
    return `<div class="card"><h3>Equipment changes</h3><p class="mute">Marked on the charts, so a new trainer or power meter isn't mistaken for a change in fitness.</p>
      ${table([["Date"], ["What changed"], [""]], D.markers.map((m, i) => `<tr><td>${fmtFull(m.date)}</td><td>${esc(m.label)}</td><td><button class="btn quiet" data-unmark="${i}">Remove</button></td></tr>`).join(""), "None yet.")}
      <div class="controls" style="margin:14px 0 0">${field("mDate", "Date", "", {type: "date"})}${field("mLabel", "What changed", "", {placeholder: "New trainer", attrs: 'maxlength="40"'})}<button class="btn" id="mAdd">Add</button></div></div>`;
  },
  files() {
    const counts = ["swim", "ride", "run"].map(s => `${of(s).length} ${sport(s).l.toLowerCase()}`).join(", ");
    return `<div class="card"><h3>Import files</h3><p class="mute">Paste the path of a FIT file, a folder, or an export zip from Intervals.icu, Zwift or Garmin. Duplicates are skipped. Use this for runs and outdoor rides that reach Intervals.icu through Strava.</p>
        ${field("path", "Path", "", {placeholder: "C:\\Users\\you\\Downloads\\export.zip"})}
        <div class="row" style="margin-top:12px"><button class="btn" id="importBtn">Import</button></div></div>
      <div class="card"><h3>Your library</h3><p class="mute" style="margin:0">${D.activities.length} activities: ${counts}. Everything stays on this computer, in the <code>data</code> folder.</p></div>
      <div class="card"><h3>How training load is worked out</h3><p class="mute" style="margin:0">Intervals.icu's number when it has one. Otherwise from power, then heart rate, and with neither, a moderate effort for the time you trained. So runs without a heart rate monitor still count, but roughly.</p></div>`;
  },
};
async function loadProfile() {
  if (P && CONN) return true;
  const at = location.hash;
  try { [P, CONN] = await Promise.all([api("GET", "/api/profile").then(r => r.profile), api("GET", "/api/settings")]); }
  catch (e) { alertLine(e.message); return false; }
  return location.hash === at;  // false when you've moved on to another page
}
async function goals() {
  if (!(P && CONN) && !await loadProfile()) return;
  $("view").innerHTML = `<div class="head"><h1>Goals</h1>${editing == null ? '<button class="btn" data-goal="new">Add a goal</button>' : ""}</div>
    <p class="mute" style="max-width:62ch;margin:8px 0 16px">What each goal takes is worked out from your weight, FTP and training, so it changes when they do.</p>
    ${editing == null ? "" : goalForm()}${D.goals.map((g, i) => i === editing ? "" : goalCard(g, i)).join("") || '<div class="empty"><div class="mike">${mascot("focus")}</div>No goals yet. Even a monster needs something to chase.</div>'}`;
  if (editing != null) preview();
}
async function settings() {
  const part = SECTIONS[location.hash.split("/")[1]] ? location.hash.split("/")[1] : "user";
  if (!(P && CONN) && !await loadProfile()) return;
  $("view").innerHTML = `<h1>Settings</h1><div class="subnav">${Object.entries(SECTIONS).map(([k, l]) => `<a href="#settings/${k}" aria-current="${k === part}">${l}</a>`).join("")}</div>${SETTINGS[part]()}`;
}
/* change: from the profile as it is now to the new one. Coach Mike can change goals from Discord too, so never save an old copy. */
async function saveProfile(change) {
  const r = await api("PUT", "/api/profile", change((await api("GET", "/api/profile")).profile));
  P = (await api("GET", "/api/profile")).profile;
  D = await api("GET", "/api/library");
  if (r.warnings?.length) alertLine(r.warnings.join(" "));
}
async function saveUser(input) {
  const key = input.id.slice(2), text = input.value.trim(), note = $("saved");
  let value = text || null;
  if (key === "name") value = text;
  else if (value && !key.endsWith("pace")) value = key.endsWith("_kg") ? +text : Math.round(+text);
  note.textContent = "Saving…";
  try { await saveProfile(p => ({...p, athlete: {...p.athlete, [key]: value}})); note.textContent = "Saved ✓"; $("banner").hidden = true; }
  catch (e) { note.textContent = "Not saved"; alertLine("Not saved: " + e.message.replace(/^[\w.]+: (Value error, )?/, "")); }
}
/* While Discord is being set up, show each step as soon as it's done. */
setInterval(async () => {
  if (location.hash !== "#settings/discord" || !(CONN?.discord?.key_set || CONN?.discord?.shared) || CONN.discord.linked && CONN.discord.state === "online" || $("dcKey")?.value || document.hidden) return;
  const now = await api("GET", "/api/discord").catch(() => null);
  if (now && CONN && JSON.stringify(now) !== JSON.stringify(CONN.discord)) { CONN.discord = now; render(true); }
}, 2500);
async function saveConnection(body, message) {
  try { CONN = await api("PUT", "/api/settings", body); P = null; await load(); alertLine(message); }
  catch (e) { alertLine(e.message); }
}
async function saveGoal() {
  const g = {...draft}, menu = D.goal_menu.kinds[g.kind];
  if (g.kind === "free" || !menu) { delete g.kind; g.type = "free"; if (!g.title?.trim()) throw new Error("Give the goal a name."); }
  if (g.date === "day") delete g.date;
  if (g.kind === "weight" && !g.current_kg) g.current_kg = weightNow();
  for (const k of Object.keys(g)) if (g[k] == null || g[k] === "") delete g[k];
  g.title ||= menu.label;
  await saveProfile(p => {
    const at = p.goals.findIndex(x => x.id === g.id);
    if (at >= 0) return {...p, goals: p.goals.with(at, g)};
    const base = (g.kind || g.title.toLowerCase()).replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 30) || "goal";
    g.id = base;
    for (let n = 2; p.goals.some(x => x.id === g.id); n++) g.id = `${base}-${n}`;
    return {...p, goals: [...p.goals, g]};
  });
  editing = null;
}

/* ---------- goals: cards, form and live preview ---------- */
let draft = {}, asked = 0;
const goalState = g => {
  const i = g.info;
  if (!g.kind) return "";
  if (i.missing.length) return `<span class="status off">Fill in ${esc(i.missing.join(" and "))}</span>`;
  if (i.progress == null) return '<span class="status off">Not measured yet</span>';
  return i.progress >= 1 ? `<span class="status on">${i.estimate ? "You look ready" : "Reached"}</span>` : `<b>${Math.floor(i.progress * 100)}%</b>`;
};
const goalColor = g => `--c:${g.kind && SPORT[g.sport] ? SPORT[g.sport].c : "var(--s4)"}`;
const goalMeter = g => g.info.progress == null ? "" : `<div class="meter" style="${goalColor(g)}"><i style="width:${Math.max(1.5, g.info.progress * 100)}%"></i></div>`;
const facts = (title, rows) => rows.length ? `<div><h4>${title}</h4><dl class="facts">${rows.map(([l, v, n]) => `<div><dt>${esc(l)}</dt><dd><b>${esc(v)}</b>${n ? `<small>${esc(n)}</small>` : ""}</dd></div>`).join("")}</dl></div>` : "";
const goalFacts = i => `${i.needs.length || i.now.length ? `<div class="cols goalfacts">${facts("What it takes", i.needs)}${facts("Where you are", i.now)}</div>` : ""}${i.note ? `<p class="small mute" style="margin:10px 0 0">${esc(i.note)}</p>` : ""}`;
function goalCard(g, i) {
  const kind = D.goal_menu.kinds[g.kind], group = kind ? D.goal_menu.groups[kind.group] : "Your own words";
  return `<div class="card"><div class="head"><div><h3>${esc(g.title)}</h3><p class="small mute" style="margin:0">${esc([group, "priority " + g.priority, whenLabel(g.date)].filter(Boolean).join(" · "))}</p></div>${goalState(g)}</div>
    ${goalMeter(g)}${goalFacts(g.info)}
    <div class="row" style="margin-top:14px"><button class="btn quiet" data-goal="${i}">Edit</button><button class="btn danger" data-goaldel="${i}">Delete</button></div></div>`;
}
const goalRows = () => D.goals.map(g => `<div class="goalrow"><div class="head"><b>${esc(g.title)}</b><span class="small">${goalState(g)}</span></div>${goalMeter(g)}</div>`).join("") || '<p class="mute">No goals yet.</p>';

/* when: seasons to pick from, or an exact day */
const SEASONS = {spring: "Spring", summer: "Summer", autumn: "Autumn", winter: "Winter"};
const isDay = d => /^\d{4}-\d\d-\d\d$/.test(d || "");
function whenLabel(d) {
  if (!d) return "";
  if (isDay(d)) return fmtD(d, {day: "numeric", month: "short", year: "numeric"});
  const [y, s] = d.split(" ");
  return SEASONS[s] ? `${SEASONS[s]} ${y}` : d;
}
function whenOptions(now) {
  const y = day(D.today).getFullYear(), month = day(D.today).getMonth(), out = {"": "No date"};
  for (let i = 0; i < 3; i++) Object.keys(SEASONS).forEach((s, k) => { if (i || month < [5, 8, 11, 12][k]) out[`${y + i} ${s}`] = whenLabel(`${y + i} ${s}`); });
  if (now && !isDay(now) && !out[now]) out[now] = now;
  out.day = "On a set day…";
  return options(out, isDay(now) ? "day" : now);
}
const kindsOf = group => Object.fromEntries(Object.entries(D.goal_menu.kinds).filter(([, k]) => k.group === group).map(([k, v]) => [k, v.label]));
const pick = (id, label, opts) => `<label class="field" for="${id}">${esc(label)}<select id="${id}">${opts}</select></label>`;
function goalInput(f) {
  const v = draft[f.key], id = "gf_" + f.key;
  if (f.type === "select") return pick(id, f.label, options(f.options, v ?? f.default));
  if (f.type === "time") {
    const parts = v == null ? ["", "", ""] : [Math.floor(v / 3600), Math.floor(v % 3600 / 60), v % 60];
    if (!f.hours && v != null) { parts[1] += parts[0] * 60; }
    const box = (i, l, max) => `<label><input type="number" min="0" max="${max}" id="${id}_${i}" value="${parts[i]}" aria-label="${esc(f.label)}, ${l}"><small>${l}</small></label>`;
    return `<fieldset class="field time"><legend>${esc(f.label)}</legend><div>${f.hours ? box(0, "hours", 20) : ""}${box(1, "min", 59)}${box(2, "sec", 59)}</div></fieldset>`;
  }
  const unit = f.key === "value" ? (draft.unit === "w" ? "W" : "W/kg") : f.unit;
  return field(id, f.label + (unit ? ` (${unit})` : ""), v, {type: "number", attrs: `min="${f.min}" max="${f.max}" step="${f.key === "value" && draft.unit === "w" ? 1 : f.step}"`});
}
function goalForm() {
  const menu = D.goal_menu, kind = menu.kinds[draft.kind], group = kind ? kind.group : "other";
  return `<div class="card" id="goalForm"><h3>${editing === "new" ? "New goal" : "Edit goal"}</h3>
    <div class="grid2">${pick("g_group", "Sport", options(menu.groups, group))}${kind ? pick("g_kind", "Goal", options(kindsOf(group), draft.kind)) : field("g_title", "Goal", draft.title, {placeholder: "In your own words"})}
      ${kind ? kind.fields.map(goalInput).join("") : ""}
      ${pick("g_priority", "Priority", options({A: "A, most important", B: "B", C: "C"}, draft.priority))}
      ${pick("g_when", "When", whenOptions(draft.date))}${isDay(draft.date) || draft.date === "day" ? field("g_day", "Day", isDay(draft.date) ? draft.date : "", {type: "date"}) : ""}</div>
    <div id="goalPreview" class="preview" aria-live="polite"></div>
    <div class="row" style="margin-top:14px"><button class="btn" id="goalSave">Save goal</button><button class="btn quiet" id="goalCancel">Cancel</button></div></div>`;
}
function openGoal(i) {
  editing = i;
  draft = i === "new" ? {kind: "zwift_climb", priority: "B"} : {...P.goals.find(g => g.id === D.goals[i].id)};
  fillDefaults(); showForm();
  $("goalForm").scrollIntoView({block: "nearest"});
}
function fillDefaults() { for (const f of D.goal_menu.kinds[draft.kind]?.fields || []) if (f.type === "select") draft[f.key] ??= f.default; }
function showForm() { render(true); }
/* switching to another kind keeps only what belongs to every goal */
function setKind(kind) {
  const {id, priority, date} = draft;
  draft = {id, priority, date, ...(D.goal_menu.kinds[kind] ? {kind} : {title: ""})};
  fillDefaults(); showForm();
}
function readGoal(el) {
  const id = el.id;
  if (id === "g_group") return setKind(Object.keys(kindsOf(el.value))[0]);
  if (id === "g_kind") return setKind(el.value);
  if (id === "g_title") draft.title = el.value;
  if (id === "g_priority") draft.priority = el.value;
  if (id === "g_when") { draft.date = el.value === "day" ? "day" : el.value; return showForm(); }
  if (id === "g_day") draft.date = el.value || "day";
  if (id.startsWith("gf_")) {
    const f = D.goal_menu.kinds[draft.kind].fields.find(f => id.replace(/_\d$/, "") === "gf_" + f.key);
    if (f.type === "select") { draft[f.key] = el.value; if (f.key === "unit") { delete draft.value; return showForm(); } }
    else if (f.type === "time") {
      const v = [0, 1, 2].map(i => $(`gf_${f.key}_${i}`)?.value ?? "");
      draft[f.key] = v.some(x => x !== "") ? +v[0] * 3600 + +v[1] * 60 + +v[2] : null;
    } else draft[f.key] = el.value === "" ? null : +el.value;
  }
  preview();
}
async function preview() {
  const box = $("goalPreview"), n = ++asked;
  if (!box) return;
  if (!draft.kind) { box.innerHTML = ""; return; }
  let html;
  try {
    const i = await api("POST", "/api/goal", draft);
    html = i.missing.length ? `<p class="small mute">Fill in ${esc(i.missing.join(" and "))} to see what it takes.</p>`
      : `<div class="head"><h3>${esc(i.title)}</h3>${goalState({kind: draft.kind, info: i})}</div>${goalFacts(i)}`;
  } catch (e) { html = `<p class="small mute">${esc(e.message)}</p>`; }
  if (n === asked && $("goalPreview")) $("goalPreview").innerHTML = html;
}

/* ---------- every Coach Mike on one page ---------- */
function monsters() {
  const fig = (art, name, when) => `<figure class="monster"><div>${art}</div><figcaption><b>${name}</b><span>${when}</span></figcaption></figure>`;
  $("view").innerHTML = `<div class="head"><h1>Meet Coach Mike</h1></div>
    <h2>In action</h2><div class="monsters">${fig(mascot.sport("swim"), "Swimming", "On Swim")}${fig(mascot.sport("ride"), "Cycling", "On Bike")}${fig(mascot.sport("run"), "Running", "On Run")}</div>
    <h2>His moods</h2><p class="mute">On Overview. Which one you see depends on your training.</p>
    <div class="monsters moods">${fig(mascot("happy"), "Happy", "Training and rest are in balance")}${fig(mascot("fresh"), "Fresh", "You're rested: go for it")}${fig(mascot("focus"), "Strong", "You're building fitness, keep going")}${fig(mascot("careful"), "Careful", "You did a lot more than usual")}${fig(mascot("tired"), "Tired", "You need rest")}${fig(mascot("asleep"), "Asleep", "You haven't trained for a week")}</div>
    <h2>The logo</h2><div class="monsters four">${fig('<img class="mk" src="logo.png" width="256" height="256" alt="Coach Mike logo">', "Coach Mike", "In the top bar and the browser tab")}</div>`;
}

/* ---------- routing and events ---------- */
const PAGES = {overview, swim, bike, run, triathlon: race, goals, log, settings, monsters};
function render(keepScroll) {
  if (!D) return;
  if (location.hash === "#data") return location.replace("#settings/files");
  if (location.hash === "#race") return location.replace("#triathlon");
  if (location.hash === "#settings/goals") return location.replace("#goals");
  const [p, id] = location.hash.slice(1).split("/");
  const y = scrollY;
  page = PAGES[p] ? p : "overview";
  VC.tip();
  document.querySelectorAll("nav a.tab").forEach(a => a.getAttribute("href") === "#" + page ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));
  const bar = document.querySelector("nav"), tab = bar.querySelector("[aria-current]");
  if (tab) bar.scrollLeft = tab.offsetLeft - (bar.clientWidth - tab.offsetWidth) / 2;
  if (!D.activities.length && !["settings", "goals", "monsters"].includes(page)) $("view").innerHTML = `<div class="empty"><div class="mike">${mascot("happy")}</div>No activities yet. <a href="#settings/connections">Connect Intervals.icu</a> or <a href="#settings/files">import your files</a>.</div>`;
  else if (page === "log" && id) detail(id);
  else PAGES[page]();
  scrollTo(0, keepScroll ? y : 0);
}
async function load() {
  try { D = await api("GET", "/api/library"); $("banner").hidden = true; $("demo").hidden = !D.demo; }
  catch (e) { $("banner").textContent = e.message; $("banner").hidden = false; return; }
  render(true);
}
async function working(btn, label, fn) {
  const old = btn.textContent; btn.disabled = true; btn.textContent = label;
  try { await fn(); } catch (e) { $("banner").textContent = e.message; $("banner").hidden = false; }
  btn.disabled = false; btn.textContent = old;
}
$("view").addEventListener("click", e => {
  const s = e.target.closest("[data-seg] button");
  if (s) { const k = s.parentElement.dataset.seg; setPref(k, ["range"].includes(k) ? +s.dataset.v : s.dataset.v); return render(true); }
  const row = e.target.closest("tr[data-id]");
  if (row) { location.hash = "#log/" + row.dataset.id; return; }
  const b = e.target.closest("button");
  if (!b) return;
  arrangeClick(b);
  if (b.id === "syncBtn") working(b, "Syncing…", async () => { const r = await api("POST", "/api/sync"); await load(); alertLine(`Added ${r.new} new activities.`); });
  if (b.id === "importBtn") working(b, "Importing…", async () => {
    const r = await api("POST", "/api/import", {path: $("path").value});
    await load(); alertLine(`${r.files} files: ${r.new} new, ${r.duplicate} already there, ${r.failed.length} unreadable.`);
  });
  if (b.id === "mAdd") saveMarkers(b, [...D.markers, {date: $("mDate").value, label: $("mLabel").value}]);
  if (b.dataset.test) working(b, "Testing…", async () => alertLine((await api("POST", "/api/test/" + b.dataset.test)).detail));
  if (b.dataset.clear) {
    if (!b.dataset.sure) { b.dataset.sure = "1"; b.textContent = "Really remove?"; return; }
    saveConnection({[`clear_${b.dataset.clear}_key`]: true}, "Key removed.");
  }
  if (b.dataset.copy) navigator.clipboard.writeText(b.dataset.copy).then(() => { b.textContent = "Copied"; });
  if (b.dataset.dc === "connect") working(b, "Connecting…", () => saveConnection({discord_connect: true}, "Now add Coach Mike and send him your code."));
  if (b.dataset.dc === "disconnect") {
    if (!b.dataset.sure) { b.dataset.sure = "1"; b.textContent = "Really disconnect?"; return; }
    saveConnection({discord_disconnect: true}, "Discord is disconnected.");
  }
  if (b.dataset.unlink) saveConnection({discord_unlink: true}, "Unlinked. Send Coach Mike the new code from the account you want to use.");
  if (b.dataset.goal) openGoal(b.dataset.goal === "new" ? "new" : +b.dataset.goal);
  if (b.id === "goalCancel") { editing = null; render(true); }
  if (b.id === "goalSave") working(b, "Saving…", async () => { await saveGoal(); render(true); });
  if (b.dataset.goaldel) {
    if (!b.dataset.sure) { b.dataset.sure = "1"; b.textContent = "Really delete?"; return; }
    working(b, "Deleting…", async () => { editing = null; const gone = D.goals[+b.dataset.goaldel].id; await saveProfile(p => ({...p, goals: p.goals.filter(g => g.id !== gone)})); render(true); });
  }
  if (b.dataset.unmark) saveMarkers(b, D.markers.filter((_, i) => i !== +b.dataset.unmark));
});
const alertLine = text => { $("banner").textContent = text; $("banner").hidden = false; };
const saveMarkers = (b, markers) => working(b, "Saving…", async () => { await api("PUT", "/api/markers", {markers}); await load(); });
$("view").addEventListener("change", e => { if (e.target.dataset.size != null) return resizeTo(e.target.closest("[data-w]").dataset.w, e.target.value);
  const k = e.target.dataset.pick; if (k) { setPref(k, e.target.value); return render(true); }
  const id = e.target.id, value = e.target.value.trim();
  if (id.startsWith("u_")) saveUser(e.target);
  if (/^gf?_/.test(id) && (e.target.tagName === "SELECT" || id === "g_day")) readGoal(e.target);
  if (id === "ivKey" && value) saveConnection({intervals_key: value}, "Key saved. Press Sync now to fetch your activities.");
  if (id === "clKey" && value) saveConnection({claude_key: value}, "Claude key saved.");
  if (id === "ivAthlete") saveConnection({athlete_id: value}, "Athlete ID saved.");
  if (id === "dcKey" && value) saveConnection({discord_key: value}, "Token saved.");
  if (id === "dcEngine") saveConnection(value === "rules" ? {discord: {ai: false}} : {engine: value, discord: {ai: true}}, "Saved.");
  if (e.target.dataset.discord) saveConnection({discord: {[e.target.dataset.discord]: e.target.checked}}, "Saved.");
});
$("view").addEventListener("input", e => { if (/^gf?_/.test(e.target.id) && e.target.tagName === "INPUT" && e.target.type !== "date") readGoal(e.target); });
addEventListener("hashchange", () => { editing = null; arranging = picking = false; $("banner").hidden = true; render(); });
let timer, width = innerWidth;
addEventListener("resize", () => { if (innerWidth === width || ["settings", "goals"].includes(page)) return; width = innerWidth; clearTimeout(timer); timer = setTimeout(() => render(true), 150); });
load();
}

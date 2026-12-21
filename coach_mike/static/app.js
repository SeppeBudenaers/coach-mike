{
const $ = id => document.getElementById(id);
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const SPORT = {ride:{c:"#ff5a36",l:"Ride"},run:{c:"#3fa7e0",l:"Run"},swim:{c:"#8b6cf0",l:"Swim"},strength:{c:"#e0a020",l:"Strength"}};
const sc = s => (SPORT[s] || {c:"#8a9bb0"}).c;
const sl = s => (SPORT[s] || {l:s}).l;
const DAYS = ["mon","tue","wed","thu","fri","sat","sun"];
const DN = {mon:"Monday",tue:"Tuesday",wed:"Wednesday",thu:"Thursday",fri:"Friday",sat:"Saturday",sun:"Sunday"};
const GOAL_TYPES = {race_category:"Race category (e.g. Zwift D to B)", body_weight:"Body weight", event_time:"Event with a target time or pace",
  finish_event:"Finish an event", distance:"Distance (e.g. swim 1.5 km non-stop)", progression:"Step by step (e.g. sprint → olympic → 70.3)", free:"Something else"};
const GOAL_SPORTS = {"":"Any / not sport-specific", ride:"Cycling", run:"Running", swim:"Swimming", triathlon:"Triathlon"};
const NUMBERS = [
  ["weight_kg", "Weight", "kg", "num", "e.g. 78.5"], ["height_cm", "Height", "cm", "num", "e.g. 180"],
  ["ftp_w", "Cycling FTP", "W", "num", "e.g. 230"], ["indoor_ftp_w", "Indoor FTP (Zwift)", "W", "num", "if different"],
  ["lthr_bpm", "Threshold heart rate", "bpm", "num", "e.g. 168"], ["max_hr_bpm", "Max heart rate", "bpm", "num", "e.g. 190"],
  ["resting_hr_bpm", "Resting heart rate", "bpm", "num", "e.g. 52"],
  ["run_threshold_pace", "Run threshold pace", "min/km", "pace", "e.g. 5:30"], ["swim_threshold_pace", "Swim threshold pace", "min/100 m", "pace", "e.g. 2:05"]];
const KNOWN = ["id","type","title","sport","priority","date","current_kg","target_kg"];
const zone = p => p < 60 ? "#9fb8d0" : p < 76 ? "#6cc4f0" : p < 88 ? "#ffc04d" : p < 105 ? "#ff8a3d" : "#e5383b";
const fmtDay = iso => new Date(iso + "T12:00:00").toLocaleDateString(undefined, {weekday:"short", day:"numeric", month:"short"});
const hm = m => m >= 60 ? `${Math.floor(m/60)}h${String(Math.round(m%60)).padStart(2,"0")}` : `${Math.round(m)} min`;
const sum = o => Object.values(o).reduce((a, b) => a + b, 0);

let S = null, P = null, SET = null, canSave = true, editing = null;

function toast(text, err) {
  const t = document.createElement("div"); t.className = "toast" + (err ? " err" : ""); t.textContent = text;
  t.setAttribute("role", "status"); document.body.append(t); setTimeout(() => t.remove(), err ? 7000 : 3500);
}
async function api(method, url, body) {
  const r = await fetch(url, {method, headers: {"Content-Type": "application/json"}, body: body ? JSON.stringify(body) : undefined});
  const j = await r.json().catch(() => ({error: "Bad response from Coach Mike"}));
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
async function busy(btn, label, fn) {
  const old = btn.innerHTML; btn.disabled = true; btn.innerHTML = `<span class="spin"></span>${esc(label)}`;
  try { await fn(); } catch (e) { toast(e.message, true); } finally { btn.disabled = false; btn.innerHTML = old; }
}

/* ---------- routing ---------- */
function route() {
  const h = (location.hash || "#home").slice(1);
  const [page, sub] = h.split("-");
  const known = ["home","plan","goals","training","settings"];
  const pg = known.includes(page) ? page : "home";
  document.querySelectorAll("[data-page]").forEach(s => s.hidden = s.dataset.page !== pg);
  document.querySelectorAll("nav a.tab").forEach(a => a.getAttribute("href") === "#" + pg ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));
  if (pg === "settings") {
    const sb = ["connections","profile","training","coach"].includes(sub) ? sub : "connections";
    document.querySelectorAll("#subnav a").forEach(a => a.setAttribute("aria-current", a.dataset.sub === sb));
    document.querySelectorAll("section[data-page=settings] > .wrap > [data-sub]").forEach(d => d.hidden = d.dataset.sub !== sb);
  }
  window.scrollTo(0, 0);
}
addEventListener("hashchange", route);

/* ---------- status pages ---------- */
function renderBanner() {
  const b = $("banner");
  if (S && S.error) { b.innerHTML = `${esc(S.error)} <a href="#settings-connections">Open Settings</a>`; b.hidden = false; return; }
  if (S && S.setup_needed) { b.innerHTML = `Welcome! Tell Coach Mike <a href="#settings-profile">your name</a>, <a href="#settings-training">when you can train</a> and <a href="#goals">your goals</a>.`; b.hidden = false; return; }
  if (SET && SET.demo) { b.innerHTML = `You're looking at made-up demo data. <a href="#settings-connections">Connect your own</a> when you're ready.`; b.hidden = false; return; }
  b.hidden = true;
}

function renderStatus() {
  const s = S, w = s.wellness || {};
  $("demoBadge").hidden = !s.demo;
  const h = new Date().getHours();
  const greet = h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
  $("hello").textContent = s.athlete ? `${greet}, ${s.athlete}` : greet;
  $("date").textContent = new Date(s.today + "T12:00:00").toLocaleDateString(undefined, {weekday:"long", day:"numeric", month:"long", year:"numeric"});
  $("warn").textContent = (s.warnings || []).join(" ");
  const form = w.form;
  const formTxt = form == null ? "" : form < -25 ? "Rest soon" : form < -10 ? "Training hard" : form <= 5 ? "Balanced" : "Fresh";
  const wg = s.goals.find(g => g.now_kg != null);
  const nums = w.error ? [{b:"–", s:"Fitness data", m:w.error}] : [
    {b: w.fitness_ctl ?? "–", s:"Fitness", m:`Ramp ${w.ramp_rate ?? "–"} per week`},
    {b: w.fatigue_atl ?? "–", s:"Fatigue", m:`Avg weekly load ${s.recent_load}`},
    {b: form ?? "–", s:"Form", m:formTxt, hl:1},
    {b: wg ? wg.now_kg : (w.weight_kg_latest ?? s.numbers?.effective?.weight_kg ?? "–"), s:"Weight (kg)", m: wg ? `Goal ${wg.target_kg} kg` : "No weight goal"}];
  $("nums").innerHTML = nums.map(n => `<div class="num${n.hl ? " hl" : ""}"><b>${esc(n.b)}</b><span>${esc(n.s)}</span><small>${esc(n.m)}</small></div>`).join("");

  const today = new Date(s.today + "T12:00:00");
  $("strip").innerHTML = [...Array(7)].map((_, i) => {
    const d = new Date(today); d.setDate(d.getDate() + i);
    const iso = d.toLocaleDateString("sv-SE");
    const evs = s.calendar.filter(e => e.date === iso);
    return `<div class="dayc"><b>${i === 0 ? "Today" : esc(fmtDay(iso))}</b>${evs.map(e => `<div class="ev${e.by_coach_mike ? " cm" : ""}">${esc(e.name)}</div>`).join("") || '<span class="mute">–</span>'}</div>`;
  }).join("");
  if (!$("start").value) $("start").value = s.next_monday;
  $("start").min = s.today;
  $("planNote").textContent = s.demo ? "Demo: a rule-based plan, no AI, free." : `Uses ${s.plan_model}: about $0.10–0.40 per plan, up to a minute.`;

  const max = Math.max(60, ...s.weeks.map(w => sum(w.minutes)));
  const sports = [...new Set(s.weeks.flatMap(w => Object.keys(w.minutes)))];
  $("weeks").innerHTML = s.weeks.map(w => `<div class="wcol">${sports.map(sp => w.minutes[sp] ? `<i style="height:${w.minutes[sp] / max * 100}%;background:${sc(sp)}" title="${esc(sl(sp))} ${esc(hm(w.minutes[sp]))}"></i>` : "").join("")}</div>`).join("");
  $("wlab").innerHTML = s.weeks.map(w => `<span>${esc(fmtDay(w.start).replace(/^\w+,?\s/, ""))}<br><b>${esc(hm(sum(w.minutes)))}</b></span>`).join("");
  $("legend").innerHTML = sports.map(sp => `<span style="--c:${sc(sp)}">${esc(sl(sp))}</span>`).join("");
  $("acts").innerHTML = s.recent.map(a => `<div class="act"><span class="dot" style="background:${sc(a.sport)}"></span><div><b>${esc(a.name)}</b><br><span class="small mute">${esc(fmtDay(a.date))} · ${esc(hm(a.minutes))}${a.km ? ` · ${esc(a.km)} km` : ""}</span></div><span class="small">load ${esc(a.load ?? "–")}</span></div>`).join("") || '<div class="empty">Nothing in the last 7 days.</div>';
}

async function loadPlans() {
  try {
    const r = await api("GET", "/api/plans");
    $("saved").innerHTML = r.plans.length ? `<span class="small mute">Saved plans:</span>` + r.plans.map(p =>
      `<button class="btn quiet" data-open="${esc(p.file)}">Week of ${esc(fmtDay(p.start))} · ${esc(p.workouts)} sessions · ${esc(hm(p.minutes))}</button>`).join("") : "";
  } catch (e) { $("saved").innerHTML = ""; }
}

function renderPlan(p) {
  const ok = !p.errors.length;
  const ex = p.existing || [];
  const exLoad = ex.reduce((a, e) => a + (e.load || 0), 0);
  $("plan").innerHTML = `<p style="font-size:18px">${esc(p.summary)}</p>
  ${ex.length ? `<div class="check bad" style="background:light-dark(#fff4d6,#3a3010);color:light-dark(#5b4300,#f5dc8c)">Your calendar already has ${ex.length} session${ex.length > 1 ? "s" : ""} on these days that Coach Mike didn't make${exLoad ? ` (load ${exLoad})` : ""}:
    <ul>${ex.map(e => `<li>${esc(fmtDay(e.date))}: ${esc(e.name)} (${esc(hm(e.minutes))})</li>`).join("")}</ul>
    Sending adds Coach Mike's sessions on top of these. If you want to swap, delete the ones you don't want in Intervals.icu first.</div>` : ""}
  <div class="check ${ok ? "ok" : "bad"}">${ok ? `Passed all safety checks · ${esc(hm(p.total_minutes))} · load ~${esc(p.total_load)}` :
    `This plan breaks the safety rules, so it can't be sent:<ul>${p.errors.map(e => `<li>${esc(e)}</li>`).join("")}</ul>`}</div>
  <div class="wk">${p.workouts.map(w => {
    const steps = w.blocks.flatMap(b => Array.from({length: b.repeat}, () => b.steps).flat());
    const tot = steps.reduce((a, s) => a + s.minutes, 0) || 1;
    const bars = steps.map(s => { const pct = (s.low + (s.high ?? s.low)) / 2; return `<i style="flex:${s.minutes / tot};height:${Math.min(100, Math.max(12, pct / 1.3))}%;background:${zone(pct)}" title="${esc(s.minutes)} min at ${esc(s.low)}${s.high ? "-" + esc(s.high) : ""}%"></i>`; }).join("");
    return `<div class="wo"><div class="when"><b>${esc(new Date(w.date + "T12:00:00").toLocaleDateString(undefined, {weekday:"short"}))}</b><span>${esc(fmtDay(w.date))}</span></div>
    <div><h3>${esc(w.name)}</h3>
    <span class="tag sport" style="background:${sc(w.sport)}">${esc(sl(w.sport))}</span><span class="tag">${esc(hm(w.minutes))}</span><span class="tag">${esc(w.intensity)}</span><span class="tag">${w.indoor ? "Indoor" : "Outdoor"}</span><span class="tag">load ~${esc(w.load)}</span>
    ${w.sport !== "strength" ? `<div class="chart">${bars}</div>` : ""}
    <p style="margin:6px 0">${esc(w.purpose)}</p>
    ${w.text ? `<details><summary>Workout steps (as sent to Intervals.icu)</summary><pre>${esc(w.text)}</pre></details>` : ""}</div></div>`;
  }).join("")}</div>
  ${ok && p.workouts.length ? `<p style="margin-top:16px"><button class="btn" id="pushBtn">Send to Intervals.icu</button> <span class="small mute">${S.demo ? "Demo: goes to a pretend calendar." : "Replaces Coach Mike's earlier workouts in these days. Your own entries stay."}</span></p>` : ""}`;
  const pb = $("pushBtn");
  if (pb) pb.addEventListener("click", () => busy(pb, "Sending…", async () => {
    const r = await api("POST", "/api/push");
    toast(`Sent ${r.pushed} workouts${r.replaced ? `, replaced ${r.replaced}` : ""}. They're on your calendar.`);
    await loadStatus();
  }));
}

/* ---------- goals ---------- */
function renderGoals() {
  const prog = Object.fromEntries((S?.goals || []).filter(g => g.progress != null).map(g => [g.id, g]));
  $("goalList").innerHTML = P.goals.map((g, i) => {
    const pg = prog[g.id];
    return `<div class="goal"><h3>${esc(g.title)}</h3>
    <div><span class="tag ${g.priority === "A" ? "A" : ""}">Priority ${esc(g.priority)}</span>${g.date ? `<span class="tag">${esc(g.date)}</span>` : ""}${g.sport ? `<span class="tag">${esc(GOAL_SPORTS[g.sport] || g.sport)}</span>` : ""}</div>
    ${pg ? `<div class="bar"><span style="width:${Math.max(2, pg.progress * 100)}%"></span></div><p class="small" style="margin:6px 0 0;color:#b9cde2">${esc(g.current_kg)} → ${esc(pg.now_kg)} kg now, goal ${esc(g.target_kg)} kg (${Math.round(pg.progress * 100)}%)</p>` : ""}
    <div class="acts"><button data-edit="${i}">Edit</button><button data-del="${i}">Delete</button></div></div>`;
  }).join("") || '<div class="empty">No goals yet. Press <b>Add a goal</b> to tell Coach Mike what you\'re working towards.</div>';
}

function extrasText(g) {
  return Object.entries(g).filter(([k, v]) => !KNOWN.includes(k) && v != null && v !== "").map(([k, v]) => `${k}: ${typeof v === "string" ? v : JSON.stringify(v)}`).join("\n");
}
function parseExtras(text) {
  const out = {};
  for (const line of text.split("\n")) {
    const m = line.match(/^\s*([A-Za-z_][\w]*)\s*:\s*(.+?)\s*$/);
    if (!m || KNOWN.includes(m[1])) continue;
    try { const v = JSON.parse(m[2]); out[m[1]] = (typeof v === "number" || Array.isArray(v) || typeof v === "boolean") ? v : m[2]; } catch { out[m[1]] = m[2]; }
  }
  return out;
}

function openGoal(i) {
  editing = i;
  const g = i == null ? {type:"event_time", title:"", priority:"B", sport:"", date:""} : P.goals[i];
  const f = $("goalForm");
  f.innerHTML = `<h3>${i == null ? "New goal" : "Edit goal"}</h3>
  <div class="grid2" style="margin-top:12px">
    <label class="field" for="gTitle">Goal, in your own words<input type="text" id="gTitle" value="${esc(g.title)}" placeholder="e.g. Run a 10K in under 60 minutes"></label>
    <label class="field" for="gType">Kind of goal<select id="gType">${Object.entries(GOAL_TYPES).map(([k, v]) => `<option value="${k}" ${g.type === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
    <label class="field" for="gSport">Sport<select id="gSport">${Object.entries(GOAL_SPORTS).map(([k, v]) => `<option value="${k}" ${(g.sport || "") === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
    <label class="field" for="gPrio">Priority<select id="gPrio">${["A","B","C"].map(p => `<option ${g.priority === p ? "selected" : ""}>${p}</option>`).join("")}</select></label>
    <label class="field" for="gDate">When <small>A date, month or season, e.g. 2027-05 or "next summer"</small><input type="text" id="gDate" value="${esc(g.date || "")}"></label>
  </div>
  <div class="grid2" id="gWeight" style="margin-top:14px">
    <label class="field" for="gCur">Weight now (kg)<input type="number" id="gCur" step="0.1" value="${esc(g.current_kg ?? "")}"></label>
    <label class="field" for="gTar">Target weight (kg) <small>Coach Mike plans at most 0.5 kg a week</small><input type="number" id="gTar" step="0.1" value="${esc(g.target_kg ?? "")}"></label>
  </div>
  <label class="field" for="gExtra" style="margin-top:14px">Extra details <small>Optional, one per line, like <code>distance_km: 10</code> or <code>target_time: 59:00</code></small><textarea id="gExtra">${esc(extrasText(g))}</textarea></label>
  <div class="row" style="margin-top:14px"><button class="btn" id="gSave">Save goal</button><button class="btn quiet" id="gCancel">Cancel</button></div>`;
  const syncType = () => $("gWeight").hidden = $("gType").value !== "body_weight";
  $("gType").addEventListener("change", syncType); syncType();
  $("gCancel").addEventListener("click", () => { f.hidden = true; });
  $("gSave").addEventListener("click", e => busy(e.currentTarget, "Saving…", saveGoal));
  f.hidden = false; $("gTitle").focus();
}

function slug(t) { return (t.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 30)) || "goal"; }

async function saveGoal() {
  const title = $("gTitle").value.trim();
  if (!title) throw new Error("Give the goal a name.");
  const type = $("gType").value;
  const old = editing == null ? null : P.goals[editing];
  let id = old ? old.id : slug(title);
  if (!old) { let n = 2; const base = id; while (P.goals.some(g => g.id === id)) id = `${base}-${n++}`; }
  const g = {id, type, title, priority: $("gPrio").value, ...parseExtras($("gExtra").value)};
  if ($("gSport").value) g.sport = $("gSport").value;
  if ($("gDate").value.trim()) g.date = $("gDate").value.trim();
  if (type === "body_weight") {
    const c = parseFloat($("gCur").value), t = parseFloat($("gTar").value);
    if (isNaN(c) || isNaN(t)) throw new Error("Fill in both weights.");
    g.current_kg = c; g.target_kg = t;
  }
  const goals = [...P.goals];
  if (old) goals[editing] = g; else goals.push(g);
  await saveProfile({...P, goals}, "Goal saved.");
  $("goalForm").hidden = true;
}

/* ---------- settings ---------- */
function renderSettings() {
  const s = SET;
  $("modeDemo").checked = s.demo; $("modeReal").checked = !s.demo;
  $("modeReal").disabled = s.demo_forced || !s.intervals.key_set;
  $("modeDemo").disabled = s.demo_forced;
  $("realHint").textContent = s.demo_forced ? "(Locked to demo: started with --demo.)" : s.intervals.key_set ? "" : "Connect Intervals.icu below first.";
  const st = (el, on, onTxt, offTxt) => { el.className = "status " + (on ? "on" : "off"); el.textContent = on ? onTxt : offTxt; };
  st($("ivStatus"), s.intervals.key_set, `Key saved ${s.intervals.key_hint || ""}`, "Not connected");
  st($("clStatus"), s.claude.key_set, `Key saved ${s.claude.key_hint || ""}`, "No key saved");
  $("ivClear").hidden = !s.intervals.key_set; $("clClear").hidden = !s.claude.key_set;
  $("ivAthlete").value = s.intervals.athlete_id;
  const opts = sel => s.model_options.map(m => `<option value="${esc(m.id)}" ${sel === m.id ? "selected" : ""}>${esc(m.label)}</option>`).join("")
    + (s.model_options.some(m => m.id === sel) ? "" : `<option value="${esc(sel)}" selected>${esc(sel)}</option>`);
  $("mPlan").innerHTML = opts(s.models.plan); $("mDaily").innerHTML = opts(s.models.daily);
  modelNote();
}
function modelNote() {
  const n = id => (SET.model_options.find(m => m.id === id) || {note: ""}).note;
  $("mNote").textContent = `Weekly plan: ${n($("mPlan").value)}. Daily message: ${n($("mDaily").value)}.`;
}

function renderProfileForms() {
  const a = P.athlete;
  $("pName").value = a.name || ""; $("pLang").value = a.language || "en";
  if (![...$("pLang").options].some(o => o.value === $("pLang").value)) $("pLang").insertAdjacentHTML("beforeend", `<option value="${esc(a.language)}" selected>${esc(a.language)}</option>`);
  $("pBirth").value = a.birth_year ?? ""; $("pNotes").value = a.notes || "";
  renderNumbers();
  $("sports").innerHTML = Object.entries(SPORT).map(([k, v]) => `<label><input type="checkbox" id="sp-${k}" ${P.sports.includes(k) ? "checked" : ""}> ${esc(v.l)}</label>`).join("");
  const av = P.availability;
  $("avail").innerHTML = DAYS.map(d => { const x = av.days[d] || {minutes:0, indoor_only:false, note:""}; return `<tr>
    <td>${DN[d]}</td><td><input type="number" id="m-${d}" min="0" max="600" step="5" value="${esc(x.minutes)}" aria-label="${DN[d]} minutes"></td>
    <td><input type="checkbox" id="i-${d}" ${x.indoor_only ? "checked" : ""} aria-label="${DN[d]} indoor only"></td>
    <td><input type="text" id="n-${d}" value="${esc(x.note)}" aria-label="${DN[d]} note" placeholder="optional"></td></tr>`; }).join("");
  $("maxh").value = av.weekly_hours_max;
  sumNote();
}
function renderNumbers() {
  if (!P) return;
  const iv = S?.numbers?.intervals || {};
  $("numbers").innerHTML = NUMBERS.map(([k, label, unit, kind, ex]) => {
    const mine = P.athlete[k], from = iv[k];
    const src = from != null ? `<span class="num-src on">Intervals.icu: ${esc(from)} ${esc(unit)}</span>` : `<span class="num-src">Not set in Intervals.icu</span>`;
    return `<label class="field" for="nb-${k}">${esc(label)} (${esc(unit)}) ${src}
      <input type="${kind === "pace" ? "text" : "number"}" id="nb-${k}" ${kind === "num" ? 'step="any" min="0"' : 'inputmode="numeric"'} value="${esc(mine ?? "")}" placeholder="${esc(from ?? ex)}"></label>`;
  }).join("");
}
function sumNote() {
  const tot = DAYS.reduce((a, d) => a + (+$("m-" + d).value || 0), 0);
  $("sumNote").textContent = `Your days add up to ${hm(tot)} a week.`;
}

async function saveProfile(next, msg) {
  const r = await api("PUT", "/api/profile", next);
  P = (await api("GET", "/api/profile")).profile;
  toast(r.saved ? msg : "Updated for now (the example profile isn't saved).");
  if (r.warnings?.length) toast(r.warnings.join(" "), true);
  renderGoals(); renderProfileForms();
  await loadStatus();
}
async function saveSettings(body, msg) {
  SET = await api("PUT", "/api/settings", body);
  renderSettings(); renderBanner();
  if (msg) toast(msg);
  await loadStatus();
}
async function test(kind, out) {
  out.className = "result"; out.textContent = "Testing…";
  try { const r = await api("POST", `/api/test/${kind}`); out.className = "result ok"; out.textContent = r.detail; }
  catch (e) { out.className = "result bad"; out.textContent = e.message; }
}

/* ---------- loading ---------- */
async function loadStatus() {
  try { S = await api("GET", "/api/status"); renderStatus(); }
  catch (e) { S = {error: e.message}; }
  renderBanner();
  if (P) { renderGoals(); renderNumbers(); }
}
async function load() {
  try {
    const [pr, set] = await Promise.all([api("GET", "/api/profile"), api("GET", "/api/settings")]);
    P = pr.profile; canSave = pr.can_save; SET = set;
    renderProfileForms(); renderSettings(); renderGoals();
  } catch (e) { toast(e.message, true); }
  await loadStatus();
}

/* ---------- events ---------- */
$("todayBtn").addEventListener("click", e => busy(e.currentTarget, "Thinking…", async () => { $("msg").textContent = (await api("POST", "/api/today")).message; }));
$("planBtn").addEventListener("click", e => busy(e.currentTarget, S && !S.demo ? "Planning… up to a minute" : "Planning…", async () => {
  renderPlan(await api("POST", "/api/plan", {start: $("start").value, days: +$("days").value}));
  loadPlans();
}));
$("saved").addEventListener("click", e => {
  const b = e.target.closest("[data-open]");
  if (b) busy(b, "Opening…", async () => renderPlan(await api("POST", "/api/plans/open", {file: b.dataset.open})));
});
$("addGoal").addEventListener("click", () => openGoal(null));
$("goalList").addEventListener("click", e => {
  const ed = e.target.closest("[data-edit]"), del = e.target.closest("[data-del]");
  if (ed) { openGoal(+ed.dataset.edit); $("goalForm").scrollIntoView({behavior: "smooth"}); }
  if (del) {
    const i = +del.dataset.del, g = P.goals[i];
    if (del.dataset.confirm !== "1") { del.dataset.confirm = "1"; del.textContent = "Really delete?"; return; }
    busy(del, "Deleting…", () => saveProfile({...P, goals: P.goals.filter((_, j) => j !== i)}, `Deleted "${g.title}".`));
  }
});
$("avail").addEventListener("input", sumNote);
$("pSave").addEventListener("click", e => busy(e.currentTarget, "Saving…", () => {
  const b = parseInt($("pBirth").value);
  const athlete = {...P.athlete, name: $("pName").value.trim(), language: $("pLang").value, notes: $("pNotes").value,
    birth_year: isNaN(b) ? null : b};
  return saveProfile({...P, athlete}, "Saved.");
}));
$("nSave").addEventListener("click", e => busy(e.currentTarget, "Saving…", () => {
  const athlete = {...P.athlete};
  for (const [k, label, , kind] of NUMBERS) {
    const v = $("nb-" + k).value.trim();
    if (!v) { athlete[k] = null; continue; }
    if (kind === "pace") {
      if (!/^\d{1,2}:[0-5]\d$/.test(v)) throw new Error(`${label}: write it as minutes:seconds, like 5:30.`);
      athlete[k] = v;
    } else {
      const n = Number(v);
      if (!(n > 0)) throw new Error(`${label}: that doesn't look like a number.`);
      athlete[k] = k.endsWith("_kg") || k === "height_cm" ? n : Math.round(n);
    }
  }
  return saveProfile({...P, athlete}, "Numbers saved.");
}));
$("nRefresh").addEventListener("click", e => busy(e.currentTarget, "Refreshing…", async () => {
  await loadStatus();
  if (S.error) throw new Error(S.error);
  toast(Object.keys(S.numbers?.intervals || {}).length ? "Updated from Intervals.icu." : "Intervals.icu didn't return any numbers. Fill them in yourself.");
}));
$("tSave").addEventListener("click", e => busy(e.currentTarget, "Saving…", () => {
  const sports = Object.keys(SPORT).filter(k => $("sp-" + k).checked);
  if (!sports.length) throw new Error("Tick at least one sport.");
  const days = Object.fromEntries(DAYS.map(d => [d, {minutes: Math.max(0, +$("m-" + d).value || 0), indoor_only: $("i-" + d).checked, note: $("n-" + d).value}]));
  return saveProfile({...P, sports, availability: {weekly_hours_max: Math.max(0, +$("maxh").value || 0), days}}, "Training time saved.");
}));
$("modeDemo").addEventListener("change", () => saveSettings({demo: true}, "Now showing demo data.").catch(e => toast(e.message, true)));
$("modeReal").addEventListener("change", () => saveSettings({demo: false}, "Now using your real data.").catch(e => toast(e.message, true)));
$("ivSave").addEventListener("click", e => busy(e.currentTarget, "Saving…", async () => {
  const body = {athlete_id: $("ivAthlete").value};
  if ($("ivKey").value.trim()) body.intervals_key = $("ivKey").value;
  await saveSettings(body, "Intervals.icu settings saved.");
  $("ivKey").value = "";
  if (SET.intervals.key_set) await test("intervals", $("ivResult"));
}));
$("ivTest").addEventListener("click", e => busy(e.currentTarget, "Testing…", () => test("intervals", $("ivResult"))));
$("ivClear").addEventListener("click", e => busy(e.currentTarget, "Removing…", async () => { await saveSettings({clear_intervals_key: true, demo: true}, "Key removed. Back to demo data."); $("ivResult").textContent = ""; }));
$("clSave").addEventListener("click", e => busy(e.currentTarget, "Saving…", async () => {
  if (!$("clKey").value.trim()) throw new Error("Paste your Claude API key first.");
  await saveSettings({claude_key: $("clKey").value}, "Claude key saved.");
  $("clKey").value = "";
  await test("claude", $("clResult"));
}));
$("clTest").addEventListener("click", e => busy(e.currentTarget, "Testing…", () => test("claude", $("clResult"))));
$("clClear").addEventListener("click", e => busy(e.currentTarget, "Removing…", async () => { await saveSettings({clear_claude_key: true}, "Claude key removed."); $("clResult").textContent = ""; }));
$("mPlan").addEventListener("change", modelNote);
$("mDaily").addEventListener("change", modelNote);
$("mSave").addEventListener("click", e => busy(e.currentTarget, "Saving…", () => saveSettings({models: {plan: $("mPlan").value, daily: $("mDaily").value}}, "Models saved.")));

route();
load();
loadPlans();
}

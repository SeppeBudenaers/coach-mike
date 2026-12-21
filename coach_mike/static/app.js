{
const $ = id => document.getElementById(id);
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const SPORT = {ride:{c:"var(--s2)",l:"Ride"},run:{c:"var(--s1)",l:"Run"},swim:{c:"var(--s3)",l:"Swim"},strength:{c:"var(--s4)",l:"Strength"}};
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
  if (pg === "training") loadHistory();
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
  const managed = !!MGR?.manage;
  const ex = managed ? [] : (p.existing || []);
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
  ${managed && ok ? `<p class="check ok" style="margin-top:16px">On your Intervals.icu calendar ✓</p>` :
    ok && p.workouts.length ? `<p style="margin-top:16px"><button class="btn" id="pushBtn">Send to Intervals.icu</button> <span class="small mute">${S?.demo ? "Demo: goes to a pretend calendar." : "Replaces Coach Mike's earlier workouts in these days. Your own entries stay."}</span></p>` : ""}`;
  $("fbBox").hidden = false;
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
  renderEngines();
  renderManagerSettings();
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

/* ---------- saving (automatic) ---------- */
const timers = {};
function autosave(key, fn, delay = 800) {
  clearTimeout(timers[key]);
  const el = document.querySelector(`.saved[data-for="${key}"]`);
  if (el) { el.className = "small mute saved"; el.textContent = "Saving…"; }
  timers[key] = setTimeout(async () => {
    try { await fn(); if (el) { el.className = "small saved ok"; el.textContent = "Saved ✓"; } }
    catch (e) { if (el) { el.className = "small mute saved"; el.textContent = "Not saved"; } toast(e.message, true); }
  }, delay);
}
async function putProfile(next) {
  const r = await api("PUT", "/api/profile", next);
  P = (await api("GET", "/api/profile")).profile;
  if (r.warnings?.length) toast(r.warnings.join(" "), true);
  if (!r.saved) toast("Updated for now (the example profile isn't saved).");
  if (MGR?.manage) { MGR.stale = true; renderManager(); }
}
async function saveProfile(next, msg) {  // used by goals: re-renders everything
  await putProfile(next);
  toast(msg);
  renderGoals(); renderProfileForms(); renderBlock();
  await loadStatus();
}
async function saveSettings(body, msg) {
  SET = await api("PUT", "/api/settings", body);
  renderSettings(); renderBanner();
  if (msg) toast(msg);
}
async function test(kind, out) {
  out.className = "result"; out.textContent = "Testing…";
  try { const r = await api("POST", `/api/test/${kind}`); out.className = "result ok"; out.textContent = r.detail; }
  catch (e) { out.className = "result bad"; out.textContent = e.message; }
}

function aboutAthlete() {
  const b = parseInt($("pBirth").value);
  return {...P.athlete, name: $("pName").value.trim(), language: $("pLang").value, notes: $("pNotes").value, birth_year: isNaN(b) ? null : b};
}
function numbersAthlete() {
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
  return athlete;
}
function trainingPayload() {
  const sports = Object.keys(SPORT).filter(k => $("sp-" + k).checked);
  if (!sports.length) throw new Error("Tick at least one sport.");
  const days = Object.fromEntries(DAYS.map(d => [d, {minutes: Math.max(0, +$("m-" + d).value || 0), indoor_only: $("i-" + d).checked, note: $("n-" + d).value}]));
  return {...P, sports, availability: {weekly_hours_max: Math.max(0, +$("maxh").value || 0), days}};
}

/* ---------- calendar management ---------- */
let MGR = null;
const ENGINES = [
  ["rules", "Rules", "Free, no AI. Plans from your training time, goals and fitness with fixed rules. Can't change a plan from your feedback."],
  ["claude_code", "Claude Code", "Uses your Claude Pro or Max subscription, no extra cost. Needs Claude Code installed on this computer."],
  ["api", "Claude API key", "Pay per use, about $3–5 a month. Works anywhere, most reliable."]];
const engineLabel = id => (ENGINES.find(e => e[0] === id) || [id, id])[1];

function renderEngines() {
  const s = SET;
  const avail = {rules: "Always available.",
    claude_code: s.claude_code ? "Installed ✓" : "Not installed yet. Open PowerShell and run <code>irm https://claude.ai/install.ps1 | iex</code>, then run <code>claude</code> once and sign in with your Claude account. Then restart Coach Mike.",
    api: s.claude.key_set ? "Key saved ✓" : 'Add a key under <a href="#settings-connections">Connections</a> first.'};
  const ok = {rules: true, claude_code: !!s.claude_code, api: s.claude.key_set};
  $("engines").innerHTML = ENGINES.map(([id, label, note]) => `<label><input type="radio" name="engine" value="${id}" ${s.engine === id ? "checked" : ""} ${(!ok[id] || s.demo) ? "disabled" : ""}>
    <span><b>${esc(label)}</b><span class="small mute">${esc(note)}</span><br><span class="small">${avail[id]}</span></span></label>`).join("");
  if (s.demo) $("engines").insertAdjacentHTML("beforeend", `<p class="small mute">Demo data always uses rules. Switch to your real data under Connections.</p>`);
}

function renderManagerSettings() {
  if (!MGR) return;
  const on = MGR.manage;
  $("mgStatus").className = "status " + (on ? "on" : "off"); $("mgStatus").textContent = on ? "On" : "Off";
  const t = $("mgToggle"); t.dataset.confirm = ""; t.textContent = on ? "Turn off" : "Turn on"; t.className = on ? "btn quiet" : "btn";
  $("mgRestore").hidden = !(MGR.backups > 0);
  $("mgRestore").textContent = `Turn off and bring back my own workouts (${MGR.backups})`;
}

function renderManager() {
  const m = MGR;
  if (!m) return;
  renderManagerSettings();
  $("manual").hidden = m.manage;
  const box = $("mgr");
  if (m.manage) {
    const lr = m.last_run || {};
    box.innerHTML = `<div class="row" style="justify-content:space-between"><h3>Coach Mike is managing your calendar</h3><span class="status on">On</span></div>
      <p class="${lr.ok === false ? "result bad" : "mute"}" style="margin-bottom:6px">${m.busy ? '<span class="spin"></span> Coach Mike is planning…' : esc(lr.msg || "")}</p>
      <p class="small mute">${m.planned_until ? `Planned until ${esc(fmtDay(m.planned_until))}. ` : ""}${m.stale ? "You changed your settings: the plan updates in a couple of minutes. " : ""}Engine: ${esc(engineLabel(m.engine))} (<a href="#settings-coach">change</a>).</p>
      <button class="btn quiet" id="replanBtn">Re-plan now</button>`;
    $("replanBtn").addEventListener("click", e => busy(e.currentTarget, "Planning… up to a minute", async () => {
      MGR = await api("POST", "/api/manager", {replan: true}); renderManager(); toast("Plan updated on your calendar.");
    }));
    if (m.plan) renderPlan(m.plan);
  } else {
    box.innerHTML = `<h3>Let Coach Mike run your calendar</h3>
      <p class="mute">Turn it on and Coach Mike plans the coming week by itself, puts it straight on your Intervals.icu calendar and keeps it up to date. No sending needed.</p>
      <a class="btn" href="#settings-coach">Set it up</a>`;
  }
  $("fbList").innerHTML = m.feedback?.length ? "Your feedback on this week:<ul>" + m.feedback.map(f => `<li>${esc(f.text)}</li>`).join("") + "</ul>" : "";
}
async function loadManager() {
  try { MGR = await api("GET", "/api/manager"); renderManager(); } catch (e) { /* not connected yet */ }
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
  await loadManager();
  await loadBlock();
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
$("fbBtn").addEventListener("click", e => busy(e.currentTarget, "Re-planning… up to a minute", async () => {
  const text = $("fbText").value.trim();
  if (!text) throw new Error("Write what you'd like to change.");
  const r = await api("POST", "/api/feedback", {text});
  MGR = r; $("fbText").value = ""; $("fbNote").textContent = r.note || "";
  if (r.plan) renderPlan(r.plan);
  renderManager();
}));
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

// Settings save themselves.
["pName", "pLang", "pBirth", "pNotes"].forEach(id => $(id).addEventListener("input", () => autosave("about", () => putProfile({...P, athlete: aboutAthlete()}))));
$("numbers").addEventListener("change", () => autosave("numbers", () => putProfile({...P, athlete: numbersAthlete()}), 200));
const saveTraining = () => { sumNote(); autosave("training", () => putProfile(trainingPayload())); };
$("sports").addEventListener("change", saveTraining);
$("avail").addEventListener("input", saveTraining);
$("maxh").addEventListener("input", saveTraining);
$("nRefresh").addEventListener("click", e => busy(e.currentTarget, "Refreshing…", async () => {
  await loadStatus();
  if (S.error) throw new Error(S.error);
  toast(Object.keys(S.numbers?.intervals || {}).length ? "Updated from Intervals.icu." : "Intervals.icu didn't return any numbers. Fill them in yourself.");
}));
$("modeDemo").addEventListener("change", () => saveSettings({demo: true}, "Now showing demo data.").then(() => { loadStatus(); loadManager(); }).catch(e => toast(e.message, true)));
$("modeReal").addEventListener("change", () => saveSettings({demo: false}, "Now using your real data.").then(() => { loadStatus(); loadManager(); }).catch(e => toast(e.message, true)));
$("ivKey").addEventListener("change", () => {
  const key = $("ivKey").value.trim();
  if (!key) return;
  saveSettings({intervals_key: key}, "Intervals.icu key saved.").then(() => { $("ivKey").value = ""; return test("intervals", $("ivResult")); }).catch(e => toast(e.message, true));
});
$("ivAthlete").addEventListener("change", () => saveSettings({athlete_id: $("ivAthlete").value}, "Athlete ID saved.").catch(e => toast(e.message, true)));
$("ivTest").addEventListener("click", e => busy(e.currentTarget, "Testing…", () => test("intervals", $("ivResult"))));
$("ivClear").addEventListener("click", e => busy(e.currentTarget, "Removing…", async () => { await saveSettings({clear_intervals_key: true, demo: true}, "Key removed. Back to demo data."); $("ivResult").textContent = ""; loadStatus(); }));
$("clKey").addEventListener("change", () => {
  const key = $("clKey").value.trim();
  if (!key) return;
  saveSettings({claude_key: key}, "Claude key saved.").then(() => { $("clKey").value = ""; return test("claude", $("clResult")); }).catch(e => toast(e.message, true));
});
$("clTest").addEventListener("click", e => busy(e.currentTarget, "Testing…", () => test("claude", $("clResult"))));
$("clClear").addEventListener("click", e => busy(e.currentTarget, "Removing…", async () => { await saveSettings({clear_claude_key: true}, "Claude key removed."); $("clResult").textContent = ""; }));
$("mPlan").addEventListener("change", () => { modelNote(); autosave("models", () => saveSettings({models: {plan: $("mPlan").value, daily: $("mDaily").value}}), 100); });
$("mDaily").addEventListener("change", () => { modelNote(); autosave("models", () => saveSettings({models: {plan: $("mPlan").value, daily: $("mDaily").value}}), 100); });
$("engines").addEventListener("change", e => {
  if (e.target.name === "engine") autosave("engine", async () => { await saveSettings({engine: e.target.value}); await loadManager(); }, 100);
});
$("mgToggle").addEventListener("click", e => {
  const b = e.currentTarget;
  if (!MGR.manage && b.dataset.confirm !== "1") {
    b.dataset.confirm = "1"; b.textContent = "Yes, replace my planned workouts";
    $("mgResult").className = "result"; $("mgResult").textContent = "Coach Mike will remove the workouts planned from tomorrow on (it keeps a copy) and put its own plan in their place.";
    return;
  }
  busy(b, MGR.manage ? "Turning off…" : "Planning your week… up to a minute", async () => {
    MGR = await api("POST", "/api/manager", {manage: !MGR.manage});
    $("mgResult").className = "result ok";
    $("mgResult").textContent = MGR.manage ? (MGR.last_run?.msg || "On.") : "Off. Coach Mike's planned workouts stay on your calendar until you change them.";
    renderManager(); loadStatus();
  });
});
$("mgRestore").addEventListener("click", e => {
  const b = e.currentTarget;
  if (b.dataset.confirm !== "1") { b.dataset.confirm = "1"; b.textContent = "Yes: remove Coach Mike's future workouts and bring mine back"; return; }
  busy(b, "Restoring…", async () => {
    const r = await api("POST", "/api/restore");
    MGR = r; b.dataset.confirm = "";
    $("mgResult").className = "result ok"; $("mgResult").textContent = `Brought back ${r.restored} of your workouts. Calendar management is off.`;
    renderManager(); loadStatus();
  });
});

// While managing, check now and then for updates from the background planner.
setInterval(() => { if (MGR?.manage && !document.hidden) loadManager(); }, 60000);

/* ---------- training charts ---------- */
let HIST = null, histDays = +(localStorage.getItem("cm-days") || 90), loadMode = localStorage.getItem("cm-loadmode") || "load", histBusy = false;
function pressed(group, attr, val) { document.querySelectorAll(`#${group} button`).forEach(b => b.setAttribute("aria-pressed", String(b.dataset[attr] === String(val)))); }
async function loadHistory() {
  if (histBusy) return;
  histBusy = true;
  pressed("range", "days", histDays); pressed("loadMode", "mode", loadMode);
  try { HIST = await api("GET", `/api/history?days=${histDays}`); drawTraining(); }
  catch (e) { $("fitNote").textContent = e.message; }
  finally { histBusy = false; }
}
function drawTraining() {
  if (!HIST || $("fitChart").closest("[data-page]").hidden) return;
  const C = window.CoachCharts;
  C.reset();
  const last = C.fitness($("fitChart"), HIST.daily);
  C.form($("formChart"), HIST.daily);
  $("fitLegend").innerHTML = `<span style="--c:var(--s1)">Fitness</span><span style="--c:var(--s2)">Fatigue</span>`;
  $("fitNote").textContent = last ? `Now: fitness ${last.fitness}, fatigue ${last.fatigue}, form ${last.form > 0 ? "+" : ""}${last.form}.` : "";
  const used = C.load($("loadChart"), HIST.weeks, loadMode);
  $("loadLegend").innerHTML = used.map(([, name, c]) => `<span style="--c:${c}">${esc(name)}</span>`).join("");
  const rows = HIST.daily.slice(-60).reverse();
  $("fitTable").innerHTML = "<thead><tr><th>Date</th><th>Fitness</th><th>Fatigue</th><th>Form</th></tr></thead><tbody>" +
    rows.map(d => `<tr><td>${esc(fmtDay(d.date))}</td><td>${esc(d.fitness)}</td><td>${esc(d.fatigue)}</td><td>${esc(d.form)}</td></tr>`).join("") + "</tbody>";
  $("actTable").innerHTML = "<thead><tr><th>Date</th><th>Activity</th><th>Sport</th><th>Time</th><th>Distance</th><th>Load</th></tr></thead><tbody>" +
    (HIST.activities.slice(0, 100).map(a => `<tr><td>${esc(fmtDay(a.date))}</td><td>${esc(a.name)}</td><td><span class="dot" style="display:inline-block;width:10px;height:10px;background:${C.sportColor(a.sport)};margin-right:6px"></span>${esc(C.sportName(a.sport))}</td><td>${esc(hm(a.minutes))}</td><td>${a.km ? esc(a.km) + " km" : "–"}</td><td>${esc(a.load ?? "–")}</td></tr>`).join("")
      || '<tr><td colspan="6" class="mute">No activities in this range.</td></tr>') + "</tbody>";
}
$("range").addEventListener("click", e => {
  const b = e.target.closest("[data-days]"); if (!b) return;
  histDays = +b.dataset.days; try { localStorage.setItem("cm-days", histDays); } catch {}
  loadHistory();
});
$("loadMode").addEventListener("click", e => {
  const b = e.target.closest("[data-mode]"); if (!b) return;
  loadMode = b.dataset.mode; try { localStorage.setItem("cm-loadmode", loadMode); } catch {}
  pressed("loadMode", "mode", loadMode); drawTraining();
});
let redrawTimer;
const chartResize = new ResizeObserver(() => { clearTimeout(redrawTimer); redrawTimer = setTimeout(drawTraining, 100); });
chartResize.observe($("fitChart"));

/* ---------- training block ---------- */
const PHASES = {base: ["Base", "var(--s1)"], build: ["Build", "var(--s2)"], peak: ["Peak", "var(--s3)"],
  recovery: ["Recovery", "var(--axis)"], taper: ["Taper", "var(--axis)"], race: ["Race", "var(--s4)"]};
let BLOCK = null;
async function loadBlock() {
  try { BLOCK = await api("GET", "/api/block"); renderBlock(); } catch (e) { /* not connected yet */ }
}
function renderBlock() {
  if (!BLOCK || !P) return;
  const sel = $("bGoal"), prev = sel.value;
  sel.innerHTML = P.goals.map(g => `<option value="${esc(g.id)}">${esc(g.title)}${g.date ? " (" + esc(g.date) + ")" : ""}</option>`).join("");
  if (prev) sel.value = prev;
  if (!$("bStart").value) $("bStart").value = BLOCK.next_monday;
  const b = BLOCK.block;
  $("bClear").hidden = !b;
  $("bMake").textContent = b ? "Make a new block" : "Make a block";
  if (!b) {
    $("blockLegend").innerHTML = "";
    $("blockBody").innerHTML = `<p class="mute" style="margin:6px 0 0">Plan the next 8–12 weeks towards one goal: base, build and recovery weeks with a target load for each. Your weekly plans then follow it.${BLOCK.engine === "rules" ? " (With the Rules engine the block follows a fixed 3-up, 1-down pattern.)" : ""}</p>`;
    return;
  }
  const g = P.goals.find(x => x.id === b.goal_id);
  const max = Math.max(...b.weeks.map(w => w.target_load), 1);
  const used = [...new Set(b.weeks.map(w => w.phase))];
  $("blockLegend").innerHTML = used.map(ph => `<span style="--c:${PHASES[ph][1]}">${esc(PHASES[ph][0])}</span>`).join("");
  $("blockBody").innerHTML = `<p style="margin:6px 0 0"><b>${esc(g ? g.title : b.goal_id)}</b> · ${esc(b.weeks.length)} weeks from ${esc(fmtDay(b.weeks[0].week_start))}</p>
    <p class="small mute">${esc(b.summary)}</p>
    <div class="blk" role="img" aria-label="Target load per week of the block">${b.weeks.map((w, i) => `<div class="wk${w.week_start === BLOCK.current_week ? " now" : ""}" data-i="${i}">
      <i style="height:${Math.max(3, w.target_load / max * 100)}%;background:${PHASES[w.phase][1]}"></i></div>`).join("")}</div>
    <div class="blklab">${b.weeks.map((w, i) => `<span><b>${w.week_start === BLOCK.current_week ? "Now" : "W" + (i + 1)}</b>${esc(CoachCharts.fmtDate(w.week_start))}</span>`).join("")}</div>
    <details style="margin-top:10px"><summary>Week by week</summary><div class="scroll"><table><thead><tr><th>Week</th><th>Phase</th><th>Target load</th><th>Focus</th><th>Key sessions</th></tr></thead><tbody>
    ${b.weeks.map((w, i) => `<tr><td>${i + 1}: ${esc(fmtDay(w.week_start))}</td><td>${esc(PHASES[w.phase][0])}</td><td>${esc(w.target_load)}</td><td>${esc(w.focus)}</td><td>${esc(w.key_sessions.join(", "))}</td></tr>`).join("")}</tbody></table></div></details>`;
  document.querySelectorAll("#blockBody .wk").forEach(el => {
    const w = b.weeks[+el.dataset.i];
    el.addEventListener("pointermove", e => CoachCharts.showTip(e, `<b>Week ${+el.dataset.i + 1} · ${esc(fmtDay(w.week_start))}</b>
      <div class="r"><span><i style="background:${PHASES[w.phase][1]}"></i>${esc(PHASES[w.phase][0])}</span><span>load ${esc(w.target_load)}</span></div>
      <div style="max-width:260px;margin-top:4px">${esc(w.focus)}</div><div class="small" style="margin-top:4px">${esc(w.key_sessions.join(" · "))}</div>`));
    el.addEventListener("pointerleave", CoachCharts.hideTip);
  });
}
$("bMake").addEventListener("click", e => busy(e.currentTarget, BLOCK?.engine === "rules" ? "Planning…" : "Planning the block… up to two minutes", async () => {
  BLOCK = await api("POST", "/api/block", {goal_id: $("bGoal").value, weeks: +$("bWeeks").value, start: $("bStart").value});
  renderBlock();
  toast(MGR?.manage ? "Block saved. Coach Mike will re-plan the coming week to follow it." : "Block saved. New weekly plans follow it.");
}));
$("bClear").addEventListener("click", e => {
  const b = e.currentTarget;
  if (b.dataset.confirm !== "1") { b.dataset.confirm = "1"; b.textContent = "Really remove?"; return; }
  busy(b, "Removing…", async () => { BLOCK = await api("POST", "/api/block", {clear: true}); b.dataset.confirm = ""; b.textContent = "Remove block"; renderBlock(); });
});

route();
load();
loadPlans();
}

// "Flexibler Zielplaner" (user, 2026-12-28): a copy of start-planner-v2.js to develop further. Its stored values use
// the keys "iudb-startplaner3-…" and are independent of the other planners; the first opening starts with the values
// of Zielplaner V2 (server side, techtree.views._version_data). Changes made here do not reach the other planners.
// Start planner (techtree/start_planner.html): simulates the building queue (one at a time) and
// research (in parallel) after a restart until "Kolonie auf felsigen Planeten". Data: #sp-data.
(function () {
"use strict";
// The same file runs as the background worker that computes the plan (user, 2026-12-27): the page stays usable
// while it computes. The worker receives the planner data and settings and returns the finished plan.
const SCRIPT_SRC = typeof document !== "undefined" && document.currentScript ? document.currentScript.src : "";
if (typeof document === "undefined" && typeof self !== "undefined") {
  self.onmessage = ev => {
    const { id, D, c, snap, startAt } = ev.data;
    try {
      let r = plan(D, c);
      if (snap) r = syncPlan(D, c, r, snap, startAt) || r;
      self.postMessage({ id, r });
    } catch (err) { self.postMessage({ id, error: String(err) }); }
  };
}
// Start planner simulation: the building queue (one building at a time; 1 waiting place, 2 with the
// Bauarbeitersiedlung until "Race into Space"), research in parallel.
// D = {R: [...research in order], B: [...buildings]}; cfg = settings from the page.
// resources of a delivery (flexible planner): names and the text of a delivery entry
const FX_DELIV_RES = [["eisen", "Eisen"], ["stahl", "Stahl"], ["chemie", "Chemie"], ["eis", "Eis"], ["wasser", "Wasser"], ["energie", "Energie"], ["credits", "Credits"]];
const FX_DELIV_TEXT = amt => FX_DELIV_RES.filter(([k]) => +(amt || {})[k] > 0).map(([k, l]) => `${l} ${Math.round(+amt[k]).toLocaleString("de-DE")}`).join(" · ") || "nichts";
const MIN_NOTE = "Mindestbestand nicht eingehalten: mit ihm kommt kein gültiger Plan zustande";
// storage (user, 2026-12-24): 5,000 places each for chemicals, ice, water and energy, plus the levels of the
// stores (added up); iron and steel have no limit. Levels: [Eisen, Stahl, added places]
const STORE_BASE = 5000;
const STORE_LV = [[800, 200, 5000], [1600, 400, 10000], [3200, 800, 25000], [6400, 1600, 50000], [12800, 3200, 85000], [25600, 6400, 130000], [51200, 12800, 185000], [102400, 25600, 250000]];
const STORES = [
  { id: "chemielager", n: "Chemielager", res: ["chemie"], lv: STORE_LV },
  { id: "energielager", n: "Energielager", res: ["energie"], lv: STORE_LV },
  { id: "eis_wasserlager", n: "Eis- & Wasserlager", res: ["eis", "wasser"], lv: [[1000, 300, 2500], [2000, 600, 5000], [4000, 1200, 12500], [8000, 2400, 25000], [16000, 4800, 42500], [32000, 9600, 65000]] },
];
const STORE_FOR = { chemie: "chemielager", energie: "energielager", eis: "eis_wasserlager", wasser: "eis_wasserlager" };
// the stores as buildings with levels (each level counts like one more of the building)
function withStores(D) {
  if (D._stores) return D;
  const lagerbau = D.R.some(r => r.id === "lagerbau") ? ["lagerbau"] : [];
  for (const st of STORES) {
    let b = D.B.find(x => x.id === st.id);
    if (!b) { b = { id: st.id, n: st.n, p: 0, h: 3, rr: lagerbau, br: [], prod: {}, cons: {}, cap: 0, once: 0 }; D.B.push(b); }
    Object.assign(b, { c: { eisen: st.lv[0][0], stahl: st.lv[0][1] }, max: st.lv.length, store: st, prod: b.prod || {}, cons: b.cons || {} });
  }
  D._stores = true;
  return D;
}

function simulate(D, cfg) {
  withStores(D);
  const RES = ["eisen", "stahl", "chemie", "eis", "wasser", "energie", "credits", "vv4a"];
  const B = Object.fromEntries(D.B.map(b => [b.id, b]));
  const R = Object.fromEntries(D.R.map(r => [r.id, r]));
  // targets (Ziel, Folgeziele): research or buildings; default the last research of the planner's chain
  const goals = (cfg.targets || []).filter(id => R[id] || B[id]);
  if (!goals.length) goals.push(D.R.filter(r => !r.optional && !r.extra).at(-1).id);
  // research order: what the targets need (their requirements, also those of required buildings) plus
  // the optional research chosen, in the planner's order; research from the tech tree that the planner
  // does not know goes after its own, but always after its requirements
  const needed = new Set(), seenB = new Set();
  const addR = id => { if (!R[id] || needed.has(id)) return; needed.add(id); R[id].rr.forEach(addR); R[id].br.forEach(addB); };
  const addB = id => { if (!B[id] || seenB.has(id)) return; seenB.add(id); B[id].rr.forEach(addR); B[id].br.forEach(addB); };
  // what each target needs, so research for a later target does not hold up the current one
  const needFor = {};
  goals.forEach(g => { const before = new Set(needed); R[g] ? addR(g) : addB(g); needFor[g] = new Set([...needed].filter(x => !before.has(x))); });
  (cfg.extra || []).forEach(addR);
  // what the chosen optional research needs (all requirements): it belongs to the first target, even if a
  // later target needs it too, so that research does not wait for the later target
  const extraNeed = new Set();
  const seenXB = new Set();
  const addX = id => { if (!R[id] || extraNeed.has(id)) return; extraNeed.add(id); R[id].rr.forEach(addX); R[id].br.forEach(addXB); };
  const addXB = id => { if (!B[id] || seenXB.has(id)) return; seenXB.add(id); B[id].rr.forEach(addX); B[id].br.forEach(addXB); };
  (cfg.extra || []).forEach(addX);
  const orderRank = Object.fromEntries(D.R.map((r, i) => [r.id, r.extra ? 1e6 + i : i]));
  const order = [];
  // first everything the first target needs (and the optional research chosen), then the additions of
  // each further target
  const groups = goals.map(g => needFor[g]);
  groups[0] = new Set([...groups[0], ...[...needed].filter(id => !goals.some(g => needFor[g].has(id)))]);
  for (const group of groups) {
    const left = new Set(group);
    while (left.size) {
      const ready = [...left].filter(id => R[id].rr.every(x => !left.has(x))).sort((a, b) => orderRank[a] - orderRank[b]);
      const pick = ready[0] || [...left].sort((a, b) => orderRank[a] - orderRank[b])[0];
      order.push(pick); left.delete(pick);
    }
  }
  const goalSet = new Set(goals), reached = {};
  const checkGoals = when => {
    if (!fixOnly) for (const g of goals) if (reached[g] == null && (R[g] ? done.has(g) : cnt[g] > 0)) {
      reached[g] = when;
      events.push({ t: when, kind: "ziel", id: g, n: (R[g] || B[g]).n });
    }
    return (fixOnly || goals.every(g => reached[g] != null)) && creditEndOk(when) && listDone(when);
  };
  // own building list only (flexible planner, user, 2026-12-28: "Bis zum Ziel erweitern" off): the plan ends
  // when the list is built and researched
  const fixOnly = !!(cfg.fixed && cfg.fixed.only);
  let listEnd = null;
  const listDone = when => {
    if (!fixOnly) return true;
    if (fixRel || fixB.some(b => B[b.id] && have(b.id) < b.nr) || fixR.some(id => R[id] && !done.has(id)) || fixAct.length || when < holdUntil || builds.length || research) return false;
    if (listEnd == null) { listEnd = when; events.push({ t: when, kind: "ziel", id: "", n: "Eigene Bauliste fertig" }); }
    return true;
  };
  // credits at the end (user, 2026-12-26: "Creditziel am Schluss"): the plan is done when all targets are reached and
  // at least this many credits are in stock; from the last research toward the goal on, the tax saves for it
  const CREDIT_END = Math.max(0, +cfg.creditEnd || 0);
  let creditEndAt = null;
  const creditEndOk = when => {
    if (CREDIT_END <= 0) return true;
    if (credits + 1e-6 < CREDIT_END) return false;
    if (creditEndAt == null) { creditEndAt = when; events.push({ t: when, kind: "ziel", n: `Creditziel erreicht: ${Math.round(credits).toLocaleString("de-DE")} Credits` }); }
    return true;
  };
  const BOXRES = { hilfskiste_eisen: "eisen", hilfskiste_stahl: "stahl", hilfskiste_wasser: "wasser", hilfskiste_energie: "energie", hilfskiste_eis: "eis", hilfskiste_chemie: "chemie" };
  const dt = cfg.dt || 0.1, limit = cfg.maxDays * 24;
  const st = Object.fromEntries(RES.map(k => [k, +cfg.start[k] || 0]));
  const cnt = Object.fromEntries(D.B.map(b => [b.id, 0]));
  // speed caches (see below); declared here because loading a synced state resets them
  let act = null, convAct = null, convList = null, prodRate = {};
  const done = new Set();
  let pop = +cfg.pop || 0, cap = +cfg.popMax || 0, used = 0, t = 0;
  const builds = []; // buildings in progress: {id, end}
  const inProg = Object.fromEntries(D.B.map(b => [b.id, 0]));
  const have = id => cnt[id] + inProg[id]; // built or in progress
  // satisfaction and credits (game formulas): loss/h = tax/100 × ceil(pop/500) × g; income/h = 0.05 ×
  // employed × tax/100; social costs/h = 0.02 × unemployed. Below 20 % satisfaction production halves.
  let sat = cfg.sat0 ?? 100, credits = +cfg.start.credits || 0, tax = cfg.taxMin, minSat = sat, minCredits = credits;
  let allyIncome = 0, allyNext = 24, lastTaxChange = -Infinity;
  // the rate set in the game right now (setting; empty: the minimum)
  if (cfg.tax0 != null) tax = Math.max(cfg.taxMin, Math.min(cfg.taxMax, cfg.tax0));
  let bonus = 0;
  // government (after the research "Staatsform"): Demokratie +15 % research points, research buildings
  // −10 % build time and −15 % cost; Diktatur +10 % raw material production, +5 % conversion output;
  // Monarchie +50 % effect of positive satisfaction buildings; Kommunismus only ships
  const gov = () => (done.has("staatsform") ? cfg.government || "" : "");
  const RESEARCH_BUILDINGS = new Set(["kleines_forschungslabor", "grosses_forschungslabor", "universitaet"]);
  const govProd = (b, k) => (gov() !== "diktatur" || k === "energie" ? 1 : b.conv ? 1.05 : 1.1);
  const buildHours = id => B[id].h * cfg.timeFactor * (gov() === "demokratie" && RESEARCH_BUILDINGS.has(id) ? 0.9 : 1);
  // satAdj: what the game's own satisfaction rate (parsed overview) shows beyond the building bonuses
  // credits per worker and hour at 100 % tax: 0.05, raised by the buildings with higher tax income once they are
  // built (in the plan or on the pasted buildings page); the bonuses multiply (user, 2026-12-28: Kommerztempel
  // and Bevölkerungszentrum, 2 × 1.5 = 3, give exactly the 169 Cr/h of the game). The percentages
  // come from the game data ("steuereinnahmen_prozent"), else from this list of the game's values.
  const TAX_KNOWN = { kommerztempel: 100, "5 sterne pizzalokal": 100, spaceport: 75, "bevölkerungszentrum": 50, feuchtbiotop: 50, goldmine: 50, bank: 10 };
  const taxPct = b => b.tax || TAX_KNOWN[b.n.toLowerCase()] || TAX_KNOWN[String(b.id).replace(/_/g, " ")] || 0;
  const TAX_B = D.B.filter(b => taxPct(b) > 0);
  const INCOME_F = () => TAX_B.reduce((f, b) => (cnt[b.id] > 0 ? f * (1 + taxPct(b) / 100) ** (b.max === 1 ? 1 : cnt[b.id]) : f), 0.05);
  // workers on a building site pay no tax (the game: 4,337 of 4,437 when 100 build the SpacePort)
  const taxUsed = () => Math.max(0, used - builds.reduce((sum, x) => sum + (x.id && B[x.id] ? B[x.id].p || 0 : 0), 0));
  let satAdj = 0, keepHigh = false, aborted = false, rateAdj = null; // rateAdj: production gap to the pasted page
  const fixB = cfg.fixed ? (cfg.fixed.builds || []).map(x => ({ ...x })) : null, fixR = cfg.fixed ? [...(cfg.fixed.research || [])] : null;
  let fixRel = !!(cfg.fixed && cfg.fixed.relative);
  // "Ergänzungen nur hinten" (own list): while the list has entries, nothing else is built in between
  const fixStrict = !!(cfg.fixed && cfg.fixed.strict);
  // special actions of the own list (user, 2026-12-28: "Wandlungsverhältnis umstellen, Steuer umstellen …"): each
  // comes when the list has reached it (the buildings and research before it started) and a pause is over
  const fixAct = cfg.fixed ? (cfg.fixed.actions || []).map((a, i) => ({ ...a, i })) : [], actAt = [];
  let fixBDone = 0, fixRDone = 0, manualTax = false, holdUntil = -1, buildMoment = true, lastStartAt = null, momentAt = null;
  const manualSlider = {};
  // normal view of the flexible planner: sliders and tax as in the game, nothing decided by the planner
  if (cfg.fixed && cfg.fixed.asIs) { manualTax = true; Object.assign(manualSlider, cfg.fixed.asIs); }
  const satBonus = () => (gov() === "monarchie" ? D.B.reduce((sum, b) => sum + (b.sat || 0) * (b.sat > 0 ? 1.5 : 1) * cnt[b.id], 0) : bonus) + satAdj;
  const satLoss = () => (tax / 100) * Math.max(1, Math.ceil(pop / 500)) * cfg.gravity;
  // the highest rate satisfaction bears for good (loss per hour = bonus of the buildings)
  const sustainableTax = () => Math.floor((100 * Math.max(0, satBonus())) / (Math.max(1, Math.ceil(pop / 500)) * cfg.gravity));
  const creditRate = rate => INCOME_F() * taxUsed() * rate / 100 * (1 - (+cfg.allyTax || 0) / 100) - 0.02 * Math.max(0, pop - used);
  const creditsShort = () => (+cfg.creditMin || 0) > 0 && used > 0 && creditRate(Math.max(cfg.taxMin, Math.min(cfg.taxMax, sustainableTax()))) < +cfg.creditMin;
  const prodFactor = () => (sat < 20 ? 0.5 : 1);
  let bfm = 0; // Baufreiminuten from research, spent on long buildings in progress
  let short = 0; // hours without energy or water: the model does not slow production down, so it counts against the plan
  let lastProgress = 0; // last time a building or research started: a plan that gets nowhere stops early
  let research = null, wasted = 0, growthPct = 0, lastWait = "", researchIdle = 0, researchWaitSince = null, researchEndedAt = null;
  const events = [], samples = [], notes = new Set(cfg.minDropped ? [MIN_NOTE] : []);
  // quiet hours (clock time, e.g. 0:00-5:00): no building or research has to be started then
  const clockAt = time => (((cfg.clock0 || 0) + time) % 24 + 24) % 24;
  const Q = cfg.quiet && cfg.quiet.from !== cfg.quiet.to ? cfg.quiet : null;
  const isQuiet = time => {
    if (!Q) return false;
    const c = clockAt(time);
    return Q.from < Q.to ? c >= Q.from && c < Q.to : c >= Q.from || c < Q.to;
  };
  // the next quiet window starting after (or containing) time: [start, end]
  const nextQuiet = time => {
    if (!Q) return null;
    const c = clockAt(time);
    const len = (Q.to - Q.from + 24) % 24;
    if (isQuiet(time)) { const since = (c - Q.from + 24) % 24; return [time - since, time - since + len]; }
    const toStart = (Q.from - c + 24) % 24;
    return [time + toStart, time + toStart + len];
  };
  // a build or research started at `start` that ends inside the next quiet window leaves its slot idle
  // until the window ends: look for one that lasts through it instead
  const quietQueued = {};
  const endsInQuiet = (start, hours) => { const w = nextQuiet(start); return w && start < w[0] && start + hours > w[0] && start + hours < w[1]; };
  // continue from a snapshot of the planet (parsed buildings page): t = 0 is the time of the paste
  const S = cfg.state;
  // storage places: from the setting or the pasted page (which also gives the stores' levels), else
  // 5,000 plus the levels of the stores that exist
  const storeLevel = (st0, cap0) => { let c = STORE_BASE, n = 0; while (n < st0.lv.length && c + st0.lv[n][2] <= cap0) c += st0.lv[n++][2]; return n; };
  const capGiven = (S && S.storage) || cfg.storage || null;
  if (S) {
    for (const [id, n] of Object.entries(S.counts || {})) if (id in cnt) cnt[id] = n;
    act = null;
    for (const k of RES) if (S.st && S.st[k] != null) st[k] = S.st[k];
    if (S.pop != null) pop = S.pop;
    if (S.cap != null) cap = S.cap;
    used = S.used != null ? S.used : D.B.reduce((sum, b) => sum + (b.p || 0) * cnt[b.id], 0);
    if (S.sat != null) sat = minSat = S.sat;
    if (S.credits != null) credits = minCredits = S.credits;
    // the tax rate set in the game, worked out from the credits per hour in the sidebar
    if (cfg.tax0 == null && S.creditsRate != null && S.used > 0 && S.pop != null) {
      const keep = 1 - (+cfg.allyTax || 0) / 100;
      const rate = Math.round((100 * (S.creditsRate + 0.02 * Math.max(0, S.pop - S.used))) / (INCOME_F() * Math.max(1, S.used - (S.queue || []).reduce((sum, q) => sum + (q.id && B[q.id] ? B[q.id].p || 0 : 0), 0)) * keep));
      tax = Math.max(cfg.taxMin, Math.min(cfg.taxMax, rate));
    }
    for (const id of S.done || []) if (R[id]) { done.add(id); growthPct += R[id].g || 0; }
    for (const q of S.queue || []) {
      builds.push({ id: q.id && B[q.id] ? q.id : null, end: q.hours, name: q.name });
      // the game's "Frei" already leaves out the workers of buildings in progress (user, 2026-12-24)
      if (q.id && B[q.id]) { inProg[q.id]++; if (S.used == null) used += B[q.id].p || 0; }
    }
    // research running now: one of the plan's, or another that keeps the research slot busy
    if (S.research) research = { id: S.research.id && R[S.research.id] && !done.has(S.research.id) ? S.research.id : null, left: S.research.left, start: 0, name: S.research.name, until: S.research.hours ?? null };
    bonus = D.B.reduce((sum, b) => sum + (b.sat || 0) * cnt[b.id], 0);
    // the game's satisfaction per hour: real bonus = rate + loss at the tax set now; the difference to
    // the building bonuses (research, government, buildings the data lacks) is kept for the whole plan.
    // At 100 % the game may show no gain, so there it only says the rate is borne.
    if (S.satRate != null && S.pop != null) {
      const real = S.satRate + satLoss();
      satAdj = S.satRate > 0 || sat < 99.5 ? real - satBonus() : Math.max(0, real - satBonus());
    }
  }

  // speed: production and consumption as arrays once, and the list of buildings that exist (rebuilt when
  // a count changes) instead of walking the whole catalogue every time step
  const ENT = D._ent || (D._ent = Object.fromEntries(D.B.map(b => [b.id, { p: Object.entries(b.prod || {}), c: Object.entries(b.cons || {}) }])));
  const active = () => act || (act = D.B.filter(b => cnt[b.id]));
  // converters in their order: power plants burning chemicals or water, the energy check (null), the rest
  const convOrder = () => {
    if (convAct === active()) return convList;
    const convs = active().filter(b => b.conv);
    convAct = active();
    return (convList = [...convs.filter(b => ENT[b.id].p[0][0] === "energie"), null, ...convs.filter(b => ENT[b.id].p[0][0] !== "energie")]);
  };
  const costCache = new Map();
  const scap = {};
  for (const st0 of STORES) {
    if (capGiven && capGiven[st0.res[0]] != null) cnt[st0.id] = storeLevel(st0, +capGiven[st0.res[0]]);
    for (const k of st0.res) scap[k] = capGiven && capGiven[k] != null ? +capGiven[k] : STORE_BASE + st0.lv.slice(0, cnt[st0.id]).reduce((a, l) => a + l[2], 0);
  }
  act = null;
  const fullAt = {};
  // a store too small for a cost (with the minimum stock): its next level, if there is one
  // (the store needs the research Lagerbau: it is put first in the research order then)
  const storeResearch = new Set();
  const storeFor = c => {
    for (const [k, v] of Object.entries(c)) {
      const sid = STORE_FOR[k];
      // (only when the cost plus a 10 % buffer does not fit: 5,000 in a 5,000 store needs the next level, 4,500 not)
      if (!sid || scap[k] == null || v * 1.1 <= scap[k] || !B[sid] || have(sid) >= B[sid].max) continue;
      if (reqOk(B[sid])) return sid;
      for (const r of B[sid].rr) if (!done.has(r)) storeResearch.add(r);
    }
    return null;
  };
  const costMult = id => 1 + (cfg.costStep / 100) * have(id);
  // per-building surcharge from the game: "step" = {from, add}: building no. from+1 costs add more, and so on
  const cost = id => {
    const key = id + "|" + have(id) + "|" + gov();
    const hit = costCache.get(key);
    if (hit) return hit;
    const c = Object.freeze(costRaw(id)); // shared: never changed by the callers
    costCache.set(key, c);
    return c;
  };
  const costRaw = id => {
    if (B[id].store) { const L = B[id].store.lv[Math.min(have(id), B[id].store.lv.length - 1)]; return { eisen: L[0], stahl: L[1] }; }
    const b = B[id], extra = b.step ? Math.max(0, have(id) + 1 - b.step.from) : 0;
    const govCost = gov() === "demokratie" && RESEARCH_BUILDINGS.has(id) ? 0.85 : 1;
    return Object.fromEntries(Object.entries(b.c).map(([k, v]) => [k, Math.round(v * costMult(id) * govCost + extra * ((b.step && b.step.add[k]) || 0))]));
  };
  const net = () => {
    const n = Object.fromEntries(RES.map(k => [k, +cfg.base[k] || 0]));
    n.wasser -= pop * cfg.waterPerPop; // every inhabitant drinks
    for (const b of active()) {
      const e = ENT[b.id], c = cnt[b.id];
      for (const [k, v] of e.p) n[k] += v * c * govProd(b, k);
      for (const [k, v] of e.c) n[k] -= v * c;
    }
    return n;
  };
  // stock and production when a build or research is finished, shown under it in the own list (user, 2026-12-28:
  // "unter dem Gebäude der Stand danach"): the stock at that moment, the rates as they really flow in the next
  // hour with the new building (sliders and the own list's switches included)
  const SNAP_ST = ["eisen", "stahl", "chemie", "eis", "wasser", "energie"], SNAP_RATE = ["eisen", "stahl", "chemie", "eis", "wasser", "energie"];
  let flow = {}, snapDue = [];
  const snapMark = e => {
    e.snap = { st: Object.fromEntries(SNAP_ST.map(k => [k, Math.round(st[k])]).concat([["credits", Math.round(credits)]])), rate: null,
      pop: Math.round(pop), cap: Math.round(cap), used: Math.round(used), sat: Math.round(sat), tax: Math.round(tax), fp: Math.round(fpRate()), satRate: Math.round((satBonus() - satLoss()) * 100) / 100,
      min: Object.fromEntries(SNAP_ST.concat(["credits"]).map(k => [k, keepMin(k)])), satMin: +cfg.satMin || 0 };
    snapDue.push(e);
  };
  const snapFill = (h, given) => {
    if (!snapDue.length) return;
    if (given) flow = given;
    // as the game's economy page shows it: without the alliance tax (settled once a day in the plan)
    const cr = INCOME_F() * taxUsed() * tax / 100 - 0.02 * Math.max(0, pop - used) + (+cfg.base.credits || 0);
    const rate = Object.fromEntries(SNAP_RATE.map(k => [k, Math.round((flow[k] || 0) / (h || 1))]).concat([["credits", Math.round(cr)]]));
    for (const e of snapDue) e.snap.rate = rate;
    snapDue = [];
  };
  // ice and water only when they run short: hours until the stock (minus what the next building needs)
  // is gone, counting the drinking water of the inhabitants that grow within a day; a producer is due when
  // that is less than its build time plus a day
  const WATER_HORIZON = 24;
  const runsShort = (k, nk, need) => nk < 0 && (st[k] - need - keepMin(k)) / -nk < WATER_HORIZON + buildHours(k === "eis" ? "design_ice_crusher_sirius_corp" : "tauchsieder_mk4");
  const waterShort = () => {
    const n = net(), need = (rootId && cost(rootId).wasser) || 0;
    // inhabitants still to come within the horizon (growth rate, at most up to the housing places)
    const rate = (pop < 1000 ? cfg.growthLow ?? 5 : cfg.growth ?? 2) / 100 * (1 + growthPct / 100);
    const coming = Math.min(Math.max(0, cap - pop), pop * (Math.pow(1 + rate, WATER_HORIZON) - 1));
    return runsShort("wasser", n.wasser - cfg.waterPerPop * coming, need);
  };
  const iceShort = () => {
    const n = net(), need = (rootId && cost(rootId).eis) || 0;
    return runsShort("eis", n.eis, need);
  };
  // research points: each lab gets its base value when it is finished, by the base production of all
  // labs before it (bonuses do not count): small labs 25 FP up to 500, then 15/10/5/2, nothing from 4000;
  // large labs 50 FP up to 2200, then 35/25/15, and 5 from 4500
  const SMALL_LAB = [[500, 25], [900, 15], [1300, 10], [1700, 5], [4000, 2]];
  const LARGE_LAB = [[2200, 50], [2900, 35], [3500, 25], [4500, 15], [Infinity, 5]];
  const labValue = (id, base) => { const step = (id === "grosses_forschungslabor" ? LARGE_LAB : SMALL_LAB).find(([limit]) => base < limit); return step ? step[1] : 0; };
  let labBase = 0;
  const addLabs = (id, n) => { while (n-- > 0) labBase += labValue(id, labBase); };
  addLabs("kleines_forschungslabor", cnt.kleines_forschungslabor);
  addLabs("grosses_forschungslabor", cnt.grosses_forschungslabor || 0);
  // labs × University (+8 %) × planetary supercomputer (+13 %) × research Internet (+5 %)
  const fpRate = () => (gov() === "demokratie" ? 1.15 : 1) * labBase * (cnt.universitaet ? 1.08 : 1) * (cnt.planetarer_supercomputer ? 1.13 : 1) * (done.has("internet") ? 1.05 : 1) + (+cfg.baseFp || 0);
  const stock = k => (k === "credits" ? credits : st[k]);
  const pay = c => { for (const [k, v] of Object.entries(c)) if (k === "credits") credits -= v; else st[k] -= v; };
  const reqOk = x => x.rr.every(r => done.has(r)) && x.br.every(b => cnt[b] > 0);
  // why a building cannot start yet, in words (user, 2026-12-28): the research or building still missing (running
  // research marked), else the resources it lacks, else the workers
  const RES_NAME = { eisen: "Eisen", stahl: "Stahl", chemie: "Chemie", eis: "Eis", wasser: "Wasser", energie: "Energie", credits: "Credits", vv4a: "VV4A" };
  const waitWhy = id => {
    const b = B[id];
    if (!reqOk(b)) {
      const out = [];
      for (const r of b.rr || []) if (!done.has(r)) out.push(`Forschung ${(R[r] || {}).n || r}${research && research.id === r ? " (läuft noch)" : " (noch nicht begonnen)"}`);
      for (const x of b.br || []) if (!(cnt[x] > 0)) out.push(`Gebäude ${(B[x] || {}).n || x}${inProg[x] ? " (im Bau)" : ""}`);
      return out.join(", ") || "Voraussetzung";
    }
    const missing = lack(cost(id));
    if (missing.length) return missing.map(([k]) => RES_NAME[k] || k).join(", ");
    return b.p > 0 && free() < b.p ? "Bevölkerung" : b.max && have(id) >= b.max ? "Höchstzahl" : "Voraussetzung";
  };
  // the next entry of the own list while it cannot start: since when and why (also while fillers run)
  let fixWait = null, fixRWait = null;
  // credit costs only while the reserve stays: the credit stock must never run into the minus
  // minimum stock per resource (setting): never spent below it; credits keep their reserve
  const keepMin = k => (k === "credits" ? cfg.creditReserve || 0 : +(cfg.minStock || {})[k] || 0);
  // the credits the tax steers by: the reserve, or more in a planner variant that saves earlier (user,
  // 2026-12-24: the reserve tipped the tax rules; a higher reserve must never give a faster plan)
  const TAX_RESERVE = Math.max(+cfg.creditReserve || 0, +cfg.taxReserve || 0);
  // (the minimum stock never asks for more than the store holds: a cost that just fits may use it)
  const keepFor = (k, v) => (scap[k] != null ? Math.min(keepMin(k), Math.max(0, scap[k] - v)) : keepMin(k));
  const lack = c => Object.entries(c).filter(([k, v]) => stock(k) < v + keepFor(k, v));
  const hoursFor = (c, n) => {
    let worst = 0, what = "";
    for (const [k, v] of Object.entries(c)) {
      if (stock(k) >= v) continue;
      const h = n[k] > 0 ? (v - stock(k)) / n[k] : Infinity;
      if (h > worst) [worst, what] = [h, k];
    }
    return [worst, what];
  };
  const free = () => pop - used;

  const PRODUCER = { eisen: "kleine_eisenmine", stahl: "kleines_stahlwerk", energie: "solarplatten", eis: "design_ice_crusher_sirius_corp", wasser: "tauchsieder_mk4", chemie: "kleine_chemiefabrik" };
  const house = () => (cfg.bigHouse && done.has("menschliches_zusammenleben") ? "grosses_haus" : done.has("staedtebau") ? "mittleres_haus" : "kleines_haus");
  // energy: solar panels while cheap, then the combustion power plant (200/h for 60 chemicals/h)
  // energy: solar panels while cheap, then the best plant researched: nuclear (400/h for 20 Chemie +
  // 5 Wasser), solar plant (50/h, no upkeep), combustion (200/h for 60 Chemie)
  // energy: the plant with the best cost/benefit that can be built: building costs (steel counts
  // double: 2 iron per steel) plus upkeep and satisfaction loss over the next days, per energy/h, plus
  // the hours until it produces (wait for resources + build time)
  const ENERGY_WORTH = { eisen: 1, stahl: 2, chemie: 1.5, wasser: 1, eis: 0.5, energie: 1, credits: 2, vv4a: 3 };
  const worth = c => Object.entries(c).reduce((sum, [k, v]) => sum + (ENERGY_WORTH[k] ?? 1) * v, 0);
  const ENERGY_HORIZON = 72;
  const power = () => {
    const n = net(), options = [];
    const consider = id => {
      const b = B[id];
      if (!b || !reqOk(b) || (b.max && have(id) >= b.max)) return;
      const gain = (b.prod.energie || 0) * govProd(b, "energie");
      if (gain <= 0) return;
      const upkeep = Object.fromEntries(Object.entries(b.cons).filter(([k]) => k !== "energie"));
      const delay = hoursFor(cost(id), n)[0] + buildHours(id);
      const satLossCost = Math.max(0, -(b.sat || 0)) * ENERGY_HORIZON * 50; // keeping satisfaction up costs too
      options.push([(worth(cost(id)) + worth(upkeep) * ENERGY_HORIZON + satLossCost) / gain + delay, id]);
    };
    if (cost("solarplatten").eisen <= cfg.solarLimit) consider("solarplatten"); // "bis 900" includes 900 (user)
    if (have("kraftwerk_atomar") < (cfg.maxNuclear ?? Infinity)) consider("kraftwerk_atomar");
    consider("kraftwerk_solar");
    consider("kraftwerk_solar_orbital");
    if (cfg.allowCombustion !== false) consider("kraftwerk_verbrennung");
    if (!options.length) return "solarplatten";
    options.sort((a, b) => a[0] - b[0]);
    const best = options[0][1], need = B[best].cons;
    // energy already short and the plant lacks workers (their house would need energy too): solar panels,
    // which need no workers, whatever they cost
    if (n.energie < 0 && B[best].p > free()) return "solarplatten";
    if (need.chemie && n.chemie < need.chemie) return "kleine_chemiefabrik"; // the plant's fuel first
    if (best === "kraftwerk_verbrennung" && n.energie <= 0 && st.energie < B[best].c.energie) return "solarplatten"; // it needs energy itself
    return best;
  };

  // Build ``id`` if it can start within ``waitHours``; otherwise the building that removes the bottleneck.
  const BOX_FOR = Object.fromEntries(Object.entries(BOXRES).map(([box, k]) => [k, box]));
  let waitId = null; // the building the queue is waiting for (resources missing), even a second of its kind
  let rootId = null; // the building the queue is working towards (a producer may be built for it first)
  function want(id, depth = 0, urgent = false) {
    const b = B[id];
    if (depth === 0) rootId = id;
    // a building it requires comes first (the first lab needs a steel works, also with a late steel works)
    const needB = (b.br || []).find(x => B[x] && !have(x) && !inProg[x]);
    if (needB && depth <= 2) return want(needB, depth + 1, urgent);
    // a store first when the building costs more than fits in it
    const sNeed = !b.store && storeFor(cost(id));
    if (sNeed && depth <= 2) return want(sNeed, depth + 1, urgent);
    // workers: a tent brings 10 people at once, otherwise a house
    // unemployed inhabitants cost credits: with a short credit stock, housing for the workers of a
    // building only comes when its resources are close
    const farAway = credits < 3 * (TAX_RESERVE || 100) && hoursFor(cost(id), net())[0] > 4;
    if (b.p && !farAway && (free() < b.p || cap - used < b.p + 10) && have("zelt") < B.zelt.max ) return "zelt";
    // the house itself may lack resources (energy): it goes through want() like any building
    if (b.p && !farAway && cap - used < b.p + 10) return depth > 2 ? house() : want(house(), depth + 1);
    if (!farAway && free() < b.p && cap - pop < (cfg.houseFactor ?? 1) * (b.p - free())) return depth > 2 ? house() : want(house(), depth + 1); // room for the missing workers (growth does not depend on empty places)
    const n = net();
    // a building that would use up the drinking water while the water balance is negative: a water heater
    // first (parks cost 200 water)
    const cw = cost(id).wasser || 0;
    if (cw && depth <= 2 && id !== "tauchsieder_mk4" && n.wasser < 0 && st.wasser - cw < 12 * pop * cfg.waterPerPop && reqOk(B.tauchsieder_mk4))
      return want(n.eis < 20 && st.eis < 20 * 48 ? "design_ice_crusher_sirius_corp" : "tauchsieder_mk4", depth + 1);
    const [h, what] = hoursFor(cost(id), n);
    for (const [k] of lack(cost(id))) if (BOX_FOR[k] && !have(BOX_FOR[k])) return BOX_FOR[k]; // relief box only when needed
    if (h <= cfg.waitHours || depth > 2 || (urgent && h < 12)) return id;
    const moon = reqOk(B.mondbergwerk) && have("mondbergwerk") < B.mondbergwerk.max && ["eisen", "chemie", "eis"].includes(what);
    // a steel works needs 40 Eisen/h: without spare iron production another mine comes first
    const prod = what === "energie" ? power() : moon ? "mondbergwerk" : what === "stahl" && n.eisen < 40 ? "kleine_eisenmine" : PRODUCER[what];
    if (!prod || prod === id || !reqOk(B[prod])) return id;
    // ice and water: a producer only when it is faster than waiting (it takes hours to build itself), or
    // when the stock runs short anyway
    if ((cfg.leanWater !== false) && (what === "wasser" || what === "eis") && !(what === "wasser" ? waterShort() : iceShort())) {
      const gap = (cost(id)[what] || 0) - st[what], gain = Object.values(B[prod].prod)[0] || 0;
      if (gap > 0 && h <= buildHours(prod) + gap / Math.max(1e-6, n[what] + gain)) return id;
    }
    return want(prod, depth + 1);
  }

  // the member's role in the alliance: with nothing else to build and enough of the rest produced,
  // the queue builds the role's building (chemicals, iron, or steel from iron)
  const ROLE = { chemie: "kleine_chemiefabrik", eisen: "kleine_eisenmine", stahl: "kleines_stahlwerk" };
  // all-rounder (user, 2026-12-24): the role's buildings in turn: iron, chemicals, 2× iron, steel, again
  const ALLROUND = ["kleine_eisenmine", "kleine_chemiefabrik", "kleine_eisenmine", "kleine_eisenmine", "kleines_stahlwerk"];
  let roleIdx = 0, roleHit = false, labsSinceMoon = 0;
  function roleBuilding() {
    const id = cfg.role === "allround" ? ALLROUND[roleIdx % ALLROUND.length] : ROLE[cfg.role];
    if (!id || !reqOk(B[id])) return null;
    const n = net(), b = B[id];
    if (n.energie - (b.cons.energie || 0) < cfg.energyBuffer) return null; // energy first
    if (id === "kleines_stahlwerk" && n.eisen < (b.cons.eisen || 40)) return null; // iron for the steel works
    // nothing the role's building costs or uses is short (no negative balance that empties its stock within
    // two days); other shortages (water for a chemical factory) are fixed elsewhere and do not block it
    const touches = new Set([...Object.keys(cost(id)), ...Object.keys(b.cons || {})]);
    if (["eisen", "stahl", "chemie", "eis", "wasser"].some(k => touches.has(k) && n[k] < 0 && st[k] - keepMin(k) < -48 * n[k])) return null;
    return id;
  }

  function goalBuilding() {
    const step = (id, seen = new Set()) => {
      if (!B[id] || seen.has(id)) return null;
      seen.add(id);
      if (!B[id].rr.every(r => done.has(r))) return null; // research first
      const missing = B[id].br.filter(b => !cnt[b] && !inProg[b]);
      if (!missing.length) return inProg[id] || (B[id].max && have(id) >= B[id].max) ? null : id;
      for (const b of missing) { const s = step(b, seen); if (s) return s; }
      return null;
    };
    for (const g of goals) if (B[g] && reached[g] == null && !cnt[g]) return step(g);
    return null;
  }

  function researchNeeds() {
    const maxIdle = cfg.noResearchIdle ? 0 : cfg.researchIdleMax ?? Infinity;
    if (maxIdle === Infinity || fpRate() <= 0) return null;
    const runs = research ? (research.until != null ? research.until - t : research.left / fpRate()) : 0;
    let lead = runs; // hours until each later research would start
    for (const id of order) {
      if (done.has(id) || (research && research.id === id)) continue;
      const r = R[id];
      for (const b of r.br) {
        if (cnt[b] || inProg[b] || !B[b] || !reqOk(B[b])) continue;
        const prep = buildHours(b) + hoursFor(cost(b), net())[0];
        if (lead < prep + maxIdle) return b;
      }
      lead += r.fp / fpRate();
      if (lead > 72) break; // far enough ahead
    }
    return null;
  }

  // energy without the steel works: their conversion can be turned down in the game (slider), so a deficit
  // that only comes from them is no shortage
  const energyCore = () => net().energie + (ENT.kleines_stahlwerk ? (ENT.kleines_stahlwerk.c.find(([k]) => k === "energie") || [0, 0])[1] * (cnt.kleines_stahlwerk || 0) : 0);
  // the last research toward the goal is running and every other goal is reached
  const endPhase = () => {
    const last = goals[goals.length - 1];
    return !!(R[last] && research && research.id === last && goals.slice(0, -1).every(g => reached[g] != null));
  };
  function choose() {
    // the shortest way to research: mine, steel works, first lab. Tents bring their workers, relief
    // boxes are opened only when one of these lacks exactly their resource (see want()).
    // the settlement adds a waiting place (2 instead of 1): only useful to bridge quiet hours
    if (Q && !have("bauarbeitersiedlung_container_plumsklo") && !done.has("race_into_space")) return want("bauarbeitersiedlung_container_plumsklo");
    if (!have("kleine_eisenmine")) return want("kleine_eisenmine");
    // a steel works only once the start stock of steel runs low; until then it would eat iron
    if (!have("kleines_stahlwerk") && st.stahl < (cfg.steelReserve ?? (cfg.lateSteel ? 100 : Infinity))) return want("kleines_stahlwerk");
    if (!have("kleines_forschungslabor")) return want("kleines_forschungslabor", 0, true);
    // acute water shortage comes before everything else: less than 6 hours of drinking water left and the
    // balance negative (the inhabitants would be without water)
    { const n0 = net(); if (n0.wasser < 0 && st.wasser < 6 * pop * cfg.waterPerPop && reqOk(B.tauchsieder_mk4)) return want(n0.eis < 20 && st.eis < 20 * 48 ? "design_ice_crusher_sirius_corp" : "tauchsieder_mk4", 0, true); }
    // acute energy shortage likewise: the balance negative and the stock lasts less than a day (steel works
    // and water heaters stop without energy, then the water runs out too)
    if (!cfg.noAcuteEnergy) { const n0 = net(); if (n0.energie < 0 && st.energie < 24 * -n0.energie) return want(power(), 0, true); }
    // a resource running short (user, 2026-12-24): its producer comes so that it is finished before the
    // stock reaches the minimum stock (or 0): balance negative and the stock above the minimum lasts less
    // than the producer's build time plus a few hours (ice and water: waterShort, iceShort)
    if (!cfg.noShortFix) {
      const n0 = net();
      // (energy and chemicals, used up by power plants and buildings; iron and steel are only used by the
      // steel works, which the conversion setting pauses, and early on they are spent down to 0 anyway)
      for (const [k, prod] of [["energie", null], ["chemie", "kleine_chemiefabrik"], ["wasser", "tauchsieder_mk4"], ["eis", "design_ice_crusher_sirius_corp"]]) {
        if (k === "energie" && cfg.noAcuteEnergy) continue; // the fallback without the energy priority
        let p = prod || power();
        if (!p || !B[p] || !reqOk(B[p])) continue;
        const lead = buildHours(p) + 6;
        // water: also the drinking water of the inhabitants growing until then; a water heater needs ice
        let nk = n0[k];
        if (k === "wasser") {
          const rate = (pop < 1000 ? cfg.growthLow ?? 5 : cfg.growth ?? 2) / 100 * (1 + growthPct / 100);
          nk -= cfg.waterPerPop * Math.min(Math.max(0, cap - pop), pop * (Math.pow(1 + rate, lead) - 1));
          if (n0.eis < 20 && st.eis < 20 * 48 && reqOk(B.design_ice_crusher_sirius_corp)) p = "design_ice_crusher_sirius_corp";
        }
        if (nk >= 0) continue;
        if ((st[k] - keepMin(k)) / -nk < lead) return want(p, 0, true);
      }
    }
    // the plan ends healthy (user, 2026-12-24): once the last research toward the goal runs (no building moves the
    // goal any more), energy and water get their producer while their balance is negative
    if (endPhase()) {
      const n0 = net();
      if (energyCore() < 0) { const p = power(); if (p && B[p] && reqOk(B[p])) return want(p); }
      if (n0.wasser < 0 && reqOk(B.tauchsieder_mk4)) return want(n0.eis < 20 && st.eis < 20 * 48 && reqOk(B.design_ice_crusher_sirius_corp) ? "design_ice_crusher_sirius_corp" : "tauchsieder_mk4");
      if (n0.chemie < 0 && reqOk(B.kleine_chemiefabrik)) return want("kleine_chemiefabrik");
    }
    // research must not stand still longer than allowed: the building the next research needs comes
    // in time (its build time plus the wait for its resources before the running research ends)
    // the next research costs more than fits in a store (e.g. 25,000 Eis for the ice planet colony): its next level
    { const nr = order.find(x => !done.has(x) && (!research || research.id !== x)); const sid = nr && storeFor(R[nr].c); if (sid) return want(sid); }
    const ahead = researchNeeds();
    if (ahead) return want(ahead, 0, true);
    // a building as target: it (or the building it still needs) as soon as its research is done
    const aim = goalBuilding();
    if (aim) return want(aim, 0, true);
    const n = net();
    if (n.energie < cfg.energyBuffer) return want(power());
    if (n.chemie < 0) return want("kleine_chemiefabrik");
    // moon mines as soon as they can be built: iron, chemicals and ice with few workers per unit. Mixed with the
    // small labs (user, 2026-12-26: "kann auch vermischt sein"): ``moonMix`` = labs per moon mine (0: moon mines
    // first), ``labsBeforeMoon`` = labs to have before the first moon mine; the search keeps the fastest mix
    if (reqOk(B.mondbergwerk) && have("mondbergwerk") < B.mondbergwerk.max) {
      const labsLeft = have("kleines_forschungslabor") < cfg.labs;
      if (labsLeft && have("kleines_forschungslabor") < (cfg.labsBeforeMoon || 0)) return want("kleines_forschungslabor");
      if (labsLeft && cfg.moonMix > 0 && labsSinceMoon < cfg.moonMix && have("mondbergwerk") > 0) return want("kleines_forschungslabor");
      return want("mondbergwerk");
    }
    // satisfaction: falling and getting low -> Stadtzentrum, Park, Taverne
    // ... also when the minimum credit production needs a higher tax than satisfaction bears
    // (with credits to spare only when even the lowest rate does not stop the fall: a lower tax is cheaper)
    const floorLoss = credits > 3 * (TAX_RESERVE || 100) ? (cfg.taxMin / 100) * Math.max(1, Math.ceil(pop / 500)) * cfg.gravity : satLoss();
    // (credits at the end: after the targets, satisfaction buildings while the rate satisfaction bears brings less than the
    // missing credits within two days)
    const endShort = CREDIT_END > 0 && goals.every(g => reached[g] != null) && credits < CREDIT_END && used > 0 && creditRate(Math.max(cfg.taxMin, Math.min(cfg.taxMax, sustainableTax()))) < (CREDIT_END - credits) / 48;
    if ((satBonus() - floorLoss < 0 && sat < cfg.satMin) || creditsShort() || endShort) {
      // in this order (the Taverne costs much energy and uses energy and chemicals); one that can be paid
      // now comes before one that waits for resources as a variant (parks need water, then a Taverne
      // instead; costs energy, so not always better)
      const open = ["stadtzentrum", "park", "taverne_zum_volltrunkenen_raumfahrer"].filter(id => B[id] && reqOk(B[id]) && have(id) < B[id].max);
      const now = cfg.satFallback ? open.find(id => !lack(cost(id)).length) : null; // variant
      if (now || open.length) return want(now || open[0]);
    }
    // water for the inhabitants: a Tauchsieder needs 20 Eis/h, so first a crusher when ice is short
    // water and ice only before they run out (also for the inhabitants still to come); iron, steel,
    // chemicals and energy come first
    // (a crusher first only when ice for the water heater is missing in production and in stock)
    if ((cfg.leanWater !== false) ? waterShort() : n.wasser < 0) return want(n.eis < 20 && st.eis < 20 * 48 ? "design_ice_crusher_sirius_corp" : "tauchsieder_mk4");
    if ((cfg.leanWater !== false) ? iceShort() : n.eis < 0) return want("design_ice_crusher_sirius_corp");
    if (done.has("chemische_reaktionen") && !have("kleine_chemiefabrik")) return want("kleine_chemiefabrik");
    if (done.has("computer") && !have("universitaet")) return want("universitaet");
    if (done.has("raumfahrt") && !have("kontrollzentrum_mit_startrampe")) return want("kontrollzentrum_mit_startrampe");
    if (cap - used < 60) return want(house());
    if (!(cfg.leanWater !== false) && have("kleines_forschungslabor") && !have("design_ice_crusher_sirius_corp")) return want("design_ice_crusher_sirius_corp");
    if (!(cfg.leanWater !== false) && have("design_ice_crusher_sirius_corp") && !have("tauchsieder_mk4")) return want("tauchsieder_mk4");
    if (have("kleines_forschungslabor") < cfg.labs) return want("kleines_forschungslabor");
    // large labs (option): the supercomputer first, it is needed for their research and adds 13 %
    if (cfg.extra && cfg.extra.includes("semiintelligente_ki_technik")) {
      if (reqOk(B.planetarer_supercomputer) && !have("planetarer_supercomputer")) return want("planetarer_supercomputer");
      // at most as many as set (user, 2026-12-25: "ein Limit für große Forschungslabore")
      if (reqOk(B.grosses_forschungslabor) && have("grosses_forschungslabor") < (cfg.bigLabs ?? Infinity)) return want("grosses_forschungslabor");
    }
    // small labs complete (more would bring few points): income for the big buildings still to come
    const more = () => roleBuilding() || (have("kleine_eisenmine") < cfg.maxMines ? want("kleine_eisenmine") : null);
    const pending = ["universitaet", "kontrollzentrum_mit_startrampe"].filter(b => !have(b));
    if (!pending.length) return more();
    const need = {};
    for (const b of pending) for (const [k, v] of Object.entries(B[b].c)) need[k] = (need[k] || 0) + v;
    const [h, what] = hoursFor(need, n);
    if (!what || h < 24 || have("kleine_eisenmine") >= cfg.maxMines) return more();
    return want(what === "energie" ? power() : PRODUCER[what] || "kleine_eisenmine");
  }

  // Something useful for the idle queue while ``target`` cannot start: affordable now, and paid only
  // with resources the target does not lack (so the target is not delayed).
  // fillers are iron, steel and chemistry (and houses with the setting) (user, 2026-12-24: solar panels had
  // filled gaps beyond their price limit; solar panels only up to that limit); energy, labs, ice and water
  // otherwise come only where the plan needs them
  const FILLERS = () => ["kleine_eisenmine", house(), "solarplatten", "kleines_stahlwerk", "kleine_chemiefabrik"];
  // inhabitants that grow within h hours, as far as there is housing room
  const grows = h => {
    const rate = (pop < 1000 ? cfg.growthLow ?? 5 : cfg.growth ?? 2) / 100 * (1 + growthPct / 100);
    return Math.min(Math.max(0, cap - pop), pop * (Math.pow(1 + rate, h) - 1));
  };
  // a filler that leaves the plan as it is (user, 2026-12-24: such gaps can take any building): finished before
  // the waited-for building could start anyway (its resources and workers), and taking nothing it waits for
  function freeGap(fid, target) {
    if (!target || !B[target]) return true;
    const tc = cost(target), n0 = net(), fc = cost(fid);
    const etaOf = stock => Math.max(0, ...Object.keys(tc).filter(k => k !== "credits" && stock[k] < tc[k]).map(k => n0[k] > 0 ? (tc[k] - stock[k]) / n0[k] : Infinity));
    let ready = etaOf(st);
    const need = (B[target].p || 0) - free();
    if (need > 0) { const rate = (pop < 1000 ? cfg.growthLow ?? 5 : cfg.growth ?? 2) / 100 * pop; ready = Math.max(ready, rate > 0 ? need / rate : Infinity); }
    if (buildHours(fid) > ready + 0.1) return false;
    const after = { ...st };
    for (const [k, v] of Object.entries(fc)) if (k !== "credits") after[k] -= v;
    if (etaOf(after) > ready + 0.1) return false;
    return !(B[fid].p > 0 && B[target].p > 0 && free() - B[fid].p + grows(buildHours(fid)) < B[target].p);
  }
  function filler(target) {
    const tc = target ? cost(target) : {};
    const short = new Set(Object.keys(tc).filter(k => st[k] < tc[k]));
    const needPop = target && free() < B[target].p;
    // hours until the target is affordable from a given stock (Infinity if a short resource does not grow)
    const n0 = net();
    const eta = stock => Math.max(0, ...[...short].map(k => (tc[k] - stock[k]) <= 0 ? 0 : n0[k] > 0 ? (tc[k] - stock[k]) / n0[k] : Infinity));
    const eta0 = eta(st);
    // iron stockpiled (more than 3000 and the balance clearly positive): the iron mine only as the last
    // filler, so a gap is still filled when nothing else fits
    const ironFull = st.eisen > 3000 && n0.eisen > 100;
    const list = ironFull ? [...FILLERS().filter(x => x !== "kleine_eisenmine"), "kleine_eisenmine"] : FILLERS();
    const fits = (id, strict) => {
      const b = B[id], c = cost(id);
      if (id === target || !reqOk(b) || (b.max && have(id) >= b.max) || lack(c).length || (b.p > 0 && free() < b.p)) return false;
      if (id === "kleines_forschungslabor" && have(id) >= cfg.labs) return false;
      if (id === "kleine_eisenmine" && have(id) >= cfg.maxMines && !cfg.ratios) return false; // the ratio decides in V2
      if (id === "kleines_stahlwerk" && net().eisen < 40) return false;
      // no stockpiling producers without need: ice only while it is short, water likewise
      if (id === "design_ice_crusher_sirius_corp" && ((cfg.leanWater !== false) ? !iceShort() : net().eis > 40)) return false;
      if (id === "tauchsieder_mk4" && ((cfg.leanWater !== false) ? !waterShort() : net().wasser > 20)) return false;
      if (id === "kleine_chemiefabrik" && !cfg.ratios && cfg.role !== "chemie" && !(cfg.role === "allround" && id === rb) && net().chemie > 100) return false;
      if (!cfg.alwaysFill && Object.keys(c).some(k => short.has(k))) return false;
      // nor, with "Bauschlange immer füllen", eat what the waited-for building lacks: its running use of a short
      // resource (steel works use energy) never, its cost only if the target is not pushed back by it
      // (user, 2026-12-24: the moon mine waited for days behind steel works and mines)
      if (Object.entries(b.cons || {}).some(([k, v]) => v > 0 && short.has(k))) return false;
      // a filler must not take the workers the waited-for building needs, counting the inhabitants that grow
      // while the filler is built (variant; as far as there is housing room): e.g. 100 missing, +50/h, a 3 h
      // mine with 10 workers is fine; otherwise only buildings with few or no workers
      // (with a buffer of 10: housing that only just fits, e.g. 400 free of 900 with 1010 places before a
      // university, is too tight; a house afterwards does not bring people at once)
      if (target && B[target].p && b.p && (free() - b.p + (cfg.growFill ? grows(buildHours(id)) : 0) < B[target].p + 10 || cap - used - b.p < B[target].p + 10)) return false;
      // variant: with one building at a time a filler must not push the target back: what it takes from a short
      // resource has to grow back while the filler is being built anyway
      if (Object.keys(c).some(k => short.has(k)) && !(strict === "own" && paysBack(id))) {
        const after = { ...st };
        for (const [k, v] of Object.entries(c)) after[k] -= v;
        if (eta(after) > Math.max(eta0, buildHours(id)) + 0.1) return false;
      }
      if (id === "solarplatten" && c.eisen > cfg.solarLimit) return false;
      // houses as fillers only with the setting (off by default: the members do not want them), and then only
      // when the inhabitants would reach the housing places within 12 hours (variant: its build
      // time plus 2 hours, fewer houses; early on growth is fast and houses pay off, later fewer are better): empty
      // places do not speed up growth, and houses cost the iron the queue waits for
      if ((id === "kleines_haus" || id === "mittleres_haus" || id === "grosses_haus") && (!cfg.houseFill || cap - used > 400 || cap - pop > pop * ((pop < 1000 ? cfg.growthLow ?? 5 : cfg.growth ?? 2) / 100) * (cfg.fewHouses ? buildHours(id) + 2 : 12))) return false;
      return true;
    };
    // a producer of what the waited-for building lacks may spend some of it, if it earns that back before the
    // building could start anyway (an iron mine while it waits for iron)
    function paysBack(id) {
      const b = B[id], c = cost(id);
      return Object.keys(c).filter(k => short.has(k)).every(k => {
        const prod = (b.prod || {})[k] || 0;
        const wait = n0[k] > 0 ? (tc[k] - st[k]) / n0[k] : Infinity;
        return prod > 0 && prod * (wait - buildHours(id)) >= c[k];
      });
    }
    // production ratio (V2, user, 2026-12-27): in a gap the producer of iron, steel, VV4A or chemicals. First what
    // the waited-for building still lacks (the longest wait first), then the resource furthest below its share of
    // the net production per hour (the role's ratio from the settings; without VV4A research the second table)
    if (cfg.ratios) {
      const P = { eisen: "kleine_eisenmine", stahl: "kleines_stahlwerk", vv4a: "vv4a_walzwerk", chemie: "kleine_chemiefabrik" };
      const vv = B.vv4a_walzwerk && reqOk(B.vv4a_walzwerk) && ((B.vv4a_walzwerk.prod || {}).vv4a > 0);
      const share = (vv ? cfg.ratios.vv : cfg.ratios.novv) || {};
      // only producers that can be built at all now (user, 2026-12-27: at the start the chemical factory was not
      // researched yet and steel works lacked iron, so iron counted as above its share and the queue stood still);
      // the shares are compared among these
      const keys = Object.keys(P).filter(k => B[P[k]] && reqOk(B[P[k]]) && (k !== "vv4a" || vv) && (share[k] || 0) > 0
        && !(k === "stahl" && n0.eisen < 40));
      const lackFirst = keys.filter(k => short.has(k)).sort((a, b) => {
        const w = k => n0[k] > 0 ? (tc[k] - st[k]) / n0[k] : Infinity;
        return w(b) - w(a);
      });
      const pos = Object.fromEntries(keys.map(k => [k, Math.max(0, n0[k] || 0)]));
      const sum = keys.reduce((a, k) => a + pos[k], 0) || 1;
      const sumShare = keys.reduce((a, k) => a + share[k], 0) || 1;
      // only resources below their share (user, 2026-12-27: one far above it, chemicals, must not fill the gaps
      // because the one below, iron, did not fit)
      const gap = k => share[k] / sumShare - pos[k] / sum;
      const below = keys.filter(k => gap(k) > -0.02).sort((a, b) => gap(b) - gap(a));
      // energy first when the producers would leave too little, or the waited-for building lacks it
      const eOk = id => n0.energie - ((B[id].cons || {}).energie || 0) >= (cfg.energyBuffer ?? 10);
      const pw = power();
      if ((short.has("energie") || n0.energie < (cfg.energyBuffer ?? 10)) && pw && B[pw] && fits(pw, short.has("energie") ? "own" : false)) return pw;
      // only in a gap that leaves the plan's timing as it is (user, 2026-12-27: "massive Verzögerungen schon am
      // Anfang im Gegensatz zum alten Zielplaner"); otherwise the fastest filler as before
      for (const k of [...new Set([...lackFirst, ...below])]) if (eOk(P[k]) && fits(P[k], short.has(k) ? "own" : false) && freeGap(P[k], target)) return P[k];
      // none of them fits such a gap: the fillers as in the Zielplaner (fastest first)
    }
    // the role in the alliance comes before the other fillers (user, 2026-12-24: fillers had pushed it out),
    // as long as energy and the other resources allow it and it does not push back the waited-for building
    const rb = cfg.roleFrom != null && t >= cfg.roleFrom ? roleBuilding() : null;
    const pick = list.find(id => fits(id, false));
    if (rb && rb !== pick && fits(rb, true)) { roleHit = true; return rb; }
    // a gap that leaves the plan as it is goes to the role's building, whenever in the plan (user,
    // 2026-12-24: "für Lückenfüller natürlich die Rolle beachten"); it costs the plan nothing
    const rbAny = cfg.role ? roleBuilding() : null;
    if (rbAny && rbAny !== pick && fits(rbAny, true) && freeGap(rbAny, target)) { roleHit = true; return rbAny; }
    if (pick) return pick;
    return null;
  }

  let sampleAt = 0, idle = 0, needNow = new Set();
  let low = {};
  const sliderLog = {}; // per converted resource: [time, level] whenever the slider changes (1, 0.5 or 0)
  const sl0 = k => (cfg.slider0 && cfg.slider0[k] != null && !isNaN(cfg.slider0[k]) ? cfg.slider0[k] : 1); // slider at the start
  const quietConv = {}; // slider setting per quiet window
  // own list (flexible planner): counts per entry ("5× kleine Eisenmine" = 5 more than at the start)
  if (fixB && fixRel) { const run = {}; for (const b of fixB) { run[b.id] = (run[b.id] ?? have(b.id)) + (b.n || 1); b.nr = run[b.id]; } fixRel = false; }
  const fixBAll = fixB ? fixB.map(b => ({ ...b })) : [], fixRAll = fixR ? [...fixR] : [];
  // the resources at the start, shown above the own list (rates of the first step)
  const startSnap = {}; snapMark(startSnap);
  while (t < limit) {
    // how far the list has got: the leading entries already started (buildings placed, research started or done)
    if (fixAct.length) {
      fixBDone = 0; while (fixBDone < fixBAll.length && (!B[fixBAll[fixBDone].id] || have(fixBAll[fixBDone].id) >= fixBAll[fixBDone].nr)) fixBDone++;
      fixRDone = 0; while (fixRDone < fixRAll.length && (!R[fixRAll[fixRDone]] || done.has(fixRAll[fixRDone]) || (research && research.id === fixRAll[fixRDone]))) fixRDone++;
    }
    while (fixAct.length && fixBDone >= fixAct[0].bAfter && fixRDone >= fixAct[0].rAfter && t >= holdUntil - 1e-9) {
      const a = fixAct.shift();
      // at the start of the entry that brought it (between two steps), not at the next step (user, 2026-12-28:
      // "4 Minuten nach Start des Ice Crusher")
      const ta = lastStartAt != null && lastStartAt > t - dt - 1e-9 && lastStartAt <= t + 1e-9 ? lastStartAt : t;
      actAt[a.i] = ta;
      if (a.type === "steuer") {
        tax = Math.max(0, Math.min(100, +a.pct || 0)); manualTax = true; lastTaxChange = t;
        events.push({ t: ta, kind: "steuer", pct: tax, n: `Steuersatz auf ${tax} % stellen`, act: true });
      } else if (a.type === "regler") manualSlider[a.res] = +a.level;
      else if (a.type === "lieferung") {
        // a delivery of resources from someone else (user, 2026-12-28), at the moment the entries above started
        for (const [k, v] of Object.entries(a.amt || {})) { if (k === "credits") credits += +v || 0; else if (k in st) st[k] += +v || 0; }
        events.push({ t: ta, kind: "lieferung", n: `Lieferung: ${FX_DELIV_TEXT(a.amt)}`, act: true });
      } else if (a.type === "warten") {
        holdUntil = t + Math.max(0, +a.hours || 0);
        events.push({ t: ta, kind: "warten", hours: +a.hours || 0, n: `Eigene Pause: ${+a.hours || 0} h`, act: true });
      }
    }
    if (fixOnly && listDone(t)) break; // own list only, and it is done (or empty)
    // finish buildings; what starts next starts at the exact finishing time, not at the next tick
    let freedAt = null;
    buildMoment = false; momentAt = null; // a building finished or started in this step (slider changes only then)
    for (const x of builds.filter(x => t >= x.end - 1e-9)) {
      freedAt = Math.max(freedAt ?? x.end, x.end);
      if (!x.id) { builds.splice(builds.indexOf(x), 1); events.push({ t: x.end, kind: "baufertig", n: x.name || "Bauauftrag", nr: 0 }); continue; }
      const b = B[x.id];
      if (b.fp) labBase += labValue(b.id, labBase);
      cnt[b.id]++;
      act = null;
      const fin = { t: x.end, kind: "baufertig", id: b.id, n: b.n, nr: cnt[b.id], ...(x.own ? { own: true } : {}) };
      events.push(fin);
      cap += b.cap;
      if (b.store) { const L = b.store.lv[cnt[b.id] - 1]; if (L) for (const k of b.store.res) scap[k] += L[2]; }
      pop += b.once;
      if (BOXRES[b.id]) st[BOXRES[b.id]] += +cfg.box[BOXRES[b.id]] || 0;
      builds.splice(builds.indexOf(x), 1);
      inProg[x.id]--;
      buildMoment = true; momentAt = Math.max(momentAt ?? x.end, x.end);
      bonus = D.B.reduce((s, b) => s + (b.sat || 0) * cnt[b.id], 0);
      snapMark(fin); // after what the building brings at once (relief box contents, inhabitants, satisfaction)
    }
    if (freedAt != null && checkGoals(freedAt)) { t = freedAt; break; }
    // start buildings while a slot is free
    // one building at a time; the other places are a waiting queue (1, with the settlement 2 until
    // Race into Space): they only matter for quiet hours
    const slots = 1;
    const waiting = 1 + (cnt.bauarbeitersiedlung_container_plumsklo && !done.has("race_into_space") ? 1 : 0);
    while (builds.length < slots) {
      // quiet hours: nothing new to start, except the buildings that were put into the waiting queue
      // before (1 waiting place, 2 with the settlement)
      const startAt = cfg.state && freedAt != null ? freedAt : t;
      let queued = false;
      if (isQuiet(startAt)) {
        const w = nextQuiet(startAt), key = Math.round(w[0] * 60);
        if ((quietQueued[key] || 0) >= waiting) break;
        queued = key;
      }
      // fixed plan (setting): the buildings in the stored order; what exists already is skipped, the
      // times come from the simulation. When the stored list is used up, the planner goes on freely
      let fixedId = null;
      // own list (flexible planner): counts per entry ("5× kleine Eisenmine" = 5 more than at the start)
      if (fixB) {
        while (fixB.length && (!B[fixB[0].id] || have(fixB[0].id) >= fixB[0].nr)) fixB.shift();
        fixedId = fixB.length ? fixB[0].id : null;
      }
      if (fixedId && fixWait && fixWait.id !== fixedId) fixWait = null;
      const chosen = choose(); // also with a fixed plan: it sets what the converters pause for
      const id = fixedId || chosen;
      const ready = x => x && reqOk(B[x]) && !(B[x].max && have(x) >= B[x].max) && !lack(cost(x)).length && (!(B[x].p > 0) || free() >= B[x].p); // no workers: also when more are employed than live here
      let pick = ready(id) ? id : null, fill = false;
      if (fixedId && !ready(fixedId) && t >= holdUntil) {
        const w = waitWhy(fixedId);
        // what was missing when it started waiting (user, 2026-12-28: "nicht wie viel fehlt"), counting what must stay
        const short = () => Object.fromEntries(lack(cost(fixedId)).map(([k, v]) => [k, Math.round(v + keepFor(k, v) - stock(k))]));
        if (!fixWait) fixWait = { id: fixedId, t, why: [w], short: short() };
        else { if (!fixWait.why.includes(w)) fixWait.why.push(w); for (const [k, v] of Object.entries(short())) if (!(k in fixWait.short)) fixWait.short[k] = v; }
      }
      roleHit = false;
      // fixed plan: while the next stored building waits, fillers that do not delay it may go first; when
      // it waits for a resource that is not produced at all (another start than stored), the planner's
      // own choice comes in between, so the fixed plan does not stall
      if (!pick && fixedId && !fixStrict) {
        const never = lack(cost(fixedId)).some(([k]) => k !== "credits" && (net()[k] || 0) <= 0);
        if (never && chosen !== fixedId && ready(chosen)) { pick = chosen; fill = true; }
      }
      if (!pick && !(fixedId && fixStrict)) { pick = filler(id); fill = !!pick; }
      // role window (see plan()): from then on the role's building also takes the place of a production
      // building the queue chose for itself (iron mines while only research is left)
      // (never a producer of a resource that is falling: that one is wanted for the shortage, e.g. a water heater)
      if (pick && !fixedId && cfg.roleFrom != null && t >= cfg.roleFrom && pick === roleBuilding() && (fill || FILLERS().includes(pick))) roleHit = true; // counts as the role's turn
      if (pick && !fixedId && cfg.roleFrom != null && t >= cfg.roleFrom && pick !== roleBuilding() && !(cfg.ratios && fill) && (fill || FILLERS().includes(pick))
        && !Object.keys(B[pick].prod || {}).some(k => net()[k] <= 0) && ready(roleBuilding())) { pick = roleBuilding(); fill = true; roleHit = true; }
      // (V2: a gap follows the ratio only)
      if (!pick && !fixedId && !(cfg.ratios && id) && ready(roleBuilding())) { pick = roleBuilding(); fill = !!id; roleHit = true; } // idle queue: the role's building
      if (fixOnly && !fixedId) pick = null; // own list only: nothing after it
      if (t < holdUntil) pick = null; // a pause of the own list
      if (!pick) {
        if (!builds.length && !isQuiet(t)) idle += dt; // nothing at all in the queue (quiet hours do not count)
        if (id) {
          waitId = id;
          const b = B[id], why = waitWhy(id);
          const w = `${b.n}: wartet auf ${why}`;
          if (w !== lastWait && t >= holdUntil && !(fixOnly && !fixedId)) { lastWait = w; events.push({ t, kind: "warten", n: w }); }
        }
        break;
      }
      if (Q && endsInQuiet(t, buildHours(pick)) && !(fixedId && fixStrict)) { // an exact list keeps its order
        // another useful building that runs at least until the end of the quiet hours
        const w = nextQuiet(t);
        const longer = [...new Set([id, ...FILLERS(), "kleines_forschungslabor", "kraftwerk_atomar", "kraftwerk_solar", "universitaet", "kontrollzentrum_mit_startrampe", "mondbergwerk", "kleine_chemiefabrik", "kleines_stahlwerk", "kleine_eisenmine"])]
          .filter(x => x && B[x] && ready(x) && t + buildHours(x) >= w[1] && !(x === "kleines_forschungslabor" && have(x) >= cfg.labs) && !(x === "kleine_eisenmine" && have(x) >= cfg.maxMines) && !(x === "kraftwerk_atomar" && have(x) + inProg[x] >= (cfg.maxNuclear ?? Infinity)))
          .sort((a, b2) => buildHours(a) - buildHours(b2));
        if (longer.length) { fill = longer[0] !== id; pick = longer[0]; }
      }
      const b = B[pick], c = cost(pick);
      const flex = fill && freeGap(pick, id); // before paying: the stock and workers as they are now
      pay(c);
      used += b.p;
      // after a sync the queue ends at real clock times between the ticks: start right then
      const ts = cfg.state && freedAt != null ? freedAt : t;
      if (queued !== false) quietQueued[queued] = (quietQueued[queued] || 0) + 1;
      const own = !!fixedId && pick === fixedId; // from the own list, not added by the planner
      const waited = own && fixWait && fixWait.id === pick && ts - fixWait.t >= 0.1 ? { h: ts - fixWait.t, why: fixWait.why.join("; dann "), short: fixWait.short } : null;
      if (own) fixWait = null;
      const atStart = {}; snapMark(atStart); // the stock right after paying (user, 2026-12-28)
      events.push({ t: ts, kind: "bau", cost: c, snapS: atStart.snap, ...(waited ? { waited } : {}), ...(own ? { own: true } : {}), id: pick, n: b.n, h: buildHours(pick), nr: have(pick) + 1, fill: fill ? B[id] && B[id].n : "", ...(flex ? { flex: true } : {}), slot: builds.length, ...(queued !== false ? { queued: true } : {}) });
      builds.push({ id: pick, end: ts + buildHours(pick), own });
      if (pick === "mondbergwerk") labsSinceMoon = 0; else if (pick === "kleines_forschungslabor") labsSinceMoon++;
      lastProgress = t;
      waitId = null;
      inProg[pick]++;
      buildMoment = true; lastStartAt = ts; momentAt = Math.max(momentAt ?? ts, ts);
      lastWait = "";
      if (roleHit && cfg.role === "allround") roleIdx++; // next building of the all-rounder's turn
      roleHit = false;
    }
    // spend Baufreiminuten: University and control centre first (600 min = the whole university), labs
    // otherwise; while one of the two big buildings is still to come, keep the rest for it
    const bigLeft = ["universitaet", "kontrollzentrum_mit_startrampe"].some(id => !cnt[id]);
    const BFM_FOR = bigLeft && bfm >= cfg.bfmReserve ? ["universitaet", "kontrollzentrum_mit_startrampe"] : ["universitaet", "kontrollzentrum_mit_startrampe", "kleines_forschungslabor"];
    while (bfm > 0) {
      const x = builds.filter(x => BFM_FOR.includes(x.id) && x.end - t > dt).sort((a, b) => b.end - a.end)[0];
      if (!x) break;
      const use = Math.min(bfm, Math.floor((x.end - t) * 60));
      if (use <= 0) break;
      x.end -= use / 60; bfm -= use;
      events.push({ t, kind: "bfm", id: x.id, n: `${use} Baufreiminuten auf ${B[x.id].n}` });
    }
    // research
    if (!research) {
      for (const r of storeResearch) if (R[r] && !done.has(r) && !order.includes(r)) order.unshift(r);
      const nr = order.find(x => !done.has(x));
      if (nr) for (const [k] of lack(R[nr].c)) needNow.add(k);
      if (order.every(id => done.has(id)) && checkGoals(t)) break;
      // research chosen as an option is not skipped: the goal waits until it is done; other research
      // may go first while it waits for a building
      const open = order.filter(id => !done.has(id));
      const chosen = new Set(cfg.extra || []);
      // (only the last target waits: earlier ones like "Staatsform" before the colony may come first)
      const last = goals[goals.length - 1];
      const allowed = open.some(id => chosen.has(id)) && open.some(id => id !== last) ? open.filter(id => id !== last) : open;
      // the next research in order waits for its resources as long as research may stand still;
      // otherwise (or while it waits for a building) a later one that can start goes first
      const head = allowed[0], maxIdle = cfg.noResearchIdle ? 0 : cfg.researchIdleMax ?? 2;
      if (researchWaitSince == null) researchWaitSince = t;
      const waitHead = head && reqOk(R[head]) && lack(R[head].c).length && t - researchWaitSince + hoursFor(R[head].c, net())[0] <= maxIdle;
      // while the next research waits, another may go first: one for the current target, or a short one
      // (at most 4 h) for a later target
      const current = goals.find(g => reached[g] == null);
      const later = id => goals.some(g => g !== current && needFor[g] && needFor[g].has(id)) && !(current && needFor[current] && needFor[current].has(id)) && !(current === goals[0] && extraNeed.has(id));
      const canStart = id => reqOk(R[id]) && !lack(R[id].c).length && (!later(id) || id === head || R[id].fp / Math.max(fpRate(), 1) <= 4);
      let next = waitHead ? head : allowed.find(canStart) || head;
      if (fixR) {
        while (fixR.length && (!R[fixR[0]] || done.has(fixR[0]))) fixR.shift();
        if (fixR.length) next = fixR[0];
        else if (fixOnly) next = null; // own list only: no research beyond it
        if (t < holdUntil) next = null; // a pause of the own list
      }
      if (Q && !(fixR && fixR.length) && next && fpRate() > 0 && endsInQuiet(t, R[next].fp / fpRate())) {
        const w = nextQuiet(t);
        const through = allowed.filter(canStart).find(x => t + R[x].fp / fpRate() >= w[1]);
        if (through) next = through;
      }
      const r = R[next];
      // the next research of the own list while it cannot start (user, 2026-12-28: delays of research too)
      const ownNext = fixR && fixR.length && R[fixR[0]] && !done.has(fixR[0]) ? fixR[0] : null;
      // counted only once the entries above it in the list have started (its turn has come)
      const rIdx = fixR ? fixRAll.length - fixR.length : 0, rAfter = ((cfg.fixed && cfg.fixed.researchAfter) || [])[rIdx] || 0;
      let bStarted = 0; while (bStarted < fixBAll.length && B[fixBAll[bStarted].id] && have(fixBAll[bStarted].id) >= fixBAll[bStarted].nr) bStarted++;
      if (ownNext && bStarted >= rAfter && !(r && next === ownNext && !isQuiet(t) && t >= holdUntil && reqOk(r) && !lack(r.c).length && fpRate() > 0)) {
        const rr = R[ownNext];
        const why = t < holdUntil ? "eigene Pause" : isQuiet(t) ? "Ruhezeit"
          : !reqOk(rr) ? [...(rr.rr || []).filter(x => !done.has(x)).map(x => `Forschung ${(R[x] || {}).n || x}`), ...(rr.br || []).filter(x => !(cnt[x] > 0)).map(x => `Gebäude ${(B[x] || {}).n || x}${inProg[x] ? " (im Bau)" : ""}`)].join(", ") || "Voraussetzung"
          : lack(rr.c).length ? lack(rr.c).map(([k]) => RES_NAME[k] || k).join(", ") : fpRate() <= 0 ? "Forschungspunkte (kein Labor)" : "Voraussetzung";
        const short = Object.fromEntries(lack(rr.c).map(([k, v]) => [k, Math.round(v + keepFor(k, v) - stock(k))]));
        if (!fixRWait || fixRWait.id !== ownNext) fixRWait = { id: ownNext, t, why: [why], short };
        else { if (!fixRWait.why.includes(why)) fixRWait.why.push(why); for (const [k, v] of Object.entries(short)) if (!(k in fixRWait.short)) fixRWait.short[k] = v; }
      }
      if (!r || isQuiet(t)) { /* nothing left to research, or quiet hours: nothing new to start */ }
      else if (reqOk(r) && !lack(r.c).length && fpRate() > 0) {
        for (const [k, v] of Object.entries(r.c)) st[k] -= v;
        // exact start: when the previous research ended or the lab that brought the points was finished
        const rs = researchEndedAt != null && t - researchEndedAt <= dt + 1e-9 ? researchEndedAt : freedAt ?? t;
        research = { id: next, left: r.fp - fpRate() * (t - rs), start: rs };
        researchWaitSince = null;
        const ownR = !!(fixR && fixR[0] === next);
        if (ownR) fixR.shift();
        const waitedR = ownR && fixRWait && fixRWait.id === next && rs - fixRWait.t >= 0.1 ? { h: rs - fixRWait.t, why: fixRWait.why.join("; dann "), short: fixRWait.short } : null;
        if (ownR) fixRWait = null;
        research.own = ownR;
        const atStart = {}; snapMark(atStart);
        lastStartAt = rs;
        events.push({ t: rs, kind: "forschung", cost: r.c, snapS: atStart.snap, ...(waitedR ? { waited: waitedR } : {}), id: next, n: r.n, fp: r.fp, ...(ownR ? { own: true } : {}) });
        lastProgress = t;
      } else { wasted += fpRate() * dt; if (fpRate() > 0 && !isQuiet(t)) researchIdle += dt; }
    }
    if (research) {
      // the research running at the time of the snapshot: the game's finishing time gives the points still
      // missing at the FP/h of that moment; from then on it runs at the planner's FP/h, so a lab finished during
      // it speeds it up as in the game (user, 2026-12-27: "sie wird schneller, weil ab der Fertigstellung sind
      // mehr FP zur Verfügung")
      if (research.until != null && fpRate() > 0) { research.left = Math.max(0, research.until - t) * fpRate(); research.until = null; }
      let te = t + dt; // exact end within this tick
      if (fpRate() <= 0) { /* no lab finished: no research points, nothing moves */ }
      else if (research.until != null) { if (t + dt >= research.until) { te = Math.max(t, research.until); research.left = 0; } }
      else {
        const rate = fpRate();
        if (research.left <= rate * dt) te = t + Math.max(0, research.left) / rate;
        research.left -= rate * dt;
      }
      if (research.left <= 0) {
        researchEndedAt = te;
        if (!research.id) {
          events.push({ t: te, kind: "fertig", n: research.name || "laufende Forschung", start: research.start });
          research = null;
        } else {
          const r = R[research.id];
          done.add(r.id);
          growthPct += r.g || 0;
          if (cfg.bfm) bfm += r.bfm || 0; // only when the game has them (setting; not yet in the alpha)
          const fin = { t: te, kind: "fertig", id: r.id, n: r.n, start: research.start, ...(research.own ? { own: true } : {}) };
          events.push(fin); snapMark(fin);
          research = null;
          if (checkGoals(te)) { t = te; break; }
        }
      }
    }
    needNow = new Set(rootId && !cnt[rootId] || rootId === "kleines_forschungslabor" ? lack(cost(rootId)).map(([k]) => k) : []);
    if (waitId) for (const [k] of lack(cost(waitId))) needNow.add(k);
    if (!research) { const nr = order.find(x => !done.has(x)); if (nr) for (const [k] of lack(R[nr].c)) needNow.add(k); }
    // production: ordinary buildings first, then converters (steel, water, power plant) with what is left;
    // a converter runs only as far as its inputs reach, like the game's "Rohstoffumwandlung"
    for (const k of RES) st[k] += (+cfg.base[k] || 0) * dt;
    credits += (+cfg.base.credits || 0) * dt; // deliveries from others (credits are kept apart)
    // (per hour, summed once while the buildings, the 20 % satisfaction rule and the government stay the same)
    const pf = prodFactor(), gv = gov();
    if (prodRate.act !== active() || prodRate.pf !== pf || prodRate.gv !== gv) {
      const r = Object.fromEntries(RES.map(k => [k, 0]));
      for (const b of active()) {
        if (b.conv) continue;
        const e = ENT[b.id], c = cnt[b.id];
        for (const [k, v] of e.p) r[k] += v * c * pf * govProd(b, k);
        for (const [k, v] of e.c) r[k] -= v * c;
      }
      prodRate = { act: active(), pf, gv, r: RES.map(k => [k, r[k]]).filter(([, v]) => v) };
    }
    flow = {};
    for (const [k, v] of prodRate.r) { st[k] += v * dt; flow[k] = (flow[k] || 0) + v * dt; }
    st.wasser -= pop * cfg.waterPerPop * dt; flow.wasser = (flow.wasser || 0) - pop * cfg.waterPerPop * dt;
    // converters: power plants that burn chemicals or water first, so their energy counts before the
    // check; then steel and water with what is left
    const energyFirst = convOrder();
    for (const b of energyFirst) {
      if (b === null) { if (st.energie < 0) { notes.add("Energie reicht zeitweise nicht"); short += dt; st.energie = 0; } continue; }
      // slider down: convert only up to what the next building needs plus a buffer (for water also a
      // day of drinking water), so steel works do not eat the iron the next building is waiting for
      // and only from input beyond what the next building needs itself (iron first, then the surplus)
      const e = ENT[b.id], out = e.p[0][0], input = (e.c.find(([k]) => k !== "energie") || [])[0];
      let off = false;
      if (out !== "energie" && cfg.convMode === "surplus") {
        const c = rootId ? cost(rootId) : {};
        const keep = (out === "wasser" ? 24 * pop * cfg.waterPerPop + 100 : 200) + keepMin(out);
        off = st[out] >= (c[out] || 0) + keep || st[input] <= (c[input] || 0);
      } else if (out !== "energie" && needNow.has(input) && !needNow.has(out) && st[out] >= 100 + keepMin(out)) off = true;
      // slider at 0 % while there is enough steel in stock (the works stays ready for later)
      if (out === "stahl" && cfg.steelKeep != null && !needNow.has("stahl") && st.stahl >= cfg.steelKeep + ((rootId && cost(rootId).stahl) || 0)) off = true;
      let level = 1;
      if (out !== "energie") {
        const log = sliderLog[out] || (sliderLog[out] = []);
        level = off ? 0 : 1;
        // quiet hours (user, 2026-12-24): nobody moves the slider then. It is set once for the whole window
        // when it starts: running, unless the input it eats is needed by the building due at the window's end
        if (isQuiet(t)) {
          const w = nextQuiet(t), key = out + "|" + Math.round(w[0] * 60);
          if (quietConv[key] == null) {
            const hrs = w[1] - t, nIn = net()[input] || 0, c = rootId ? cost(rootId) : {};
            quietConv[key] = !!(input && c[input] && st[input] + nIn * hrs < c[input] + keepMin(input));
          }
          level = quietConv[key] ? 0 : 1;
        }
        // a given slider schedule (fewer moves, see plan()): [[from, level], …] in hours
        const plan0 = cfg.sliderPlan && cfg.sliderPlan[out];
        if (plan0) { level = 1; for (const [from, l] of plan0) if (from <= t + 1e-9) level = l; else break; }
        // the flexible planner moves a slider only when a building is finished or a new one starts (user,
        // 2026-12-28), so it fits the moments the member is in the game anyway
        // (with nothing in the building queue a change is allowed, else a building waiting for steel would wait forever)
        if (!buildMoment && builds.length) level = log.length ? log[log.length - 1][1] : sl0(out);
        if (manualSlider[out] != null) level = manualSlider[out]; // set by the own list
        // (a change for the quiet window is set just before it starts)
        // the change at the exact moment the building finished or started, not at the end of the step
        const at = momentAt != null && momentAt > t - dt - 1e-9 ? momentAt : lastStartAt != null && lastStartAt > t - dt - 1e-9 ? lastStartAt : t;
        if (log.length ? log[log.length - 1][1] !== level : level !== sl0(out)) log.push([isQuiet(t) ? Math.max(log.length ? log[log.length - 1][0] : 0, nextQuiet(t)[0] - 1 / 60) : at, level, manualSlider[out] != null]);
      }
      if (!level) continue;
      let f = level;
      for (const [k, v] of e.c) f = Math.min(f, Math.max(0, st[k]) / (v * cnt[b.id] * dt));
      for (const [k, v] of e.c) { st[k] -= v * cnt[b.id] * dt * f; flow[k] = (flow[k] || 0) - v * cnt[b.id] * dt * f; }
      for (const [k, v] of e.p) { const d = v * cnt[b.id] * dt * f * prodFactor() * govProd(b, k); st[k] += d; flow[k] = (flow[k] || 0) + d; }
    }
    // the production the pasted page shows (user, 2026-12-28: 330 in the game, 320 in the plan): the gap of the
    // first step (bonuses the plan does not know) is added from then on; big gaps are left alone (other planet)
    if (S && S.rates && rateAdj == null) {
      rateAdj = {};
      for (const k of ["eisen", "chemie", "eis", "energie"]) {
        if (S.rates[k] == null) continue;
        const gap = S.rates[k] - (flow[k] || 0) / dt;
        if (Math.abs(gap) >= 0.5 && Math.abs(gap) <= Math.max(50, 0.3 * Math.abs(S.rates[k]))) rateAdj[k] = gap;
      }
    }
    if (rateAdj) for (const [k, v] of Object.entries(rateAdj)) { st[k] += v * dt; flow[k] = (flow[k] || 0) + v * dt; }
    if (st.wasser < 0) { notes.add("Wasser reicht zeitweise nicht"); short += dt; }
    for (const k of RES) if (st[k] < 0) st[k] = 0;
    // storage limits: what does not fit is lost (noted once per resource)
    for (const k in scap) if (st[k] > scap[k]) {
      st[k] = scap[k];
      if (fullAt[k] == null) { fullAt[k] = t; notes.add(`${{ chemie: "Chemie", eis: "Eis", wasser: "Wasser", energie: "Energie" }[k]}-Lager voll ab Tag ${Math.floor(t / 24) + 1} (Überschuss verfällt)`); }
    }
    snapFill(dt);
    // taxes: the normal rate while the credit stock lasts; when it falls below the reserve, the lowest
    // rate at which credits stop shrinking (checked every hour)
    // the flexible planner changes the tax only when a building is finished or a new one starts (user, 2026-12-28);
    // with nothing in the building queue still every hour
    if (cfg.autoTax && !manualTax && (buildMoment || (!builds.length && t >= sampleAt))) {
      const keep = 1 - (+cfg.allyTax || 0) / 100;
      const need = used > 0 ? Math.ceil((100 * 0.02 * Math.max(0, pop - used)) / (INCOME_F() * taxUsed() * keep)) : cfg.taxMin;
      // never trade satisfaction below the threshold for credits: the tax may only rise while
      // satisfaction stays above it (and does not fall with the higher rate); otherwise credits run negative
      const steps = Math.max(1, Math.ceil(pop / 500)) * cfg.gravity;
      // at or below the threshold: a little under that rate, so satisfaction recovers without a trip to the minimum
      const bearable = Math.floor((100 * Math.max(0, satBonus())) / steps) - (sat > cfg.satMin ? 0 : 5);
      // credits must never reach 0: below the reserve the tax may rise even if satisfaction falls,
      // as long as it stays clear of the 20 % where production halves
      let cap = Math.max(cfg.taxMin, Math.min(cfg.taxMax, sat > cfg.satMin + 10 || (credits < TAX_RESERVE && sat > 30) ? cfg.taxMax : bearable));
      // last resort before the minus: any rate that stops the loss, as long as satisfaction is above 20 %
      if (credits < Math.max(20, TAX_RESERVE / 4) && sat > 20) cap = 100;
      // a building that costs credits (supercomputer, large lab): save up for it with a higher rate,
      // as far as satisfaction allows; otherwise just stop the loss below the reserve
      const allReached = goals.every(g => reached[g] != null);
      const saveFor = Math.max((rootId && cost(rootId).credits) || 0, CREDIT_END > 0 && allReached ? CREDIT_END - TAX_RESERVE : 0);
      // minimum credit production per hour (setting): the rate that brings at least that much
      const minProd = +cfg.creditMin || 0;
      const needMin = minProd > 0 && used > 0 ? Math.ceil((100 * (0.02 * Math.max(0, pop - used) + minProd)) / (INCOME_F() * taxUsed() * keep)) : cfg.taxMin;
      // the minimum production only up to the rate satisfaction bears for good (more needs
      // satisfaction buildings, which the queue then builds)
      // with plenty of credits and satisfaction well above the threshold: the highest rate satisfaction
      // bears for good (credits keep their value for later projects); near the threshold the lowest rate
      // with the minimum production, so satisfaction builds a buffer for times short of credits
      // (down below threshold + 15, up again above threshold + 30)
      if (sat < cfg.satMin + 15) keepHigh = false; else if (sat > cfg.satMin + 30) keepHigh = true;
      let next = credits > TAX_RESERVE + saveFor ? Math.max(cfg.taxMin, Math.min(cap, keepHigh ? Math.max(sustainableTax(), needMin) : Math.min(sustainableTax(), needMin)))
        : credits >= TAX_RESERVE ? Math.min(cap, Math.max(cfg.taxMin, need + 10))
        : Math.min(cap, Math.max(cfg.taxMin, need));
      // credits at the end: once all targets are reached, the highest rate satisfaction bears until they are there
      if (CREDIT_END > 0 && allReached && credits < CREDIT_END) next = Math.max(next, Math.min(cap, Math.max(cfg.taxMin, sustainableTax(), need)));
      // no lower rate while satisfaction does not sink at the current one: satisfaction stops at 100 %,
      // a lower rate would only give away credits
      if (next < tax && sat > cfg.satMin && satBonus() - satLoss() >= 0) next = tax;
      // after a cut for satisfaction: no rise again until it is 5 points above the threshold
      if (next > tax && credits > TAX_RESERVE + saveFor && sat < cfg.satMin + 5) next = tax;
      // ... nor while satisfaction stays above the threshold for two more days at the current rate
      if (next < tax && credits > TAX_RESERVE + saveFor && sat > cfg.satMin && (sat - cfg.satMin) / Math.max(1e-9, satLoss() - satBonus()) > 48) next = tax;
      // no small steps: a change of less than 5 points is not worth a visit to the game (the rate still
      // in place keeps doing its job a while longer); credits running out still count at once
      if (Math.abs(next - tax) < (cfg.taxStep ?? 5) && credits >= TAX_RESERVE && next !== cfg.taxMin && !(next < tax && sat <= cfg.satMin + 2)) next = tax;
      // calmer (variant): a rate that keeps credits from shrinking stays while credits are near the reserve
      // and satisfaction is above the threshold, instead of dropping to the minimum and back
      if (cfg.taxCalm && next < tax && credits <= TAX_RESERVE + saveFor + 150 && tax >= need && sat > cfg.satMin) next = tax;
      // the plan ends healthy: during the last research toward the goal the rate does not let credits shrink
      if (endPhase() && next < need && need <= cap) next = need;
      // change the rate at most every few hours (setting), except shortly before the credits run out;
      // never in quiet hours
      const urgent = credits < Math.max(20, TAX_RESERVE / 4);
      if (next !== tax && !isQuiet(t) && (urgent || t - lastTaxChange >= (cfg.taxEvery ?? 3))) {
        tax = next; lastTaxChange = t;
        events.push({ t: buildMoment && momentAt != null && momentAt > t - dt - 1e-9 ? momentAt : t, kind: "steuer", pct: tax, n: `Steuersatz auf ${tax} % stellen` });
      }
    }
    const income = INCOME_F() * taxUsed() * tax / 100;
    credits += (income - 0.02 * Math.max(0, pop - used)) * dt;
    // alliance tax (income tax): once a day a share of the income since the last settlement
    allyIncome += income * dt;
    if (t >= allyNext) { const due = allyIncome * (+cfg.allyTax || 0) / 100; if (due > 0) credits -= due; allyIncome = 0; allyNext += 24; }
    sat = Math.max(0, Math.min(100, sat + (satBonus() - satLoss()) * dt));
    minSat = Math.min(minSat, sat); minCredits = Math.min(minCredits, credits);
    if (sat < 20) notes.add("Zufriedenheit zeitweise unter 20 % (Produktion halbiert)");
    if (credits < 0) notes.add("Credits zeitweise im Minus");
    // growth: a share of the inhabitants per hour as long as there is room (game, alpha update: 5 % below
    // 1,000 inhabitants, then 2 %); more empty places do not make it faster
    const rate = pop < 1000 ? cfg.growthLow ?? 5 : cfg.growth ?? 2;
    pop = Math.min(cap, pop + (rate / 100) * (1 + growthPct / 100) * pop * dt);
    // lowest stock of each resource within the hour: what could be given away without delaying anything
    for (const k of RES) if (k !== "credits") low[k] = Math.min(low[k] ?? Infinity, st[k] - keepMin(k));
    low.credits = Math.min(low.credits ?? Infinity, credits - (cfg.creditReserve || 0));
    if (t >= sampleAt) { samples.push({ t, fp: fpRate(), pop, cap, sat, credits, low }); low = {}; sampleAt += 1; }
    // all targets reached, waiting for the credits at the end
    if (CREDIT_END > 0 && goals.every(g => reached[g] != null) && creditEndOk(t)) break;
    if (t - lastProgress > 7 * 24 && !(CREDIT_END > 0 && goals.every(g => reached[g] != null))) { notes.add("Plan kommt nicht weiter: eine Woche lang kein neuer Bau und keine neue Forschung"); break; }
    // strategy search only: a run already invalid for good (two days without energy or water, or credits
    // deep in the minus) stops early instead of running on to 90 days
    if (cfg.abortBad && (short > 48 || minCredits < -1000)) { aborted = true; break; }
    t += dt;
  }
  const goal = (fixOnly ? listEnd != null : goals.every(g => reached[g] != null)) && (CREDIT_END <= 0 || creditEndAt != null);
  if (CREDIT_END > 0 && goals.every(g => reached[g] != null) && creditEndAt == null) notes.add(`Creditziel ${CREDIT_END.toLocaleString("de-DE")} nicht erreicht (am Ende ${Math.round(credits).toLocaleString("de-DE")})`);
  // slider hints: settings that last at least an hour; shorter ones count to the setting before
  const SLIDER = { stahl: "Stahlproduktion", wasser: "Wasserproduktion" };
  let sliderMoves = 0;
  for (const [res, log] of Object.entries(sliderLog)) {
    const segs = [];
    let last = 0, lv = sl0(res), man = false; // man: set by the own list (not added by the planner)
    for (const [t0, l, m] of log) { if (t0 > last) segs.push([last, t0, lv, man]); last = Math.max(last, t0); lv = l; man = !!m; }
    if (t > last) segs.push([last, t, lv, man]);
    const kept = [];
    for (const sg of segs) {
      const prev = kept[kept.length - 1];
      if (prev && (sg[1] - sg[0] < 1 || prev[2] === sg[2])) prev[1] = sg[1];
      else kept.push([...sg]);
    }
    let shown = sl0(res);
    for (const [a, , l, m] of kept) {
      if (l === shown) continue;
      const word = l === 0 ? "auf 0 % stellen" : l === 0.5 ? "auf 50 % stellen" : "wieder auf 100 % stellen";
      events.push({ t: a, kind: "regler", res, level: l, ...(m ? { own: true } : {}), n: `${SLIDER[res] || res} ${word}` });
      sliderMoves++;
      shown = l;
    }
  }
  // same minute: finished buildings first, then what starts with them
  const rank = e => (e.kind === "baufertig" ? 0 : 1);
  events.sort((x, y) => Math.round(x.t * 60) - Math.round(y.t * 60) || rank(x) - rank(y));
  // how long each wait lasts: until the next building starts
  events.forEach((e, i) => {
    if (e.kind !== "warten") return;
    const next = events.slice(i + 1).find(x => x.kind === "bau");
    const min = Math.round(((next ? next.t : t) - e.t) * 60);
    e.n += min < 60 ? ` (${min} min)` : ` (${Math.floor(min / 60)} h ${min % 60} min)`;
  });
  // once the last research toward the goal is running, no building moves the goal any more (only one that
  // brings research points would speed it up): those buildings are free gaps too
  const lastGoal = goals[goals.length - 1];
  if (R[lastGoal] && reached[lastGoal] != null) {
    const lastStart = events.filter(e => e.kind === "forschung" && e.t <= reached[lastGoal]).reduce((a, e) => Math.max(a, e.t), -1);
    if (lastStart >= 0) for (const e of events) if (e.kind === "bau" && e.t >= lastStart - 1e-9 && e.t < reached[lastGoal] && B[e.id] && !B[e.id].fp) e.flex = true;
  }
  // after the goal: what still shrinks (the plan ends at the goal; user, 2026-12-24)
  if (goal) {
    const n1 = net(), cr = INCOME_F() * taxUsed() * tax / 100 * (1 - (+cfg.allyTax || 0) / 100) - 0.02 * Math.max(0, pop - used) + (+cfg.base.credits || 0);
    const e1 = energyCore();
    if (e1 < -0.5) notes.add(`Energie sinkt nach dem Ziel um ${Math.round(-e1)}/h`);
    if (n1.wasser < -0.5) notes.add(`Wasser sinkt nach dem Ziel um ${Math.round(-n1.wasser)}/h`);
    if (cr < -0.5) notes.add(`Credits sinken nach dem Ziel um ${Math.round(-cr)}/h (Steuer anheben, sobald die Zufriedenheit es trägt)`);
  }
  const targetsAt = fixOnly ? listEnd : goals.length && goals.every(g => reached[g] != null) ? Math.max(...goals.map(g => reached[g])) : null;
  // finished in the last step (the plan ends there, no step follows): the rates from the buildings as they are,
  // converters with their slider at 0 % left out
  if (snapDue.length) {
    const n = net();
    for (const b of active()) {
      const e = ENT[b.id], out = e.p[0] && e.p[0][0], input = e.c.find(([k]) => k !== "energie");
      if (!out || out === "energie" || !input) continue;
      const log = sliderLog[out], level = manualSlider[out] ?? (log && log.length ? log[log.length - 1][1] : sl0(out));
      if (level) continue;
      for (const [k, v] of e.p) n[k] -= v * cnt[b.id] * govProd(b, k);
      for (const [k, v] of e.c) n[k] += v * cnt[b.id];
    }
    snapFill(1, n);
  }
  return { aborted, short, events, samples, startSnap: startSnap.snap, end: t, targetsAt, goal, sliderMoves, sliderLog, goals: fixOnly ? [{ id: "", n: "Eigene Bauliste", t: listEnd }] : goals.map(g => ({ id: g, n: (R[g] || B[g]).n, t: reached[g] ?? null })), listEnd, actAt, wasted, idle, researchIdle, minSat, minCredits, sat, credits, tax, notes: [...notes], counts: cnt, fp: fpRate(), netEnd: net(), creditsEnd: INCOME_F() * taxUsed() * tax / 100 * (1 - (+cfg.allyTax || 0) / 100) - 0.02 * Math.max(0, pop - used) + (+cfg.base.credits || 0) };
}

// Continue a plan from the member's pasted buildings page (pure, also used in the background worker): steps
// before the paste that match what is built (or researched) are ticked; everything after is computed anew.
function syncPlan(D, c, r0, SNAP, startAt) {
  const offset = (new Date(SNAP.at) - new Date(startAt)) / 3.6e6;
  if (offset < 0) return null;
  // buildings the page does not show (relief boxes, hidden ones): as many as the plan had by then
  const counts = {...SNAP.counts};
  for (const b of D.B) if (!(b.id in counts)) counts[b.id] = r0.events.filter(e => e.kind === "baufertig" && e.id === b.id && e.t < offset).length;
  const state = {counts, queue: SNAP.queue, st: SNAP.st, pop: SNAP.pop, cap: SNAP.cap, used: SNAP.used, sat: SNAP.sat, satRate: SNAP.satRate, creditsRate: SNAP.creditsRate, storage: SNAP.storage, credits: SNAP.credits, done: SNAP.done, research: SNAP.research, rates: SNAP.rates};
  const pasted = new Date(SNAP.at);
  const r1 = plan(D, {...c, state, clock0: pasted.getHours() + pasted.getMinutes() / 60});
  const queued = {};
  for (const q of SNAP.queue) if (q.id) queued[q.id] = (queued[q.id] || 0) + 1;
  const doneR = new Set(SNAP.done), running = SNAP.research && SNAP.research.id;
  const past = r0.events.filter(e => e.t < offset && (
    e.kind === "bau" ? e.nr <= (counts[e.id] || 0) + (queued[e.id] || 0) :
    e.kind === "baufertig" ? e.nr <= (counts[e.id] || 0) :
    e.kind === "forschung" ? doneR.has(e.id) || e.id === running :
    e.kind === "fertig" ? doneR.has(e.id) :
    // tax, slider and Baufreiminuten steps of the plan from the start time never happened as such:
    // the paste shows the state, not how it was reached, so they are left out instead of ticked
    !["warten", "steuer", "regler", "bfm"].includes(e.kind))).map(e => ({...e, auto: true}));
  // normal view of the flexible planner (user, 2026-12-29): the loaded plan, not a plan from the start time. What
  // the pasted pages show as built or researched is ticked ("erledigt"), entry by entry, at the time of the paste
  if (c.fixed && c.fixed.asIs) {
    past.length = 0;
    for (const f of c.fixed.builds || []) {
      const b = D.B.find(x => x.id === f.id); if (!b) continue;
      for (let nr = f.from || f.nr; nr <= Math.min(f.nr, counts[f.id] || 0); nr++) {
        past.push({t: offset, kind: "bau", id: f.id, n: b.n, nr, h: 0, fill: "", auto: true});
        past.push({t: offset, kind: "baufertig", id: f.id, n: b.n, nr, auto: true});
      }
    }
    for (const id of c.fixed.research || []) {
      const x = D.R.find(y => y.id === id); if (!x) continue;
      if (doneR.has(id) || id === running) past.push({t: offset, kind: "forschung", id, n: x.n, fp: x.fp || 0, auto: true});
      if (doneR.has(id)) past.push({t: offset, kind: "fertig", id, n: x.n, auto: true});
    }
  }
  // buildings in the queue at the time of the paste: their start, ticked, if the plan had it later
  const nth = {};
  for (const q of SNAP.queue) {
    const b = D.B.find(x => x.id === q.id);
    const nr = q.id ? (counts[q.id] || 0) + (nth[q.id] = (nth[q.id] || 0) + 1) : 0;
    if (q.id && past.some(e => e.kind === "bau" && e.id === q.id && e.nr === nr)) continue;
    past.push({t: offset, kind: "bau", id: q.id, n: b ? b.n : q.name, nr, h: q.hours, fill: "", auto: true});
  }
  const shift = e => ({...e, t: e.t + offset, ...(e.start != null ? {start: e.start + offset} : {})});
  const future = r1.events.map(shift);
  // no research running at the time of the paste: the next one is due right then (marked red); with
  // 0 FP (no lab finished yet) research cannot run, so it starts with the first lab as computed
  if (!SNAP.research) {
    const first = future.find(e => e.kind === "forschung");
    if (first && first.t - offset < 0.1) first.overdue = true;
  }
  // goal times on the same clock as the events (user, 2026-12-27: the figures at the top were counted from the
  // pasted page, the list from the start time)
  const goals = (r1.goals || []).map(g => ({ ...g, t: g.t == null ? null : g.t + offset }));
  return {...r1, events: past.concat(future), actAt: (r1.actAt || []).map(x => (x == null ? x : x + offset)), listEnd: r1.listEnd == null ? null : r1.listEnd + offset, end: r1.end + offset, goals, targetsAt: r1.targetsAt == null ? null : r1.targetsAt + offset, synced: true, samplesOffset: offset};
}

// Optional research sets the page offers (fixed choice) or tries (automatic).
const EXTRA_SETS = [
  { key: "keine", label: "ohne Zusatzforschung", ids: [] },
  { key: "atom", label: "Atomkraft", ids: ["atomkraft"] },
  { key: "atom_solar", label: "Atomkraft und Solarkraftwerk", ids: ["atomkraft", "verbesserte_nutzung_solarenergie"] },
  { key: "mond", label: "Atomkraft und Mondbergwerke", ids: ["atomkraft", "exterrestrischer_bergbau"] },
  { key: "orbit", label: "Atomkraft und orbitales Solarkraftwerk", ids: ["atomkraft", "wo_bekomme_ich_was_zu_essen_her", "verbesserte_nutzung_solarenergie", "microwellen"] },
  { key: "mond_orbit", label: "Atomkraft, Mondbergwerke und orbitales Solarkraftwerk", ids: ["atomkraft", "exterrestrischer_bergbau", "wo_bekomme_ich_was_zu_essen_her", "verbesserte_nutzung_solarenergie", "microwellen"] },
];

// Try several strategies and keep the best: goal reached, credits not negative, then the earliest.

const TAX_RESERVES = [250, 450, 1000];
function plan(D, cfg) {
  // no role (solo player): the all-rounder's buildings (user, 2026-12-24)
  if (!cfg.role) cfg = { ...cfg, role: "allround" };
  const variants = [];
  for (const extra of cfg.extraSets || EXTRA_SETS.filter(x => x.key !== "mond_orbit").map(x => x.ids))
    for (const convMode of ["pause", "surplus"])
      for (const waitHours of [cfg.waitHours, cfg.waitHours * 2 + 1]) variants.push({ extra, convMode, waitHours, dt: 0.05 });
  let best = null;
  // valid: credits never negative and at most 2 hours without energy or water
  // with "Bauschlange immer füllen" every hour without a building counts like an hour longer: build time
  // lost now is missing after the goal (a slightly longer plan without gaps is better)
  // (with credits at the end: the targets first, then the time until the credits are there)
  const score = x => [x.goal ? 0 : 1, x.minCredits < 0 || x.short > 2 ? 1 : 0, (x.targetsAt ?? x.end) + (cfg.alwaysFill ? x.idle : 0), x.end];
  const better = (a, b) => { const x = score(a), y = score(b); return x[0] < y[0] || (x[0] === y[0] && (x[1] < y[1] || (x[1] === y[1] && (x[2] < y[2] - 1e-9 || (Math.abs(x[2] - y[2]) <= 1e-9 && x[3] < y[3]))))); };
  let runs = 0;
  // the same strategy twice (e.g. the filler rules on a strategy that has them already) is run only once
  const seen = new Map();
  const run = v => {
    const maxDays = (+cfg.creditEnd || 0) > 0 ? cfg.maxDays : Math.min(cfg.maxDays, best && best.goal ? best.end / 24 + 1 : cfg.maxDays);
    const key = JSON.stringify(Object.keys(v).sort().map(k => [k, v[k]])) + "|" + maxDays;
    if (seen.has(key)) return seen.get(key);
    runs++;
    const r = simulate(D, { ...cfg, ...v, abortBad: true, maxDays });
    seen.set(key, r);
    r.variant = v;
    if (!best || better(r, best)) best = r;
    return r;
  };
  const base = variants.map(run);
  // none reaches the goal: all variants once more with a satisfaction building that can be paid now
  // instead of one that waits for resources (parks need water), with and without strict fillers
  if (!best.goal) for (const v of variants.slice()) for (const strictFill of [false, true]) variants.push({ ...v, satFallback: true, strictFill }), run(variants.at(-1));
  // then the two best strategies once more with other filler rules (the best combination is not always
  // built on the best strategy: with the defaults waiting 1 h plus strict fillers is 2.5 days faster)
  const extras = [{ growFill: true }, ...(cfg.houseFill ? [{ fewHouses: true }] : []), { strictFill: true }];
  const valid0 = x => x.goal && x.minCredits >= 0 && x.short <= 2;
  // the two best of a set of runs once more with the other filler rules
  const withExtras = (set, n = 2) => {
    const top = set.filter(r => r.goal).sort((a, b) => (better(a, b) ? -1 : better(b, a) ? 1 : 0)).slice(0, n).map(r => r.variant);
    for (const v of top.length ? top : [best.variant]) for (const x of extras) run({ ...v, ...x });
  };
  const baseValid = valid0(best);
  withExtras(base);
  // still no valid plan (goal, credits, energy and water): the strategies once more without the last filler
  // stage and without the energy priority (each helps most plans, but tips a few into a spiral)
  // (also when only the filler rules made one valid: these runs are short and often better still)
  if (!baseValid || !valid0(best)) {
    const more = [];
    for (const v of variants.filter(x => !x.satFallback)) for (const x of [{ noLastResort: true }, { noAcuteEnergy: true }, { noAcuteEnergy: true, growFill: true }]) more.push(run({ ...v, ...x }));
    withExtras(more, 1);
  }
  // still none: the minimum stock may be what tips it (large labs with an energy minimum): once more without
  // it, said in the notes, rather than no plan
  if ((!valid0(best) || best.minSat < 20) && Object.values(cfg.minStock || {}).some(v => +v > 0)) {
    const more = [];
    for (const v of variants.filter(x => !x.satFallback)) for (const x of [{}, { noAcuteEnergy: true, growFill: true }]) more.push(run({ ...v, ...x, minStock: {}, minDropped: true }));
    if (!valid0(best)) withExtras(more, 1);
  }
  // fewer tax changes: the variants once more with a calm tax; the fastest taken if it costs at most 6 hours
  // (with the defaults about 6 instead of 30 changes at the same time)
  let calm = null;
  for (const v of variants.filter(x => !x.satFallback).map(x => ({ ...x, leanWater: best.variant.leanWater }))) {
    runs++;
    const r = simulate(D, { ...cfg, ...v, taxCalm: true, abortBad: true, maxDays: Math.min(cfg.maxDays, best.goal ? best.end / 24 + 1 : cfg.maxDays) });
    r.variant = { ...v, taxCalm: true };
    if (r.goal && (!calm || better(r, calm))) calm = r;
  }
  const valid = x => x.minCredits >= 0 && x.short <= 2;
  const eff = x => x.end + (cfg.alwaysFill ? x.idle : 0);
  if (calm && calm.goal && (!best.goal || eff(calm) <= eff(best) + 6) && !(valid(best) && !valid(calm))) best = calm;
  // the role's buildings before the other fillers only where the plan is not longer for it (user, 2026-12-24:
  // "nur wenn sie keinen Einfluss auf die Dauer haben"): the earliest time from which they may go first and the
  // goal still comes at the same time (from the start, else found by halving, e.g. while only research is left)
  if (cfg.role && best.goal) {
    const tryFrom = from => {
      runs++;
      const v = { ...best.variant, roleFrom: from };
      const r = simulate(D, { ...cfg, ...v, maxDays: Math.min(cfg.maxDays, best.end / 24 + 1) });
      r.variant = v;
      return r.goal && r.end <= best.end + 0.01 && eff(r) <= eff(best) + 0.01 && (valid(r) || !valid(best)) ? r : null;
    };
    let found = tryFrom(0);
    if (!found) {
      let lo = 0, hi = best.end;
      for (let i = 0; i < 7; i++) { const mid = (lo + hi) / 2, r = tryFrom(mid); if (r) { found = r; hi = mid; } else lo = mid; }
    }
    if (found) best = found;
  }
  // the tax steered by a higher reserve (saving earlier): the same strategy with every step of the
  // list that is at least the reserve set; the fastest valid one is taken. A low reserve thereby tries
  // everything a higher one does, so it is never slower
  {
    const prev = best;
    // the strategies (extra research, conversion, waiting) of the three best base runs
    const topBase = base.slice().sort((a, b) => (better(a, b) ? -1 : better(b, a) ? 1 : 0)).slice(0, 3).map(r => r.variant);
    for (const x of TAX_RESERVES) {
      if (x <= (+cfg.creditReserve || 0)) continue;
      const set = topBase.flatMap(v => [run({ ...v, taxReserve: x }), run({ ...v, taxReserve: x, taxCalm: true })]);
      withExtras(set, 1);
    }
    // taken only when valid (or nothing valid before), like the other variants
    if (best !== prev && !valid(best) && valid(prev)) best = prev;
  }
  // moon mines and small labs mixed (user, 2026-12-26): with the moon mines in the plan, the best strategies once
  // more with labs per moon mine (1, 2, 4, 6, 8), labs before the first moon mine (10, 20, all) and both; the fastest
  // valid plan is kept
  if (best && best.variant && !best.aborted && (best.variant.extra || []).includes("exterrestrischer_bergbau")) {
    const prev = best;
    let chosen = prev;
    const top = [best.variant, ...base.slice().sort((a, b) => (better(a, b) ? -1 : better(b, a) ? 1 : 0)).slice(0, 3).map(r => r.variant)];
    const MIXES = [{ moonMix: 1 }, { moonMix: 2 }, { moonMix: 4 }, { moonMix: 6 }, { moonMix: 8 }, { labsBeforeMoon: 10 }, { labsBeforeMoon: 20 }, { labsBeforeMoon: cfg.labs }, { labsBeforeMoon: 10, moonMix: 1 }];
    // (satisfaction below 20 % halves production: such a mix only when the plan before had that too)
    best = prev;
    for (const v of top) for (const mix of MIXES) {
      const r = run({ ...v, ...mix });
      best = prev;
      if (r.goal && valid(r) && !(r.minSat < 20 && prev.minSat >= 20) && better(r, chosen)) chosen = r;
    }
    best = chosen;
  }
  // nothing better than a stopped run: that strategy in full, so the page shows the whole (invalid) plan
  if (best.aborted) { const v = best.variant; best = simulate(D, { ...cfg, ...v }); best.variant = v; runs++; }
  // fewer slider moves (user, 2026-12-25): the same plan (builds and research fixed in their order) with the steel
  // slider kept down across short breaks, at 0 % or at 50 %; taken only if the goal comes no later, the plan
  // stays valid and the slider moves less. Changes are only removed, so quiet hours stay respected.
  // not with an own list (flexible planner): this run would replace the list and its special actions by the
  // plain order of builds (user, 2026-12-28: "Stahlproduktion auf 0 / 100" in the list was not kept)
  if (best.goal && valid(best) && best.sliderMoves > 1 && best.sliderLog && best.sliderLog.stahl && !(cfg.fixed && (cfg.fixed.relative || cfg.fixed.strict))) {
    const base0 = best;
    const fixed = {
      builds: base0.events.filter(e => e.kind === "bau" && e.id).map(e => ({ id: e.id, nr: e.nr })),
      research: base0.events.filter(e => e.kind === "forschung" && e.id).map(e => e.id),
    };
    // the steel settings of the plan as [from, level] changes; a "break" is a running stretch between two downs
    const changes = base0.sliderLog.stahl.map(([t0, l]) => [t0, l ? 1 : 0]);
    const breaks = [];
    for (let i = 1; i + 1 < changes.length; i++)
      if (changes[i][1] === 1 && changes[i - 1][1] === 0 && changes[i + 1][1] === 0) breaks.push(i);
    // lowAt: a down (by its index) set to 50 % instead of 0 %
    const tryPlan = (drop, lowAt) => {
      const plan0 = changes.filter((_, i) => !drop.has(i) && !drop.has(i - 1)).map(([from, l], k, arr) => [from, l]);
      const kept = changes.map((c, i) => [c, i]).filter(([, i]) => !drop.has(i) && !drop.has(i - 1));
      const plan1 = kept.map(([[from, l], i]) => [from, l ? 1 : lowAt.get(i) ?? 0]);
      void plan0;
      const v = { ...base0.variant, fixed, sliderPlan: { stahl: plan1 } };
      const r = simulate(D, { ...cfg, ...v, maxDays: Math.min(cfg.maxDays, base0.end / 24 + 0.05) });
      r.variant = v; runs++;
      return r.goal && valid(r) && r.end <= base0.end + 1e-6 ? r : null;
    };
    // greedy, shortest breaks first: a break stays down (0 %) if the goal does not move back; otherwise the
    // whole stretch runs at 50 % instead of switching between 0 % and 100 %, if that keeps the goal
    const order = breaks.sort((x, y) => (changes[x + 1][0] - changes[x][0]) - (changes[y + 1][0] - changes[y][0]));
    const drop = new Set(), lowAt = new Map();
    const chainStart = i => { let j = i - 1; while (j > 0 && drop.has(j - 1)) j -= 2; return j; };
    let cand = null;
    for (const i of order.slice(0, 16)) {
      drop.add(i);
      const start = chainStart(i), before = lowAt.get(start);
      let r = before ? null : tryPlan(drop, lowAt);
      if (!r) { lowAt.set(start, 0.5); r = tryPlan(drop, lowAt); }
      if (r) cand = r;
      else { drop.delete(i); if (before == null) lowAt.delete(start); else lowAt.set(start, before); }
    }
    if (cand && cand.sliderMoves < best.sliderMoves) best = cand;
  }
  best.tried = runs;
  return best;
}


if (typeof document !== "undefined") document.addEventListener("DOMContentLoaded", () => {
const D = JSON.parse(document.getElementById("sp-data").textContent);
const RES = [["eisen","Eisen"],["stahl","Stahl"],["chemie","Chemie"],["eis","Eis"],["wasser","Wasser"],["energie","Energie"]];
const DEF = {start:{eisen:1000,stahl:1000,chemie:50,eis:700,wasser:500,energie:1000},box:{eisen:500,stahl:250,chemie:100,eis:250,wasser:500,energie:1000}};
const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
$("sp-startF").innerHTML = RES.map(([k,n]) => `<label>${n}<input type="number" min="0" id="s_${k}" value="${DEF.start[k]}" inputmode="numeric"></label>`).join("");
$("sp-extF").innerHTML = [...RES, ["credits", "Credits"]].map(([k,n]) => `<label>${n}<input type="number" min="0" id="x_${k}" value="0" inputmode="numeric"></label>`).join("");
const MIN_DEFAULT = {eis: 100, wasser: 100, energie: 100}; // minimum stock by default (user, 2026-12-24)
$("sp-minF").innerHTML = RES.map(([k,n]) => `<label>${n}<input type="number" min="0" id="m_${k}" value="${MIN_DEFAULT[k] || 0}" inputmode="numeric"></label>`).join("");
$("sp-boxF").innerHTML = RES.map(([k,n]) => `<label>${n}<input type="number" min="0" id="b_${k}" value="${DEF.box[k]}" inputmode="numeric"></label>`).join("");
const pad = n => String(n).padStart(2, "0");
const now = new Date(); now.setMinutes(now.getMinutes() - now.getMinutes() % 5, 0, 0);
$("startAt").value = `${now.getFullYear()}-${pad(now.getMonth()+1)}-${pad(now.getDate())}T${pad(now.getHours())}:${pad(now.getMinutes())}`;
const EXTRA_OPTIONS = {x_atom: ["atomkraft"], x_solar: ["verbesserte_nutzung_solarenergie"], x_mond: ["exterrestrischer_bergbau"], x_orbit: ["wo_bekomme_ich_was_zu_essen_her", "verbesserte_nutzung_solarenergie", "microwellen"], x_big: ["semiintelligente_ki_technik"], x_staat: ["staatsform"]};
// the orbital solar plant needs "Verbesserte Nutzung der Solarenergie": tick and lock it with the orbital option
const syncPrereq = () => {
  const orbit = $("x_orbit").checked, solar = $("x_solar");
  if (orbit) solar.checked = true;
  solar.disabled = orbit;
  solar.title = orbit ? "Voraussetzung für das orbitale Solarkraftwerk" : "";
  // a government needs the research "Staatsform"
  const gov = !!$("government").value, staat = $("x_staat");
  if (gov) staat.checked = true;
  staat.disabled = gov;
  staat.title = gov ? "Voraussetzung für die gewählte Staatsform" : "";
};
syncPrereq();
$("x_orbit").addEventListener("change", syncPrereq);
$("government").addEventListener("change", syncPrereq);
// no alliance: no alliance tax, its field locked
const syncAlly = () => { $("allyTax").disabled = !$("inAlly").checked; };
$("inAlly").addEventListener("change", syncAlly);
const extraIds = () => (syncPrereq(), [...new Set([...Object.entries(EXTRA_OPTIONS).filter(([k]) => $(k).checked).flatMap(([, ids]) => ids)])]);
// targets: any research or building by name
const TARGET_IDS = Object.fromEntries([...D.R.map(x => [x.n.toLowerCase(), x.id]), ...D.B.map(x => [x.n.toLowerCase(), x.id])]);
$("sp-target-list").innerHTML = [...D.R.map(x => [x.n, "Forschung"]), ...D.B.map(x => [x.n, "Gebäude"])].sort((a, b) => a[0].localeCompare(b[0], "de")).map(([n, k]) => `<option value="${esc(n)}">${k}</option>`).join("");
const targets = () => ["target1", "target2", "target3"].map(id => TARGET_IDS[($(id).value || "").trim().toLowerCase()]).filter(Boolean);
// target fields: show the whole list on focus (a filled field would only offer its own value);
// the target keeps its value when nothing new is chosen
for (const id of ["target1", "target2", "target3"]) {
  const f = $(id);
  f.addEventListener("focus", () => { f.dataset.prev = f.value; f.value = ""; });
  f.addEventListener("blur", () => { if (!f.value.trim() && id === "target1") { f.value = f.dataset.prev || ""; } f.dispatchEvent(new Event("input", { bubbles: true })); });
}
// an admin planning for another member: values and ticks are kept apart per member (own plan unchanged)
const PLAN_FOR = $("sp-cfg").dataset.planFor ? ":" + $("sp-cfg").dataset.planFor : "";
// stored in iudb (user, 2026-12-24): "Speichern" sends the settings, ticks, fixed plan and hand-set times to
// the server; a page opened later takes them if they are newer than what this browser last had, and an
// open page on another device checks every 30 seconds and offers to take a newer saved state
const SYNC_URL = $("sp-cfg").dataset.stateUrl, SYNC_CSRF = $("sp-cfg").dataset.csrf;
const SYNC_KEYS = ["iudb-startplaner3-v3", "iudb-startplaner3-erledigt", "iudb-startplaner3-fixiert", "iudb-startplaner3-gesetzt"].map(k => k + PLAN_FOR);
const SYNC_STAMP = "iudb-startplaner3-sync" + PLAN_FOR;
let syncStamp = 0, syncOffered = 0;
try { syncStamp = +localStorage.getItem(SYNC_STAMP) || 0; } catch (e) {}
const syncApply = st => {
  try {
    for (const k of SYNC_KEYS) { if (k in st.data) localStorage.setItem(k, st.data[k]); else localStorage.removeItem(k); }
    syncStamp = st.updated; localStorage.setItem(SYNC_STAMP, String(syncStamp));
  } catch (e) {}
};
{
  const el = $("sp-state"), st = el ? JSON.parse(el.textContent || "null") : null;
  if (st && st.updated > syncStamp) syncApply(st);
}
const hm = v => { const [h, m] = String(v || "0:0").split(":").map(Number); return (h || 0) + (m || 0) / 60; };
const KEYS = [...document.querySelectorAll("#sp-cfg input, #sp-cfg select")].map(e => e.id);
const val = k => $(k).type === "checkbox" ? $(k).checked : $(k).value;
const setVal = (k, v) => { if ($(k).type === "checkbox") $(k).checked = !!v; else $(k).value = v; };
const DEFAULTS = Object.fromEntries(KEYS.map(k => [k, val(k)]));
try { const saved = JSON.parse(localStorage.getItem("iudb-startplaner3-v3" + PLAN_FOR) || "{}"); for (const k of KEYS) if (k in saved) setVal(k, saved[k]); } catch (e) {}
// the universe data knows whether the planned member is in an alliance: that wins over a saved value
if ($("sp-cfg").dataset.inAlliance) $("inAlly").checked = $("sp-cfg").dataset.inAlliance === "1";
syncAlly();

const BIG = new Set(["universitaet","kontrollzentrum_mit_startrampe"]);
// finished buildings and research are hidden by default, except the targets themselves
const show = {ziel:true, bau:true, baufertig:false, bfm:true, steuer:true, regler:true, forschung:true, fertig:false, warten:false};
// "nur Ergänzungen" (user, 2026-12-28): without the entries and actions of the own list, only what the planner added
// in the planning mode only; the normal view always shows the whole loop, own list and additions together
// (not when printing: the PDF holds the whole building loop, user 2026-12-28)
let fxPrinting = false;
const fxOnlyAdded = () => { try { return !fxPrinting && FX.on && FX.onlyAdded && FX.computed && fxView === "plan"; } catch (e) { return false; } };
// the normal view of the flexible planner is a to-do list (user, 2026-12-28): what to build and research, and the
// tax, steel and water settings; the goals stay as markers
const FX_NORMAL_KINDS = new Set(["bau", "forschung", "steuer", "regler", "ziel", "lieferung"]);
const fxNormalView = () => { try { return fxView === "normal"; } catch (e) { return false; } };
// normal view without a loaded plan: only what the pasted pages show running, no "list finished" goal
const fxNormalEmpty = () => { try { return fxView === "normal" && !FX.normal; } catch (e) { return false; } };
const shown = (e, goalIds) => !(fxNormalEmpty() && e.kind === "ziel") && !(fxOnlyAdded() && (e.own || e.act || e.kind === "ziel")) && !(fxNormalView() && !FX_NORMAL_KINDS.has(e.kind)) && (show[e.kind] || e.kind === "lieferung" || ((e.kind === "fertig" || e.kind === "baufertig") && goalIds.has(e.id)));
const KIND = {ziel:"Ziel erreicht", bau:"Bau starten", baufertig:"Bau fertig", bfm:"Baufreiminuten", steuer:"Steuer", regler:"Rohstoffumwandlung", forschung:"Forschung starten", fertig:"Forschung fertig", warten:"wartet", lieferung:"Lieferung"};
let last = null, lastFull = null; // lastFull: the plan before an empty own list hides it
// fixed plan: the order of buildings and research stays, a newer paste and changed values only move the
// times (stored in this browser per member, like the settings)
const FIX_KEY = "iudb-startplaner3-fixiert" + PLAN_FOR;
let FIXED = null;
try { FIXED = JSON.parse(localStorage.getItem(FIX_KEY) || "null"); } catch (e) {}
const fixFrom = r => ({at: Date.now(), builds: r.events.filter(e => e.kind === "bau" && e.id).map(e => ({id: e.id, nr: e.nr})), research: r.events.filter(e => e.kind === "forschung" && e.id).map(e => e.id)});
function fixInfo() {
  // flexible planner: the own building list replaces "Plan fixieren"
  $("sp-fixInfo").hidden = true; return;
  $("sp-fixPlan").checked = !!FIXED;
  $("sp-fixInfo").hidden = !FIXED;
  if (FIXED) $("sp-fixInfo").textContent = `Plan fixiert am ${new Date(FIXED.at).toLocaleString("de-DE", {day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit"})}: Reihenfolge der Bauten und Forschungen bleibt, eine neue Seite aus dem Spiel und geänderte Werte verschieben nur die Zeiten. Wäre ein Schritt sonst nie möglich, kommt ein Bau dazwischen („während … wartet“).`;
}
const SNAP = JSON.parse(($("sp-snapshot") || {}).textContent || "null");
// ice density of the planet from the pasted page (user, 2027-01-02): the game's ice production of buildings
// scales with it ("effektiv"); the data holds the value at 100 %. Done once, before any plan runs.
if (SNAP && SNAP.iceDensity > 0 && SNAP.iceDensity < 100) {
  for (const b of D.B) if (b.prod && b.prod.eis > 0) b.prod.eis = +(b.prod.eis * SNAP.iceDensity / 100).toFixed(4);
  delete D._ent;
}

// Continue the plan from the member's pasted buildings page: steps before the paste that match what
// is built (or researched) are ticked automatically; everything after is computed anew from the planet
// as it was at the time of the paste.
function syncWithSnapshot(c, r0) { return syncPlan(D, c, r0, SNAP, $("startAt").value); }

// starting values of the computation (user, 2026-12-29): set in the planning mode ("Ausgangswerte"), no longer
// taken from "Jetzt im Spiel", which is only a display of what is set in the game and what to change
function fxP0() {
  let p = null; try { p = FX.p0; } catch (e) { /* before the own list is set up */ }
  if (!p) return { tax: $("taxNow").value.trim() === "" ? null : parseFloat($("taxNow").value.replace(",", ".")) || 0, slider: null };
  return { tax: p.tax === "" || p.tax == null ? null : +String(p.tax).replace(",", "."), slider: { stahl: +p.steel / 100, wasser: +p.water / 100 } };
}
function cfg() {
  const num = id => parseFloat($(id).value.replace(",", ".")) || 0;
  return {maxDays:90, start:{...Object.fromEntries(RES.map(([k]) => [k, num("s_"+k)])), credits:num("credits0")},
    box:Object.fromEntries(RES.map(([k]) => [k, num("b_"+k)])),
    base: $("extOn").checked ? Object.fromEntries([...RES.map(([k]) => k), "credits"].map(k => [k, num("x_" + k) / 24])) : {}, pop:num("pop"), popMax:num("popMax"), growth:num("growthHigh"), growthLow:num("growthLow"), labs:Math.max(1, num("labs")), bigLabs: $("bigLabs").value.trim() === "" ? Infinity : Math.max(0, Math.floor(num("bigLabs"))),
    waitHours:num("waitHours"), energyBuffer:num("energyBuffer"), timeFactor:num("timeFactor") || 1,
    costStep:num("costStep"), solarLimit:num("solarLimit") || 500, alwaysFill:$("alwaysFill").checked, bfm:$("bfmOn").checked, houseFill:$("houseFill").checked, taxEvery:num("taxEvery"), tax0: fxP0().tax, slider0: fxP0().slider, creditMin:num("creditMin"), creditEnd:num("creditEnd"), clock0: (() => { const d = new Date($("startAt").value || Date.now()); return d.getHours() + d.getMinutes() / 60; })(), quiet: $("quietOn").checked ? { from: hm($("quietFrom").value), to: hm($("quietTo").value) } : null, targets: targets(), government:$("government").value, role:$("role").value, ratios: (() => { const r = ["eisen", "chemie", "stahl"].includes($("role").value) ? $("role").value : "allround"; const t = (p, ks) => Object.fromEntries(ks.map(k => [k, num(p + "_" + r + "_" + k)])); return $("rv_" + r + "_eisen") ? { vv: t("rv", ["eisen", "stahl", "vv4a", "chemie"]), novv: t("rn", ["eisen", "stahl", "chemie"]) } : null; })(), researchIdleMax:num("researchIdleMax"), noResearchIdle:$("noResearchIdle").checked, lateSteel:$("lateSteel").checked, maxNuclear:num("maxNuclear"), allowCombustion:$("allowCombustion").checked, extraSets: [extraIds()], bigHouse: $("x_house").checked, bfmReserve:600, waterPerPop:num("waterPerPop"), taxMin:num("taxMin"), taxMax:num("taxMax") || 100, creditReserve:num("creditReserve"), allyTax:$("inAlly").checked ? num("allyTax") : 0, gravity:num("gravity") || 1, satMin:num("satMin"), sat0:num("sat0"), autoTax:true, maxMines:Infinity, baseFp:0,
    minStock: Object.fromEntries(RES.map(([k]) => [k, num("m_" + k)])), fixed: typeof fxFixed === "function" ? fxFixed() : null,
    storage: {chemie: num("l_chemie") || 5000, eis: num("l_eiswasser") || 5000, wasser: num("l_eiswasser") || 5000, energie: num("l_energie") || 5000}};
}
const at = h => { const d = new Date($("startAt").value || Date.now()); d.setMinutes(d.getMinutes() + Math.round(h * 60)); return d; };
const fmtDate = d => d.toLocaleString("de-DE", {weekday:"short", day:"2-digit", month:"2-digit", hour:"2-digit", minute:"2-digit"});
const rel = h => { const m = Math.round(h * 60); return `Tag ${Math.floor(m / 1440) + 1}, ${pad(Math.floor(m % 1440 / 60))}:${pad(m % 60)}`; };
const dur = h => { const m = Math.round(h * 60), d = Math.floor(m / 1440); return (d ? d + " Tage " : "") + Math.floor(m % 1440 / 60) + " h"; };

// a plan that starts after the pasted page (new plan, start = now): it starts at the page instead,
// otherwise the page could not be matched
function startAtSnapshot() {
  if (!SNAP || !$("syncSnap") || !$("syncSnap").checked) return;
  const pasted = new Date(SNAP.at);
  if (new Date($("startAt").value || Date.now()) <= pasted) return;
  $("startAt").value = `${pasted.getFullYear()}-${pad(pasted.getMonth()+1)}-${pad(pasted.getDate())}T${pad(pasted.getHours())}:${pad(pasted.getMinutes())}`;
}

// settings changed often in the game (tax, steel and water conversion): the change due now that the
// value entered as "jetzt im Spiel" does not match yet (forgotten), otherwise the next one
const taxRate = e => +(e.n.match(/(\d+) %/) || [])[1];
const GAME_SETTINGS = [
  {id: "taxNow", label: "Steuer", match: e => e.kind === "steuer"},
  {id: "steelNow", label: "Stahlproduktion", match: e => e.kind === "regler" && e.n.startsWith("Stahlproduktion")},
  {id: "waterNow", label: "Wasserproduktion", match: e => e.kind === "regler" && e.n.startsWith("Wasserproduktion")},
];
const entered = S => S.id === "taxNow" && $("taxNow").value.trim() === "" ? +$("taxMin").value : +String($(S.id).value).replace(",", ".");
function settingState(r, S) {
  const nowH = (Date.now() - new Date($("startAt").value || Date.now())) / 3.6e6;
  const list = r.events.filter(e => S.match(e) && !e.auto);
  const due = list.filter(e => e.t <= nowH).pop();
  // what the plan wants right now (user, 2026-12-26: the next change was shown, the value needed now no longer)
  const cur = due ? taxRate(due) : entered(S);
  return {due: due && taxRate(due) !== entered(S) ? due : null, next: list.find(e => e.t > nowH), last: list[list.length - 1], cur};
}
// one line under "Jetzt im Spiel": what tax and conversions should be set to now according to the plan
const nowLine = r => "Laut Plan jetzt: " + GAME_SETTINGS.map(S => {
  const s = settingState(r, S), v = `${S.label} ${s.cur} %`;
  return s.due ? `<b class="sp-taxdue">${esc(v)}</b>` : esc(v);
}).join(" · ");
const dueEvents = r => new Set(GAME_SETTINGS.map(S => settingState(r, S).due).filter(Boolean));
// figures at the top: the tax, and the next (or forgotten) conversion change if there is one
function settingFigs(r) {
  const fig = (S, s, none) => s.due ? [taxRate(s.due) + " %", `${S.label} fällig seit ${fmtDate(at(s.due.t))} – noch nicht umgestellt`, "taxdue"]
    : s.next ? [taxRate(s.next) + " %", `${S.label} ab ${fmtDate(at(s.next.t))}`, "tax"] : none;
  const tax = GAME_SETTINGS[0], ts = settingState(r, tax);
  const out = [fig(tax, ts, [(ts.last ? taxRate(ts.last) : entered(tax)) + " %", "Steuersatz (keine Änderung mehr)", "tax"])];
  const conv = GAME_SETTINGS.slice(1).map(S => [S, settingState(r, S)]);
  const pick = conv.find(([, s]) => s.due) || conv.filter(([, s]) => s.next).sort((a, b) => a[1].next.t - b[1].next.t)[0];
  if (pick) out.push(fig(pick[0], pick[1], null));
  return out;
}
// mark the fields red while a change is due (checked every minute, the plan is not recomputed)
function markSettings(r) {
  for (const S of GAME_SETTINGS) {
    const s = settingState(r, S);
    $(S.id).classList.toggle("sp-taxdue", !!s.due);
    $(S.id).title = s.due ? `Laut Plan seit ${fmtDate(at(s.due.t))} auf ${taxRate(s.due)} % stellen` : "";
  }
}
const figHtml = ([v, l, cl]) => `<div${cl && cl.startsWith("tax") ? " data-setting" : ""}><b class="${cl === "tax" ? "sp-taxfig" : cl === "taxdue" ? "sp-taxdue" : cl ? "sp-goal" : ""}">${esc(v)}</b><span>${esc(l)}</span></div>`;
// when each value was last entered by hand (a newer pasted page may fill in the conversion sliders)
const SET_AT_KEY = "iudb-startplaner3-gesetzt" + PLAN_FOR;
let setAt = {};
try { setAt = JSON.parse(localStorage.getItem(SET_AT_KEY) || "{}"); } catch (e) {}
const touched = id => { setAt[id] = Date.now(); try { localStorage.setItem(SET_AT_KEY, JSON.stringify(setAt)); } catch (e) {} };
// "Jetzt im Spiel" matters for the other devices: saved in iudb by itself like the ticks (user, 2026-12-24)
for (const S of GAME_SETTINGS) $(S.id).addEventListener("change", () => { touched(S.id); saveValues(); autoSave(); });
// the pasted page shows the production per hour: steel at 0/h means its slider is at 0 % (water at 0/h
// likewise; more water says nothing, the water heaters produce some too). Used when the page is newer
// than the value entered by hand
if (SNAP && SNAP.rates) for (const [id, res] of [["steelNow", "stahl"], ["waterNow", "wasser"]]) {
  const v = SNAP.rates[res];
  if (v == null || new Date(SNAP.at).getTime() <= (setAt[id] || 0)) continue;
  if (v === 0) $(id).value = "0"; else if (res === "stahl") $(id).value = "100";
}
// the tax rate from the economy page (user, 2026-12-30), when newer than the value entered by hand
if (SNAP && SNAP.tax && SNAP.tax.value != null && new Date(SNAP.tax.at).getTime() > (setAt.taxNow || 0)) $("taxNow").value = String(SNAP.tax.value);
// every minute: only the markers and those figures
setInterval(() => {
  if (!last) return;
  markSettings(last);
  $("sp-figs-now").innerHTML = settingFigs(last).map(figHtml).join("");
  $("sp-nowLine").innerHTML = nowLine(last);
  nextSteps();
}, 60000);
// "Als Nächstes": the next three open steps with the time until them
// "Wann was einstellen" (user, 2026-12-27): the next 4 buildings and the next 2 research steps; what is already
// running (from the pasted overview or ticked) says so in green, with the time it is done
function nextSteps() {
  const r = last, box = $("sp-next"); if (!r || !box) return;
  const now = Date.now(), seen = {}, keyed = [];
  for (const e of r.events) {
    const k0 = e.kind + "|" + e.n + "|" + (e.nr || ""); seen[k0] = (seen[k0] || 0) + 1;
    keyed.push([e, k0 + "|" + seen[k0]]);
  }
  const isDone = ([e, k]) => e.auto || !!doneSteps[k];
  const finishOf = e => keyed.find(([x]) => e.kind === "bau" ? x.kind === "baufertig" && x.id === e.id && x.nr === e.nr : x.kind === "fertig" && x.id === e.id);
  const pick = (kind, n) => {
    const out = [];
    for (const item of keyed) {
      const [e] = item;
      if (e.kind !== kind) continue;
      const fin = finishOf(e);
      // started: running until its end is ticked, pasted or its planned end has passed
      if (isDone(item)) { if (fin && !isDone(fin) && at(fin[0].t).getTime() > now) out.push({ e, running: true, fin: fin[0] }); }
      else out.push({ e, running: false, fin: fin && fin[0] });
      if (out.length === n) break;
    }
    return out;
  };
  const until = t => {
    const m = Math.round((at(t).getTime() - now) / 60000);
    if (m <= 0) return null;
    const d = Math.floor(m / 1440), h = Math.floor(m % 1440 / 60), mm = m % 60;
    return "in " + (d ? d + " T " : "") + (d || h ? h + " h " : "") + (d ? "" : mm + " min");
  };
  const row = ({ e, running, fin }) => {
    const name = (e.kind === "bau" && e.flex ? "Lückenfüller: " : "") + e.n + (e.nr > 1 ? " Nr. " + e.nr : "");
    if (running) {
      const done = fin ? until(fin.t) : null;
      const label = e.kind === "bau" ? "bereits im Bau" : "am Forschen";
      return `<li class="sp-next-run"><b>${esc(label)}</b><span>${esc("fertig " + (done || "jetzt") + " · " + fmtDate(at(fin.t)))}</span><span>${esc(name)}</span></li>`;
    }
    const due = until(e.t);
    // normal view: earliest (a place in the game's queue is free) on the left, latest (no idle time) on the right
    if (e.kind === "bau" && e.early != null && e.early < e.t - 1 / 60 && fxNormalView()) {
      const early = until(e.early);
      return `<li class="fx-next-win${due ? "" : " sp-next-due"}"><span class="fx-win"><b class="fx-early">${esc(early || "jetzt möglich")}</b><small>frühestens ${esc(fmtDate(at(e.early)))}</small></span>`
        + `<span class="fx-win"><b>${esc(due || "fällig")}</b><small>spätestens ${esc(fmtDate(at(e.t)))}</small></span><span>${esc(name)}</span></li>`;
    }
    return `<li class="${due ? "" : "sp-next-due"}"><b>${esc(due || "fällig")}</b><span>${esc(fmtDate(at(e.t)))}</span><span>${esc(name)}</span></li>`;
  };
  // research (user, 2026-12-27): the current one ("am Forschen", or "fällig" if it should have started) and the next
  const pickResearch = () => {
    const out = [];
    // running from the pasted overview: only its end is in the plan, or its start is ticked or pasted
    for (const item of keyed) {
      const [e] = item;
      if (e.kind === "fertig" && !isDone(item) && at(e.t).getTime() > now) {
        const start = keyed.find(([x]) => x.kind === "forschung" && x.id === e.id);
        if (!start || isDone(start)) { out.push({ e: start ? start[0] : e, running: true, fin: e }); break; }
      }
    }
    for (const item of keyed) {
      const [e] = item;
      if (e.kind !== "forschung" || isDone(item) || (out[0] && out[0].running && out[0].fin.id === e.id)) continue;
      out.push({ e, running: false, fin: null });
      if (out.length === 2) break;
    }
    return out;
  };
  const builds = pick("bau", 4), research = pickResearch();
  // building and research side by side (compact page, user, 2026-12-29)
  box.innerHTML = (builds.length ? `<div class="fx-nextcol"><h4>Bau</h4><ol>${builds.map(row).join("")}</ol></div>` : "") + (research.length ? `<div class="fx-nextcol"><h4>Forschung</h4><ol>${research.map(row).join("")}</ol></div>` : "");
}

// The plan takes seconds to compute (many strategies). Opening the page with unchanged settings, data and planner code
// reuses the last result (user, 2026-12-27: "lädt lange, auch wenn sich nichts geändert hat"); the key covers
// everything the computation reads, including the planner code itself, so any change computes anew. The result is
// kept in the browser and on the server (another device shows it at once); a new one is computed in a background
// worker while the page shows the previous plan, marked as being recomputed.
const sig = t => {
  let h = 2166136261, g = 5381;
  for (let i = 0; i < t.length; i++) { const k = t.charCodeAt(i); h = Math.imul(h ^ k, 16777619); g = Math.imul(g, 33) ^ k; }
  return (h >>> 0).toString(36) + (g >>> 0).toString(36) + t.length.toString(36);
};
const PLAN_SIG = sig(String(plan) + String(simulate) + String(syncPlan) + document.getElementById("sp-data").textContent + (($("sp-snapshot") || {}).textContent || ""));
const RESULT_KEY = "iudb-startplaner3-ergebnis" + PLAN_FOR;
const RESULT_URL = $("sp-cfg").dataset.resultUrl || "";
let lastKey = null, job = 0, worker = null, workerBroken = !SCRIPT_SRC || typeof Worker === "undefined";
const localResult = () => { try { return JSON.parse(localStorage.getItem(RESULT_KEY) || "null"); } catch (e) { return null; } };
function keepResult(key, r, computed) {
  try { localStorage.setItem(RESULT_KEY, JSON.stringify({ key, r })); } catch (e) { try { localStorage.removeItem(RESULT_KEY); } catch (e2) {} }
  if (computed && RESULT_URL) fetch(RESULT_URL, { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json", "X-CSRFToken": SYNC_CSRF }, body: JSON.stringify({ key: sig(key), r }) }).catch(() => {});
}
function serverResult(key) {
  if (!RESULT_URL) return Promise.resolve(null);
  return fetch(RESULT_URL + (RESULT_URL.includes("?") ? "&" : "?") + "key=" + encodeURIComponent(sig(key)), { credentials: "same-origin", cache: "no-store" })
    .then(res => res.status === 200 ? res.json() : null).then(x => x && x.r).catch(() => null);
}
function computeAsync(c, sync) {
  const msg = { D, c, snap: sync ? SNAP : null, startAt: $("startAt").value };
  const local = () => new Promise(done => setTimeout(() => {
    let r = plan(D, c);
    if (sync) r = syncWithSnapshot(c, r) || r;
    done(r);
  }, 30));
  if (workerBroken) return local();
  return new Promise(done => {
    if (worker) worker.terminate();
    try { worker = new Worker(SCRIPT_SRC); } catch (e) { workerBroken = true; done(local()); return; }
    const w = worker;
    w.onmessage = ev => { w.terminate(); if (worker === w) worker = null; if (ev.data.error) { workerBroken = true; done(local()); } else done(ev.data.r); };
    w.onerror = ev => { ev.preventDefault(); w.terminate(); if (worker === w) worker = null; workerBroken = true; done(local()); };
    w.postMessage({ id: 1, ...msg });
  });
}
function busy(on) {
  let el = $("sp-busy");
  if (!el && on) { el = document.createElement("p"); el.id = "sp-busy"; el.className = "sp-busy"; el.setAttribute("aria-live", "polite"); $("sp-figs-goal").before(el); }
  if (el) { el.hidden = !on; el.textContent = on ? (last ? "⏳ Plan wird neu berechnet … (angezeigt: vorheriger Plan)" : "⏳ Plan wird berechnet …") : ""; }
  for (const id of ["sp-figs-goal", "sp-figs-now", "sp-figs-end"]) if ($(id)) $(id).style.opacity = on && last ? "0.55" : "";
}
// the page's values in the browser store, read again on reload and sent to iudb by saveServer
const saveValues = () => { try { localStorage.setItem("iudb-startplaner3-v3" + PLAN_FOR, JSON.stringify(Object.fromEntries(KEYS.map(k => [k, val(k)])))); } catch (e) {} };
function render() {
  startAtSnapshot();
  // stored in "Normal" too (user, 2026-12-30: "Jetzt im Spiel" went back to 100 % after a reload)
  saveValues();
  // "Normal": the saved flow, nothing computed (user, 2026-12-29)
  if (fxNormalView()) { job++; lastKey = null; busy(false); draw(fxNormalResult()); return; }
  const c = cfg();
  const sync = !!(SNAP && $("syncSnap") && $("syncSnap").checked);
  const key = JSON.stringify([PLAN_SIG, sync, $("startAt").value, c]);
  if (key === lastKey && lastFull) { job++; busy(false); draw(lastFull); return; }
  const kept = localResult();
  if (kept && kept.key === key) { job++; lastKey = key; busy(false); draw(kept.r); return; }
  const my = ++job;
  // the previous plan stays visible (or the one kept from the last visit) until the new one is there
  if (!last && kept && kept.r) { try { draw(kept.r); } catch (e) { last = null; } }
  busy(true);
  const finish = (r, computed) => {
    if (my !== job || !r) return;
    job++;
    if (!computed && worker) { worker.terminate(); worker = null; }
    lastKey = key; keepResult(key, r, computed); busy(false); draw(r);
  };
  serverResult(key).then(r => finish(r, false));
  computeAsync(c, sync).then(r => finish(r, true));
}
function draw(r) {
  // empty own list: nothing in the building loop, also not the steps already done from the pasted pages
  // "lastFull" keeps the full result, so a later "Berechnen" with the same settings shows it without recomputing
  if (!r.normal) {
    lastFull = r;
    try { fxKeepOrder(r); } catch (e) { /* before the own list is set up */ }
    try { fxAutoFrom(r); } catch (e) { /* before the own list is set up */ }
  }
  if (fxPrintPending && fxNormalView()) { fxPrintPending = false; setTimeout(() => { try { window.print(); } catch (e) {} }, 300); }
  const hidden = typeof fxTable === "function" && !!$("fx-rows") && FX.on && !FX.computed && !fxNormalView();
  if (hidden) r = { ...r, events: [] };
  // nothing computed yet: no result at the foot either (user, 2026-12-28)
  document.body.classList.toggle("fx-nocalc", hidden);
  last = r;
  if (typeof fxTable === "function" && $("fx-rows") && !r.normal) { fxTable(r); fxAfterPlan(r); }
  const c = cfg();
  markSettings(r);
  const total = r.end, lab = r.counts.kleines_forschungslabor;
  const builds = r.events.filter(e => e.kind === "bau");
  // every goal with its date and the time from the start (user, 2026-12-27: "Fr., 08.01., 08:08 (11T 23h 48m)")
  const dhm = h => { const m = Math.round(h * 60); return `${Math.floor(m / 1440)}T ${Math.floor(m % 1440 / 60)}h ${m % 60}m`; };
  // one compact row per goal: what (small), then date and time from the start (user, 2026-12-27: "Schrift
  // ist etwas groß und neu strukturieren")
  const goalRow = (lbl, name, h, main) => `<div class="goalrow${main ? " main" : ""}"><span class="goallbl">${esc(lbl)}${name ? ": <span class=\"goalname\">" + esc(name) + "</span>" : ""}</span><b>${h == null ? "–" : esc(fmtDate(at(h)))}</b><small>${h == null ? "noch nicht erreicht" : esc(dhm(h))}</small></div>`;
  const rows = r.goal ? r.goals.map((g, i) => goalRow(r.goals.length > 1 ? (i ? "Folgeziel " + i : "Ziel") : "Ziel", g.n, g.t, i === 0))
    : r.normal ? [`<div class="goalrow main"><span class="goallbl">Plan</span><b>–</b><small>${FX.normal ? "ohne Zeiten" : "kein Plan geladen"}</small></div>`]
    : [`<div class="goalrow main"><span class="goallbl">Ziel</span><b>nicht erreicht</b><small>in 90 Tagen, siehe Wartehinweise</small></div>`];
  if (r.goal && +c.creditEnd > 0) rows.push(goalRow("Credits am Schluss", "", total, false));
  $("sp-figs-goal").innerHTML = `<div class="goallist">${rows.join("")}</div>`;
  $("sp-figs-now").innerHTML = settingFigs(r).map(figHtml).join("");
  $("sp-nowLine").innerHTML = nowLine(r);
  $("sp-figs-end").innerHTML = [
    [lab, "Forschungslabore"],
    [Math.round(r.fp) + " FP/h", "Forschung am Ende"],
    [builds.length, "Bauaufträge"],
    [dur(r.idle).replace(/^0 h$/, "0 h"), "nichts im Bau (Leerlauf)"],
    [dur(r.researchIdle || 0), "keine Forschung (Leerlauf)"],
    ...(($("role").value || "allround") === "allround" ? [[["eisen", "chemie", "stahl"].map(k => Math.round(r.netEnd[k])).join(" / ") + "/h", "Eisen / Chemie / Stahl am Ende (Rolle)"]]
      : $("role").value ? [[`${Math.round(r.netEnd[{chemie:"chemie", eisen:"eisen", stahl:"stahl"}[$("role").value]])}/h`, `${{chemie:"Chemie", eisen:"Eisen", stahl:"Stahl"}[$("role").value]} am Ende (Rolle)`]] : []),
    [r.minSat.toFixed(0) + " %", "niedrigste Zufriedenheit"],
    [Math.round(r.minCredits).toLocaleString("de-DE"), "niedrigster Credit-Stand"]].map(figHtml).join("");
  const fmtRate = v => (v >= 0 ? "+" : "−") + Math.abs(Math.round(v)).toLocaleString("de-DE");
  // production at the goal and spare resources now, as one small table (resources as columns)
  {
    const now = (Date.now() - new Date($("startAt").value || Date.now())) / 3.6e6 - (r.samplesOffset || 0);
    const from = Math.max(0, now), rest = r.samples.filter(x => x.t >= from - 1e-9 && x.low);
    const spare = {};
    for (const x of rest) for (const [k, v] of Object.entries(x.low)) spare[k] = Math.min(spare[k] ?? Infinity, v);
    const when = now < 0 ? "vor dem Start" : now > r.end ? "nach dem Ziel" : "jetzt";
    const cols = [...RES, ["credits", "Credits"]];
    const prodRow = cols.map(([k]) => { const v = k === "credits" ? r.creditsEnd : r.netEnd[k]; return `<td class="${v < 0 ? "sp-neg" : ""}">${fmtRate(v)}</td>`; }).join("");
    $("sp-restab").innerHTML = `<thead><tr><th></th>${cols.map(([, n]) => `<th>${esc(n)}</th>`).join("")}</tr></thead><tbody>` +
      `<tr><th title="netto pro Stunde">${r.goal ? "Produktion am Ziel" : "Produktion am Ende"} (/h)</th>${prodRow}</tr></tbody>`;
    // spare resources now: at the top of the page (user, 2026-12-24: one of the four most important figures)
    $("sp-spareTitle").textContent = "Überschuss " + when;
    $("sp-spare").innerHTML = rest.length
      ? cols.map(([k, n]) => `<div><b>${Math.max(0, Math.floor(spare[k] ?? 0)).toLocaleString("de-DE")}</b><span>${esc(n)}</span></div>`).join("")
      : `<p class="muted">–</p>`;
  }
  // notes as a list (warnings), the chosen strategy small below
  $("sp-noteList").innerHTML = r.notes.map(n => `<li>${esc(n)}</li>`).join("");
  $("sp-notes").classList.toggle("sp-notes-ok", !r.notes.length);
  $("sp-warn").textContent = `Beste von ${r.tried} durchgerechneten Strategien` + (r.variant.extra.length ? `, mit Zusatzforschung ${r.variant.extra.map(id => D.R.find(x => x.id === id).n).join(" und ")}.` : ", ohne Zusatzforschung.");
  $("sp-printInfo").textContent = `Startwerte: ${c.pop} Einwohner, ${c.popMax} Wohnplätze, ${c.sat0} % Zufriedenheit, ${c.start.credits} Credits, ` + RES.map(([k, n]) => `${n} ${c.start[k]}`).join(", ") + ` · Start ${fmtDate(at(0))} · Atomkraftwerke höchstens ${c.maxNuclear}` + (c.allowCombustion ? "" : ", ohne Verbrennungskraftwerk") + ".";
  $("sp-span").textContent = r.goal ? `${dur(total)} gesamt` : "";
  const pct = h => (100 * h / total).toFixed(3) + "%";
  $("sp-trR").innerHTML = r.events.filter(e => e.kind === "fertig").map(e => {
    const goal = r.goals.some(g => g.id === e.id);
    return `<div class="sp-bar${goal ? " sp-big" : ""}" style="left:${pct(e.start)};width:${pct(e.t - e.start)}" title="${esc(e.n)}: ${esc(rel(e.start))} bis ${esc(rel(e.t))}">${esc(e.n)}</div>`;
  }).join("");
  $("sp-trB").innerHTML = builds.map(e => {
    const cl = e.id === "kleines_forschungslabor" ? "sp-lab" : BIG.has(e.id) ? "sp-big" : "sp-b";
    return `<div class="sp-bar ${cl}" style="left:${pct(e.t)};width:${pct(e.h)}" title="${esc(e.n)} (${esc(rel(e.t))})"></div>`;
  }).join("");
  const days = Math.ceil(total / 24), room = Math.max(1, Math.floor($("sp-ticks").clientWidth / 64)), step = [1, 2, 3, 5, 7, 10, 14].find(x => days / x <= room) || 21;
  let ticks = "";
  for (let d = 0; d * 24 <= total; d += step) ticks += `<span style="left:${pct(d * 24)}">Tag ${d + 1}</span>`;
  $("sp-ticks").innerHTML = ticks;
  table();
}

// calendar subscription (user, 2026-12-24: Apple Watch): the upcoming steps of the own plan go to iudb,
// which serves them as a calendar with a reminder at each start; sent a few seconds after the plan changed
const CAL_URL = $("sp-cfg").dataset.calUrl;
let calTimer = null, calSent = "";
const CAL_PREFIX = { bau: "Bau starten: ", forschung: "Forschung starten: ", fertig: "Forschung fertig: ", baufertig: "Gebäude fertig: " };
function calendarEvents(r) {
  // the next days as set (default 2, user, 2026-12-25: keep the calendar short)
  const days = Math.min(14, Math.max(0.25, +$("calDays").value || 2));
  const now = Date.now(), until = now + days * 864e5, seen = {}, out = [];
  const extra = new Set([$("calRes").checked && "fertig", $("calBuild").checked && "baufertig"].filter(Boolean));
  const list = [...r.events, ...($("calEmpty").checked ? emptyQueueEvents(r.events) : [])];
  for (const e of list) {
    const k0 = e.kind + "|" + e.n + "|" + (e.nr || ""); seen[k0] = (seen[k0] || 0) + 1;
    const step = NOTIFY_KINDS.has(e.kind) && !e.auto && !doneSteps[k0 + "|" + seen[k0]];
    if (!step && !extra.has(e.kind) && e.kind !== "leer") continue;
    if (e.kind === "baufertig" && !e.id) continue;
    const when = at(e.t).getTime();
    if (when < now - 5 * 6e4 || when > until) continue;
    out.push({ t: new Date(when).toISOString(), k: e.kind, n: (CAL_PREFIX[e.kind] || "") + e.n + (e.nr > 1 ? " Nr. " + e.nr : "") });
    if (out.length >= 500) break;
  }
  return out.sort((a, b) => a.t.localeCompare(b.t));
}
function calendarSync() {
  if (!CAL_URL || !$("calOn") || !last) return;
  // box off: the calendar is emptied once, if there is one (user, 2026-12-25: entries stayed)
  if (!$("calOn").checked && ($("sp-calBox").hidden || calSent === '{"events":[]}')) return;
  clearTimeout(calTimer);
  calTimer = setTimeout(async () => {
    const events = $("calOn").checked ? calendarEvents(last) : [], body = JSON.stringify({ events });
    if (body === calSent) return;
    try {
      const res = await fetch(CAL_URL, { method: "POST", headers: { "Content-Type": "application/json", "X-CSRFToken": SYNC_CSRF }, body, credentials: "same-origin" });
      if (!res.ok) throw new Error(res.status);
      const st = await res.json();
      calSent = body;
      $("sp-calUrl").textContent = st.url; $("sp-calBox").hidden = false;
      $("sp-calInfo").textContent = (st.count ? `${st.count} Termine übertragen ` : "Kalender geleert ") + new Date().toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" });
    } catch (e) { $("sp-calInfo").textContent = "Kalender nicht übertragen"; }
  }, 3000);
}
function table() {
  const r = last; if (!r) return;
  nextSteps();
  calendarSync();
  const goalIds = new Set(r.goals.map(g => g.id));
  const seen = {};
  const keyed = r.events.map(e => { const k = e.kind + "|" + e.n + "|" + (e.nr || ""); seen[k] = (seen[k] || 0) + 1; return [e, k + "|" + seen[k]]; });
  const isDone = (e, k) => e.auto || doneSteps[k];
  const total = keyed.filter(([e]) => e.kind !== "warten").length, ticked = keyed.filter(([e, k]) => e.kind !== "warten" && isDone(e, k)).length;
  $("sp-doneCount").textContent = `${ticked} von ${total} Schritten erledigt`;
  const dueSet = dueEvents(r);
  const rows = keyed.filter(([e, k]) => shown(e, goalIds) && !(hideDone && isDone(e, k))).map(([e, key]) => {
    let what = (e.kind === "bau" && e.flex ? "Lückenfüller: " : "") + esc(e.n); // only fillers that leave the plan as it is
    if (e.kind === "bau" && e.fill) what += ` <small class="muted">(während ${esc(e.fill)} wartet)</small>`;
    if ((e.kind === "bau" || e.kind === "baufertig")) what += e.nr > 1 ? ` <span class="badge">Nr. ${e.nr}</span>` : "";
    // normal view (user, 2026-12-29): what the pasted pages show, said in words
    if (fxNormalView() && e.auto && (e.kind === "bau" || e.kind === "forschung")) {
      const finKind = e.kind === "bau" ? "baufertig" : "fertig", same = x => x.kind === finKind && x.id === e.id && (e.kind !== "bau" || x.nr === e.nr);
      const fin = r.events.find(same);
      what += fin && fin.auto ? ` <span class="badge fx-doneBadge">erledigt</span>`
        : ` <span class="badge fx-runBadge">${e.kind === "bau" ? "bereits im Bau" : "am Forschen"}${fin ? ", fertig " + esc(fmtDate(at(fin.t))) : ""}</span>`;
    }
    if (fxNormalView() && e.kind === "bau" && !e.auto && e.early != null && e.early < e.t - 1 / 60) what += ` <small class="muted">(frühestens ${esc(fmtDate(at(e.early)))})</small>`;
    if (dueSet.has(e)) what += ` <strong>(fällig, noch nicht umgestellt)</strong>`;
    if (e.kind === "forschung") what += ` <span class="badge">${e.fp.toLocaleString("de-DE")} FP</span>`;
    if (e.queued) what += ` <small>(vor der Ruhezeit in die Warteschlange stellen)</small>`;
    if (e.overdue) what += ` <strong>(keine Forschung aktiv: jetzt starten)</strong>`;
    const cls = (e.kind === "fertig" && goalIds.has(e.id)) || e.kind === "ziel" ? "sp-k-ziel" : "sp-k-" + e.kind;
    const box = e.kind === "warten" ? "" : e.auto ? `<input type="checkbox" checked disabled aria-label="erledigt laut Gebäudeübersicht" title="laut Gebäudeübersicht">` : `<input type="checkbox" data-key="${esc(key)}" aria-label="erledigt"${doneSteps[key] ? " checked" : ""}>`;
    return `<tr class="${cls}${e.overdue || dueSet.has(e) ? " sp-overdue" : ""}${isDone(e, key) ? " sp-done" : ""}"><td class="sp-chk">${box}</td><td class="t">${esc(fmtDate(at(e.t)))}</td><td>${what}</td><td>${esc(KIND[e.kind])}</td></tr>`;
  });
  document.querySelector("#sp-tbl tbody").innerHTML = rows.join("") || `<tr><td colspan="5">Nichts ausgewählt.</td></tr>`;
}

// sidebar groups: remember which are open
{
  const GKEY = "iudb-startplaner3-gruppen", sel = "#sp-cfg details[data-group]";
  try { const o = JSON.parse(localStorage.getItem(GKEY) || "null"); if (o) document.querySelectorAll(sel).forEach(d => { if (d.dataset.group in o) d.open = o[d.dataset.group]; }); } catch (e) {}
  document.querySelectorAll(sel).forEach(d => d.addEventListener("toggle", () => {
    try { const o = {}; document.querySelectorAll(sel).forEach(x => { o[x.dataset.group] = x.open; }); localStorage.setItem(GKEY, JSON.stringify(o)); } catch (e) {}
  }));
}
// "Als PDF speichern" from the planning mode prints the normal view (the to-do list), once it is computed
let fxPrintPending = false;
$("sp-pdf").addEventListener("click", () => {
  if (typeof fxView !== "undefined" && fxView === "plan" && FX.on) {
    fxPrintPending = true;
    document.querySelector('#fx-view [data-view="normal"]').click();
    return;
  }
  try { window.print(); } catch (e) {}
});
// printing from the planning mode: the whole loop, not only the additions
window.addEventListener("beforeprint", () => { fxPrinting = true; if (fxNormalView()) render(); else if (lastFull) draw(lastFull); });
window.addEventListener("afterprint", () => { fxPrinting = false; if (fxNormalView()) render(); else if (lastFull) draw(lastFull); });
// take over the values of another stored plan (user, 2026-12-26): from another member's plan for themselves the
// settings and "Jetzt im Spiel"; a member's own plan into the plan made for them, or a plan made for the user,
// completely (start time, sync, ticks, fixed plan as well), so settings can be handed both ways
{
  const dlg = $("sp-copydlg");
  if (dlg) {
    const KEEP = new Set(["startAt", "syncSnap", "calOn", "calDays", "calEmpty", "calRes", "calBuild", "sp-fixPlan", "sp-notifyOn", "sp-notifyEmpty", "sp-notifyRes", "sp-notifyBuild"]);
    const msg = $("sp-copyMsg");
    const say = t => { msg.textContent = t; msg.hidden = !t; };
    $("sp-copyOpen").addEventListener("click", () => { say(""); dlg.showModal(); });
    $("sp-copyCancel").addEventListener("click", () => dlg.close());
    dlg.addEventListener("click", e => { if (e.target === dlg) dlg.close(); });
    $("sp-copyDo").addEventListener("click", async () => {
      const opt = $("sp-copyFrom").selectedOptions[0], full = opt.dataset.full === "1";
      say("Wird geladen …");
      try {
        const res = await fetch(dlg.dataset.url.replace(/\/0\/$/, "/" + opt.value + "/"), { credentials: "same-origin", cache: "no-store" });
        if (!res.ok) { say("Die Einstellungen konnten nicht geladen werden."); return; }
        const got = await res.json();
        if (full) {
          // everything of that plan under this page's keys, saved, then the page starts again with it
          try {
            for (const k of SYNC_KEYS) {
              const base = k.slice(0, k.length - PLAN_FOR.length).replace("iudb-startplaner3-", "iudb-startplaner-");
              if (base in got.values) localStorage.setItem(k, got.values[base]); else localStorage.removeItem(k);
            }
          } catch (e) {}
          dlg.close();
          await saveServer();
          location.reload();
          return;
        }
        let n = 0;
        for (const k of KEYS) {
          if (!(k in got.settings) || KEEP.has(k) || !$(k)) continue;
          setVal(k, got.settings[k]); n++;
          if (["taxNow", "steelNow", "waterNow"].includes(k)) touched(k);
        }
        $("government").dispatchEvent(new Event("change"));
        dlg.close();
        render(); saveServer();
        const info = $("sp-saveInfo"); if (info) info.textContent = `Einstellungen von ${got.name} übernommen (${n} Werte).`;
      } catch (e) { say("Die Einstellungen konnten nicht geladen werden."); }
    });
  }
}
let doneSteps = {}, hideDone = false;
let saveServer = () => {}, autoSave = () => {}; // set below when the page can save in iudb
try { const saved = JSON.parse(localStorage.getItem("iudb-startplaner3-erledigt" + PLAN_FOR) || "{}"); doneSteps = saved.steps || {}; hideDone = !!saved.hide; } catch (e) {}
const saveDone = () => { try { localStorage.setItem("iudb-startplaner3-erledigt" + PLAN_FOR, JSON.stringify({steps: doneSteps, hide: hideDone})); } catch (e) {} autoSave(); };
const tbody = document.querySelector("#sp-tbl tbody");
tbody.addEventListener("change", ev => {
  const c = ev.target.closest("input[data-key]"); if (!c) return;
  if (c.checked) doneSteps[c.dataset.key] = true; else delete doneSteps[c.dataset.key];
  saveDone();
  // ticking a change that is due (tax, conversion): the value counts as set in the game
  for (const S of c.checked && last ? GAME_SETTINGS : []) {
    const due = settingState(last, S).due;
    if (due && c.dataset.key.startsWith(due.kind + "|" + due.n + "|")) { $(S.id).value = String(taxRate(due)); touched(S.id); render(); return; }
  }
  table();
});
const hideBtn = $("sp-hideDone"), clearBtn = $("sp-clearDone");
const hideLabel = () => { hideBtn.textContent = hideDone ? "Erledigte zeigen" : "Erledigte ausblenden"; hideBtn.setAttribute("aria-pressed", hideDone); };
hideLabel();

// notifications (user, 2026-12-24): with the box ticked and the page open, a tone and a browser message for
// every step that falls due (building, research, tax, conversion, Baufreiminuten); checked every 20 seconds
const NOTIFY_KEY = "iudb-startplaner3-benachrichtigung";
const NOTIFY_KINDS = new Set(["bau", "forschung", "steuer", "regler", "bfm"]);
let notifyOn = false, notifySince = Date.now(), audioCtx = null;
try { notifyOn = localStorage.getItem(NOTIFY_KEY + PLAN_FOR) === "1"; } catch (e) {}
// sounds (user, 2026-12-24: louder, selectable): [type, frequency Hz, start s, length s] per tone
const SOUNDS = {
  glocke: [["sine", 784, 0, .5], ["sine", 1046, .3, .7], ["sine", 1568, .3, .5]],
  alarm: [0, .25, .5, .75, 1, 1.25].map((d, i) => ["square", i % 2 ? 660 : 880, d, .2]),
  piep: [0, .3, .6].map(d => ["triangle", 1000, d, .18]),
  gong: [["sine", 220, 0, 2.2], ["sine", 440, 0, 1.6], ["sine", 660, 0, 1]],
};
const SOUND_KEY = NOTIFY_KEY + "-ton";
let soundCfg = { ton: "glocke", vol: "laut", rep: "1" };
try { soundCfg = { ...soundCfg, ...JSON.parse(localStorage.getItem(SOUND_KEY) || "{}") }; } catch (e) {}
// one sound per kind of message (user, 2026-12-29): building loop (what to start or change), buildings (finished,
// queue empty) and research; at first all as the one sound set before
// (user, 2026-12-29: one box and one sound row per kind, named alike) Bauschleife: start a building, queue empty;
// Gebäude fertig; Steuer/Wandlung; Forschung fertig: research start and end
const SOUND_GROUPS = [["bau", "Bauschleife"], ["geb", "Gebäude fertig"], ["stw", "Steuer/Wandlung"], ["res", "Forschung fertig"]];
const SOUND_GROUP_KEY = NOTIFY_KEY + "-toene";
let soundGroups = {};
try { soundGroups = JSON.parse(localStorage.getItem(SOUND_GROUP_KEY) || "{}") || {}; } catch (e) {}
for (const [g] of SOUND_GROUPS) soundGroups[g] = { ...soundCfg, ...(soundGroups[g] || {}) };
const soundGroupOf = kind => (kind === "forschung" || kind === "fertig" ? "res" : kind === "baufertig" ? "geb" : kind === "steuer" || kind === "regler" ? "stw" : "bau");
// lead time in seconds: minutes and seconds (the first version had minutes only, "lead")
const leadSec = g => { const c = soundGroups[g] || {}; return (+(c.leadMin ?? c.lead ?? 0) || 0) * 60 + (+c.leadSec || 0); };
// staged messages (user, 2026-12-29: "5 min vorher und dann nochmal 1 min vorher"): further lead times per kind
const leadList = g => { const more = ((soundGroups[g] || {}).more || []).map(x => (+x.m || 0) * 60 + (+x.s || 0)); return [...new Set([leadSec(g), ...more])].sort((a, b) => b - a); };
// iPad/iPhone (user, 2026-12-25): web audio follows the mute setting unless the page asks for media playback,
// and an audio context that was put to sleep often only works again as a new one created on a tap
function audioSetup(fromTap) {
  try { if (navigator.audioSession) navigator.audioSession.type = "playback"; } catch (e) {}
  try {
    if (audioCtx && audioCtx.state !== "running" && fromTap) { try { audioCtx.close(); } catch (e) {} audioCtx = null; }
    audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)();
    if (audioCtx.state !== "running") audioCtx.resume();
  } catch (e) {}
}
for (const ev of ["touchend", "click", "keydown"]) document.addEventListener(ev, () => { if (!audioCtx || audioCtx.state !== "running") audioSetup(true); }, { passive: true });
document.addEventListener("visibilitychange", () => { if (!document.hidden) { audioSetup(false); setTimeout(notifyCheck, 500); } });
function beep(times, group, delay = 0) {
  try {
    audioSetup(false);
    const sc = (group && soundGroups[group]) || soundCfg;
    const vol = { leise: .25, mittel: .55, laut: 1 }[sc.vol] || 1;
    // a compressor in front of the output makes the tones as loud as the device volume allows
    const comp = audioCtx.createDynamicsCompressor(); comp.threshold.value = -24; comp.ratio.value = 6; comp.connect(audioCtx.destination);
    const tones = SOUNDS[sc.ton] || SOUNDS.glocke, n = times || +sc.rep || 1;
    for (let r = 0; r < n; r++) for (const [type, f, d, len] of tones) {
      const o = audioCtx.createOscillator(), g = audioCtx.createGain();
      o.type = type; o.frequency.value = f; o.connect(g); g.connect(comp);
      const t0 = audioCtx.currentTime + delay + r * 2.5 + d, peak = vol * (type === "square" ? .5 : 1);
      g.gain.setValueAtTime(0.0001, t0); g.gain.exponentialRampToValueAtTime(peak, t0 + 0.02); g.gain.exponentialRampToValueAtTime(0.0001, t0 + len);
      o.start(t0); o.stop(t0 + len + .05);
    }
  } catch (e) {}
}
// the sound rows per group, below the message boxes; the single sound choice of the page is hidden
function soundGroupsInit(prefix) {
  const bar = document.querySelector(".sp-notifybar"), opt = k => ($(prefix + k) || {}).innerHTML || "";
  if (!bar || $("fx-sounds")) return;
  for (const k of ["ton", "vol", "rep", "test"]) if ($(prefix + k)) $(prefix + k).hidden = true;
  const box = document.createElement("div");
  box.className = "fx-sounds"; box.id = "fx-sounds";
  box.innerHTML = SOUND_GROUPS.map(([g, name]) => `<div class="fx-sound"><label class="fx-on"><input type="checkbox" data-on="${g}"> ${esc(name)}</label>
    <select data-g="${g}" data-k="ton" aria-label="Ton ${esc(name)}">${opt("ton")}</select><select data-g="${g}" data-k="vol" aria-label="Lautstärke ${esc(name)}">${opt("vol")}</select>
    <select data-g="${g}" data-k="rep" aria-label="Wiederholungen ${esc(name)}">${opt("rep")}</select>
    <label class="fx-lead"><input type="number" min="0" max="240" step="1" data-g="${g}" data-k="leadMin" inputmode="numeric" aria-label="Minuten vorher ${esc(name)}"> min</label>
    <label class="fx-lead"><input type="number" min="0" max="59" step="1" data-g="${g}" data-k="leadSec" inputmode="numeric" aria-label="Sekunden vorher ${esc(name)}"> sek vorher</label>
    <span class="fx-more" data-more="${g}"></span><button type="button" class="secondary outline fx-addStage" data-add="${g}" title="Weitere Meldung vorher">+ Stufe</button>
    <button type="button" class="secondary" data-test="${g}" title="Ton abspielen">▶</button></div>`).join("");
  bar.after(box);
  for (const el of box.querySelectorAll("select, input[data-k]")) {
    const c = soundGroups[el.dataset.g], k = el.dataset.k;
    el.value = k === "leadMin" ? String(+(c.leadMin ?? c.lead ?? 0) || 0) : k === "leadSec" ? String(+c.leadSec || 0) : c[k];
    el.addEventListener("change", () => {
      const max = k === "leadMin" ? 240 : 59;
      c[k] = k.startsWith("lead") ? String(Math.max(0, Math.min(max, Math.round(+el.value || 0)))) : el.value;
      if (k.startsWith("lead")) { el.value = c[k]; delete c.lead; }
      try { localStorage.setItem(SOUND_GROUP_KEY, JSON.stringify(soundGroups)); } catch (e) {}
      notifySince = Date.now();
      if (!k.startsWith("lead")) beep(1, el.dataset.g);
    });
  }
  // further stages: minutes and seconds each, removable
  const saveG = () => { try { localStorage.setItem(SOUND_GROUP_KEY, JSON.stringify(soundGroups)); } catch (e) {} notifySince = Date.now(); };
  const drawMore = g => {
    const wrap = box.querySelector(`[data-more="${g}"]`), more = soundGroups[g].more || [];
    wrap.innerHTML = more.map((x, i) => `<span class="fx-stage"><input type="number" min="0" max="240" step="1" data-i="${i}" data-f="m" value="${+x.m || 0}" inputmode="numeric" aria-label="Minuten vorher, Stufe ${i + 2}"> min <input type="number" min="0" max="59" step="1" data-i="${i}" data-f="s" value="${+x.s || 0}" inputmode="numeric" aria-label="Sekunden vorher, Stufe ${i + 2}"> sek<button type="button" class="secondary outline" data-del="${i}" title="Stufe entfernen">×</button></span>`).join("");
    for (const el of wrap.querySelectorAll("input")) el.addEventListener("change", () => {
      const v = Math.max(0, Math.min(el.dataset.f === "m" ? 240 : 59, Math.round(+el.value || 0)));
      el.value = v; soundGroups[g].more[+el.dataset.i][el.dataset.f] = v; saveG();
    });
    for (const b of wrap.querySelectorAll("button[data-del]")) b.addEventListener("click", () => { soundGroups[g].more.splice(+b.dataset.del, 1); saveG(); drawMore(g); });
  };
  for (const [g] of SOUND_GROUPS) drawMore(g);
  for (const b of box.querySelectorAll("button[data-add]")) b.addEventListener("click", () => {
    const g = b.dataset.add; (soundGroups[g].more = soundGroups[g].more || []).push({ m: 1, s: 0 }); saveG(); drawMore(g);
  });
  for (const el of box.querySelectorAll("input[data-on]")) {
    el.checked = !!notifyMore[el.dataset.on];
    el.addEventListener("change", () => {
      notifyMore[el.dataset.on] = el.checked; notifySince = Date.now();
      try { localStorage.setItem(NOTIFY_MORE_KEY, JSON.stringify(notifyMore)); } catch (e) {}
      if (el.checked) beep(1, el.dataset.on); // a tap unlocks the sound on tablets
    });
  }
  for (const b of box.querySelectorAll("button[data-test]")) b.addEventListener("click", () => { audioSetup(true); beep(0, b.dataset.test); });
}
function soundInit(prefix) {
  for (const k of ["ton", "vol", "rep"]) {
    const el = $(prefix + k); if (!el) continue;
    el.value = soundCfg[k];
    el.addEventListener("change", () => { soundCfg[k] = el.value; try { localStorage.setItem(SOUND_KEY, JSON.stringify(soundCfg)); } catch (e) {} beep(1); });
  }
  const t = $(prefix + "test"); if (t) t.addEventListener("click", () => { audioSetup(true); beep(); });
  // sound state for checking on the tablet
  const info = $(prefix + "state");
  if (info) setInterval(() => {
    const st = audioCtx ? audioCtx.state : "aus";
    info.textContent = st === "running" ? "Ton bereit" : st === "aus" ? "Ton noch nicht freigegeben (▶ antippen)" : "Ton schläft (▶ antippen)";
  }, 3000);
}
// extra sounds (user, 2026-12-24): queue empty, research finished, building finished; each with its own box
// per planned member (user, 2026-12-28: it rang for another member's plan): on for one's own plan does not
// switch it on for the plans made for others
const NOTIFY_MORE_KEY = NOTIFY_KEY + "-mehr" + PLAN_FOR;
let notifyMore = { empty: false, res: false, build: false };
try { notifyMore = { ...notifyMore, ...JSON.parse(localStorage.getItem(NOTIFY_MORE_KEY) || "{}") }; } catch (e) {}
// one box per kind (user, 2026-12-29); from the former boxes: building loop = start and queue empty, research
// = start and end; "Benachrichtigung aktivieren" stays the switch for all
if (!("bau" in notifyMore)) {
  Object.assign(notifyMore, { bau: notifyOn || notifyMore.empty, geb: notifyMore.build, stw: notifyOn, res: notifyOn || notifyMore.res });
  if (notifyMore.empty || notifyMore.build || notifyMore.res) { notifyOn = true; try { localStorage.setItem(NOTIFY_KEY + PLAN_FOR, "1"); } catch (e) {} }
  try { localStorage.setItem(NOTIFY_MORE_KEY, JSON.stringify(notifyMore)); } catch (e) {}
}
// the moments the queue runs empty: a building finishes and no other one is under construction or ordered
function emptyQueueEvents(events) {
  return queueFinishEvents(events).filter(e => e.kind === "leer");
}
// every building finished (user, 2026-12-29): with another one still being built a place in the game's queue is
// free ("Gebäude fertig"), with none the queue is empty ("Bauschlange leer"); finishes the pasted pages already
// show (ticked) are no news
function queueFinishEvents(events) {
  let n = 0;
  const out = [], starts = new Set(events.filter(e => e.kind === "bau").map(e => Math.round(e.t * 60)));
  const sorted = events.map((e, i) => [e, i]).sort((a, b) => a[0].t - b[0].t || (a[0].kind === "bau" ? -1 : 0) - (b[0].kind === "bau" ? -1 : 0) || a[1] - b[1]).map(([e]) => e);
  for (const e of sorted) {
    if (e.kind === "bau") n++;
    else if (e.kind === "baufertig") {
      n = Math.max(0, n - 1);
      if (e.auto) continue;
      if (!n && !starts.has(Math.round(e.t * 60))) out.push({ t: e.t, kind: "leer", n: "Bauschlange leer" });
      else if (e.id) out.push({ ...e, n: e.n + (e.nr > 1 ? " Nr. " + e.nr : "") + " – ein Platz in der Bauschlange ist frei", nr: 0 });
    }
  }
  return out;
}
// steps already announced (key and time), so a step sounds once even though the check repeats
const NOTIFIED_KEY = NOTIFY_KEY + "-gemeldet" + PLAN_FOR;
const notified = new Set();
try { for (const x of JSON.parse(localStorage.getItem(NOTIFIED_KEY) || "[]")) if (+x.split("|").pop() > Date.now() - 12 * 36e5) notified.add(x); } catch (e) {}
let notifyFrom = Date.now() - 12 * 36e5;
function notifyCheck() {
  if (!notifyOn || !last) { notifySince = Date.now(); return; }
  const now = Date.now(), seen = {}, due = [];
  const on = e => !e.auto && !!notifyMore[e.kind === "leer" ? "bau" : soundGroupOf(e.kind)];
  const pool = [...last.events.filter(e => NOTIFY_KINDS.has(e.kind) || e.kind === "fertig"),
    ...queueFinishEvents(last.events)].filter(on);
  const MORE = new Set(["fertig", "baufertig", "leer"]);
  for (const e of pool) {
    const k0 = e.kind + "|" + e.n + "|" + (e.nr || ""); seen[k0] = (seen[k0] || 0) + 1;
    const k = k0 + "|" + seen[k0];
    if (!MORE.has(e.kind) && (!NOTIFY_KINDS.has(e.kind) || (e.auto || doneSteps[k]))) continue;
    // every stage once (minutes and seconds before, per kind of message), also when a new plan moves a step to a
    // time that has already passed (user, 2026-12-25); up to 12 hours back. Of stages passed together only one sounds
    let hit = false;
    for (const lead of leadList(e.kind === "leer" ? "bau" : soundGroupOf(e.kind))) {
      const when = at(e.t).getTime() - lead * 1e3;
      if (when <= now && when > now - 12 * 36e5 && when > notifyFrom && !notified.has(k + "|" + when)) { notified.add(k + "|" + when); hit = true; }
    }
    if (hit) due.push(e);
  }
  notifySince = now;
  if (!due.length) return;
  try { localStorage.setItem(NOTIFIED_KEY, JSON.stringify([...notified].filter(x => +x.split("|").pop() > now - 12 * 36e5))); } catch (e) {}
  // each kind of message with its own sound, one after the other
  [...new Set(due.map(e => (e.kind === "leer" ? "bau" : soundGroupOf(e.kind))))].forEach((g, i) => { const sc = soundGroups[g] || soundCfg; beep(0, g, i * 2.5 * (+sc.rep || 1)); });
  const text = due.map(e => {
    const sec = Math.round((at(e.t).getTime() - now) / 1e3);
    return (sec > 0 ? `in ${sec >= 60 ? Math.floor(sec / 60) + " min " : ""}${sec % 60 ? (sec % 60) + " sek " : ""}– ` : "") + ({ bau: "Bau starten: ", forschung: "Forschung starten: ", fertig: "Forschung fertig: ", baufertig: "Gebäude fertig: " }[e.kind] || "") + e.n + (e.nr > 1 ? " Nr. " + e.nr : "");
  }).join("\n");
  // planned for another member (user, 2026-12-28: "im Pop-up steht nicht für wen"): the name in the message
  const forName = $("sp-cfg").dataset.planForName;
  try { if ("Notification" in window && Notification.permission === "granted") new Notification(forName ? `Zielplaner für ${forName}: jetzt fällig` : "Zielplaner: jetzt fällig", { body: text, tag: "zielplaner" + PLAN_FOR }); } catch (e) {}
}
setInterval(notifyCheck, 20000);
function notifyInit() {
  const box = $("sp-notifyOn");
  box.checked = notifyOn;
  box.addEventListener("change", () => {
    notifyOn = box.checked; notifySince = Date.now();
    try { localStorage.setItem(NOTIFY_KEY + PLAN_FOR, notifyOn ? "1" : "0"); } catch (e) {}
    if (notifyOn) {
      beep(); // a tap unlocks the sound on tablets, and plays it once as a test
      try { if ("Notification" in window && Notification.permission === "default") Notification.requestPermission(); } catch (e) {}
    }
  });
}
notifyInit();
// the page's three boxes are replaced by one box per kind in the sound rows
for (const id of ["sp-notifyEmpty", "sp-notifyRes", "sp-notifyBuild"]) { const box = $(id); if (box && box.closest("label")) box.closest("label").hidden = true; }
for (const [k, id] of []) {
  const box = $(id); if (!box) continue;
  box.checked = !!notifyMore[k];
  box.addEventListener("change", () => {
    notifyMore[k] = box.checked; notifySince = Date.now();
    try { localStorage.setItem(NOTIFY_MORE_KEY, JSON.stringify(notifyMore)); } catch (e) {}
    if (box.checked) beep(1); // a tap unlocks the sound on tablets
  });
}
soundInit("sp-snd-");
soundGroupsInit("sp-snd-");
{ // settings live in a dialog; "Jetzt im Spiel" stays on the page
  const dlg = $("sp-setdlg");
  if (dlg) {
    // (user, 2026-12-26: the plan is computed only with "Speichern"; "Schließen" drops the changes)
    const close = () => { if (dlg.open) dlg.close(); };
    $("sp-openSet").addEventListener("click", () => { dlgSnap = Object.fromEntries(KEYS.map(k => [k, val(k)])); dlg.showModal(); });
    $("sp-dlgClose").addEventListener("click", close);
    $("sp-dlgSave").addEventListener("click", () => { dlgSnap = null; render(); saveServer(); close(); });
    dlg.addEventListener("close", () => { if (dlgSnap) { for (const k of KEYS) if (k in dlgSnap) setVal(k, dlgSnap[k]); dlgSnap = null; } });
    dlg.addEventListener("click", (e) => { if (e.target === dlg) close(); });
  }
}

// time line: folding remembered per device; folded at first on small screens (user, 2026-12-24)
{
  const qbox = $("sp-queuebox"), QKEY = "iudb-startplaner3-bauschleife";
  if (qbox) {
    try { if (localStorage.getItem(QKEY) === "0") qbox.open = false; } catch (e) {}
    qbox.addEventListener("toggle", () => { if (!qbox.dataset.print) try { localStorage.setItem(QKEY, qbox.open ? "1" : "0"); } catch (e) {} });
    // the PDF always contains the list; "Zur Bauliste" opens it
    addEventListener("beforeprint", () => { if (!qbox.open) { qbox.dataset.print = "1"; qbox.open = true; } });
    addEventListener("afterprint", () => { if (qbox.dataset.print) { qbox.open = false; setTimeout(() => delete qbox.dataset.print, 0); } });
    const jump = document.querySelector(".sp-jump");
    if (jump) jump.addEventListener("click", () => { qbox.open = true; });
  }
  const box = $("sp-ganttbox"), KEY = "iudb-startplaner3-zeitstrahl";
  if (box) {
    let o = null;
    try { o = localStorage.getItem(KEY); } catch (e) {}
    box.open = o == null ? window.innerWidth >= 1024 : o === "1";
    box.addEventListener("toggle", () => { try { localStorage.setItem(KEY, box.open ? "1" : "0"); } catch (e) {} });
  }
}
// saving in iudb: settings via "Speichern" in the dialog, ticks and the fixed plan by themselves
// a few seconds after a change (user, 2026-12-24: no separate save button on the page)
if (SYNC_URL) {
  let autoTimer = null;
  autoSave = () => { clearTimeout(autoTimer); autoTimer = setTimeout(() => { autoTimer = null; saveServer(); }, 4000); };
  // reloaded or closed within those seconds: send it now (keepalive lets the request outlive the page)
  addEventListener("pagehide", () => { if (autoTimer) saveServer(true); });
  saveServer = async (leaving = false) => {
    clearTimeout(autoTimer); autoTimer = null;
    const data = {};
    try { for (const k of SYNC_KEYS) { const v = localStorage.getItem(k); if (v != null) data[k] = v; } } catch (e) {}
    $("sp-saveInfo").textContent = "Speichert …";
    const body = JSON.stringify({ data });
    try {
      const res = await fetch(SYNC_URL, { method: "POST", headers: { "Content-Type": "application/json", "X-CSRFToken": SYNC_CSRF }, body, credentials: "same-origin", keepalive: leaving && body.length < 60000 });
      if (!res.ok) throw new Error(res.status);
      const st = await res.json();
      syncStamp = st.updated; try { localStorage.setItem(SYNC_STAMP, String(syncStamp)); } catch (e) {}
      $("sp-saveInfo").textContent = "Gespeichert " + new Date().toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" });
    } catch (e) { $("sp-saveInfo").textContent = "Speichern fehlgeschlagen"; }
  };
  let pending = null;
  const poll = async () => {
    if (document.hidden) return;
    try {
      // never from the browser cache (the iPad answered from it and missed newer states)
      const res = await fetch(SYNC_URL + (SYNC_URL.includes("?") ? "&" : "?") + "_=" + Date.now(), { credentials: "same-origin", cache: "no-store" });
      if (!res.ok) return;
      const st = await res.json();
      if (st.updated > syncStamp && st.updated !== syncOffered) { pending = st; syncOffered = st.updated; $("sp-syncpop").hidden = false; }
    } catch (e) {}
  };
  setInterval(poll, 30000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) poll(); });
  // tablets pause timers in the background: check again when the page comes back
  window.addEventListener("focus", poll);
  window.addEventListener("pageshow", poll);
  $("sp-syncLoad").addEventListener("click", () => { if (pending) syncApply(pending); location.reload(); });
  $("sp-syncLater").addEventListener("click", () => { $("sp-syncpop").hidden = true; });
}
// own building list (flexible planner, user, 2026-12-28: "man kann nun selber eine Bauliste erstellen und auf Wunsch
// wird der vorhandene Bauplan erweitert bis zum Ziel"): buildings and research in one list; an entry goes only
// where its requirements (research, buildings) are owned at the start or come earlier in the list. Two views
// ("Ansicht umschaltbar: Planungsmodus, Normal"): the planning mode edits the list; the plan follows the list
// that was computed last; computing and extending to the goal only with their buttons ("Ergänzen/Berechnen nur mit
// Button"). Stored with the fixed-plan key (saved in iudb).
// the stores join the catalogue inside the simulation (also in the worker): here too, so the own list knows them
// (user, 2026-12-28: "Lager hat er nicht übernommen")
withStores(D);
const FX_B = Object.fromEntries(D.B.map(b => [b.id, b])), FX_R = Object.fromEntries(D.R.map(r => [r.id, r]));
// special actions (k "a"): tax rate, converter setting, a pause
const FX_SLIDER = { stahl: "Stahlproduktion", wasser: "Wasserproduktion" };
const fxActName = row => row.type === "lieferung" ? `Lieferung: ${FX_DELIV_TEXT(row.amt)}` : row.type === "steuer" ? `Steuersatz auf ${row.pct} %` : row.type === "regler" ? `${FX_SLIDER[row.res] || row.res} auf ${Math.round(row.level * 100)} %` : `Warten ${row.hours} h`;
const fxName = row => row.k === "p" ? row.text || "Platzhalter" : row.k === "a" ? fxActName(row) : (row.k === "f" ? FX_R[row.id] : FX_B[row.id] || {}).n || row.id;
// a new planner starts with the own list on and empty: an empty plan (user, 2026-12-28)
let FX = FIXED && FIXED.own ? FIXED : { own: true, at: Date.now(), on: true, between: true, rows: [], applied: [] };
if (!Array.isArray(FX.applied)) FX.applied = [];
if (FX.showRes == null) FX.showRes = true;
if (FX.onlyAdded == null) FX.onlyAdded = false;
if (FX.split == null) FX.split = false;
if (FX.autoRes == null) FX.autoRes = false;
if (!(+FX.autoSec > 0)) FX.autoSec = 5; // resource lines under the entries, switched off by a filter
if (FX.computed == null) FX.computed = FX.applied.length > 0; // until a button computes it, the building loop stays empty
if (!FX.plans || typeof FX.plans !== "object") FX.plans = {};
let fxExtendWanted = false;
// one view for all planned members: switching "Planung für" keeps the planning mode (user, 2026-12-28)
const FX_VIEW_KEY = "iudb-startplaner3-ansicht";
let fxView = "normal";
try { fxView = localStorage.getItem(FX_VIEW_KEY) === "plan" ? "plan" : "normal"; } catch (e) {}
const fxSame = (a, b) => JSON.stringify(a) === JSON.stringify(b);
function fxSave() {
  FX.at = Date.now(); FIXED = FX;
  try { localStorage.setItem(FIX_KEY, JSON.stringify(FX)); } catch (e) {}
  autoSave();
}
// what the planet has at the start: the pasted pages when synced, else nothing (new start)
// what the last synced plan took as done from the pasted pages (its ticked steps)
let fxAutoHave = { counts: {}, done: [] };
function fxAutoFrom(r) {
  if (!r || !r.synced) return;
  const counts = {}, done = [];
  for (const e of r.events) if (e.auto && e.id) {
    if (e.kind === "baufertig") counts[e.id] = Math.max(counts[e.id] || 0, e.nr || 0);
    else if (e.kind === "fertig") done.push(e.id);
  }
  fxAutoHave = { counts, done };
}
// the order of the plan computed in the planning mode, kept for the normal view (absolute counts, so buildings
// finished since then are skipped there and not built again)
function fxKeepOrder(r) {
  if (fxView !== "plan" || !FX.on || !FX.computed || !fxSame(FX.rows, FX.applied) || !r || !r.events.length) return;
  const evs = r.events.map((e, i) => [e, i]).sort((a, b) => a[0].t - b[0].t || a[1] - b[1]).map(([e]) => e);
  const builds = [], research = [], actions = [];
  for (const e of evs) {
    if (e.kind === "bau" && e.id) builds.push({ id: e.id, nr: e.nr });
    else if (e.kind === "forschung" && e.id) research.push(e.id);
    else if (e.kind === "steuer" && e.pct != null) actions.push({ type: "steuer", pct: e.pct, bAfter: builds.length, rAfter: research.length });
    else if (e.kind === "regler" && e.res) actions.push({ type: "regler", res: e.res, level: e.level, bAfter: builds.length, rAfter: research.length });
  }
  const order = { builds, research, actions };
  if (JSON.stringify(order) === JSON.stringify(FX.order)) return;
  FX.order = order; fxSave();
}
function fxStart() {
  const sync = !!(SNAP && $("syncSnap") && $("syncSnap").checked);
  if (!sync) return { counts: {}, done: new Set() };
  // what is being built or researched at the time of the paste counts as there, as in the synced plan
  const counts = { ...(SNAP.counts || {}) }, done = new Set(SNAP.done || []);
  for (const q of SNAP.queue || []) if (q.id) counts[q.id] = (counts[q.id] || 0) + 1;
  if (SNAP.research && SNAP.research.id) done.add(SNAP.research.id);
  // buildings the page does not show (relief boxes, hidden ones): as the synced plan counted them
  for (const [id, n] of Object.entries(fxAutoHave.counts)) if (!(id in (SNAP.counts || {}))) counts[id] = Math.max(counts[id] || 0, n);
  for (const id of fxAutoHave.done) done.add(id);
  return { counts, done };
}
// requirements of an entry not met before position i: ["Forschung X", "Gebäude Y"]
function fxMissing(rows, i, row = rows[i], withOff = false) {
  if (row.k === "a" || row.k === "p" || row.off) return [];
  const item = row.k === "f" ? FX_R[row.id] : FX_B[row.id];
  if (!item) return [];
  const s = fxStart(), before = rows.slice(0, i).filter(x => withOff || !x.off); // switched off: as if not there
  const out = [];
  for (const r of item.rr || []) if (!s.done.has(r) && !before.some(x => x.k === "f" && x.id === r)) out.push("Forschung " + ((FX_R[r] || {}).n || r));
  for (const b of item.br || []) if (!((s.counts[b] || 0) > 0) && !before.some(x => x.k === "b" && x.id === b)) out.push("Gebäude " + ((FX_B[b] || {}).n || b));
  return out;
}
function fxHint(text, ok) { const h = $("fx-hint"); h.textContent = text || ""; h.hidden = !text; h.classList.toggle("fx-ok", !!ok); }
// what the simulation gets: the list as last computed; while extending, the planner goes on to the goal
function fxFixed(rows = FX.applied, listOnly = false) {
  try {
    // normal view (user, 2026-12-29): never the planning mode's list or plan, only a saved plan the member loaded
    // for it ("Plan laden"). Its order stays exactly as saved; the pasted pages only update the times, what is
    // being built ("bereits im Bau") and what is finished (ticked). The building numbers are absolute (counted
    // from what the planet had when the plan was saved), so buildings finished since are not built again.
    // The sliders and the tax stay as set in the game ("Jetzt im Spiel"), changed only by the plan's own actions.
    if (!listOnly && fxView === "normal") {
      const lvl = id => { const v = ($(id) || {}).value; return v === "" || v == null ? 1 : +v / 100; };
      const asIs = { stahl: lvl("steelNow"), wasser: lvl("waterNow") };
      const N = FX.normal, rows = N && N.rows ? N.rows.filter(r => !r.off) : [];
      const run = { ...((N && N.base) || {}) }, builds = [], researchAfter = [];
      for (const r of rows) {
        if (r.k === "b" && FX_B[r.id]) { const from = (run[r.id] || 0) + 1; run[r.id] = from - 1 + Math.max(1, r.n | 0); builds.push({ id: r.id, nr: run[r.id], from }); }
        else if (r.k === "f" && FX_R[r.id]) researchAfter.push(builds.length);
      }
      return { relative: false, strict: true, only: true, builds, research: rows.filter(r => r.k === "f" && FX_R[r.id]).map(r => r.id),
        researchAfter, actions: fxActions(rows), asIs };
    }
    // with the own list on, the plan is that list only (empty: an empty plan, user, 2026-12-28)
    if (!FX.on) return null;
    // with a goal set, the plan goes on from the list to the goal ("Berechnen", user, 2026-12-28: "ich gebe ein
    // Ziel an und die Bauschleife berechnet nicht bis zum Ziel"); without one it ends with the list
    const hasGoal = ["target1", "target2", "target3"].some(k => $(k) && $(k).value.trim());
    return { relative: true, strict: !FX.between, only: listOnly || (!fxExtendWanted && !hasGoal),
      builds: rows.filter(r => !r.off && r.k === "b" && FX_B[r.id]).map(r => ({ id: r.id, n: Math.max(1, r.n | 0) })),
      research: rows.filter(r => !r.off && r.k === "f" && FX_R[r.id]).map(r => r.id),
      // for each research: how many building entries stand above it (its delay counts from then on)
      researchAfter: (() => { let b = 0; const out = []; for (const r of rows) { if (r.off) continue; if (r.k === "b" && FX_B[r.id]) b++; else if (r.k === "f" && FX_R[r.id]) out.push(b); } return out; })(),
      actions: fxActions(rows.filter(r => !r.off)) };
  } catch (e) { return null; } // before the list is set up
}
// each action with the number of building and research entries before it (it comes when those have started)
function fxActions(rows) {
  let b = 0, f = 0; const out = [];
  for (const row of rows) {
    if (row.k === "b" && FX_B[row.id]) b++;
    else if (row.k === "f" && FX_R[row.id]) f++;
    // research runs alongside and does not hold a special action back: it waits only for the buildings above it
    // (user, 2026-12-28: moving "Stahlproduktion 100 %" past a research must not change anything)
    else if (row.k === "a") out.push({ type: row.type, pct: row.pct, res: row.res, level: row.level, hours: row.hours, amt: row.amt, bAfter: b, rAfter: 0 });
  }
  return out;
}
// the computed steps (ticked ones from the pasted pages left out), same buildings in a row together
function fxRowsFrom(r) {
  const rows = [];
  // in time order; the tax and slider changes of the plan (also the automatic ones) and the own pauses come
  // along as special actions at their place (user, 2026-12-28: "Wandlung umstellen" was left out)
  const evs = r.events.map((e, i) => [e, i]).sort((a, b) => a[0].t - b[0].t || a[1] - b[1]).map(([e]) => e);
  for (const e of evs) {
    if (e.auto) continue;
    if (e.kind === "steuer" && e.pct != null) { rows.push({ k: "a", type: "steuer", pct: e.pct }); continue; }
    if (e.kind === "regler" && e.res && e.level != null) { rows.push({ k: "a", type: "regler", res: e.res, level: e.level }); continue; }
    if (e.kind === "warten" && e.act && e.hours != null) { rows.push({ k: "a", type: "warten", hours: e.hours }); continue; }
    if (!e.id) continue;
    if (e.kind === "forschung" && FX_R[e.id]) rows.push({ k: "f", id: e.id });
    else if (e.kind === "bau" && FX_B[e.id]) {
      const prev = rows[rows.length - 1];
      if (prev && prev.k === "b" && prev.id === e.id && !FX.split) prev.n++; else rows.push({ k: "b", id: e.id, n: 1 });
    }
  }
  return rows;
}
// times of the entries from the last plan: the matching start and finish events in their order
function fxTimes(r, applied = FX.applied, rows = FX.rows) {
  const out = rows.map(() => ({}));
  if (!r || !FX.on || !fxSame(rows, applied)) return out;
  const used = new Set();
  rows.forEach((row, i) => {
    if (row.off || row.k === "p") return; // switched off or a placeholder: not in the plan
    if (row.k === "a") {
      const j = applied.slice(0, i + 1).filter(x => x.k === "a" && !x.off).length - 1;
      const t0 = (r.actAt || [])[j];
      if (t0 != null) { out[i].start = t0; if (row.type === "warten") out[i].end = t0 + (+row.hours || 0); }
      return;
    }
    if (row.k === "f") {
      const s = r.events.findIndex((e, j) => !used.has(j) && e.kind === "forschung" && e.id === row.id);
      if (s >= 0) { used.add(s); out[i].start = r.events[s].t; out[i].cost = r.events[s].cost; out[i].snapS = r.events[s].snapS; if (r.events[s].waited) out[i].delay = r.events[s].waited; }
      const f = r.events.find(e => e.kind === "fertig" && e.id === row.id);
      if (f) { out[i].end = f.t; out[i].snap = f.snap; }
    } else {
      let need = Math.max(1, row.n | 0); const nrs = [];
      r.events.forEach((e, j) => { if (need > 0 && !used.has(j) && e.kind === "bau" && e.id === row.id && !e.auto) { used.add(j); need--; nrs.push(e.nr); if (out[i].start == null) { out[i].start = e.t; out[i].cost = e.cost; out[i].snapS = e.snapS; if (e.waited) out[i].delay = e.waited; } } });
      const lastNr = nrs.length ? nrs[nrs.length - 1] : null;
      const f = lastNr != null && r.events.find(e => e.kind === "baufertig" && e.id === row.id && e.nr === lastNr);
      if (f) { out[i].end = f.t; out[i].snap = f.snap; }
      if (need > 0) out[i].missing = need;
    }
    if (out[i].start == null) {
      // the last reason the plan gave for it (the first one is often long over)
      const w = [...r.events].reverse().find(e => e.kind === "warten" && e.n.startsWith(fxName(row) + ":"));
      if (w) out[i].wait = w.n.slice(fxName(row).length + 1).trim();
    }
  });
  return out;
}
function fxTable(r = last) {
  if (!$("fx-rows")) return;
  const times = fxTimes(r), fresh = FX.on && fxSame(FX.rows, FX.applied);
  // resource lines: from the plan when it is computed for this list, else from "Ressourcen berechnen"
  // after a change the last lines stay, marked as not current (user, 2026-12-28), until they are computed again
  let src = FX.computed && fresh ? { r, rows: FX.applied } : fxResFresh() ? fxRes : null;
  const resStale = !src && FX.rows.length > 0;
  if (resStale) src = fxRes || (FX.computed && r ? { r, rows: FX.applied } : null);
  const resTimes = src ? fxMapTimes(fxTimes(src.r, src.rows, src.rows), src.rows) : FX.rows.map(() => ({}));
  const startSnap = src && src.r ? src.r.startSnap : null;
  fxResState(fresh);
  if ($("fx-pending")) {
    const nNew = FX.rows.filter(x => x.nw).length;
    if (FX.pending && !nNew) FX.pending = null; // all marked entries edited away
    $("fx-pending").hidden = !FX.pending;
    $("fx-pendingText").textContent = FX.pending ? `${nNew} Einträge vom Planer eingefügt (grün markiert).` : "";
  }
  const fmt = h => (h == null ? "–" : fmtDate(at(h)));
  // which ones of that building an entry is, counted with those already there (pasted pages when synced)
  const have = { ...fxStart().counts }, nrs = FX.rows.map(row => {
    if (row.k !== "b" || row.off) return "";
    const from = (have[row.id] || 0) + 1, cnt = Math.max(1, row.n | 0);
    have[row.id] = from + cnt - 1;
    const max = (FX_B[row.id] || {}).max;
    return ` <span class="badge" title="${from - 1} schon da oder weiter oben${max ? `, höchstens ${max}` : ""}">Nr. ${cnt > 1 ? `${from}–${from + cnt - 1}` : from}${max ? ` / ${max}` : ""}</span>`;
  });
  // research as bars at the left side (user, 2026-12-28): from its entry down to the last entry that starts before
  // it ends; each running research its own lane and colour, the name and end in the tooltip
  const tmOf = i => { const t = times[i] || {}; return t.start != null || t.missing || t.wait ? t : resTimes[i] || {}; };
  const spans = [], LANE = ["#a855f7", "#06b6d4", "#f43f5e", "#84cc16", "#f59e0b", "#3b82f6", "#ec4899", "#14b8a6"];
  FX.rows.forEach((row, i) => {
    const end = row.k === "f" && !row.off ? tmOf(i).end : null;
    if (end == null) return;
    let pos = i;
    FX.rows.forEach((_, j) => { const st = tmOf(j).start; if (j > i && st != null && st <= end + 1e-9) pos = Math.max(pos, j); });
    const lane = [0, 1, 2, 3, 4, 5].find(l => !spans.some(x => x.lane === l && x.to >= i)) ?? 0;
    // the colour per research, not per lane: two in a row never share one (user, 2026-12-28)
    spans.push({ from: i, to: pos, lane, color: LANE[spans.length % LANE.length], text: `${fxName(row)} (Nr. ${i + 1}) läuft bis ${fmtDate(at(end))}` });
  });
  const laneAttr = i => {
    const on = spans.filter(x => x.from <= i && x.to >= i);
    if (!on.length) return "";
    // hard stops: a 3px bar per lane, 2px apart
    const max = Math.max(...on.map(x => x.lane));
    const stops = [];
    for (let l = 0; l <= max; l++) {
      const x = on.find(y => y.lane === l), c = x ? x.color : "transparent";
      stops.push(`${c} ${l * 6}px ${l * 6 + 4}px`, `transparent ${l * 6 + 4}px ${l * 6 + 6}px`);
    }
    return ` style="background: linear-gradient(to right, ${stops.join(", ")}, transparent ${max * 6 + 6}px);" title="${esc(on.map(x => x.text).join("\n"))}"`;
  };
  $("fx-rows").innerHTML = FX.rows.map((row, i) => {
    // a real order error, and requirements only missing because they are switched off (for testing)
    const miss = fxMissing(FX.rows, i, FX.rows[i], true), t = times[i];
    const missOff = fxMissing(FX.rows, i).filter(x => !miss.includes(x));
    // the costs paid in the plan, or for an entry the plan never started the costs from the catalogue (user,
    // 2026-12-28: what is missing stands at that entry too), and for a building its workers
    const item = row.k === "f" ? FX_R[row.id] : row.k === "b" ? FX_B[row.id] : null;
    const short = item ? fxShort((resTimes[i] && resTimes[i].cost) || item.c, fxBefore(resTimes, i, startSnap), row.k === "b" ? item.p || 0 : 0) : "";
    // not built (or researched) in the computed plan, also after "Ressourcen berechnen" (user, 2026-12-28)
    // start and finish from the plan, else from "Ressourcen berechnen" (user, 2026-12-28), pale when not current
    const fromLoop = t.start != null || t.missing || t.wait, tm = fromLoop ? t : resTimes[i] || {};
    const tStale = !fromLoop && resStale && tm.start != null;
    const computedFor = row.k !== "a" && row.k !== "p" && !row.off && (FX.computed && fresh || !!src);
    const notDone = computedFor && (tm.missing || tm.start == null);
    const what = row.k === "f" ? "wird im Plan nicht erforscht" : "wird im Plan nicht gebaut";
    const offNote = missOff.length ? `<small class="fx-delayNote">Voraussetzung ausgeschaltet: ${esc(missOff.join(", "))}</small>` : "";
    const note = miss.length ? `<small class="fx-bad">braucht davor: ${esc(miss.join(", "))}</small>`
      : notDone ? `<small>${tm.missing && tm.start != null ? `${tm.missing} von ${Math.max(1, row.n | 0)} ` : ""}${what}${tm.wait ? ` (zuletzt: ${esc(tm.wait)})` : ""}</small>`
      : tm.delay ? `<small class="fx-delayNote">verzögert um ${Math.floor(Math.round(tm.delay.h * 60) / 60)} h ${String(Math.round(tm.delay.h * 60) % 60).padStart(2, "0")} min: wartet auf ${esc(tm.delay.why)}${fxShortText(tm.delay.short)}</small>`
      : tm.wait ? `<small class="muted">${esc(tm.wait)}</small>` : "";
    const nwCls = (row.off ? " fx-off" : "") + (row.nw ? " fx-new" : "") + (tm.delay && !miss.length ? " fx-delayed" : "");
    return `<tr data-i="${i}" class="${miss.length ? "fx-invalid" : ""}${nwCls}"${row.nw ? ' title="vom Planer eingefügt"' : ""}><td class="num"><span class="fx-grip" title="ziehen zum Verschieben" aria-hidden="true">⠿</span> ${i + 1}</td>
      <td>${row.nw ? `<span class="badge fx-newBadge">neu${row.k === "b" && Math.max(1, row.n | 0) > row.nw ? ` +${row.nw}` : ""}</span> ` : ""}${esc(fxName(row))}${nrs[i]} <small class="muted">${row.k === "f" ? "Forschung" : row.k === "a" ? "Sonderaktion" : row.k === "p" ? "Platzhalter" : "Gebäude"}</small>${note ? "<br>" + note : ""}${offNote ? "<br>" + offNote : ""}${short ? "<br>" + short : ""}</td>
      <td class="num">${row.k === "b" ? `<input type="number" min="1" value="${Math.max(1, row.n | 0)}" data-act="n" aria-label="Anzahl">` : fxActEdit(row)}</td>
      <td${tStale ? ' class="fx-stale-t" title="nicht aktuell"' : ""}>${fmt(tm.start)}</td><td${tStale ? ' class="fx-stale-t" title="nicht aktuell"' : ""}>${fmt(tm.end)}</td>
      <td class="fx-acts"><button type="button" class="secondary outline${row.off ? " fx-offOn" : ""}" data-act="off" title="${row.off ? "wieder einschalten" : "zum Testen ausschalten: gilt als nicht vorhanden"}" aria-pressed="${!!row.off}">🚫</button>${row.k === "a" ? "" : `<button type="button" class="secondary outline" data-act="swap" title="durch ein anderes Gebäude oder eine andere Forschung ersetzen">⇄</button>`}<button type="button" class="secondary outline" data-act="up" title="nach oben"${i ? "" : " disabled"}>▲</button><button type="button" class="secondary outline" data-act="down" title="nach unten"${i < FX.rows.length - 1 ? "" : " disabled"}>▼</button><button type="button" class="secondary outline" data-act="del" title="entfernen">✕</button></td></tr>`;
  }).map((html, i) => (i ? "" : fxSnapRow({ snap: startSnap }, "Anfang", resStale)) + html + (fxSwapAt === i ? fxSwapRow(i) : "") + (fxDelivAt === i ? fxDelivRow(i) : "") + fxSnapRow(resTimes[i], "", resStale, FX.rows[i].k === "b" ? Math.max(1, FX.rows[i].n | 0) : 1)).map((html, i) => {
    // the lanes on the first cell of every line of this entry
    const a = laneAttr(i);
    return a ? html.replace(/(<tr[^>]*>)<td/g, `$1<td${a}`) : html;
  }).join("") || `<tr><td colspan="6" class="muted">Noch keine Einträge. Gebäude oder Forschung suchen und hinzufügen, oder die Bauschleife übernehmen.</td></tr>`;
  $("fx-pos").innerHTML = `<option value="end">am Ende</option>` + FX.rows.map((row, i) => `<option value="${i}">vor Nr. ${i + 1} (${esc(fxName(row))})</option>`).join("");
  $("fx-actPos").innerHTML = $("fx-pos").innerHTML;
  $("fx-on").checked = FX.on; $("fx-between").value = FX.between ? "1" : "0";
  const ref = FX.ref;
  $("fx-planName").textContent = ref ? `Planung: ${ref.title}${ref.mine ? "" : ` (von ${ref.owner})`}${fxSame(ref.rows || [], FX.rows) ? "" : " (geändert)"}` : "Planung nicht gespeichert";
  $("fx-state").textContent = !FX.on ? "Eigene Bauliste aus: der Plan wird wie im Zielplaner V2 berechnet."
    : !FX.computed ? "Noch nicht berechnet: die Bauschleife ist leer." : fresh ? "Berechnet: der Plan folgt dieser Liste." : "Geändert, noch nicht berechnet: der Plan zeigt den zuletzt berechneten Stand.";
  $("fx-state").classList.toggle("fx-bad", FX.on && !fresh && FX.rows.length > 0);
}
// "Ressourcen berechnen" (user, 2026-12-28): the list computed on its own, only for the resource lines; the
// building loop stays as it is. With "automatisch" it runs again a while after the list or settings changed.
let fxRes = null, fxResWorker = null, fxResTimer = null, fxResJob = 0;
const fxResSig = () => JSON.stringify([FX.rows, FX.between, FX.on, cfgNoFixed(), $("startAt").value, !!($("syncSnap") && $("syncSnap").checked)]);
function cfgNoFixed() { try { const c = cfg(); delete c.fixed; return c; } catch (e) { return null; } }
const fxResFresh = () => !!(fxRes && fxRes.sig === fxResSig());
function fxResRun() {
  clearTimeout(fxResTimer); fxResTimer = null;
  if (!FX.on || !FX.rows.length) { fxRes = null; fxTable(); return; }
  const c = cfg(); c.fixed = fxFixed(FX.rows, true);
  const sync = !!(SNAP && $("syncSnap") && $("syncSnap").checked), sig = fxResSig(), rows = FX.rows.map(r => ({ ...r })), my = ++fxResJob;
  const done = r => { if (my !== fxResJob || !r) return; fxRes = { r, rows, sig }; fxTable(); };
  $("fx-resState").textContent = "⏳ Ressourcen werden berechnet …";
  const local = () => setTimeout(() => { let r = plan(D, c); if (sync) r = syncWithSnapshot(c, r) || r; done(r); }, 30);
  if (workerBroken) { local(); return; }
  if (fxResWorker) fxResWorker.terminate();
  let w; try { w = fxResWorker = new Worker(SCRIPT_SRC); } catch (e) { local(); return; }
  w.onmessage = ev => { w.terminate(); if (fxResWorker === w) fxResWorker = null; if (ev.data.error) local(); else done(ev.data.r); };
  w.onerror = ev => { ev.preventDefault(); w.terminate(); if (fxResWorker === w) fxResWorker = null; local(); };
  w.postMessage({ id: 1, D, c, snap: sync ? SNAP : null, startAt: $("startAt").value });
}
function fxResState(fresh) {
  if (!$("fx-resState")) return;
  const fromPlan = FX.computed && fresh;
  const stale = !fromPlan && FX.rows.length && !fxResFresh();
  if (stale && FX.autoRes && !fxResTimer && fxResWorker == null) {
    fxResTimer = setTimeout(fxResRun, Math.max(1, +FX.autoSec || 5) * 1000);
  }
  if (fxResWorker || (fxResTimer && $("fx-resState").textContent.startsWith("⏳"))) return;
  $("fx-resState").textContent = fromPlan || !FX.rows.length ? "" : fxResFresh() ? "Ressourcen berechnet."
    : fxRes || FX.computed ? (FX.autoRes ? "Geändert: Ressourcenzeilen nicht aktuell (blass), werden gleich neu berechnet." : "Geändert: Ressourcenzeilen nicht aktuell (blass). „Ressourcen berechnen“ aktualisiert sie.")
    : FX.autoRes ? "Ressourcen werden gleich berechnet." : "";
}
// compact line under an entry: stock, production per hour, population and satisfaction once it is finished (user, 2026-12-28)
const FX_SNAP_RES = [["eisen", "Eisen"], ["stahl", "Stahl"], ["chemie", "Chemie"], ["eis", "Eis"], ["wasser", "Wasser"], ["energie", "Energie"], ["credits", "Credits"]];
// the lines of an older list on the entries of the current one: the same entry (kind, id, count) in the same order
function fxMapTimes(times, rows) {
  const key = x => JSON.stringify([x.k, x.id, x.type, x.res, x.level, x.pct, x.hours, x.text, x.amt, x.k === "b" ? Math.max(1, x.n | 0) : 0, !!x.off]);
  const pool = {};
  rows.forEach((x, i) => (pool[key(x)] = pool[key(x)] || []).push(times[i]));
  return FX.rows.map(x => { const p = pool[key(x)]; return p && p.length ? p.shift() : {}; });
}
// the stock before an entry: the line of the entry before it with one (or the start line)
function fxBefore(times, i, start) {
  // an entry the plan started could pay for itself then; only for one it never starts the stock is checked:
  // the latest one known before it in time (entries above run alongside, research often ends much later)
  if (times[i] && times[i].start != null) return null;
  let best = start ? { t: -Infinity, snap: start } : null;
  for (let j = 0; j < i; j++) {
    // research runs alongside the buildings: its end is no step of the list (user, 2026-12-28)
    const x = times[j]; if (!x || (FX.rows[j] && FX.rows[j].k === "f")) continue;
    for (const [tt, sn] of [[x.start, x.snapS], [x.end, x.snap]]) if (sn && tt != null && (!best || tt >= best.t)) best = { t: tt, snap: sn };
  }
  return best ? best.snap : null;
}
// not enough for an entry with the stock before it (user, 2026-12-28): what it needs and what is missing
function fxShort(cost, before, workers = 0) {
  if (!cost || !before || !before.st) return "";
  const names = Object.fromEntries(FX_SNAP_RES);
  const n = v => Math.round(v).toLocaleString("de-DE");
  const need = Object.entries(cost).filter(([k, v]) => v > 0 && before.st[k] != null).map(([k, v]) => [names[k] || k, v, before.st[k]]);
  // free inhabitants for the workers a building needs
  if (workers > 0 && before.pop != null && before.used != null) need.push(["Arbeiter", workers, Math.max(0, before.pop - before.used)]);
  const lack = need.filter(([, v, have]) => have < v);
  if (!lack.length) return "";
  // only what is missing in red (user, 2026-12-28)
  return `<small class="muted">braucht ${need.map(([l, v]) => `${l} ${n(v)}`).join(" · ")}; <span class="fx-bad">fehlt davor: ${lack.map(([l, v, have]) => `${l} ${n(v - have)}`).join(" · ")}</span></small>`;
}
// "(fehlten: Eisen 4.531 · Stahl 1.020)": what was missing when the entry began to wait
function fxShortText(short) {
  const e = Object.entries(short || {}).filter(([, v]) => v > 0);
  if (!e.length) return "";
  const names = Object.fromEntries(FX_SNAP_RES);
  return ` (fehlten: ${e.map(([k, v]) => `${names[k] || k} ${Math.round(v).toLocaleString("de-DE")}`).join(" · ")})`;
}
const FX_WARN_HOURS = 24; // "kurz vor dem Mindestbestand": reached within a day
// stock lines of an entry (user, 2026-12-28): right after paying at its start, and when it is finished
function fxSnapRow(t, label, stale, count = 1) {
  if (!t || !FX.showRes) return "";
  if (label) return fxSnapLine(t.snap, label, stale, true);
  // with a count: start of the first, finish of the last (all of them working then)
  return fxSnapLine(t.snapS, count > 1 ? "Start 1." : "Start", stale) + fxSnapLine(t.snap, count > 1 ? `Fertig alle ${count}` : "Fertig", stale);
}
function fxSnapLine(snap, label, stale, top = false) {
  if (!snap) return "";
  const t = { snap };
  const n = v => Math.round(v).toLocaleString("de-DE"), sign = v => (v > 0 ? "+" : v < 0 ? "−" : "±") + n(Math.abs(v));
  // a falling balance is yellow, red when it reaches the set minimum within FX_WARN_HOURS (user, 2026-12-28)
  const cls = (rate, left) => (rate >= 0 ? "muted" : left != null && left / -rate < FX_WARN_HOURS ? "fx-low" : "fx-falling");
  const parts = FX_SNAP_RES.map(([k, label]) => {
    const stock = t.snap.st[k], rate = (t.snap.rate || {})[k] || 0;
    const left = stock == null ? null : stock - ((t.snap.min || {})[k] || 0);
    return `<span>${label} ${stock == null ? "" : n(stock) + " "}<span class="${cls(rate, left)}">${sign(rate)}/h</span></span>`;
  });
  // inhabitants / housing places, and the free ones (not working in a building) for new workers (user, 2026-12-28)
  if (t.snap.pop != null) parts.push(`<span>Bevölkerung ${n(t.snap.pop)} / ${n(t.snap.cap)}${t.snap.used != null ? ` <span class="muted">(frei ${n(Math.max(0, t.snap.pop - t.snap.used))})</span>` : ""}</span>`);
  if (t.snap.sat != null) {
    // the balance per hour (user, 2026-12-28): bonus of the buildings minus what the tax costs
    const sr = t.snap.satRate, bal = sr == null ? "" : ` <span class="${cls(sr, t.snap.sat - (t.snap.satMin || 0))}">${sr > 0 ? "+" : sr < 0 ? "−" : "±"}${Math.abs(sr).toLocaleString("de-DE", { maximumFractionDigits: 2 })} %/h</span>`;
    parts.push(`<span class="${t.snap.sat < 20 ? "sp-neg" : ""}">Zufriedenheit ${t.snap.sat} %${bal}</span>`);
  }
  // the tax rate at that moment (user, 2026-12-28): it explains jumps of satisfaction and credits
  if (t.snap.tax != null) parts.push(`<span>Steuer ${t.snap.tax} %</span>`);
  // research points per hour at that moment (user, 2026-12-28)
  if (t.snap.fp != null) parts.push(`<span>Forschung ${t.snap.fp.toLocaleString("de-DE")} FP/h</span>`);
  return `<tr class="fx-snap${top ? " fx-snap-start" : ""}${stale ? " fx-stale" : ""}"${stale ? ' title="nicht aktuell: die Liste oder Einstellungen wurden geändert"' : ""}><td class="num">${label ? `<small class="muted">${label}</small>` : ""}</td><td colspan="5"><small>${parts.join(" · ")}</small></td></tr>`;
}
// "Gebäude einzeln" (user, 2026-12-28): an entry with a count becomes one entry per building; switched off,
// the same buildings in a row go back together
const fxSplit = rows => rows.flatMap(r => (r.k === "b" && (r.n | 0) > 1 ? Array.from({ length: r.n | 0 }, () => ({ ...r, n: 1 })) : [r]));
const fxMerge = rows => rows.reduce((out, r) => {
  const prev = out[out.length - 1];
  if (r.k === "b" && prev && prev.k === "b" && prev.id === r.id && !!prev.off === !!r.off) prev.n = Math.max(1, prev.n | 0) + Math.max(1, r.n | 0); else out.push({ ...r });
  return out;
}, []);
// delivery amounts from the input fields with the given id prefix (only the ones filled in)
function fxDelivRead(prefix) {
  const out = {};
  for (const [k] of FX_DELIV_RES) { const v = Math.round(+(($(prefix + k) || {}).value || 0)); if (v > 0) out[k] = v; }
  return out;
}
let fxDelivAt = null;
function fxDelivRow(i) {
  const amt = FX.rows[i].amt || {};
  return `<tr class="fx-swap"><td></td><td colspan="5"><div class="fx-opts"><small class="muted">Lieferung ändern</small>
    <span class="fx-deliv">${FX_DELIV_RES.map(([k, l]) => `<input type="number" min="0" step="1" id="fx-de-${k}" value="${+amt[k] || ""}" placeholder="${l}" aria-label="${l}" title="${l}">`).join("")}</span>
    <button type="button" data-act="dlOk">Speichern</button><button type="button" class="secondary outline" data-act="dlNo">Abbrechen</button></div></td></tr>`;
}
// replacing an entry at its place (user, 2026-12-28): the count stays, the requirement check applies
let fxSwapAt = null;
function fxSwapRow(i) {
  const row = FX.rows[i];
  return `<tr class="fx-swap"><td></td><td colspan="5"><div class="fx-opts"><small class="muted">„${esc(fxName(row))}“ ersetzen durch</small>
    <input id="fx-swapName" list="fx-names" placeholder="Gebäude oder Forschung" aria-label="Ersetzen durch">
    <button type="button" data-act="swapOk">Ersetzen</button><button type="button" class="secondary outline" data-act="swapNo">Abbrechen</button></div></td></tr>`;
}
// "Name" or "Name (Forschung)" from the search list as an entry
function fxResolve(text, n = 1) {
  text = (text || "").trim();
  const isR = / \(Forschung\)$/.test(text), name = text.replace(/ \(Forschung\)$/, "");
  const item = isR ? D.R.find(r => r.n === name) : D.B.find(b => b.n === name) || D.R.find(r => r.n === name);
  if (!item) return null;
  return FX_R[item.id] && (isR || !FX_B[item.id]) ? { k: "f", id: item.id } : { k: "b", id: item.id, n: Math.max(1, n | 0) };
}
// the value field of a special action in the count column: slider level, tax rate or pause hours
function fxActEdit(row) {
  if (row.k !== "a") return "";
  if (row.type === "regler") return `<select data-act="lvl" aria-label="Umwandlung">${[[0, "0 %"], [0.5, "50 %"], [1, "100 %"]].map(([v, l]) => `<option value="${v}"${+row.level === v ? " selected" : ""}>${l}</option>`).join("")}</select>`;
  if (row.type === "steuer") return `<input type="number" min="0" max="100" value="${+row.pct || 0}" data-act="pct" aria-label="Steuersatz %" title="Steuersatz in %">`;
  if (row.type === "warten") return `<input type="number" min="0.25" step="0.25" value="${+row.hours || 1}" data-act="hrs" aria-label="Stunden" title="Stunden">`;
  if (row.type === "lieferung") return `<button type="button" class="secondary outline" data-act="dlEdit" title="Mengen ändern">✎ Mengen</button>`;
  return "";
}
function fxChange(rows, why) {
  if (FX.split) rows = fxSplit(rows);
  // an entry never goes before its requirements, and a requirement never after what needs it
  const bad = rows.map((row, i) => [row, fxMissing(rows, i, rows[i], true)]).find(([, m]) => m.length);
  if (bad) { fxHint(`Geht nicht: „${fxName(bad[0])}“ braucht davor ${bad[1].join(", ")}.`); return false; }
  FX.rows = rows; fxSwapAt = null; fxDelivAt = null; fxHint(why || "", true); fxSave(); fxTable();
  return true;
}
function fxNormalInfo() {
  const el = $("fx-normalName"); if (!el) return;
  const N = FX.normal;
  el.innerHTML = N ? `Plan: <b>${esc(N.title)}</b> <span class="muted">· ${esc(N.owner || "")} · ${esc(N.at || "")} · ${N.rows.length} Einträge</span>${N.tl ? "" : ` <span class="sp-neg">ohne Zeiten: im Planungsmodus „Ressourcen berechnen“ und neu speichern</span>`}`
    : `<span class="muted">Kein Plan geladen. „Normal“ zeigt nur einen gespeicherten Plan, den du hier lädst, und nimmt nichts aus dem Planungsmodus.</span>`;
  $("fx-nDrop").hidden = !N;
}
function fxViewApply() {
  for (const b of document.querySelectorAll("#fx-view button[data-view]")) {
    const on = b.dataset.view === fxView;
    b.className = on ? "" : "secondary outline"; b.setAttribute("aria-pressed", on);
  }
  $("fx-box").hidden = fxView !== "plan";
  if ($("fx-normalBar")) { $("fx-normalBar").hidden = fxView !== "normal"; fxNormalInfo(); }
  document.body.classList.toggle("fx-normal", fxView === "normal");
  $("fx-openSet").hidden = fxView !== "plan";
  // the settings only in the planning mode (user, 2026-12-28)
  if ($("sp-openSet")) $("sp-openSet").hidden = fxView !== "plan";
  // planning mode (user, 2026-12-28): without "Wann was einstellen", "Jetzt im Spiel", "Überschuss jetzt", "Ziele"
  // and the notification settings
  const next = $("sp-next"), head = next && next.previousElementSibling;
  if (head && head.tagName === "H3") head.classList.add("fx-hide-plan");
  document.body.classList.toggle("fx-planning", fxView === "plan");
}
function fxCompute(extend) {
  if (FX.rows.some((_, i) => fxMissing(FX.rows, i, FX.rows[i], true).length)) { fxHint("Erst die rot markierten Einträge hinter ihre Voraussetzungen setzen."); return; }
  FX.on = true; FX.applied = FX.rows.map(r => ({ ...r })); FX.computed = true;
  fxExtendWanted = !!extend;
  fxHint(extend ? "Wird bis zum Ziel ergänzt …" : "Wird berechnet …", true);
  fxSave(); fxTable(); render();
}
// called with every new plan: after "Bis zum Ziel ergänzen" the computed steps become the list
// entries the planner put in (user, 2026-12-28): marked until the member acknowledges or discards them
const fxPlain = r => { const { nw, ...x } = r; return x; };
function fxMarkNew(rows, old) {
  const key = x => JSON.stringify([x.k, x.id, x.type, x.res, x.level, x.pct, x.hours, x.amt]);
  const pool = {};
  for (const x of old) (pool[key(x)] = pool[key(x)] || []).push(x.k === "b" ? Math.max(1, x.n | 0) : 1);
  return rows.map(x => {
    const p = pool[key(x)], n = x.k === "b" ? Math.max(1, x.n | 0) : 1;
    if (p && p.length) { const had = p.shift(); return n > had ? { ...fxPlain(x), nw: n - had } : fxPlain(x); }
    return { ...fxPlain(x), nw: n };
  });
}
function fxSetPending(before) {
  FX.pending = { rows: before.rows.map(fxPlain), applied: before.applied.map(fxPlain), computed: before.computed, between: before.between };
}
function fxAfterPlan(r) {
  if ($("fx-hint").textContent === "Wird berechnet …") fxHint("");
  if (!fxExtendWanted) return;
  fxExtendWanted = false;
  const rows = fxRowsFrom(r); // the own actions come with the plan's events at their time
  if (!r.goal || !rows.length) { fxHint("Bis zum Ziel ergänzen ging nicht: das Ziel wird mit dieser Liste nicht erreicht."); render(); return; }
  const added = rows.length - FX.applied.length;
  fxSetPending({ rows: FX.rows, applied: FX.applied, computed: FX.computed, between: FX.between });
  const marked = fxMarkNew(rows, FX.applied);
  FX.rows = marked; FX.applied = marked.map(x => ({ ...x }));
  fxSave();
  fxHint(`Bis zum Ziel ergänzt (${Math.max(0, added)} Einträge mehr), markiert bis „Quittieren“ oder „Verwerfen“.`, true);
  render(); // the plan of the extended list itself, with its times
}
// saved plans live on the server, shared by everyone with goal planner access (user, 2026-12-28)
const FX_PLANS_URL = $("sp-cfg").dataset.plansUrl || "", FX_CAN_SUBMIT = $("sp-cfg").dataset.canSubmit !== "0";
async function fxPlanFetch(url, body) {
  const res = await fetch(url, body === undefined ? { headers: { Accept: "application/json" } }
    : { method: "POST", headers: { "Content-Type": "application/json", "X-CSRFToken": SYNC_CSRF }, body: JSON.stringify(body) });
  let out = {}; try { out = await res.json(); } catch (e) {}
  if (!res.ok) throw new Error(out.error || `Fehler ${res.status}`);
  return out;
}
const fxPlanList = async () => (FX_PLANS_URL ? (await fxPlanFetch(FX_PLANS_URL)).plans || [] : []);
const fxPlanSave = async (title, kind, data) => (await fxPlanFetch(FX_PLANS_URL, { title, kind, data })).plan;
const fxPlanDelete = id => fxPlanFetch(FX_PLANS_URL + id + "/loeschen/", {});
function fxPlanData(kind) {
  // the in-game values of the moment (start time, tax, sliders now) stay out, they belong to the account
  const d = {};
  // base: what the planet had when the plan was made, so the normal view can number the buildings absolutely
  if (kind !== "einstellungen") { d.rows = FX.rows.map(fxPlain); d.between = FX.between; d.base = { ...fxStart().counts }; }
  // the computed flow of the planning mode (user, 2026-12-29): "Normal" shows it as it is, the pasted pages only
  // move its times; kept only when the plan is computed for exactly this list
  if (kind !== "einstellungen") { const tl = fxTimeline(); if (tl) d.tl = tl; }
  if (kind !== "liste") d.settings = Object.fromEntries(KEYS.filter(k => !FX_NOW_KEYS.has(k) && $(k)).map(k => [k, val(k)]));
  if (kind !== "liste" && FX.p0) d.p0 = { ...FX.p0 }; // the starting values of the computation
  return d;
}
// the steps of the computed plan with their real times (ms): building and research with their duration (h)
const FX_TL_KINDS = new Set(["bau", "forschung", "steuer", "regler", "lieferung", "warten"]);
function fxTimeline() {
  // the flow is the own building list in its order (user, 2026-12-29: "den Ablauf von der Bauliste nehmen"), with
  // the times the list shows: from "Berechnen" when the plan is computed for this list, else from "Ressourcen
  // berechnen" (the building loop does not need to be filled). The tax and slider changes the computation added
  // itself come along, they are what to change in the game.
  if (!FX.on || !FX.rows.length) return null;
  const fresh = fxSame(FX.rows, FX.applied);
  const src = FX.computed && fresh && last && !last.normal ? { r: last, rows: FX.applied } : fxResFresh() ? fxRes : null;
  if (!src || !src.r) return null;
  const times = fxMapTimes(fxTimes(src.r, src.rows, src.rows), src.rows);
  const ms = t => Math.round(at(t).getTime()), run = { ...fxStart().counts }, out = [];
  const SL = { stahl: "Stahlproduktion", wasser: "Wasserproduktion" };
  FX.rows.forEach((row, i) => {
    const tm = times[i] || {};
    if (row.off || row.k === "p" || tm.start == null) { if (row.k === "b" && !row.off && FX_B[row.id]) run[row.id] = (run[row.id] || 0) + Math.max(1, row.n | 0); return; }
    if (row.k === "b" && FX_B[row.id]) {
      const n = Math.max(1, row.n | 0), each = tm.end != null ? (tm.end - tm.start) / n : (FX_B[row.id].h || 0);
      for (let k = 0; k < n; k++) { run[row.id] = (run[row.id] || 0) + 1; out.push({ kind: "bau", id: row.id, n: fxName(row), nr: run[row.id], h: each, a: ms(tm.start + k * each), own: true }); }
    } else if (row.k === "f" && FX_R[row.id]) {
      out.push({ kind: "forschung", id: row.id, n: fxName(row), fp: FX_R[row.id].fp || 0, h: tm.end != null ? tm.end - tm.start : 0, a: ms(tm.start), own: true });
    } else if (row.k === "a") {
      const n = row.type === "steuer" ? `Steuersatz auf ${+row.pct || 0} % stellen`
        : row.type === "regler" ? `${SL[row.res] || row.res} auf ${Math.round((+row.level || 0) * 100)} % stellen`
        : row.type === "lieferung" ? `Lieferung: ${FX_DELIV_TEXT(row.amt)}` : `Eigene Pause: ${+row.hours || 0} h`;
      const kind = row.type === "steuer" ? "steuer" : row.type === "regler" ? "regler" : row.type === "lieferung" ? "lieferung" : "warten";
      out.push({ kind, n, a: ms(tm.start), act: true, ...(row.type === "steuer" ? { pct: +row.pct || 0 } : {}) });
    }
  });
  // the changes the computation added itself, unless the list already has the same change at that time
  const what = n => [n.split(" ")[0], (n.match(/(\d+) %/) || [])[1]].join("|");
  for (const e of src.r.events) {
    if ((e.kind !== "steuer" && e.kind !== "regler") || e.act || e.auto) continue;
    const a = ms(e.t);
    if (out.some(x => x.act && x.kind === e.kind && Math.abs(x.a - a) < 5 * 6e4 && what(x.n) === what(e.n))) continue;
    out.push({ kind: e.kind, n: e.n, a, ...(e.pct != null ? { pct: e.pct } : {}) });
  }
  return out.length ? out.sort((x, y) => x.a - y.a) : null;
}
// "Normal" (user, 2026-12-29): no computation, only the saved flow of the planning mode. The pasted pages tick what
// is built or researched, mark what is running with its real end and move the later steps when one runs late
// (one building and one research at a time, each with its planned duration); special actions move with the
// building flow. Never earlier than planned: the plan waited for its resources there.
// research points per lab, as in the computation (small labs give less from the 21st on)
const FX_LAB_STEPS = { kleines_forschungslabor: [[500, 25], [900, 15], [1300, 10], [1700, 5], [4000, 2]],
  grosses_forschungslabor: [[2200, 50], [2900, 35], [3500, 25], [4500, 15], [Infinity, 5]] };
const fxLabValue = (id, base) => { const st = FX_LAB_STEPS[id].find(([limit]) => base < limit); return st ? st[1] : 0; };
function fxNormalResult() {
  const N = FX.normal, tl = N && N.tl ? [...N.tl].sort((x, y) => x.a - y.a) : [];
  const base = new Date($("startAt").value || Date.now()).getTime(), hr = ms => (ms - base) / 3.6e6, H = 3.6e6;
  const snap = SNAP && $("syncSnap") && $("syncSnap").checked ? SNAP : null;
  const sAt = snap ? new Date(snap.at).getTime() : null;
  const counts = snap ? { ...snap.counts } : {};
  const queueEnd = {}, nth = {};
  let bFree = -Infinity, rFree = -Infinity, shift = 0;
  if (snap) {
    bFree = rFree = sAt;
    for (const q of snap.queue || []) {
      if (!q.id) continue;
      nth[q.id] = (nth[q.id] || 0) + 1;
      const end = sAt + (+q.hours || 0) * H;
      queueEnd[q.id + "|" + ((counts[q.id] || 0) + nth[q.id])] = end; bFree = Math.max(bFree, end);
    }
  }
  const doneR = new Set(snap ? snap.done || [] : []), running = snap && snap.research ? snap.research : null;
  const events = [];
  const what = n => [String(n).split(" ")[0], (String(n).match(/(\d+) %/) || [])[1]].join("|");
  // 1. buildings and special actions: one building at a time, never earlier than planned
  for (const e of tl) {
    if (e.kind === "forschung") continue;
    const ev = { ...e }; delete ev.a;
    if (e.kind === "bau") {
      const key = e.id + "|" + e.nr, fin = { kind: "baufertig", id: e.id, n: e.n, nr: e.nr };
      if (snap && (counts[e.id] || 0) >= e.nr) { events.push({ ...ev, t: hr(sAt), auto: true }, { ...fin, t: hr(sAt), auto: true }); continue; }
      if (key in queueEnd) { events.push({ ...ev, t: hr(sAt), auto: true }, { ...fin, t: hr(queueEnd[key]), ms: queueEnd[key] }); continue; }
      const start = Math.max(e.a, bFree); shift = start - e.a; bFree = start + (e.h || 0) * H;
      events.push({ ...ev, t: hr(start) }, { ...fin, t: hr(bFree), ms: bFree });
    } else {
      // a change the computation added that the list already has (saved before such doubles were left out)
      if (!e.act && (e.kind === "steuer" || e.kind === "regler") && tl.some(x => x.act && x.kind === e.kind && Math.abs(x.a - e.a) < 5 * 6e4 && what(x.n) === what(e.n))) continue;
      events.push({ ...ev, t: hr(e.a + shift) });
    }
  }
  // what the pasted pages show being built but the flow does not have (started before the plan): still
  // "bereits im Bau" with its end, as before (user, 2026-12-29)
  const has = (kind, id, nr) => events.some(x => x.kind === kind && x.id === id && (nr == null || x.nr === nr));
  if (snap) {
    const qn = {};
    for (const q of snap.queue || []) {
      const b = q.id ? FX_B[q.id] : null;
      const nr = q.id ? (counts[q.id] || 0) + (qn[q.id] = (qn[q.id] || 0) + 1) : 0;
      if (q.id && has("bau", q.id, nr)) continue;
      const n = b ? b.n : q.name || "Bauauftrag", end = sAt + (+q.hours || 0) * H;
      events.push({ kind: "bau", id: q.id || "", n, nr, h: +q.hours || 0, t: hr(sAt), auto: true }, { kind: "baufertig", id: q.id || "", n, nr, t: hr(end), ms: end });
    }
  }
  // the game's building queue holds two: one being built, one waiting (user, 2026-12-29). A building can go into
  // the queue as soon as the one two places before it is finished (earliest) and must be in it when the one
  // before it is finished (latest, no idle time)
  {
    const chain = events.filter(e => e.kind === "bau" && !(e.auto && events.some(x => x.kind === "baufertig" && x.auto && x.id === e.id && x.nr === e.nr)))
      .map(e => ({ e, end: (events.find(x => x.kind === "baufertig" && x.id === e.id && x.nr === e.nr && !x.auto) || {}).t }))
      .sort((x, y) => x.e.t - y.e.t || (x.end ?? 0) - (y.end ?? 0));
    chain.forEach((c, i) => {
      if (c.e.auto) return;
      const two = chain[i - 2];
      c.e.early = two ? two.end ?? c.e.t : snap ? hr(sAt) : c.e.t;
      if (c.e.early > c.e.t) c.e.early = c.e.t;
    });
  }
  // 2. research points over time (user, 2026-12-29: labs finished during a research make it faster): the rate of
  // the pasted page (remaining points / remaining hours of the running research), raised by every lab, the
  // university and the planetary supercomputer when they are finished
  const labs = { kleines_forschungslabor: counts.kleines_forschungslabor || 0, grosses_forschungslabor: counts.grosses_forschungslabor || 0 };
  let lab0 = 0;
  for (const id of ["kleines_forschungslabor", "grosses_forschungslabor"]) for (let k = 0; k < labs[id]; k++) lab0 += fxLabValue(id, lab0);
  const mult0 = (counts.planetarer_supercomputer ? 1.13 : 1) * (counts.universitaet ? 1.08 : 1);
  // without the remaining points on the page: the rate from the labs as the computation counts them
  const est = lab0 * mult0 * ($("government") && $("government").value === "demokratie" && doneR.has("staatsform") ? 1.15 : 1) * (doneR.has("internet") ? 1.05 : 1);
  const rate0 = running && running.left > 0 && running.hours > 0 ? running.left / running.hours : est > 0 ? est : null;
  let fpModel = null;
  if (snap && rate0 && lab0 > 0) {
    const k = rate0 / (mult0 * lab0), steps = [];
    let lab = lab0, sc = !!counts.planetarer_supercomputer, uni = !!counts.universitaet;
    const fins = events.filter(e => e.kind === "baufertig" && !e.auto && e.ms != null && ["kleines_forschungslabor", "grosses_forschungslabor", "planetarer_supercomputer", "universitaet"].includes(e.id)).sort((x, y) => x.ms - y.ms);
    for (const f of fins) {
      if (FX_LAB_STEPS[f.id]) lab += fxLabValue(f.id, lab);
      else if (f.id === "planetarer_supercomputer") sc = true; else uni = true;
      steps.push([f.ms, k * lab * (sc ? 1.13 : 1) * (uni ? 1.08 : 1)]);
    }
    // the end of a research of fp points started at t0 (ms)
    fpModel = (t0, fp) => {
      let t = t0, left = fp, rate = rate0;
      for (const [ts, r] of steps) { if (ts <= t) { rate = r; continue; } const need = left / rate * H; if (t + need <= ts) return t + need; left -= (ts - t) / H * rate; t = ts; rate = r; }
      return t + left / rate * H;
    };
  }
  // the running research: its remaining time at today's rate, shortened by what is finished meanwhile
  if (running) rFree = fpModel && running.hours != null ? fpModel(sAt, running.hours * rate0) : fpModel && running.left > 0 ? fpModel(sAt, running.left) : running.hours != null ? sAt + running.hours * H : rFree;
  const runEnd = rFree;
  for (const e of tl) {
    if (e.kind !== "forschung") continue;
    const ev = { ...e }; delete ev.a;
    if (ev.fp == null) ev.fp = (FX_R[e.id] || {}).fp || 0;
    const fin = { kind: "fertig", id: e.id, n: e.n };
    if (doneR.has(e.id)) { events.push({ ...ev, t: hr(sAt), auto: true }, { ...fin, t: hr(sAt), auto: true }); continue; }
    if (running && running.id === e.id) { events.push({ ...ev, t: hr(sAt), auto: true }, { ...fin, t: hr(running.hours != null || fpModel ? runEnd : e.a + (e.h || 0) * H) }); continue; }
    const start = Math.max(e.a, rFree);
    rFree = fpModel && ev.fp ? fpModel(start, ev.fp) : start + (e.h || 0) * H;
    events.push({ ...ev, t: hr(start), start: hr(start) }, { ...fin, t: hr(rFree), start: hr(start) });
  }
  // the research the pasted pages show running but the flow does not have
  if (running && (running.id || running.name) && !(running.id && has("forschung", running.id))) {
    const x = running.id ? FX_R[running.id] : null, n = x ? x.n : running.name;
    events.push({ kind: "forschung", id: running.id || "", n, fp: x ? x.fp || 0 : 0, t: hr(sAt), auto: true });
    if (running.hours != null || fpModel) events.push({ kind: "fertig", id: running.id || "", n, t: hr(runEnd) });
  }
  // same time (all that runs at the paste): in the order of the game's queue, the one finishing first first
  // (user, 2026-12-29: Nr. 29 and 30 were listed the wrong way round)
  const endOf = e => { if (e.kind !== "bau" && e.kind !== "forschung") return 0; const f = events.find(x => (x.kind === "baufertig" || x.kind === "fertig") && x.id === e.id && (e.kind !== "bau" || x.nr === e.nr)); return f ? f.t : 0; };
  events.sort((x, y) => x.t - y.t || endOf(x) - endOf(y) || (x.id === y.id ? (x.nr || 0) - (y.nr || 0) : 0));
  for (const e of events) delete e.ms;
  const end = events.length ? Math.max(...events.map(e => e.t)) : 0;
  if (N && tl.length) events.push({ t: end, kind: "ziel", n: `Plan „${N.title}“ fertig` });
  const hasPlan = !!(N && tl.length);
  return { normal: true, events, end, goal: hasPlan, goals: hasPlan ? [{ id: "", n: `Plan „${N.title}“`, t: end }] : [],
    counts: {}, netEnd: {}, creditsEnd: 0, minSat: 0, minCredits: 0, fp: 0, idle: 0, researchIdle: 0, samples: [], samplesOffset: 0,
    notes: N && !N.tl ? ["Dieser Plan hat keine Zeiten: im Planungsmodus „Ressourcen berechnen“ (oder „Berechnen“) und die Planung neu speichern."] : [],
    tried: 0, variant: { extra: [] }, actAt: [], synced: !!snap };
}
// plans saved in the browser before they were shared go to the server once, then leave the local store
async function fxMigrateLocal() {
  const names = Object.keys(FX.plans || {});
  if (!names.length || !FX_PLANS_URL || !FX_CAN_SUBMIT) return;
  for (const n of names) {
    const p = FX.plans[n], kind = fxKind(p);
    const d = { rows: p.rows || [], between: p.between !== false, settings: p.settings || {} };
    try { await fxPlanSave(n, kind, d); delete FX.plans[n]; } catch (e) { return; }
  }
  fxSave();
}
// saved entries: a project (settings and own list), settings only, or the own list only
const FX_KIND = { projekt: "Projekt", einstellungen: "Einstellungen", liste: "Bauliste" };
const fxKind = p => (p.kind in FX_KIND ? p.kind : "liste");
// values of the account at this moment, not part of a saved plan
const FX_NOW_KEYS = new Set(["startAt", "syncSnap", "taxNow", "steelNow", "waterNow"]);
// categories of the tech tree, for narrowing the choice (user, 2026-12-28)
const FX_CATS = (() => { try { return JSON.parse(($("sp-cats") || {}).textContent || "{}") || {}; } catch (e) { return {}; } })();
const fxCatList = list => [...new Set(list.map(x => FX_CATS[x.id]).filter(Boolean))].sort((a, b) => a.localeCompare(b, "de"));
function fxCatOptions() {
  const group = (label, k, list) => {
    const cats = fxCatList(list), none = list.some(x => !FX_CATS[x.id]);
    if (!cats.length) return "";
    return `<optgroup label="${label}">${cats.map(c => `<option value="${k}:${esc(c)}">${esc(c)}</option>`).join("")}${none ? `<option value="${k}:">ohne Kategorie</option>` : ""}</optgroup>`;
  };
  return `<option value="">Alle Kategorien</option><option value="b">Alle Gebäude</option><option value="f">Alle Forschungen</option>`
    + group("Gebäude", "b", D.B) + group("Forschung", "f", D.R);
}
function fxNameOptions(sel) {
  const [k, cat] = sel.includes(":") ? [sel.slice(0, sel.indexOf(":")), sel.slice(sel.indexOf(":") + 1)] : [sel, null];
  const fits = x => cat == null || (FX_CATS[x.id] || "") === cat;
  return (k === "f" ? "" : D.B.filter(fits).map(b => `<option value="${esc(b.n)}">`).join(""))
    + (k === "b" ? "" : D.R.filter(fits).map(r => `<option value="${esc(r.n)} (Forschung)">`).join(""));
}
function fxBuild() {
  const view = document.createElement("div");
  view.className = "fx-view"; view.id = "fx-view";
  view.innerHTML = `<span class="muted">Ansicht:</span><button type="button" data-view="normal">Normal</button><button type="button" data-view="plan">Planungsmodus</button><button type="button" class="secondary fx-setBtn" id="fx-openSet">Einstellungen</button>`;
  // the plan of the normal view (user, 2026-12-29): loaded from the saved plans, never taken from the planning mode
  const nbar = document.createElement("div");
  nbar.className = "fx-normalBar"; nbar.id = "fx-normalBar";
  nbar.innerHTML = `<div class="fx-opts"><span id="fx-normalName"></span>
      <button type="button" class="secondary outline" id="fx-nLoadOpen">Plan laden</button>
      <button type="button" class="secondary outline" id="fx-nDrop" hidden>Plan entfernen</button></div>
    <div class="fx-opts fx-panel" id="fx-nLoadPanel" hidden><select id="fx-nLoadSel" aria-label="Gespeicherte Planung für Normal"></select><button type="button" id="fx-nLoadBtn">Laden</button><button type="button" class="secondary outline" id="fx-nLoadNo">Abbrechen</button></div>
    <p class="fx-hint" id="fx-nHint" hidden></p>`;
  const box = document.createElement("details");
  box.className = "sp-group fx-box"; box.id = "fx-box"; box.open = true;
  box.innerHTML = `<summary>Eigene Bauliste</summary>
    <div class="fx-opts fx-plans">
      <button type="button" class="secondary outline" id="fx-new">Neue Planung</button>
      <button type="button" class="secondary outline" id="fx-saveOpen">Planung speichern</button>
      <button type="button" class="secondary outline" id="fx-loadOpen">Planung laden</button>
      <button type="button" class="secondary outline" id="fx-clear">Planung leeren</button>
      <button type="button" class="secondary outline" id="fx-clearLoop" title="Leert nur die Bauschleife, die eigene Liste bleibt">Bauschleife leeren</button>
      <button type="button" class="secondary outline" id="fx-reset">Planung resetten</button>
      <span class="muted" id="fx-planName"></span>
    </div>
    <div class="fx-opts fx-panel" id="fx-savePanel" hidden><select id="fx-saveKind" aria-label="Was speichern"><option value="projekt">Projekt (Einstellungen und eigene Bauliste)</option><option value="einstellungen">Nur Einstellungen</option><option value="liste">Nur eigene Bauliste</option></select><input id="fx-saveName" placeholder="Name" aria-label="Name" maxlength="60"><button type="button" id="fx-saveBtn">Speichern</button><button type="button" class="secondary outline" data-close>Abbrechen</button></div>
    <div class="fx-opts fx-panel" id="fx-loadPanel" hidden><select id="fx-loadSel" aria-label="Gespeicherte Planung"></select><button type="button" id="fx-loadBtn">Laden</button><button type="button" class="secondary outline" id="fx-delBtn">Löschen</button><button type="button" class="secondary outline" data-close>Abbrechen</button></div>
    <div class="fx-opts fx-p0" id="fx-p0"><span class="muted" title="Damit rechnet der Planungsmodus. „Jetzt im Spiel“ in „Normal“ zeigt nur an, was im Spiel eingestellt ist und was umzustellen ist.">Ausgangswerte:</span>
      <label>Steuersatz (%)<input type="number" id="fx-p0Tax" min="0" max="100" placeholder="leer = Mindeststeuer" inputmode="numeric"></label>
      <label>Stahlproduktion<select id="fx-p0Steel"><option value="100">100 %</option><option value="50">50 %</option><option value="0">0 %</option></select></label>
      <label>Wasserproduktion<select id="fx-p0Water"><option value="100">100 %</option><option value="0">0 %</option></select></label>
      <button type="button" class="secondary outline" id="fx-p0Copy" title="Werte aus „Jetzt im Spiel“ übernehmen">Aus „Jetzt im Spiel“ übernehmen</button></div>
    <small class="muted">Gebäude und Forschungen in deiner Reihenfolge. Ein Eintrag geht nur hinter seine Voraussetzungen (vorhanden oder weiter oben eingetragen). Änderungen gelten erst mit „Berechnen“: mit einem Ziel in den Einstellungen rechnet der Plan nach der Liste bis zum Ziel weiter, ohne Ziel endet er mit der Liste. „Bis zum Ziel ergänzen“ trägt die fehlenden Schritte zusätzlich in die Liste ein.</small>
    <div class="fx-opts">
      <label><input type="checkbox" id="fx-on"> Eigene Bauliste verwenden</label>
      <span id="fx-syncSlot"></span>
      <label title="Bestand und Produktion pro Stunde beim Start jedes Eintrags"><input type="checkbox" id="fx-showRes"> Ressourcen anzeigen</label>
      <label title="Die Bauschleife unten zeigt nur, was der Planer zur eigenen Liste ergänzt hat"><input type="checkbox" id="fx-onlyAdded"> Bauschleife: nur Ergänzungen</label>
      <label title="Einträge mit Anzahl werden zu einem Eintrag je Gebäude; ausgeschaltet kommen gleiche Gebäude hintereinander wieder zusammen"><input type="checkbox" id="fx-split"> Gebäude einzeln</label>
      <select id="fx-between" aria-label="Ergänzen"><option value="1">Ergänzen auch dazwischen (Lückenfüller, wenn ein Eintrag wartet)</option><option value="0">Ergänzen nur hinten (Liste läuft genau so ab)</option></select>
    </div>
    <div class="fx-add">
      <select id="fx-cat" aria-label="Kategorie">${fxCatOptions()}</select>
      <input id="fx-name" list="fx-names" placeholder="Gebäude oder Forschung" aria-label="Gebäude oder Forschung">
      <datalist id="fx-names">${fxNameOptions("")}</datalist>
      <input id="fx-count" type="number" min="1" value="1" aria-label="Anzahl" title="Anzahl (nur Gebäude)">
      <select id="fx-pos" aria-label="Position"></select>
      <button type="button" class="secondary" id="fx-addBtn">Hinzufügen</button>
    </div>
    <div class="fx-add">
      <select id="fx-actType" aria-label="Sonderaktion"><option value="steuer">Steuer umstellen</option><option value="regler:stahl">Stahlproduktion umstellen</option><option value="regler:wasser">Wasserproduktion umstellen</option><option value="warten">Warten (Pause)</option><option value="platzhalter">Platzhalter</option><option value="lieferung">Ressourcenlieferung</option></select>
      <span id="fx-actDeliv" class="fx-deliv" hidden>${FX_DELIV_RES.map(([k, l]) => `<input type="number" min="0" step="1" id="fx-dl-${k}" placeholder="${l}" aria-label="${l}" title="${l}">`).join("")}</span>
      <input id="fx-actText" type="text" maxlength="60" placeholder="Name des Platzhalters" aria-label="Name des Platzhalters" hidden>
      <input id="fx-actPct" type="number" min="0" max="100" value="20" aria-label="Steuersatz %" title="Steuersatz in %">
      <select id="fx-actLevel" aria-label="Umwandlung" hidden><option value="0">0 %</option><option value="0.5">50 %</option><option value="1">100 %</option></select>
      <input id="fx-actHours" type="number" min="0.25" step="0.25" value="1" aria-label="Stunden" title="Stunden" hidden>
      <select id="fx-actPos" aria-label="Position"></select>
      <button type="button" class="secondary" id="fx-actBtn">Sonderaktion hinzufügen</button>
    </div>
    <p class="fx-hint" id="fx-hint" hidden></p>
    <div class="fx-opts fx-pendingBar" id="fx-pending" hidden><span id="fx-pendingText"></span>
      <button type="button" id="fx-ack">Quittieren</button><button type="button" class="secondary outline" id="fx-discard">Verwerfen</button></div>
    <div class="overflow-auto"><table class="compact fx-table"><thead><tr><th class="num">Nr.</th><th>Was</th><th class="num">Anzahl</th><th>Start</th><th>Fertig</th><th class="fx-acts"><button type="button" class="secondary outline" id="fx-resToggle"></button></th></tr></thead><tbody id="fx-rows"></tbody></table></div>
    <p class="fx-state" id="fx-state"></p>
    <div class="fx-opts"><button type="button" class="secondary" id="fx-resCalc" title="Nur die Ressourcenzeilen der Liste, die Bauschleife bleibt">Ressourcen berechnen</button>
      <label><input type="checkbox" id="fx-autoRes"> automatisch nach Änderungen, nach</label>
      <input type="number" id="fx-autoSec" min="1" max="600" step="1" aria-label="Sekunden bis zur Neuberechnung"> s
      <small class="muted" id="fx-resState" aria-live="polite"></small></div>
    <div class="fx-opts"><button type="button" id="fx-calc">Berechnen</button><button type="button" id="fx-extendBtn">Bis zum Ziel ergänzen</button><button type="button" class="secondary outline" id="fx-fromPlan" title="Die berechnete Bauschleife mit allem, was der Planer ergänzt hat, wird zur eigenen Liste">Bauschleife in die Liste übernehmen</button></div>`;
  const qbox = $("sp-queuebox");
  // the view switch at the very top, in both views (user, 2026-12-28)
  const top = document.querySelector("#sp-cfg .sp-top");
  if (top) top.parentNode.insertBefore(view, top); else qbox.parentNode.insertBefore(view, qbox);
  view.insertBefore(nbar, view.querySelector(".fx-setBtn"));
  // compact layout of this planner only (user, 2026-12-29)
  document.body.classList.add("fx-page");
  qbox.parentNode.insertBefore(box, qbox);
  const fixLbl = $("sp-fixPlan").closest("label"); if (fixLbl) fixLbl.hidden = true;
  // the settings button of "Jetzt im Spiel" also in the planning mode (user, 2026-12-28), where that block is hidden
  $("fx-openSet").addEventListener("click", () => $("sp-openSet").click());
  view.addEventListener("click", ev => {
    const b = ev.target.closest("button[data-view]"); if (!b) return;
    fxView = b.dataset.view; try { localStorage.setItem(FX_VIEW_KEY, fxView); } catch (e) {}
    fxViewApply();
    render(); // the normal view shows the to-do steps of the plan as computed, the planning mode all (or the additions)
  });
  $("fx-on").addEventListener("change", e => { FX.on = e.target.checked; fxSave(); fxTable(); render(); });
  // the same switch as a button at the top of the list (user, 2026-12-28)
  const resToggle = () => { $("fx-showRes").checked = FX.showRes; $("fx-resToggle").textContent = FX.showRes ? "Ressourcen ausblenden" : "Ressourcen einblenden"; };
  resToggle();
  $("fx-resToggle").addEventListener("click", () => { FX.showRes = !FX.showRes; resToggle(); fxSave(); fxTable(); });
  $("fx-onlyAdded").checked = FX.onlyAdded;
  $("fx-split").checked = FX.split;
  $("fx-split").addEventListener("change", e => {
    FX.split = e.target.checked;
    const rows = FX.split ? fxSplit(FX.rows) : fxMerge(FX.rows);
    // the computed plan stays valid: the same buildings in the same order
    const same = fxSame(FX.rows, FX.applied), resWas = fxResFresh();
    FX.rows = rows; if (same) FX.applied = rows.map(r => ({ ...r }));
    fxSave(); fxTable();
    if (resWas && !(FX.computed && same)) fxResRun(); // the resource lines for the new entries
  });
  $("fx-onlyAdded").addEventListener("change", e => { FX.onlyAdded = e.target.checked; fxSave(); render(); });
  $("fx-showRes").addEventListener("change", e => { FX.showRes = e.target.checked; resToggle(); fxSave(); fxTable(); });
  // "Mit meiner Gebäudeübersicht abgleichen" on the planning page instead of the settings (user, 2026-12-28):
  // with it the plan starts from the pasted pages, without it from the start resources
  const sync = $("syncSnap");
  if (sync) {
    $("fx-syncSlot").appendChild(sync.closest("label"));
    sync.addEventListener("change", () => { afterSettings(); fxTable(); });
  }
  $("fx-between").addEventListener("change", e => { FX.between = e.target.value === "1"; fxSave(); fxTable(); });
  $("fx-calc").addEventListener("click", () => fxCompute(false));
  $("fx-ack").addEventListener("click", () => {
    const fresh = fxSame(FX.rows, FX.applied);
    FX.rows = FX.rows.map(fxPlain); if (fresh) FX.applied = FX.rows.map(x => ({ ...x })); else FX.applied = FX.applied.map(fxPlain);
    FX.pending = null; fxSave(); fxHint("Eingefügte Einträge übernommen.", true); fxTable();
  });
  $("fx-discard").addEventListener("click", () => {
    const p = FX.pending; if (!p) return;
    FX.rows = p.rows; FX.applied = p.applied; FX.computed = p.computed; FX.between = p.between; $("fx-between").value = p.between ? "1" : "0";
    FX.pending = null; fxSave(); fxHint("Eingefügte Einträge verworfen, die Liste ist wie vorher.", true); fxTable(); render();
  });
  $("fx-resCalc").addEventListener("click", () => fxResRun()); // hidden lines stay hidden (user, 2026-12-28)
  $("fx-autoRes").checked = FX.autoRes; $("fx-autoSec").value = FX.autoSec;
  $("fx-autoRes").addEventListener("change", e => { FX.autoRes = e.target.checked; clearTimeout(fxResTimer); fxResTimer = null; fxSave(); fxTable(); });
  $("fx-autoSec").addEventListener("change", e => { FX.autoSec = Math.max(1, Math.min(600, +e.target.value | 0 || 5)); e.target.value = FX.autoSec; clearTimeout(fxResTimer); fxResTimer = null; fxSave(); fxTable(); });
  $("fx-extendBtn").addEventListener("click", () => fxCompute(true));
  $("fx-addBtn").addEventListener("click", () => {
    const text = $("fx-name").value.trim(), isR = / \(Forschung\)$/.test(text), name = text.replace(/ \(Forschung\)$/, "");
    const item = isR ? D.R.find(r => r.n === name) : D.B.find(b => b.n === name) || D.R.find(r => r.n === name);
    if (!item) { fxHint("Unbekannt: bitte aus der Vorschlagsliste wählen."); return; }
    const row = FX_R[item.id] && (isR || !FX_B[item.id]) ? { k: "f", id: item.id } : { k: "b", id: item.id, n: Math.max(1, +$("fx-count").value | 0) };
    // what can be done only once (or up to a limit) is refused with a hint once it is used up (user, 2026-12-28)
    const st = fxStart();
    if (row.k === "f") {
      if (FX.rows.some(x => x.k === "f" && x.id === row.id)) { fxHint(`„${item.n}“ steht schon in der Liste und ist nur einmal forschbar.`); return; }
      if (st.done.has(row.id)) { fxHint(`„${item.n}“ ist schon erforscht.`); return; }
    }
    const limit = row.k === "b" ? FX_B[row.id].max : null;
    const used = row.k === "b" ? (st.counts[row.id] || 0) + FX.rows.filter(x => x.k === "b" && x.id === row.id).reduce((a, x) => a + Math.max(1, x.n | 0), 0) : 0;
    if (limit != null && used + row.n > limit) {
      const left = Math.max(0, limit - used);
      fxHint(limit === 1 ? `„${item.n}“ ist nur einmal baubar und ${st.counts[row.id] ? "schon vorhanden" : "steht schon in der Liste"}.`
        : `„${item.n}“ ist höchstens ${limit}-mal baubar (vorhanden und in der Liste: ${used})${left ? `, es geht noch ${left}` : ""}.`);
      return;
    }
    const pos = $("fx-pos").value === "end" ? FX.rows.length : +$("fx-pos").value;
    if (fxChange([...FX.rows.slice(0, pos), row, ...FX.rows.slice(pos)])) {
      // a building that can be built again stays chosen for the next entry (user, 2026-12-28)
      const again = row.k === "b" && (limit == null || used + row.n < limit);
      if (!again) $("fx-name").value = "";
      $("fx-count").value = 1;
    }
  });
  const actShow = () => { const v = $("fx-actType").value; $("fx-actPct").hidden = v !== "steuer"; $("fx-actLevel").hidden = !v.startsWith("regler"); $("fx-actHours").hidden = v !== "warten"; $("fx-actText").hidden = v !== "platzhalter"; $("fx-actDeliv").hidden = v !== "lieferung"; };
  $("fx-actType").addEventListener("change", actShow); actShow();
  $("fx-actBtn").addEventListener("click", () => {
    const v = $("fx-actType").value;
    // a placeholder (user, 2026-12-28): no time and no costs, the plan skips it; it can be moved, replaced and so on
    if (v === "lieferung" && !Object.keys(fxDelivRead("fx-dl-")).length) { fxHint("Bitte bei der Lieferung mindestens eine Menge eintragen."); return; }
    const row = v === "lieferung" ? { k: "a", type: "lieferung", amt: fxDelivRead("fx-dl-") }
      : v === "platzhalter" ? { k: "p", text: ($("fx-actText").value || "").trim().slice(0, 60) || "Platzhalter" }
      : v === "steuer" ? { k: "a", type: "steuer", pct: Math.max(0, Math.min(100, Math.round(+$("fx-actPct").value || 0))) }
      : v.startsWith("regler") ? { k: "a", type: "regler", res: v.split(":")[1], level: +$("fx-actLevel").value }
      : { k: "a", type: "warten", hours: Math.max(0.25, +$("fx-actHours").value || 1) };
    const pos = $("fx-actPos").value === "end" ? FX.rows.length : +$("fx-actPos").value;
    fxChange([...FX.rows.slice(0, pos), row, ...FX.rows.slice(pos)]);
  });
  $("fx-rows").addEventListener("click", ev => {
    const btn = ev.target.closest("button[data-act]"); if (!btn) return;
    if (btn.dataset.act === "swapNo") { fxSwapAt = null; fxTable(); return; }
    if (btn.dataset.act === "dlEdit") { fxDelivAt = +btn.closest("tr").dataset.i; fxTable(); return; }
    if (btn.dataset.act === "dlNo") { fxDelivAt = null; fxTable(); return; }
    if (btn.dataset.act === "dlOk") {
      const amt = fxDelivRead("fx-de-");
      if (!Object.keys(amt).length) { fxHint("Bitte mindestens eine Menge eintragen (oder die Lieferung löschen)."); return; }
      const i = fxDelivAt; fxDelivAt = null;
      FX.rows[i] = { ...FX.rows[i], amt }; fxSave(); fxTable(); return;
    }
    // (Enter in the field confirms, see the keydown handler below)
    if (btn.dataset.act === "swapOk") {
      const i = fxSwapAt, old = FX.rows[i], neu = fxResolve($("fx-swapName").value, old && old.n);
      if (!neu) { fxHint("Unbekannt: bitte aus der Vorschlagsliste wählen."); return; }
      if (neu.k === "f" && FX.rows.some((x, j) => j !== i && x.k === "f" && x.id === neu.id)) { fxHint("Diese Forschung steht schon in der Liste."); return; }
      const max = neu.k === "b" ? FX_B[neu.id].max : null;
      if (max != null) {
        const used = (fxStart().counts[neu.id] || 0) + FX.rows.reduce((a, x, j) => a + (j !== i && x.k === "b" && x.id === neu.id ? Math.max(1, x.n | 0) : 0), 0);
        if (used + neu.n > max) { fxHint(`„${fxName(neu)}“ ist höchstens ${max}-mal baubar (vorhanden und in der Liste: ${used}).`); return; }
      }
      const rows = [...FX.rows]; rows[i] = neu;
      if (fxChange(rows, `„${fxName(old)}“ durch „${fxName(neu)}“ ersetzt.`)) { fxSwapAt = null; fxTable(); }
      return;
    }
    if (btn.dataset.act === "swap") {
      fxSwapAt = +btn.closest("tr").dataset.i; fxTable();
      const f = $("fx-swapName"); if (f) f.focus();
      return;
    }
    const i = +btn.closest("tr").dataset.i, rows = [...FX.rows];
    if (btn.dataset.act === "up" && i > 0) [rows[i - 1], rows[i]] = [rows[i], rows[i - 1]];
    else if (btn.dataset.act === "down" && i < rows.length - 1) [rows[i + 1], rows[i]] = [rows[i], rows[i + 1]];
    else if (btn.dataset.act === "del") rows.splice(i, 1);
    else if (btn.dataset.act === "off") {
      // switched off for testing (user, 2026-12-28): stays in the list, but the plan and the checks treat it as not there
      const { off, ...x } = rows[i]; rows[i] = off ? x : { ...x, off: true };
    }
    else return;
    fxChange(rows);
  });
  $("fx-cat").addEventListener("change", () => { $("fx-names").innerHTML = fxNameOptions($("fx-cat").value); $("fx-name").value = ""; $("fx-name").focus(); });
  // drag and drop at the grip ⠿, with mouse and finger (user, 2026-12-28); the requirement check of fxChange applies
  let drag = null;
  const fxGhostAt = (g, ev) => { if (g) { g.style.left = ev.clientX + 14 + "px"; g.style.top = ev.clientY + 10 + "px"; } };
  const rowAt = ev => { const el = document.elementFromPoint(ev.clientX, ev.clientY); const tr = el && el.closest("#fx-rows tr[data-i]"); return tr; };
  $("fx-rows").addEventListener("pointerdown", ev => {
    const grip = ev.target.closest(".fx-grip"); if (!grip) return;
    ev.preventDefault();
    const tr = grip.closest("tr"); drag = { from: +tr.dataset.i, over: null, id: ev.pointerId };
    tr.classList.add("fx-dragging"); try { grip.setPointerCapture(ev.pointerId); } catch (e) {}
    // a "ghost" of the entry follows the pointer (user, 2026-12-28: "man sieht nicht wohin es schiebt")
    const ghost = document.createElement("div");
    ghost.className = "fx-ghost"; ghost.textContent = `${drag.from + 1}. ${fxName(FX.rows[drag.from])}`;
    document.body.appendChild(ghost); drag.ghost = ghost; fxGhostAt(ghost, ev);
  });
  $("fx-rows").addEventListener("pointermove", ev => {
    if (!drag || ev.pointerId !== drag.id) return;
    fxGhostAt(drag.ghost, ev);
    const tr = rowAt(ev);
    for (const r of $("fx-rows").querySelectorAll(".fx-drop, .fx-drop-below")) r.classList.remove("fx-drop", "fx-drop-below");
    drag.over = tr ? +tr.dataset.i : null;
    if (tr && drag.over !== drag.from) tr.classList.add(drag.over > drag.from ? "fx-drop-below" : "fx-drop");
  });
  const dragEnd = ev => {
    if (!drag || ev.pointerId !== drag.id) return;
    const { from, over, ghost } = drag; drag = null;
    if (ghost) ghost.remove();
    for (const r of $("fx-rows").querySelectorAll(".fx-drop, .fx-drop-below, .fx-dragging")) r.classList.remove("fx-drop", "fx-drop-below", "fx-dragging");
    if (ev.type !== "pointerup" || over == null || over === from) return;
    const rows = [...FX.rows], [row] = rows.splice(from, 1);
    rows.splice(over, 0, row); // takes the place of the row it was dropped on
    fxChange(rows);
  };
  $("fx-rows").addEventListener("pointerup", dragEnd);
  $("fx-rows").addEventListener("pointercancel", dragEnd);
  $("fx-rows").addEventListener("keydown", ev => {
    if (ev.target.id !== "fx-swapName") return;
    if (ev.key === "Enter") { ev.preventDefault(); $("fx-rows").querySelector('[data-act="swapOk"]').click(); }
    else if (ev.key === "Escape") { fxSwapAt = null; fxTable(); }
  });
  $("fx-rows").addEventListener("change", ev => {
    const act = ev.target.dataset.act, i = +(ev.target.closest("tr") || {}).dataset?.i;
    // the values of a special action, changed afterwards (user, 2026-12-28)
    if (act === "lvl") { FX.rows[i] = { ...FX.rows[i], level: +ev.target.value }; fxSave(); fxTable(); return; }
    if (act === "pct") { FX.rows[i] = { ...FX.rows[i], pct: Math.max(0, Math.min(100, Math.round(+ev.target.value || 0))) }; fxSave(); fxTable(); return; }
    if (act === "hrs") { FX.rows[i] = { ...FX.rows[i], hours: Math.max(0.25, +ev.target.value || 1) }; fxSave(); fxTable(); return; }
    if (act !== "n") return;
    FX.rows[i] = { ...FX.rows[i], n: Math.max(1, +ev.target.value | 0) }; fxSave(); fxTable();
  });
  // the building loop with everything the planner added moves up into the own list, to be edited there (user,
  // 2026-12-28); the special actions stay at their place, the loop is empty until "Berechnen"
  $("fx-fromPlan").addEventListener("click", () => {
    if (!FX.computed || !lastFull || !lastFull.events.length) { fxHint("Erst „Berechnen“ oder „Bis zum Ziel ergänzen“: die Bauschleife ist leer."); return; }
    const rows = fxRowsFrom(lastFull);
    // the list is then complete (user, 2026-12-28): the sliders follow it from the start (the plan began at
    // 100 %), and the planner adds nothing in between any more ("Ergänzen nur hinten")
    for (const res of [...new Set(rows.filter(r => r.k === "a" && r.type === "regler").map(r => r.res))].reverse())
      if (!(rows[0] && rows[0].k === "a" && rows[0].type === "regler" && rows[0].res === res)) rows.unshift({ k: "a", type: "regler", res, level: 1 });
    const added = rows.length - FX.rows.length;
    const before = { rows: FX.rows, applied: FX.applied, computed: FX.computed, between: FX.between };
    if (!fxChange(fxMarkNew(rows, FX.rows), "")) return; // fxChange names the entry and what it misses
    fxSetPending(before);
    FX.between = false; $("fx-between").value = "0";
    FX.computed = false; FX.applied = []; fxSave();
    fxHint(`Bauschleife in die Liste übernommen (${rows.length} Einträge${added > 0 ? `, ${added} dazu` : ""}), „Ergänzen nur hinten“. Jetzt anpassen, dann „Berechnen“.`, true);
    fxTable(); render();
  });
  // named plans (user, 2026-12-28): new (empty, no goals), save under a name, load from the list, empty the
  // list, reset (empty list and default settings)
  const armedBtn = (btn, text, run) => btn.addEventListener("click", () => {
    if (!btn.dataset.armed) { btn.dataset.armed = "1"; const old = btn.textContent; btn.textContent = text; setTimeout(() => { delete btn.dataset.armed; btn.textContent = old; }, 4000); return; }
    delete btn.dataset.armed; btn.textContent = btn.dataset.label; run();
  });
  for (const id of ["fx-new", "fx-clear", "fx-reset"]) $(id).dataset.label = $(id).textContent;
  const panels = () => { $("fx-savePanel").hidden = true; $("fx-loadPanel").hidden = true; };
  for (const b of box.querySelectorAll("[data-close]")) b.addEventListener("click", panels);
  const setTargets = list => { ["target1", "target2", "target3"].forEach((k, i) => { if ($(k)) setVal(k, list[i] || ""); }); };
  const afterSettings = () => { render(); saveServer(); };
  armedBtn($("fx-new"), "Wirklich neu (Liste und Ziele leer)?", () => {
    FX.rows = []; FX.applied = []; FX.ref = null; FX.on = true; FX.computed = false; fxSave(); setTargets([]); afterSettings();
    fxHint("Neue Planung: leer und ohne Ziele.", true); fxTable();
  });
  // emptying (and resetting) empties the building loop at once too (user, 2026-12-28)
  // only the building loop: the own list stays, "Berechnen" fills the loop again (user, 2026-12-28)
  $("fx-clearLoop").addEventListener("click", () => { FX.computed = false; FX.applied = []; fxSave(); fxHint("Bauschleife geleert, die Liste bleibt.", true); fxTable(); render(); });
  armedBtn($("fx-clear"), "Wirklich leeren?", () => { FX.rows = []; FX.applied = []; FX.on = true; FX.computed = false; fxSave(); fxHint("Liste und Bauschleife geleert.", true); fxTable(); render(); });
  armedBtn($("fx-reset"), "Wirklich resetten (Liste und Einstellungen)?", () => {
    FX.rows = []; FX.applied = []; FX.ref = null; FX.on = true; FX.computed = false; fxSave();
    for (const k of KEYS) if (!RESET_KEEP.has(k) && $(k)) setVal(k, DEFAULTS[k]);
    afterSettings(); fxHint("Liste und Bauschleife geleert, Einstellungen auf die Startwerte gesetzt.", true); fxTable();
  });
  let fxList = [];
  let fxOverwrite = ""; // the title the member agreed to overwrite
  const fxSaveReset = () => { fxOverwrite = ""; $("fx-saveBtn").textContent = "Speichern"; };
  $("fx-saveOpen").addEventListener("click", async () => {
    panels(); fxSaveReset();
    if (!FX_CAN_SUBMIT) { fxHint("Als Gast kannst du Planungen nur laden."); return; }
    $("fx-savePanel").hidden = false; $("fx-saveName").value = (FX.ref && FX.ref.mine && FX.ref.title) || ""; $("fx-saveName").focus();
    try { fxList = await fxPlanList(); } catch (e) {}
  });
  $("fx-saveName").addEventListener("input", fxSaveReset);
  $("fx-saveKind").addEventListener("change", fxSaveReset);
  $("fx-saveBtn").addEventListener("click", async () => {
    const title = $("fx-saveName").value.trim();
    if (!title) { fxHint("Bitte einen Titel eintragen."); return; }
    const kind = $("fx-saveKind").value;
    // a hint before an own plan of the same title is overwritten (user, 2026-12-28)
    const same = fxList.find(p => p.mine && p.title === title);
    if (same && fxOverwrite !== title) {
      fxOverwrite = title; $("fx-saveBtn").textContent = "Überschreiben";
      fxHint(`Du hast schon eine Planung „${title}“ (${FX_KIND[fxKind(same)]}, ${same.at}). Nochmal klicken überschreibt sie, sonst einen anderen Titel wählen.`);
      return;
    }
    fxSaveReset();
    try {
      const plan = await fxPlanSave(title, kind, fxPlanData(kind));
      fxList = fxList.filter(p => p.id !== plan.id).concat(plan);
      if (kind !== "einstellungen") FX.ref = { id: plan.id, title: plan.title, owner: plan.owner, mine: true, rows: (plan.data.rows || []).map(r => ({ ...r })) };
      fxSave(); panels(); fxHint(`${FX_KIND[kind]} „${title}“ gespeichert, für alle mit Zugriff auf den Zielplaner sichtbar.` + (kind !== "einstellungen" && !fxTimeline() ? " Ohne Zeiten: für „Normal“ erst „Ressourcen berechnen“ oder „Berechnen“ und dann nochmal speichern." : " Mit berechneten Zeiten für „Normal“."), true); fxTable();
    } catch (e) { fxHint(`Speichern ging nicht: ${e.message}`); }
  });
  $("fx-loadOpen").addEventListener("click", async () => {
    panels();
    try { fxList = await fxPlanList(); } catch (e) { fxHint(`Laden ging nicht: ${e.message}`); return; }
    if (!fxList.length) { fxHint("Noch keine Planung gespeichert."); return; }
    $("fx-loadSel").innerHTML = fxList.map(p => `<option value="${p.id}">${esc(p.title)} · ${esc(p.owner)} · ${esc(p.at)} (${FX_KIND[fxKind(p)]}${p.data.rows ? `, ${p.data.rows.length} Einträge` : ""})</option>`).join("");
    fxDelState(); $("fx-loadPanel").hidden = false;
  });
  const fxDelState = () => {
    const p = fxList.find(x => String(x.id) === $("fx-loadSel").value);
    $("fx-delBtn").hidden = !(p && p.mine); // only the owner deletes (user, 2026-12-28)
  };
  $("fx-loadSel").addEventListener("change", fxDelState);
  $("fx-loadBtn").addEventListener("click", () => {
    const p = fxList.find(x => String(x.id) === $("fx-loadSel").value); if (!p) return;
    const kind = fxKind(p), d = p.data || {};
    // loading changes only what was saved: settings alone keep the list, a list alone keeps the settings
    if (d.rows) {
      FX.rows = d.rows.map(r => ({ ...r })); FX.between = d.between !== false; FX.on = true; FX.computed = false; FX.applied = [];
      FX.ref = { id: p.id, title: p.title, owner: p.owner, mine: p.mine, rows: d.rows.map(r => ({ ...r })) };
    }
    if (d.settings) for (const [k, v] of Object.entries(d.settings)) if ($(k) && !FX_NOW_KEYS.has(k)) setVal(k, v);
    if (d.p0) { FX.p0 = { ...d.p0 }; $("fx-p0Tax").value = FX.p0.tax ?? ""; $("fx-p0Steel").value = String(FX.p0.steel); $("fx-p0Water").value = String(FX.p0.water); }
    fxSave(); afterSettings(); panels();
    fxHint(`${FX_KIND[kind]} „${p.title}“ von ${p.owner} geladen.${d.rows ? " Mit „Berechnen“ übernimmt der Plan die Liste." : ""}`, true); fxTable();
  });
  armedBtn($("fx-delBtn"), "Wirklich löschen?", async () => {
    const p = fxList.find(x => String(x.id) === $("fx-loadSel").value); if (!p) return;
    try {
      await fxPlanDelete(p.id);
      if (FX.ref && FX.ref.id === p.id) FX.ref = null;
      fxSave(); panels(); fxHint(`Planung „${p.title}“ gelöscht.`, true); fxTable();
    } catch (e) { fxHint(`Löschen ging nicht: ${e.message}`); }
  });
  $("fx-delBtn").dataset.label = "Löschen";
  // starting values of the computation (user, 2026-12-29): first a copy of "Jetzt im Spiel", then its own
  const p0FromNow = () => ({ tax: $("taxNow").value.trim(), steel: $("steelNow").value || "100", water: $("waterNow").value || "100" });
  if (!FX.p0) { FX.p0 = p0FromNow(); fxSave(); }
  const p0Show = () => { $("fx-p0Tax").value = FX.p0.tax ?? ""; $("fx-p0Steel").value = String(FX.p0.steel); $("fx-p0Water").value = String(FX.p0.water); };
  p0Show();
  const p0Set = () => { FX.p0 = { tax: $("fx-p0Tax").value.trim(), steel: $("fx-p0Steel").value, water: $("fx-p0Water").value }; fxSave(); render(); };
  for (const id of ["fx-p0Tax", "fx-p0Steel", "fx-p0Water"]) $(id).addEventListener("change", p0Set);
  $("fx-p0Copy").addEventListener("click", () => { FX.p0 = p0FromNow(); p0Show(); fxSave(); render(); });
  // normal view: load a saved plan for it (only plans with a building list)
  let fxNList = [];
  const nHint = (text, ok) => { const h = $("fx-nHint"); h.textContent = text || ""; h.hidden = !text; h.classList.toggle("fx-ok", !!ok); };
  $("fx-nLoadOpen").addEventListener("click", async () => {
    try { fxNList = (await fxPlanList()).filter(p => p.data && p.data.rows && p.data.rows.length); } catch (e) { nHint(`Laden ging nicht: ${e.message}`); return; }
    if (!fxNList.length) { nHint("Noch keine Planung mit Bauliste gespeichert. Im Planungsmodus „Planung speichern“."); return; }
    $("fx-nLoadSel").innerHTML = fxNList.map(p => `<option value="${p.id}">${esc(p.title)} · ${esc(p.owner)} · ${esc(p.at)} (${p.data.rows.length} Einträge)</option>`).join("");
    if (FX.normal && fxNList.some(p => p.id === FX.normal.id)) $("fx-nLoadSel").value = String(FX.normal.id);
    nHint(""); $("fx-nLoadPanel").hidden = false;
  });
  $("fx-nLoadNo").addEventListener("click", () => { $("fx-nLoadPanel").hidden = true; });
  $("fx-nLoadBtn").addEventListener("click", () => {
    const p = fxNList.find(x => String(x.id) === $("fx-nLoadSel").value); if (!p) return;
    const d = p.data;
    // plans saved before the base was kept: numbered from what the planet has now
    FX.normal = { id: p.id, title: p.title, owner: p.owner, at: p.at, rows: d.rows.map(fxPlain), base: d.base ? { ...d.base } : { ...fxStart().counts }, tl: d.tl || (fxSame(d.rows.map(fxPlain), FX.rows.map(fxPlain)) ? fxTimeline() : null) };
    $("fx-nLoadPanel").hidden = true;
    fxSave(); fxNormalInfo();
    nHint(`„${p.title}“ von ${p.owner} geladen. Zeiten, „bereits im Bau“ und „erledigt“ kommen aus den eingefügten Seiten.`, true);
    render();
  });
  armedBtn($("fx-nDrop"), "Wirklich entfernen?", () => { FX.normal = null; fxSave(); fxNormalInfo(); nHint(""); render(); });
  $("fx-nDrop").dataset.label = "Plan entfernen";
  fxMigrateLocal();  fxViewApply(); fxTable();
}
fxBuild();
if (FX.on) render();
fixInfo();
$("sp-fixPlan").addEventListener("change", () => {
  FIXED = $("sp-fixPlan").checked && last ? fixFrom(last) : null;
  try { if (FIXED) localStorage.setItem(FIX_KEY, JSON.stringify(FIXED)); else localStorage.removeItem(FIX_KEY); } catch (e) {}
  autoSave();
  fixInfo(); render();
});
hideBtn.addEventListener("click", () => { hideDone = !hideDone; hideLabel(); saveDone(); table(); });
let clearArmed = false;
clearBtn.addEventListener("click", () => {
  if (!clearArmed) { clearArmed = true; clearBtn.textContent = "Wirklich alle Häkchen entfernen?"; setTimeout(() => { clearArmed = false; clearBtn.textContent = "Häkchen entfernen"; }, 4000); return; }
  clearArmed = false; clearBtn.textContent = "Häkchen entfernen"; doneSteps = {}; saveDone(); table();
});
$("sp-filters").innerHTML = Object.entries(KIND).map(([k, n]) => `<button type="button" data-k="${k}" class="${show[k] ? "" : "secondary outline"}" aria-pressed="${show[k]}">${n}</button>`).join("");
new ResizeObserver(() => last && draw(last)).observe($("sp-ticks"));
$("sp-filters").addEventListener("click", ev => {
  const b = ev.target.closest("button"); if (!b) return;
  show[b.dataset.k] = !show[b.dataset.k];
  b.className = show[b.dataset.k] ? "" : "secondary outline"; b.setAttribute("aria-pressed", show[b.dataset.k]);
  table();
});
let timer;
// inside the settings window nothing is computed until "Speichern" (user, 2026-12-26)
let dlgSnap = null;
$("sp-cfg").addEventListener("input", ev => {
  const d = $("sp-setdlg");
  if (d && d.contains(ev.target)) return;
  clearTimeout(timer); timer = setTimeout(render, 250);
});
$("sp-cfg").addEventListener("submit", ev => ev.preventDefault());
// default values (user, 2026-12-26: "Standard" dropped the sync with the pasted overview and planned a new game): the
// start time, the sync, "Jetzt im Spiel" and the targets stay; computed with "Speichern"
const RESET_KEEP = new Set(["startAt", "syncSnap", "taxNow", "steelNow", "waterNow", "target1", "target2", "target3"]);
$("sp-reset").addEventListener("click", () => { for (const k of KEYS) if (!RESET_KEEP.has(k) && $(k)) setVal(k, DEFAULTS[k]); });
addEventListener("claude:export", e => e.detail.setRows("#tbl", last.events.filter(x => shown(x, new Set(last.goals.map(g => g.id)))).map(x => ({Zeitpunkt: fmtDate(at(x.t)), Was: x.n, Art: KIND[x.kind]}))));
if ($("sp-calCopy")) {
  $("sp-calCopy").addEventListener("click", async () => {
    try { await navigator.clipboard.writeText($("sp-calUrl").textContent); $("sp-calInfo").textContent = "Kopiert"; }
    catch (e) { window.prompt("Adresse (markieren und kopieren):", $("sp-calUrl").textContent); }
  });
  $("sp-calReset").addEventListener("click", async () => {
    if (!window.confirm("Neue Adresse erzeugen? Das bisherige Abo funktioniert danach nicht mehr.")) return;
    try {
      const res = await fetch($("sp-calReset").dataset.url, { method: "POST", headers: { "X-CSRFToken": SYNC_CSRF }, credentials: "same-origin" });
      if (!res.ok) throw new Error(res.status);
      $("sp-calUrl").textContent = (await res.json()).url; $("sp-calInfo").textContent = "Neue Adresse – im iPhone neu abonnieren";
    } catch (e) { $("sp-calInfo").textContent = "Fehlgeschlagen"; }
  });
}
render();
});
})();

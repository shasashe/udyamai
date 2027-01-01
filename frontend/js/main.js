"use strict";

/* =========================================================
   UdyamAI Main
   Router, events, palette, onboarding and hero motion.
   Independent application — no Claude runtime dependencies.
========================================================= */

/* ---------- Routing ---------- */

function parseHash() {
  let h = decodeURIComponent(location.hash.slice(1) || "discover");

  if (ALIAS[h]) {
    const a = ALIAS[h];
    return { v: a[0], t: a[1] || "" };
  }

  const [v, t] = h.split("-");

  if (!VIEWS.includes(v)) return { v: "discover", t: "" };

  return {
    v,
    t: TABS[v] && TABS[v].some(x => x[0] === t) ? t : first(v)
  };
}

function route() {
  let p = parseHash();
  const changed = p.v !== view || p.t !== tab;
  if (
    view === "money" &&
    tab === "dashboard" &&
    (p.v !== "money" || p.t !== "dashboard")
  ) {
    dashboardLoadedOwner = null;
  }
  if (changed && p.v === "support") {
    if (p.t === "schemes") {
      schemeRes = null;
      schemeBusy = false;
    } else if (p.t === "gst") {
      gstRes = null;
      gstBusy = false;
    }
  }

  view = p.v;
  tab = p.t;

  closeLayer();
  render(true);

  if (changed) window.scrollTo(0, 0);

  if (pendingAsk && view === "cofounder") {
    const t = pendingAsk;
    pendingAsk = "";
    // A question from another page is a new topic, so it gets its own chat.
    if (!busy) startNewChat();
    ask(t);
  }
}

let pendingAsk = "";

function go(path) {
  if (location.hash === "#" + path) {
    route();
  } else {
    location.hash = "#" + path;
  }
}

function askCofounder(t) {
  pendingAsk = t;
  go("cofounder");
}

window.addEventListener("hashchange", route);

/* ---------- Small Helpers ---------- */

function armed(el, label) {
  if (el.dataset.armed) return true;

  el.dataset.armed = "1";

  const old = el.textContent;

  el.textContent = label || T(
    "Tap again to confirm",
    "पक्का करने के लिए फिर दबाएँ"
  );

  setTimeout(() => {
    if (el.isConnected) {
      delete el.dataset.armed;
      el.textContent = old;
    }
  }, 3000);

  return false;
}

const val = id => ($("#" + id) || {}).value || "";

function csv() {
  const q = s => '"' + String(s).replace(/"/g, '""') + '"';

  return "date,type,description,category,amount,paid\n" +
    S.ledger.map(e => [
      e.date,
      e.type,
      q(e.desc),
      e.cat,
      e.amt,
      paid(e) ? "yes" : "no"
    ].join(",")).join("\n");
}

/* ---------- Voice Input ---------- */

let recognition = null;

function micToggle(btn) {
  const SpeechRecognition =
    window.SpeechRecognition ||
    window.webkitSpeechRecognition;

  if (!SpeechRecognition) {
    toast(T(
      "Voice input is not supported in this browser.",
      "इस ब्राउज़र में आवाज़ इनपुट उपलब्ध नहीं है।"
    ));
    return;
  }

  if (recognition) {
    recognition.stop();
    recognition = null;
    btn.classList.remove("on");
    return;
  }

  recognition = new SpeechRecognition();
  recognition.lang = S.lang === "hi" ? "hi-IN" : "en-IN";
  recognition.interimResults = true;
  recognition.continuous = false;

  const ci = $("#ci");

  recognition.onresult = e => {
    let transcript = "";

    for (let i = 0; i < e.results.length; i++) {
      transcript += e.results[i][0].transcript;
    }

    if (ci) ci.value = transcript;
  };

  recognition.onend = () => {
    btn.classList.remove("on");
    recognition = null;
  };

  recognition.onerror = () => {
    btn.classList.remove("on");
    recognition = null;
    toast(T(
      "Voice input could not start. Please try again.",
      "आवाज़ इनपुट शुरू नहीं हो सका। फिर कोशिश करें।"
    ));
  };

  try {
    btn.classList.add("on");
    recognition.start();
  } catch (error) {
    recognition = null;
    btn.classList.remove("on");
  }
}

/* ---------- Document Export ---------- */

function makeDoc(name, content) {
  const html = `<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<title>${esc(name)}</title>
<style>
body {
  font-family: Arial, sans-serif;
  max-width: 850px;
  margin: 50px auto;
  padding: 30px;
  line-height: 1.6;
  color: #222;
}
h1, h2, h3 { color: #243b8a; }
</style>
</head>
<body>
<h1>${esc(name)}</h1>
<pre style="white-space:pre-wrap;font-family:Arial,sans-serif">${esc(content)}</pre>
</body>
</html>`;

  const filename = String(name || "udyamai-document")
    .replace(/[^a-z0-9-_]/gi, "-")
    .toLowerCase() + ".html";

  saveFile(filename, html, "text/html;charset=utf-8");
}

/* ---------- Authentication ---------- */

const AUTH_API = "http://127.0.0.1:8000/api/auth";
const CALCULATION_HISTORY_API =
  "http://127.0.0.1:8000/api/finance/calculation-history";
const PLAN_HISTORY_API = "http://127.0.0.1:8000/api/plan/history";
const PLAN_RECOVERY_PREFIX = "udyamai.plan-recovery.v1:";
// Written at login and logout so other open tabs of this app change with it.
const SESSION_CHANGED_KEY = "udyamai.session.changed";
const CALCULATOR_HISTORY_TITLES = {
  startupBudget: ["Startup budget", "शुरुआती बजट"],
  productCosting: ["Product costing", "उत्पाद लागत"],
  sellingPrice: ["Selling price", "बिक्री मूल्य"],
  profitLoss: ["Profit & Loss", "लाभ और हानि"],
  unitEconomics: ["Unit economics", "प्रति इकाई अर्थशास्त्र"],
  breakEven: ["Break-even", "ब्रेक-ईवन"],
  cashFlow: ["Cash flow", "नकद प्रवाह"],
  scenarios: ["Scenario Analysis", "परिदृश्य विश्लेषण"]
};
let calculationHistoryOwner = null;
let calculationHistoryByType = Object.create(null);
let planHistoryOwner = null;
let planHistoryItems = [];
let planHistoryStatus = "idle";
// One setting for the whole Plan workspace: hides the history panel, never its records.
let planHistoryClosed = {}; // one open/closed state per Plan section
let planHistoryHasMore = false;
let planHistoryLoadingMore = false;
let planHistoryLegacyImporting = false;
let planHistorySyncBusy = null;
let dashboardFilter = "all";
let dashboardDateFilter = "all";
let dashboardLoading = false;
let dashboardLoadedOwner = null;

const DASHBOARD_CALCULATOR_TYPES = [
  "startupBudget",
  "productCosting",
  "sellingPrice",
  "profitLoss",
  "unitEconomics",
  "breakEven",
  "cashFlow",
  "scenarios"
];
const ONBOARDING_FIELDS = [
  "name",
  "city",
  "state",
  "business_idea",
  "business_stage",
  "budget"
];

// True for a signed-in founder. Otherwise explains that saving needs an account.
function requireLoginToSave() {
  if (authState.status === "authenticated") return true;
  toast(T("Log in to save. Guest Mode does not save anything.","सेव करने के लिए लॉग इन करें। अतिथि मोड में कुछ भी सेव नहीं होता।"));
  return false;
}

function calculatorTypeForRoute() {
  if (view !== "money") return null;
  return {
    startup: "startupBudget",
    price: "productCosting",
    sellprice: "sellingPrice",
    profit: "profitLoss",
    numbers: "unitEconomics",
    breakeven: "breakEven",
    cash: "cashFlow",
    scenarios: "scenarios"
  }[tab] || null;
}

function syncCalculationHistoryOwner() {
  const owner = authState.status === "authenticated" && authState.user?.id
    ? `account:${authState.user.id}`
    : authState.status === "guest"
      ? "guest"
      : `session:${authState.status}`;
  if (owner !== calculationHistoryOwner) {
    calculationHistoryOwner = owner;
    calculationHistoryByType = Object.create(null);
  }
  return owner;
}

function currentPlanHistoryOwner() {
  if (authState.status === "authenticated" && authState.user?.id) {
    return `account:${authState.user.id}`;
  }
  if (authState.status === "guest") return "guest";
  return `session:${authState.status}`;
}

function resetPlanWorkspace() {
  S.planWorkspace = DEFAULT_PLAN_WORKSPACE();
  S.fullPlan = null;
}

function planRecoveryKey(owner, recordId) {
  return `${PLAN_RECOVERY_PREFIX}${encodeURIComponent(owner)}:${encodeURIComponent(recordId)}`;
}

function readPlanRecovery(item, owner) {
  try {
    const recovery = JSON.parse(
      localStorage.getItem(planRecoveryKey(owner, item.id)) || "null"
    );
    if (
      !recovery ||
      recovery.owner !== owner ||
      recovery.recordId !== item.id ||
      recovery.workflow !== item.workflow ||
      !recovery.inputs || typeof recovery.inputs !== "object" ||
      Array.isArray(recovery.inputs) ||
      !recovery.state || typeof recovery.state !== "object" ||
      Array.isArray(recovery.state)
    ) return item;
    return Object.assign({}, item, {
      inputs: recovery.inputs,
      state: Object.assign({}, recovery.state, {
        persistenceStatus: "local_recovery"
      }),
      localRecovery: true
    });
  } catch (error) {
    console.error("Could not restore a locally recovered Plan:", error);
    return item;
  }
}

function writePlanRecovery(item, owner, state) {
  try {
    localStorage.setItem(planRecoveryKey(owner, item.id), JSON.stringify({
      owner,
      recordId: item.id,
      workflow: item.workflow,
      inputs: item.inputs,
      state
    }));
  } catch (error) {
    console.error("Could not preserve a locally recovered Plan:", error);
    throw new Error("The generated result could not be safely saved on this device.");
  }
}

function clearPlanRecovery(item, owner) {
  try {
    localStorage.removeItem(planRecoveryKey(owner, item.id));
  } catch (error) {
    console.error("Could not clear a local Plan recovery copy:", error);
  }
}

function validPlanHistoryItem(item) {
  return item &&
    typeof item.id === "string" &&
    ["idea", "numbers", "businessPlan", "funding", "pitch"].includes(item.workflow) &&
    typeof item.action === "string" &&
    item.inputs && typeof item.inputs === "object" && !Array.isArray(item.inputs) &&
    item.state && typeof item.state === "object" && !Array.isArray(item.state) &&
    typeof item.created_at === "string";
}

// A reload or closed page ends a generation, so "pending" with no active run is not real.
function settleInterruptedPlan(item) {
  const generation = item.state.generation;
  if (!generation || typeof generation !== "object") return item;
  const settle = (status, action, output) => {
    if (status?.status !== "pending" || planRunActive(item.id, action)) return status;
    return output
      ? Object.assign({}, status, { status: "completed", error: "" })
      : Object.assign({}, status, {
          status: "failed",
          error: T(
            "This was interrupted before it finished. Your details are saved; generate it again when you are ready.",
            "यह पूरा होने से पहले रुक गया। आपकी जानकारी सुरक्षित है; तैयार होने पर फिर बनाएँ।"
          )
        });
  };
  const settled = ["funding", "pitch"].includes(item.workflow)
    ? Object.fromEntries(Object.entries(generation).map(([action, status]) =>
        [action, settle(status, action, item.state[action])]
      ))
    : settle(
        generation,
        item.workflow === "businessPlan" ? "generate" : "assessment",
        item.state.result
      );
  return Object.assign({}, item, {
    state: Object.assign({}, item.state, { generation: settled })
  });
}

const PLAN_FUNDING_ACTIONS = ["assessment", "concisePitch", "detailedPitch"];

// Funding readiness and Pitch keep their output, status and record under the action's name.
const planKeyed = workflow => workflow === "funding" || workflow === "pitch";
const planActions = workflow => [
  workflow === "pitch" ? "concisePitch" : workflow === "businessPlan" ? "generate" : "assessment"
];

// Pitches used to be saved as funding records. They are kept as they are and shown in Pitch.
const planRecordWorkflow = (item, action) =>
  item.workflow === "funding" && action === "concisePitch" ? "pitch" : item.workflow;

// Older funding records may hold an assessment and two kinds of pitch together. Nothing in
// them is removed: each part is listed in its own history. Presentation pitches are no longer
// offered, so that part stays stored but is not listed.
function planRecordActions(item) {
  if (item.workflow !== "funding") return [item.action];
  const made = PLAN_FUNDING_ACTIONS.filter(action => item.state?.[action]);
  const tried = PLAN_FUNDING_ACTIONS.filter(action =>
    !made.includes(action) && ["pending", "failed"].includes(item.state?.generation?.[action]?.status)
  );
  const actions = PLAN_FUNDING_ACTIONS.filter(action => made.includes(action) || tried.includes(action));
  return actions.length ? actions : [item.action];
}

// One history: a single kind of record, newest first.
function planHistoryRecords(workflow, action) {
  return planHistoryItems
    .filter(item => planRecordActions(item).includes(action) && planRecordWorkflow(item, action) === workflow)
    .sort((left, right) => right.created_at.localeCompare(left.created_at));
}

function planRecordInputs(item, action) {
  const madeFrom = planKeyed(item.workflow) ? item.state?.outputInputs?.[action] : null;
  return Object.assign({}, madeFrom || item.inputs);
}

// Opens one saved record with only its own inputs and output.
function applyPlanHistoryItem(item, action = planRecordActions(item)[0]) {
  const workflow = planRecordWorkflow(item, action);
  const defaults = DEFAULT_PLAN_WORKSPACE()[workflow];
  const input = planRecordInputs(item, action);
  const persistenceStatus = item.state.persistenceStatus ||
    (item.localRecovery ? "local_recovery" : "");
  let state;
  if (planKeyed(workflow)) {
    state = Object.assign({}, defaults, {
      input,
      calculations: item.state.calculations || null,
      outputInputs: {},
      recordIds: { [action]: item.id },
      persistence: { [action]: persistenceStatus }
    });
    state[action] = item.state[action] || null;
    if (item.state.outputInputs?.[action]) {
      state.outputInputs[action] = Object.assign({}, item.state.outputInputs[action]);
    }
    state.generation = {
      [action]: Object.assign(
        { status: state[action] ? "completed" : "idle", error: "" },
        item.state.generation?.[action] || {}
      )
    };
  } else {
    state = Object.assign({}, defaults, item.state, {
      input,
      outputInputs: Object.assign({}, item.state.outputInputs || {}),
      error: "",
      recordId: item.id,
      generation: Object.assign(
        { status: "idle", error: "" }, defaults.generation, item.state.generation || {}
      ),
      persistenceStatus
    });
  }
  S.planWorkspace[workflow] = state;
  if (item.workflow === "businessPlan") S.fullPlan = null;
  if (
    item.workflow === "businessPlan" &&
    state.result &&
    Array.isArray(state.result.sections)
  ) {
    S.fullPlan = {
      sections: state.result.sections.map(section => ({
        h: String(section.h || ""),
        body: String(section.body || "")
      }))
    };
  }
  persist();
}

// After a reload, each section shows the newest record of its own kind.
function restoreLatestPlans() {
  for (const workflow of ["idea", "numbers", "businessPlan", "funding", "pitch"]) {
    const [action] = planActions(workflow);
    const latest = planHistoryRecords(workflow, action)[0];
    if (latest) applyPlanHistoryItem(latest, action);
  }
}

// Puts a saved result away and keeps the form. Nothing in the history changes.
function closePlanResult(workflow) {
  const open = S.planWorkspace[workflow];
  S.planWorkspace[workflow] = Object.assign({}, DEFAULT_PLAN_WORKSPACE()[workflow], {
    input: Object.assign({}, open.input),
    ...(open.keptDetails ? { keptDetails: open.keptDetails } : {}),
    ...(open.carriedOver ? { carriedOver: open.carriedOver } : {})
  });
  if (workflow === "businessPlan") S.fullPlan = null;
  persist();
}

async function loadPlanHistory() {
  const owner = currentPlanHistoryOwner();
  if (owner.startsWith("session:")) {
    if (owner !== planHistoryOwner) {
      planHistoryOwner = owner;
      planHistoryItems = [];
      planHistoryHasMore = false;
      resetPlanWorkspace();
    }
    planHistoryStatus = owner === "session:checking" ? "loading" : "error";
    return;
  }

  const ownerChanged = owner !== planHistoryOwner;
  if (owner === "guest") {
    // Guests have no saved Plans, so there is nothing to ask the server for.
    if (ownerChanged) resetPlanWorkspace();
    planHistoryOwner = owner;
    planHistoryItems = [];
    planHistoryHasMore = false;
    planHistoryStatus = "ready";
    return;
  }
  if (ownerChanged) {
    planHistoryOwner = owner;
    planHistoryItems = [];
    planHistoryHasMore = false;
    planHistoryStatus = "loading";
    resetPlanWorkspace();
  } else if (planHistoryStatus === "loading") {
    return;
  }

  try {
    const response = await sessionFetch(`${PLAN_HISTORY_API}?limit=50&offset=0`, {
      credentials: "include",
      cache: "no-store"
    });
    if (!response.ok) throw new Error("Saved Plans could not be loaded.");
    const data = await response.json();
    if (
      !Array.isArray(data.items) ||
      typeof data.has_more !== "boolean" ||
      !data.items.every(validPlanHistoryItem)
    ) {
      throw new Error("Invalid Saved Plans response.");
    }
    if (owner !== currentPlanHistoryOwner()) return;
    planHistoryItems = data.items.map(item => settleInterruptedPlan(readPlanRecovery(item, owner)));
    planHistoryHasMore = data.has_more;
    planHistoryStatus = "ready";
    if (ownerChanged) restoreLatestPlans();
  } catch (error) {
    if (isSessionChange(error)) return;
    console.error("Could not load Saved Plans:", error);
    if (owner === currentPlanHistoryOwner()) {
      planHistoryStatus = "error";
    }
  }
}

async function loadMorePlanHistory() {
  if (!planHistoryHasMore || planHistoryLoadingMore) return;
  planHistoryLoadingMore = true;
  render();
  try {
    const query = new URLSearchParams({
      limit: "50",
      offset: String(planHistoryItems.length)
    });
    const response = await sessionFetch(`${PLAN_HISTORY_API}?${query}`, {
      credentials: "include",
      cache: "no-store"
    });
    if (!response.ok) throw new Error("Older Saved Plans could not be loaded.");
    const data = await response.json();
    if (
      !Array.isArray(data.items) ||
      typeof data.has_more !== "boolean" ||
      !data.items.every(validPlanHistoryItem)
    ) {
      throw new Error("Invalid Saved Plans response.");
    }
    if (currentPlanHistoryOwner() !== planHistoryOwner) return;
    planHistoryItems = planHistoryItems.concat(
      data.items.map(item => settleInterruptedPlan(readPlanRecovery(item, planHistoryOwner)))
    );
    planHistoryHasMore = data.has_more;
  } catch (error) {
    if (isSessionChange(error)) return;
    console.error("Could not load older Saved Plans:", error);
    toast(T("Older Saved Plans could not be loaded. Please retry.","पुरानी योजनाएँ लोड नहीं हो सकीं। फिर कोशिश करें।"));
  } finally {
    planHistoryLoadingMore = false;
    render();
  }
}

// A record stores one output only, so saving one can never overwrite another.
function planHistoryStateSnapshot(workflow, state, action) {
  const keyed = planKeyed(workflow);
  const own = name => (keyed && name === action && state[name]) || null;
  const madeFrom = state.outputInputs || {};
  return {
    result: keyed ? null : state.result || null,
    calculations: state.calculations || null,
    assessment: own("assessment"),
    concisePitch: own("concisePitch"),
    outputInputs: keyed
      ? madeFrom[action] ? { [action]: Object.assign({}, madeFrom[action]) } : {}
      : Object.assign({}, madeFrom),
    generation: JSON.parse(JSON.stringify(
      keyed ? { [action]: state.generation?.[action] || {} } : state.generation || {}
    )),
    persistenceStatus: (keyed ? state.persistence?.[action] : state.persistenceStatus) || "",
    // The founder confirmed that details shared with another Plan also describe this idea.
    ...(state.keptDetails && state.keptDetails === state.input?.idea
      ? { keptDetails: state.keptDetails } : {})
  };
}

function legacyPlanAvailable() {
  try {
    return !!localStorage.getItem("udyamai.plan-legacy.v1");
  } catch (error) {
    console.error("Could not check for legacy Plan data:", error);
    return false;
  }
}

async function createPlanHistoryItem(
  workflow,
  action,
  inputs,
  state
) {
  const response = await sessionFetch(PLAN_HISTORY_API, {
    method: "POST",
    credentials: "include",
    cache: "no-store",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      workflow,
      action,
      inputs,
      state
    })
  });
  if (!response.ok) throw new Error("Submitted inputs could not be saved.");
  const data = await response.json();
  if (!validPlanHistoryItem(data.item)) {
    throw new Error("Invalid Saved Plan response.");
  }
  planHistoryItems.unshift(data.item);
  planHistoryStatus = "ready";
  return data.item;
}

async function importLegacyPlanWorkspace() {
  if (
    planHistoryLegacyImporting ||
    authState.status !== "authenticated"
  ) return;
  planHistoryLegacyImporting = true;
  render();
  const createdItems = [];
  try {
    const raw = localStorage.getItem("udyamai.plan-legacy.v1");
    const legacy = JSON.parse(raw || "null");
    if (!legacy || typeof legacy !== "object" || Array.isArray(legacy)) {
      throw new Error("Legacy Plan data is invalid.");
    }

    for (const workflow of ["idea", "numbers", "businessPlan", "funding"]) {
      const old = legacy[workflow];
      if (!old || typeof old !== "object" || Array.isArray(old)) continue;
      const inputs = old.input && typeof old.input === "object" && !Array.isArray(old.input)
        ? old.input
        : {};
      const state = {
        result: old.result || null,
        calculations: old.calculations || null,
        assessment: old.assessment || null,
        concisePitch: old.concisePitch || null,
        detailedPitch: old.detailedPitch || null,
        outputInputs: old.outputInputs && typeof old.outputInputs === "object"
          ? old.outputInputs
          : {}
      };
      const hasInput = Object.values(inputs).some(value =>
        value !== null && value !== undefined && String(value).trim() !== ""
      );
      const hasOutput = [
        state.result,
        state.calculations,
        state.assessment,
        state.concisePitch,
        state.detailedPitch
      ].some(value => value !== null);
      if (!hasInput && !hasOutput) continue;

      // The older funding copy may also hold pitches. A concise pitch goes to Pitch.
      const targets = workflow !== "funding"
        ? [workflow]
        : state.concisePitch
          ? [...(state.assessment ? ["funding"] : []), "pitch"]
          : ["funding"];
      for (const [index, target] of targets.entries()) {
        const [action] = planActions(target);
        const saved = planKeyed(target) ? planHistoryStateSnapshot(target, state, action) : state;
        createdItems.push(await createPlanHistoryItem(
          target,
          action,
          (planKeyed(target) && state.outputInputs[action]) || inputs,
          // No longer shown, but the browser copy is removed after importing, so keep it.
          planKeyed(target) && index === 0 && state.detailedPitch
            ? Object.assign({}, saved, { detailedPitch: state.detailedPitch }) : saved
        ));
      }
    }

    for (const item of createdItems) applyPlanHistoryItem(item, item.action);
    localStorage.removeItem("udyamai.plan-legacy.v1");
    toast(T(
      "Legacy Plans imported into the current session. Review the Saved Plans list.",
      "पुरानी योजनाएँ मौजूदा सत्र में आयात की गईं। सेव की गई योजनाएँ देखें।"
    ));
  } catch (error) {
    console.error("Could not import legacy Plan data:", error);
    for (const item of createdItems) {
      try {
        const rollback = await sessionFetch(
          `${PLAN_HISTORY_API}/${encodeURIComponent(item.id)}`,
          {
            method: "DELETE",
            credentials: "include",
            cache: "no-store"
          }
        );
        if (!rollback.ok) throw new Error("Partial import cleanup failed.");
        planHistoryItems = planHistoryItems.filter(saved => saved.id !== item.id);
      } catch (rollbackError) {
        console.error("Could not roll back a partial legacy Plan import:", rollbackError);
      }
    }
    toast(T(
      "Older Plan data could not be imported. The original browser copy is still available; retry after checking your connection.",
      "पुराना Plan डेटा आयात नहीं हो सका। मूल ब्राउज़र कॉपी सुरक्षित है; इंटरनेट जाँचकर फिर कोशिश करें।"
    ));
  } finally {
    planHistoryLegacyImporting = false;
    render();
  }
}

async function putPlanHistoryState(recordId, inputs, state) {
  const response = await sessionFetch(
    `${PLAN_HISTORY_API}/${encodeURIComponent(recordId)}`,
    {
      method: "PUT",
      credentials: "include",
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        inputs,
        state
      })
    }
  );
  if (!response.ok) throw new Error("Generated result could not be saved.");
  const data = await response.json();
  if (!validPlanHistoryItem(data.item)) {
    throw new Error("Invalid Saved Plan response.");
  }
  planHistoryItems = planHistoryItems.map(item =>
    item.id === data.item.id ? data.item : item
  );
  return data.item;
}

async function updatePlanHistoryItem(recordId, workflow, inputs, state) {
  return putPlanHistoryState(
    recordId,
    inputs,
    state
  );
}

async function syncPlanHistoryRecovery(recordId) {
  const item = planHistoryItems.find(saved => saved.id === recordId);
  if (!item || !item.localRecovery) {
    throw new Error("No locally recovered Plan is waiting to sync.");
  }
  const owner = currentPlanHistoryOwner();
  const recovery = JSON.parse(
    localStorage.getItem(planRecoveryKey(owner, recordId)) || "null"
  );
  if (
    !recovery ||
    recovery.owner !== owner ||
    recovery.recordId !== recordId ||
    recovery.workflow !== item.workflow
  ) {
    throw new Error("The local Plan recovery copy could not be verified.");
  }
  const synced = await putPlanHistoryState(
    recordId,
    recovery.inputs,
    Object.assign({}, recovery.state, { persistenceStatus: "" })
  );
  clearPlanRecovery(item, owner);
  const cleanItem = Object.assign({}, synced, {
    state: Object.assign({}, synced.state, { persistenceStatus: "" })
  });
  planHistoryItems = planHistoryItems.map(saved =>
    saved.id === cleanItem.id ? cleanItem : saved
  );
  for (const action of planRecordActions(item)) {
    const workflow = planRecordWorkflow(item, action);
    const active = S.planWorkspace[workflow];
    if (planOpenRecordId(active, workflow, action) === recordId) {
      setPlanPersistence(active, workflow, action, "");
    }
  }
  persist();
  return cleanItem;
}

async function deletePlanHistoryItem(recordId, action = "") {
  const item = planHistoryItems.find(saved => saved.id === recordId);
  const shared = item ? planRecordActions(item) : [];
  const owner = currentPlanHistoryOwner();
  if (item && action && shared.length > 1) {
    // An older combined record: take out only this output and keep the others.
    const outputInputs = Object.assign({}, item.state.outputInputs);
    const generation = Object.assign({}, item.state.generation);
    delete outputInputs[action];
    delete generation[action];
    await putPlanHistoryState(recordId, item.inputs, Object.assign({}, item.state, {
      [action]: null, outputInputs, generation, persistenceStatus: ""
    }));
    clearPlanRecovery(item, owner);
  } else {
    const response = await sessionFetch(
      `${PLAN_HISTORY_API}/${encodeURIComponent(recordId)}`,
      { method: "DELETE", credentials: "include", cache: "no-store" }
    );
    if (!response.ok) throw new Error("Saved Plan could not be deleted.");
    if (item) clearPlanRecovery(item, owner);
    planHistoryItems = planHistoryItems.filter(saved => saved.id !== recordId);
  }
  for (const run of PLAN_RUNS) {
    if (run.recordId === recordId && (!action || run.action === action)) run.deleted = true;
  }
  // The deleted result also leaves the screen. Other open results and the form stay.
  for (const [workflow, state] of Object.entries(S.planWorkspace)) {
    for (const name of planActions(workflow)) {
      if (planOpenRecordId(state, workflow, name) !== recordId) continue;
      setPlanOpenRecordId(state, workflow, name, "");
      if (planRunActive(recordId, name)) continue;
      state[planOutputField(workflow, name)] = null;
      if (state.outputInputs) delete state.outputInputs[name];
      setPlanGenerationStatus(state, workflow, name, "idle");
      if (workflow === "businessPlan") S.fullPlan = null;
    }
  }
}

function calculationHistoryState(type) {
  if (!calculationHistoryByType[type]) {
    calculationHistoryByType[type] = {
      items: [],
      status: "idle",
      error: false,
      hasMore: false,
      saving: false,
      loadingMore: false
    };
  }
  return calculationHistoryByType[type];
}

function hasValidCalculationResult(type) {
  const result = S.calculatedResults?.[type]?.values;
  return result?.valid === true || result?.ok === true;
}

async function loadFinancialDashboard() {
  if (authState.status !== "authenticated") {
    dashboardLoading = false;
    dashboardLoadedOwner = null;
    return;
  }
  const owner = syncCalculationHistoryOwner();
  if (dashboardLoading || dashboardLoadedOwner === owner) return;
  const epoch = sessionEpoch;
  dashboardLoading = true;
  try {
    await Promise.all(
      DASHBOARD_CALCULATOR_TYPES.map(type =>
        loadCalculationHistory(type, { force: true })
      )
    );
  } finally {
    if (epoch === sessionEpoch) {
      dashboardLoading = false;
      dashboardLoadedOwner = owner;
    }
  }
  if (epoch !== sessionEpoch) return;
  if (view === "money" && tab === "dashboard") render();
}

function dashboardRecords() {
  const records = [];
  for (const type of DASHBOARD_CALCULATOR_TYPES) {
    const state = calculationHistoryState(type);
    if (state.status !== "ready") continue;
    for (const item of state.items) {
      records.push({ type, item });
    }
  }
  records.sort((a, b) =>
    String(b.item.created_at).localeCompare(String(a.item.created_at))
  );
  return records.filter(record => {
    if (dashboardFilter !== "all" && record.type !== dashboardFilter) {
      return false;
    }
    if (dashboardDateFilter === "all") return true;
    const date = new Date(record.item.created_at);
    if (Number.isNaN(date.getTime())) return false;
    const now = new Date();
    const cutoff = new Date(now);
    cutoff.setDate(now.getDate() - (dashboardDateFilter === "30" ? 30 : 90));
    return date >= cutoff;
  });
}

function calculationHistoryMarkup(type) {
  const owner = syncCalculationHistoryOwner();
  const state = calculationHistoryState(type);
  const canSave = owner.startsWith("account:");
  const title = T(...CALCULATOR_HISTORY_TITLES[type]);
  if (owner === "guest") {
    return `<section class="card calc-history" data-calculation-history="${esc(type)}"><div class="rw" style="justify-content:space-between"><h2>${T("Calculation history","गणना इतिहास")}</h2><span class="tag">${esc(title)}</span></div><p class="note">${T("You can calculate freely in Guest Mode, but nothing is saved. Log in to save calculations and see your history.","अतिथि मोड में आप गणना कर सकती हैं, पर कुछ भी सेव नहीं होता। गणनाएँ सेव करने और इतिहास देखने के लिए लॉग इन करें।")} <button class="linklike" type="button" data-a="account">${T("Log in","लॉग इन करें")}</button></p></section>`;
  }
  const items = state.items.map(item => {
    const date = new Date(item.created_at);
    const dateLabel = Number.isNaN(date.getTime())
      ? T("Saved calculation", "सेव की गई गणना")
      : date.toLocaleString(S.lang === "hi" ? "hi-IN" : "en-IN", {
        dateStyle: "medium",
        timeStyle: "short"
      });
    return `<div class="calc-history-row"><span>${esc(dateLabel)}</span><div class="acts"><button class="btn sm alt" type="button" data-a="calcHistoryOpen" data-v="${esc(item.id)}" data-history-type="${esc(type)}">${T("Open","खोलें")}</button><button class="btn sm alt" type="button" data-a="calcHistoryDelete" data-v="${esc(item.id)}" data-history-type="${esc(type)}">${T("Delete","हटाएँ")}</button></div></div>`;
  }).join("");

  let message = "";
  if (owner === "session:checking") {
    message = `<p class="muted">${T("Checking your session before loading history…","इतिहास लोड करने से पहले सत्र जाँचा जा रहा है…")}</p>`;
  } else if (owner === "session:error") {
    message = `<p class="note neg">${T("Your session could not be confirmed. Account history is not available yet.","आपके सत्र की पुष्टि नहीं हो सकी। अकाउंट इतिहास अभी उपलब्ध नहीं है।")}</p><button class="btn sm alt" type="button" data-a="authretry">${T("Retry session check","सत्र फिर जाँचें")}</button>`;
  } else if (state.status === "loading" && !state.items.length) {
    message = `<p class="muted">${T("Loading saved calculations…","सेव की गई गणनाएँ लोड हो रही हैं…")}</p>`;
  } else if (state.status === "error") {
    message = `<p class="note neg">${T("Calculation history could not be loaded or saved. Please retry.","गणना इतिहास लोड या सेव नहीं हो सका। फिर कोशिश करें।")}</p><button class="btn sm alt" type="button" data-a="calcHistoryRetry" data-v="${esc(type)}">${T("Retry","फिर कोशिश करें")}</button>`;
  } else if (state.items.length) {
    message = `<div class="calc-history-list">${items}</div>`;
  } else if (state.status === "ready") {
    message = `<p class="muted">${T("No saved calculations yet.","अभी कोई गणना सेव नहीं है।")}</p>`;
  }

  return `<section class="card calc-history" data-calculation-history="${esc(type)}"><div class="rw" style="justify-content:space-between"><h2>${T("Calculation history","गणना इतिहास")}</h2><span class="tag">${esc(title)}</span></div>${canSave
      ? `<p class="muted">${T("Saved to your account. Only you can access these snapshots when signed in.","आपके अकाउंट में सेव। लॉग इन होने पर केवल आप इन रिकॉर्ड को देख सकते हैं।")}</p>`
      : ""}<button class="btn sm" type="button" data-a="calcHistorySave" data-v="${esc(type)}" ${!canSave || !hasValidCalculationResult(type) || state.saving ? "disabled" : ""}>${state.saving ? T("Saving…","सेव हो रहा है…") : T("Save to my account","मेरे अकाउंट में सेव करें")}</button>${message}${state.hasMore ? `<button class="btn sm alt" type="button" data-a="calcHistoryMore" data-v="${esc(type)}" ${state.loadingMore ? "disabled" : ""}>${state.loadingMore ? T("Loading…","लोड हो रहा है…") : T("Load older calculations","पुरानी गणनाएँ लोड करें")}</button>` : ""}</section>`;
}

function refreshCalculationHistoryPanel(type = calculatorTypeForRoute()) {
  if (!type) return;
  const host = $(`[data-calculation-history-host="${type}"]`);
  if (host) host.innerHTML = calculationHistoryMarkup(type);
}

function loadVisibleCalculationHistory() {
  const type = calculatorTypeForRoute();
  if (type) void loadCalculationHistory(type);
}

function validHistoryItem(item, type) {
  return item &&
    typeof item.id === "string" &&
    item.calculator_type === type &&
    item.inputs && typeof item.inputs === "object" && !Array.isArray(item.inputs) &&
    item.results && typeof item.results === "object" && !Array.isArray(item.results) &&
    typeof item.created_at === "string";
}

async function loadCalculationHistory(type, { append = false, force = false } = {}) {
  const owner = syncCalculationHistoryOwner();
  const state = calculationHistoryState(type);
  if (owner.startsWith("session:")) {
    state.status = owner === "session:checking" ? "checking" : "error";
    refreshCalculationHistoryPanel(type);
    return;
  }
  if (!force && !append && (state.status === "loading" || state.status === "ready")) return;
  if (append && state.loadingMore) return;

  if (owner === "guest") {
    state.items = [];
    state.status = "ready";
    refreshCalculationHistoryPanel(type);
    return;
  }

  if (append) state.loadingMore = true;
  else {
    state.status = "loading";
    state.error = false;
  }
  refreshCalculationHistoryPanel(type);
  try {
    const offset = append ? state.items.length : 0;
    const query = new URLSearchParams({
      calculator_type: type,
      limit: "50",
      offset: String(offset)
    });
    const response = await sessionFetch(`${CALCULATION_HISTORY_API}?${query}`, {
      credentials: "include",
      cache: "no-store"
    });
    if (response.status === 401) {
      await restoreAuthSession();
      return;
    }
    if (!response.ok) throw new Error("Calculation history request failed.");
    const data = await response.json();
    if (
      !Array.isArray(data.items) ||
      typeof data.has_more !== "boolean" ||
      !data.items.every(item => validHistoryItem(item, type))
    ) {
      throw new Error("Invalid calculation history response.");
    }
    state.items = append ? state.items.concat(data.items) : data.items;
    state.hasMore = data.has_more;
    state.status = "ready";
    state.error = false;
  } catch (error) {
    if (isSessionChange(error)) return;
    console.error("Could not load account calculation history:", error);
    state.status = "error";
    state.error = true;
  } finally {
    state.loadingMore = false;
    refreshCalculationHistoryPanel(type);
  }
}

function calculationInputsForHistory(type) {
  const inputs = {
    startupBudget: S.startup,
    productCosting: S.production,
    sellingPrice: S.selling,
    profitLoss: S.profitLoss,
    unitEconomics: S.ue,
    breakEven: S.breakeven,
    cashFlow: S.cashFlow,
    scenarios: S.scenarios
  }[type];
  if (!inputs) throw new Error("Unsupported calculator type.");
  return JSON.parse(JSON.stringify(inputs));
}

const CALCULATION_HISTORY_INPUT_FIELDS = {
  startupBudget: [
    [["Available budget", "उपलब्ध बजट"], "availableBudget", "currency"],
    [["Equipment and machinery", "उपकरण और मशीनरी"], "equipment", "currency"],
    [["Tools and furniture", "औज़ार और फ़र्नीचर"], "tools", "currency"],
    [["Initial raw materials", "शुरुआती कच्चा माल"], "rawMaterials", "currency"],
    [["Packaging", "पैकेजिंग"], "packaging", "currency"],
    [["Registration and licensing", "रजिस्ट्रेशन और लाइसेंस"], "registrations", "currency"],
    [["Rent and deposit", "किराया और जमा"], "rentDeposit", "currency"],
    [["Marketing and promotion", "मार्केटिंग और प्रचार"], "marketing", "currency"],
    [["Transportation", "परिवहन"], "transport", "currency"],
    [["Technology and software", "तकनीक और सॉफ़्टवेयर"], "technology", "currency"],
    [["Other expenses", "अन्य खर्च"], "other", "currency"],
    [["Initial working capital", "शुरुआती कार्यशील पूँजी"], "workingCapital", "currency"]
  ],
  productCosting: [
    [["Product or service", "उत्पाद या सेवा"], "productName", "text"],
    [["Raw material cost", "कच्चे माल की लागत"], "rawMaterial", "currency"],
    [["Labour cost", "मज़दूरी"], "labour", "currency"],
    [["Packaging cost", "पैकेजिंग लागत"], "packaging", "currency"],
    [["Transportation", "परिवहन"], "transport", "currency"],
    [["Electricity and utilities", "बिजली और उपयोगिताएँ"], "utilities", "currency"],
    [["Rent allocation", "किराये का हिस्सा"], "rentAllocation", "currency"],
    [["Other overhead costs", "अन्य अतिरिक्त लागत"], "otherOverhead", "currency"],
    [["Units produced", "उत्पादित इकाइयाँ"], "units", "quantity"]
  ],
  profitLoss: [
    [["Units sold", "बिकी हुई इकाइयाँ"], "unitsSold", "quantity"],
    [["Selling price per unit", "प्रति इकाई बिक्री मूल्य"], "sellingPrice", "currency"],
    [["Cost per unit", "प्रति इकाई लागत"], "costPerUnit", "currency"],
    [["Monthly rent", "मासिक किराया"], "rent", "currency"],
    [["Salaries", "वेतन"], "salaries", "currency"],
    [["Utilities", "उपयोगिताएँ"], "utilities", "currency"],
    [["Marketing", "मार्केटिंग"], "marketing", "currency"],
    [["Transportation", "परिवहन"], "transport", "currency"],
    [["Other operating expenses", "अन्य परिचालन खर्च"], "other", "currency"]
  ],
  unitEconomics: [
    [["Selling price per unit", "प्रति इकाई बिक्री मूल्य"], "price", "currency"],
    [["Cost to make one unit", "एक इकाई बनाने की लागत"], "vc", "currency"],
    [["Fixed costs per month", "मासिक स्थायी खर्च"], "fixed", "currency"],
    [["Expected units sold per month", "महीने में अपेक्षित बिक्री इकाइयाँ"], "units", "quantity"],
    [["Customer acquisition cost", "ग्राहक पाने की लागत"], "cac", "currency"]
  ],
  breakEven: [
    [["Fixed costs", "स्थायी लागत"], "fixedCosts", "currency"],
    [["Selling price per unit", "प्रति इकाई बिक्री मूल्य"], "sellingPrice", "currency"],
    [["Variable cost per unit", "प्रति इकाई परिवर्तनीय लागत"], "variableCost", "currency"]
  ]
};

function historyRowsFromFields(fields, values) {
  return fields.map(([label, key, format, choices]) => ({
    label,
    value: values?.[key],
    format,
    choices
  }));
}

function historyInputGroups(type, inputs) {
  if (type === "sellingPrice") {
    const usesMargin = inputs.method === "margin";
    const fields = [
      [["Cost per unit", "प्रति इकाई लागत"], "costPerUnit", "currency"],
      [["Pricing method", "मूल्य पद्धति"], "method", "choice", {
        markup: ["Markup", "मार्कअप"],
        margin: ["Target margin", "लक्ष्य मार्जिन"]
      }],
      usesMargin
        ? [["Target margin", "लक्ष्य मार्जिन"], "targetMargin", "percent"]
        : [["Markup", "मार्कअप"], "markup", "percent"],
      [["Current selling price reference", "मौजूदा बिक्री मूल्य का संदर्भ"], "currentPrice", "currency"]
    ];
    return [{ rows: historyRowsFromFields(fields, inputs) }];
  }

  if (type === "cashFlow") {
    const fields = [
      [["Opening cash", "शुरुआती नकद"], "openingCash", "currency"],
      [["Sales receipts", "बिक्री से प्राप्त राशि"], "salesReceipts", "currency"],
      [["Other income", "अन्य आय"], "otherIncome", "currency"],
      [["Owner investment", "मालिक का निवेश"], "ownerInvestment", "currency"],
      [["Loans or funding", "ऋण या फ़ंडिंग"], "loansReceived", "currency"],
      [["Raw materials", "कच्चा माल"], "rawMaterials", "currency"],
      [["Labour", "मज़दूरी"], "labour", "currency"],
      [["Rent", "किराया"], "rent", "currency"],
      [["Utilities", "उपयोगिताएँ"], "utilities", "currency"],
      [["Marketing", "मार्केटिंग"], "marketing", "currency"],
      [["Transportation", "परिवहन"], "transport", "currency"],
      [["Loan repayments", "ऋण चुकौती"], "loanRepayments", "currency"],
      [["Other expenses", "अन्य खर्च"], "otherExpenses", "currency"]
    ];
    const groups = [{ rows: historyRowsFromFields(fields, inputs) }];
    const monthFields = [
      [["Sales receipts", "बिक्री से प्राप्त राशि"], "salesReceipts"],
      [["Other income", "अन्य आय"], "otherIncome"],
      [["Owner investment", "मालिक का निवेश"], "ownerInvestment"],
      [["Loans or funding", "ऋण या फ़ंडिंग"], "loansReceived"],
      [["Raw materials", "कच्चा माल"], "rawMaterials"],
      [["Labour", "मज़दूरी"], "labour"],
      [["Rent", "किराया"], "rent"],
      [["Utilities", "उपयोगिताएँ"], "utilities"],
      [["Marketing", "मार्केटिंग"], "marketing"],
      [["Transportation", "परिवहन"], "transport"],
      [["Loan repayments", "ऋण चुकौती"], "loanRepayments"],
      [["Other expenses", "अन्य खर्च"], "otherExpenses"]
    ];
    (Array.isArray(inputs.months) ? inputs.months : []).forEach((month, index) => {
      const monthName = typeof month?.month === "string" && month.month.trim()
        ? month.month.trim()
        : T(`Projection month ${index + 2}`, `अनुमानित महीना ${index + 2}`);
      const rows = [];
      for (const [label, key] of monthFields) {
        for (const [direction, collection] of [
          ["inflows", month?.inflows],
          ["outflows", month?.outflows]
        ]) {
          rows.push({
            label: [
              `${monthName} — ${label[0]}`,
              `${monthName} — ${label[1]}`
            ],
            value: collection?.[key],
            format: "currency"
          });
        }
      }
      groups.push({ title: monthName, rows });
    });
    return groups;
  }

  if (type === "scenarios") {
    const fields = [
      [["Planned units", "नियोजित इकाइयाँ"], "plannedUnits", "quantity"]
    ];
    const groups = [{ rows: historyRowsFromFields(fields, inputs) }];
    const names = [
      ["conservative", ["Conservative assumptions", "संयमी अनुमान"]],
      ["expected", ["Expected assumptions", "अपेक्षित अनुमान"]],
      ["optimistic", ["Optimistic assumptions", "आशावादी अनुमान"]]
    ];
    const scenarioFields = [
      [["Sales volume", "बिक्री मात्रा"], "units", "quantity"],
      [["Selling price", "बिक्री मूल्य"], "price", "currency"],
      [["Variable cost per unit", "प्रति इकाई परिवर्तनीय लागत"], "costPerUnit", "currency"],
      [["Operating expenses", "परिचालन खर्च"], "fixedCosts", "currency"]
    ];
    for (const [name, title] of names) {
      groups.push({
        title: T(...title),
        rows: historyRowsFromFields(scenarioFields, inputs?.[name])
      });
    }
    return groups;
  }

  if (type === "unitEconomics") {
    const fields = [...CALCULATION_HISTORY_INPUT_FIELDS.unitEconomics];
    if (inputs.cac != null && String(inputs.cac).trim()) {
      fields.push([["Units per customer", "प्रति ग्राहक इकाइयाँ"], "unitsPerCustomer", "quantity"]);
    }
    return [{ rows: historyRowsFromFields(fields, inputs) }];
  }

  return [{
    rows: historyRowsFromFields(CALCULATION_HISTORY_INPUT_FIELDS[type] || [], inputs)
  }];
}

function historyResultGroups(type, inputs, results) {
  const fieldsByType = {
    startupBudget: [
      [["Initial investment", "शुरुआती निवेश"], "initialInvestment", "currency"],
      [["One-time costs", "एकमुश्त लागत"], "oneTimeCosts", "currency"],
      [["Working capital", "कार्यशील पूँजी"], "workingCapital", "currency"],
      [["Total projected funding need", "कुल अनुमानित पूँजी आवश्यकता"], "totalProjected", "currency"],
      [["Budget remaining", "बचा हुआ बजट"], "remainingBudget", "currency"],
      [["Budget utilisation", "बजट उपयोग"], "utilisationPercent", "percent"]
    ],
    productCosting: [
      [["Variable costs", "परिवर्तनीय लागत"], "variableCosts", "currency"],
      [["Fixed costs", "स्थायी लागत"], "fixedCosts", "currency"],
      [["Total batch cost", "कुल बैच लागत"], "totalBatchCost", "currency"],
      [["Cost per unit", "प्रति इकाई लागत"], "costPerUnit", "currency"]
    ],
    sellingPrice: [
      [["Selling price", "बिक्री मूल्य"], "sellingPrice", "currency"],
      [["Profit per unit", "प्रति इकाई लाभ"], "profitPerUnit", "currency"],
      [["Profit margin", "लाभ मार्जिन"], "marginPercent", "percent"]
    ],
    profitLoss: [
      [["Revenue", "राजस्व"], "revenue", "currency"],
      [["Cost of goods sold", "बेची गई वस्तुओं की लागत"], "variableCosts", "currency"],
      [["Gross profit", "सकल लाभ"], "grossProfit", "currency"],
      [["Operating expenses", "परिचालन खर्च"], "operatingExpenses", "currency"],
      [["Operating profit", "परिचालन लाभ"], "operatingProfit", "currency"],
      [["Profit margin", "लाभ मार्जिन"], "profitMargin", "percent"]
    ],
    unitEconomics: [
      [["Contribution per unit", "प्रति इकाई योगदान"], "cm", "currency"],
      [["Contribution margin", "योगदान मार्जिन"], "margin", "percent"],
      [["Break-even units", "ब्रेक-ईवन इकाइयाँ"], "beQ", "quantity"],
      [["Break-even revenue", "ब्रेक-ईवन राजस्व"], "beR", "currency"],
      [["Revenue at expected sales", "अपेक्षित बिक्री पर राजस्व"], "rev", "currency"],
      [["Estimated operating profit", "अनुमानित परिचालन लाभ"], "profit", "currency"]
    ],
    breakEven: [
      [["Contribution per unit", "प्रति इकाई योगदान"], "contributionPerUnit", "currency"],
      [["Contribution margin", "योगदान मार्जिन"], "contributionMargin", "percent"],
      [["Break-even units", "ब्रेक-ईवन इकाइयाँ"], "breakEvenUnits", "quantity"],
      [["Break-even revenue", "ब्रेक-ईवन राजस्व"], "breakEvenRevenue", "currency"]
    ],
    cashFlow: [
      [["Opening cash", "शुरुआती नकद"], "openingCash", "currency"],
      [["Total cash inflows", "कुल नकद प्राप्ति"], "totalInflows", "currency"],
      [["Total cash outflows", "कुल नकद भुगतान"], "totalOutflows", "currency"],
      [["Net cash flow", "शुद्ध नकद प्रवाह"], "netCashFlow", "currency"],
      [["Closing cash", "अंतिम नकद"], "closingCash", "currency"]
    ]
  };
  if (type === "scenarios") {
    const names = [
      ["conservative", ["Conservative scenario", "संयमी परिदृश्य"]],
      ["expected", ["Expected scenario", "अपेक्षित परिदृश्य"]],
      ["optimistic", ["Optimistic scenario", "आशावादी परिदृश्य"]]
    ];
    const fields = [
      [["Revenue", "राजस्व"], "revenue", "currency"],
      [["Contribution after variable costs", "परिवर्तनीय लागत के बाद योगदान"], "contribution", "currency"],
      [["Estimated profit", "अनुमानित लाभ"], "profit", "currency"],
      [["Break-even units", "ब्रेक-ईवन इकाइयाँ"], "breakEvenUnits", "quantity"]
    ];
    return names.map(([name, title]) => ({
      title: T(...title),
      rows: historyRowsFromFields(
        fields,
        results.scenarios?.find(scenario => scenario.scenario === name)
      )
    }));
  }
  const resultFields = [...(fieldsByType[type] || [])];
  const hasAcquisitionCost = type === "unitEconomics" &&
    inputs.cac != null &&
    String(inputs.cac).trim();
  if (hasAcquisitionCost) {
    resultFields.splice(2, 0,
      [["Contribution per unit after acquisition cost", "ग्राहक पाने की लागत के बाद प्रति इकाई योगदान"], "profitAfterCac", "currency"],
      [["Break-even units including acquisition cost", "ग्राहक पाने की लागत सहित ब्रेक-ईवन इकाइयाँ"], "beQAfterCac", "quantity"]
    );
    resultFields[resultFields.findIndex(([, key]) => key === "beQ")][0] = [
      "Break-even units excluding acquisition cost",
      "ग्राहक पाने की लागत के बिना ब्रेक-ईवन इकाइयाँ"
    ];
    resultFields[resultFields.findIndex(([, key]) => key === "beR")][0] = [
      "Break-even revenue excluding acquisition cost",
      "ग्राहक पाने की लागत के बिना ब्रेक-ईवन राजस्व"
    ];
    resultFields[resultFields.findIndex(([, key]) => key === "profit")][0] = [
      "Estimated monthly operating profit after acquisition cost",
      "ग्राहक पाने की लागत के बाद अनुमानित मासिक परिचालन लाभ"
    ];
  }
  if (type === "cashFlow" && Array.isArray(results.projection)) {
    const projectedFields = [
      [["Opening cash", "शुरुआती नकद"], "openingCash", "currency"],
      [["Cash inflows", "नकद प्राप्ति"], "totalInflows", "currency"],
      [["Cash outflows", "नकद भुगतान"], "totalOutflows", "currency"],
      [["Net cash flow", "शुद्ध नकद प्रवाह"], "netCashFlow", "currency"],
      [["Closing cash", "अंतिम नकद"], "closingCash", "currency"]
    ];
    return [
      { rows: historyRowsFromFields(fieldsByType.cashFlow, results) },
      ...results.projection.slice(1).map((month, index) => ({
        title: month.month || T(`Projection month ${index + 2}`, `अनुमानित महीना ${index + 2}`),
        rows: historyRowsFromFields(projectedFields, month)
      }))
    ];
  }
  return [{ rows: historyRowsFromFields(resultFields, results) }];
}

function formatHistoryDetailValue(value, format, choices) {
  if (
    value == null ||
    typeof value === "boolean" ||
    typeof value === "object" ||
    (typeof value === "string" && !value.trim())
  ) return "";

  if (format === "choice") {
    const label = choices?.[value];
    return label ? esc(T(...label)) : "";
  }
  if (format === "text") return esc(String(value));

  const number = Number(value);
  if (!Number.isFinite(number)) return "";
  if (format === "currency") return inr(number);
  const formatted = number.toLocaleString("en-IN", { maximumFractionDigits: 2 });
  if (format === "percent") return `${formatted}%`;
  if (format === "quantity") return `${formatted} ${T("units", "इकाइयाँ")}`;
  return "";
}

function historyDetailGroupMarkup(group) {
  const rows = group.rows.map(row => {
    const value = formatHistoryDetailValue(row.value, row.format, row.choices);
    if (!value) return "";
    const label = Array.isArray(row.label) ? T(...row.label) : row.label;
    return `<div class="history-detail-row"><dt>${esc(label)}</dt><dd>${value}</dd></div>`;
  }).join("");
  if (!rows) return "";
  return `${group.title ? `<h4>${esc(group.title)}</h4>` : ""}<dl class="history-detail-list">${rows}</dl>`;
}

function historyDetailSectionMarkup(title, groups) {
  const content = groups.map(historyDetailGroupMarkup).join("");
  return `<section class="history-detail-section"><h3>${esc(title)}</h3>${content || `<p class="muted">${T("No details recorded.","कोई विवरण दर्ज नहीं है।")}</p>`}</section>`;
}

function formatCalculationHistoryDate(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return T("Saved calculation", "सेव की गई गणना");
  }
  return date.toLocaleString(S.lang === "hi" ? "hi-IN" : "en-IN", {
    dateStyle: "medium",
    timeStyle: "short"
  });
}

function openCalculationHistoryItem(type, recordId) {
  const state = calculationHistoryState(type);
  const item = state.items.find(record => record.id === recordId);
  if (!item || !validHistoryItem(item, type)) {
    toast(T("That saved calculation is no longer available.","सेव की गई गणना अब उपलब्ध नहीं है।"));
    return;
  }
  const title = T(...CALCULATOR_HISTORY_TITLES[type]);
  const inputs = historyInputGroups(type, item.inputs);
  const results = historyResultGroups(type, item.inputs, item.results);
  openModal(`<h2>${T("Saved calculation","सेव की गई गणना")}: ${esc(title)}</h2><p class="muted">${esc(formatCalculationHistoryDate(item.created_at))}</p><div class="history-details">${historyDetailSectionMarkup(T("Original inputs","मूल इनपुट"), inputs)}${historyDetailSectionMarkup(T("Calculated results","गणना के नतीजे"), results)}</div><div class="acts"><button class="btn alt" type="button" data-a="ovclose">${T("Close","बंद करें")}</button></div>`);
}

async function saveCalculationHistory(type) {
  if (!requireLoginToSave()) return;
  const owner = syncCalculationHistoryOwner();
  const state = calculationHistoryState(type);
  if (!CALCULATOR_HISTORY_TITLES[type] || !hasValidCalculationResult(type)) return;
  let inputs;
  let results;
  try {
    inputs = calculationInputsForHistory(type);
    results = JSON.parse(JSON.stringify(S.calculatedResults[type].values));
  } catch (error) {
    console.error("Could not prepare calculation history snapshot:", error);
    toast(T("This calculation could not be saved.","यह गणना सेव नहीं हो सकी।"));
    return;
  }

  state.saving = true;
  refreshCalculationHistoryPanel(type);
  try {
    let item;
    if (owner.startsWith("account:")) {
      const response = await sessionFetch(CALCULATION_HISTORY_API, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          calculator_type: type,
          inputs,
          results
        })
      });
      if (response.status === 401) {
        await restoreAuthSession();
        throw new Error("Session expired before saving.");
      }
      if (!response.ok) throw new Error("Calculation history save failed.");
      const data = await response.json();
      if (!validHistoryItem(data.item, type)) {
        throw new Error("Invalid calculation history response.");
      }
      item = data.item;
    } else {
      throw new Error("Authentication state is unresolved.");
    }

    state.items.unshift(item);
    state.status = "ready";
    state.error = false;
    toast(T("Saved to your account.","आपके अकाउंट में सेव हुआ।"));
  } catch (error) {
    if (isSessionChange(error)) return;
    console.error("Could not save calculation history:", error);
    state.status = "error";
    state.error = true;
    toast(T("Calculation could not be saved. Please retry.","गणना सेव नहीं हो सकी। फिर कोशिश करें।"));
  } finally {
    state.saving = false;
    refreshCalculationHistoryPanel(type);
  }
}

async function deleteCalculationHistory(type, recordId, button) {
  if (!armed(button, T("Tap again to delete","हटाने के लिए फिर दबाएँ"))) return;
  const owner = syncCalculationHistoryOwner();
  const state = calculationHistoryState(type);
  try {
    if (owner.startsWith("account:")) {
      const response = await sessionFetch(
        `${CALCULATION_HISTORY_API}/${encodeURIComponent(recordId)}`,
        { method: "DELETE", credentials: "include", cache: "no-store" }
      );
      if (response.status === 401) {
        await restoreAuthSession();
        throw new Error("Session expired before deleting.");
      }
      if (!response.ok) throw new Error("Calculation history deletion failed.");
    } else {
      throw new Error("Authentication state is unresolved.");
    }
    state.items = state.items.filter(item => item.id !== recordId);
    toast(T("Saved calculation deleted.","सेव की गई गणना हटा दी गई।"));
  } catch (error) {
    if (isSessionChange(error)) return;
    console.error("Could not delete calculation history:", error);
    toast(T("Saved calculation could not be deleted.","सेव की गई गणना हटाई नहीं जा सकी।"));
  }
  refreshCalculationHistoryPanel(type);
}

function resetFounderOnboarding(userId = null, status = "not_required") {
  founderOnboarding = {
    status,
    userId,
    businessId: "default",
    profile: null,
    missingFields: [],
    step: 0,
    draft: {},
    error: null
  };
}

function onboardingRequired() {
  const accountMayBeActive =
    authState.status === "authenticated" ||
    (authState.status === "checking" && founderOnboarding.userId !== null) ||
    (authState.status === "error" && founderOnboarding.userId !== null);
  return accountMayBeActive && founderOnboarding.status !== "complete";
}

function forceOnboardingRoute() {
  const path = `${location.pathname}${location.search}#discover`;
  if (location.hash !== "#discover") {
    history.replaceState(history.state, "", path);
  }
  view = "discover";
  tab = "";
}

function onboardingStepForMissing(fields) {
  if (fields.includes("name")) return 0;
  if (fields.includes("city") || fields.includes("state")) return 1;
  return 2;
}

function setFounderProfileFromApi(data, userId) {
  const sameAccount = founderOnboarding.userId === userId;
  const draft = sameAccount ? founderOnboarding.draft : {};
  const step = sameAccount ? founderOnboarding.step : 0;
  founderOnboarding = {
    status: data.onboarding_complete ? "complete" : "incomplete",
    userId,
    businessId: data.business_id,
    profile: data.profile,
    missingFields: data.missing_fields,
    step: data.onboarding_complete
      ? 0
      : Object.keys(draft).length
        ? step
        : onboardingStepForMissing(data.missing_fields),
    draft: data.onboarding_complete ? {} : draft,
    error: null
  };
}

function renderAccountControl() {
  const button = $("#accountBtn");
  const label = $("#accountLabel");
  if (!button || !label) return;

  const state = authState.status;
  button.disabled = state === "checking";
  button.removeAttribute("title");

  if (state === "authenticated") {
    const email = authState.user?.email || T("Account","अकाउंट");
    label.textContent = email;
    button.setAttribute("aria-label", T("Account: " + email,"अकाउंट: " + email));
    button.title = email;
  } else if (state === "guest") {
    label.textContent = T("Log in","लॉग इन");
    button.setAttribute("aria-label", T("Log in or register","लॉग इन करें या रजिस्टर करें"));
  } else if (state === "error") {
    label.textContent = T("Session unavailable","सत्र उपलब्ध नहीं");
    button.setAttribute("aria-label", T("Retry session check","सत्र फिर जाँचें"));
  } else {
    label.textContent = T("Checking…","जाँच रहे हैं…");
    button.setAttribute("aria-label", T("Checking session","सत्र जाँचा जा रहा है"));
  }
}

function showAuthError(message) {
  const error = $("#authError");
  if (!error) {
    toast(message);
    return;
  }
  error.textContent = message;
  error.hidden = false;
}

function openPasswordChangeModal() {
  openModal(`
    <h2>${T("Change password","पासवर्ड बदलें")}</h2>
    ${passwordChangeFormHTML()}
    <div class="acts">
      <button class="btn alt" type="button" data-a="ovclose">${T("Cancel","रद्द करें")}</button>
    </div>
  `);
}

async function readCurrentUser() {
  const response = await fetch(`${AUTH_API}/me`, {
    credentials: "include",
    cache: "no-store"
  });
  if (response.status === 401) return null;
  if (!response.ok) throw new Error("Session check failed.");
  const data = await response.json();
  if (
    data.authenticated !== true ||
    !data.user ||
    typeof data.user.id !== "string" ||
    typeof data.user.email !== "string"
  ) {
    throw new Error("Invalid session response.");
  }
  return data.user;
}

async function readAuthenticatedProfile() {
  const response = await sessionFetch(`${AUTH_API}/profile`, {
    credentials: "include",
    cache: "no-store"
  });
  if (response.status === 401) return null;
  if (!response.ok) throw new Error("Profile request failed.");
  const data = await response.json();
  if (
    data.authenticated !== true ||
    typeof data.business_id !== "string" ||
    !data.business_id ||
    !data.profile ||
    typeof data.profile !== "object" ||
    Array.isArray(data.profile) ||
    typeof data.onboarding_complete !== "boolean" ||
    !Array.isArray(data.missing_fields) ||
    !data.missing_fields.every(field => typeof field === "string")
  ) {
    throw new Error("Invalid profile response.");
  }
  return data;
}

// Forgets everything shown or held for the current founder, without a page refresh.
// Requests already on their way are cancelled, so they cannot bring anything back.
function clearSessionData() {
  void flush();
  cancelSessionRequests();
  resetPrivateState();
  resetFounderOnboarding();
  startFreshGuestChat();
  mode = "";
  pendingAsk = "";
  planHistoryOwner = null;
  planHistoryItems = [];
  planHistoryStatus = "idle";
  planHistoryClosed = {};
  planHistoryHasMore = false;
  planHistoryLoadingMore = false;
  planHistoryLegacyImporting = false;
  planHistorySyncBusy = null;
  calculationHistoryOwner = null;
  calculationHistoryByType = Object.create(null);
  dashboardFilter = "all";
  dashboardDateFilter = "all";
  dashboardLoading = false;
  dashboardLoadedOwner = null;
  planDraft = {};
  filter = "all";
  q = "";
  if ($("#q")) $("#q").value = "";
  schemeRes = null;
  gstRes = null;
  schemeBusy = false;
  gstBusy = false;
  lookBusy = false;
  if (recognition) {
    recognition.onresult = null;
    recognition.stop();
  }
  if ("speechSynthesis" in window) window.speechSynthesis.cancel();
}

function announceSessionChange() {
  try {
    localStorage.setItem(SESSION_CHANGED_KEY, String(Date.now()));
  } catch (error) {
    console.error("Could not tell other tabs about the session change:", error);
  }
}

// Shows one account's own data. A login starts an empty chat; a refresh keeps the open one.
function beginAccountSession(user, freshLogin) {
  if (freshLogin || sessionUserId !== user.id) {
    clearSessionData();
    loadAccountState(user.id);
    resetFounderOnboarding(user.id, "checking");
    setAuthState("authenticated", user);
    if (freshLogin) startFreshAccountChat(user);
    else loadChatForSession();
    return;
  }
  setAuthState("authenticated", user);
}

async function restoreAuthSession({ initial = false, freshLogin = false } = {}) {
  const previousUserId = sessionUserId;
  if (!initial) {
    setAuthState("checking");
    if (previousUserId) {
      planHistoryOwner = null;
      planHistoryItems = [];
      planHistoryHasMore = false;
      planHistoryStatus = "idle";
      resetPlanWorkspace();
    }
  }
  renderAccountControl();
  updGuest();

  const epoch = sessionEpoch;
  let user = null;
  let sessionCheckError = null;
  try {
    user = await readCurrentUser();
    // A logout finished while this was being checked, so this answer is out of date.
    if (epoch !== sessionEpoch) return null;
  } catch (error) {
    sessionCheckError = error;
    setAuthState("error", null, error);
  }

  if (sessionCheckError) {
    render();
    if (onboardingRequired()) showFounderOnboarding();
  } else if (user) {
    beginAccountSession(user, freshLogin);
    founderOnboarding.status = "checking";
    founderOnboarding.error = null;

    try {
      const profile = await readAuthenticatedProfile();
      if (profile) {
        setFounderProfileFromApi(profile, user.id);
      } else {
        const currentUser = await readCurrentUser();
        if (!currentUser) {
          user = null;
        } else {
          if (currentUser.id !== user.id) {
            user = currentUser;
            beginAccountSession(user, false);
          }
          founderOnboarding.status = "error";
          founderOnboarding.error = "profile_unauthorized";
        }
      }
    } catch (error) {
      if (isSessionChange(error)) return null;
      founderOnboarding.status = "error";
      founderOnboarding.error = "profile_unavailable";
    }
  }

  if (!sessionCheckError && !user) {
    if (sessionUserId) {
      clearSessionData();
      if ($("#accountProfileForm")) closeLayer();
      if (!initial) toast(T(
        "You are logged out. Your account information has been removed from this screen.",
        "आप लॉग आउट हैं। आपके अकाउंट की जानकारी इस स्क्रीन से हटा दी गई है।"
      ));
    }
    resetFounderOnboarding();
    setAuthState("guest");
  }

  renderAccountControl();
  await connectDb();
  await loadPlanHistory();
  void loadConversations();
  if (onboardingRequired()) {
    showFounderOnboarding();
  } else if (authState.status === "authenticated" && initial) {
    forceOnboardingRoute();
    route();
  } else {
    if (
      authState.status === "guest" &&
      $("#founderOnboardingDialog")
    ) {
      closeLayer();
    }
    render();
  }
  if (
    initial &&
    authState.status === "guest" &&
    !S.onboarded &&
    !S.updated
  ) {
    obStep(0);
  }

  if (sessionCheckError && !initial) throw sessionCheckError;
  return authState.status === "authenticated" ? authState.user : null;
}

function founderOnboardingValue(field) {
  const value = Object.prototype.hasOwnProperty.call(founderOnboarding.draft, field)
    ? founderOnboarding.draft[field]
    : founderOnboarding.profile?.[field];
  if (typeof value === "string") return value;
  if (
    field === "budget" &&
    typeof value === "number" &&
    Number.isFinite(value)
  ) {
    return String(value);
  }
  return "";
}

function founderStageOptions(currentValue) {
  const options = [
    ["", T("Choose a business stage","कारोबार का चरण चुनें")],
    ["idea", T("Just exploring an idea","अभी सिर्फ़ विचार देख रही हूँ")],
    ["planning", T("Planning to start","शुरू करने की योजना है")],
    ["recently_started", T("Recently started","हाल ही में शुरू किया")],
    ["running", T("Already running a business","कारोबार पहले से चल रहा है")],
    ["start", T("Planning to start","शुरू करने की योजना है")],
    ["run", T("Already running a business","कारोबार पहले से चल रहा है")],
    ["grow", T("Growing an existing business","मौजूदा कारोबार बढ़ा रही हूँ")]
  ];
  if (currentValue && !options.some(([value]) => value === currentValue)) {
    options.splice(1, 0, [
      currentValue,
      T(`Saved stage: ${currentValue}`, `सहेजा गया चरण: ${currentValue}`)
    ]);
  }
  return options;
}

function onboardingShell(content, status) {
  openLayer(`
    <div class="ov">
      <section class="modal one onboarding-modal" id="founderOnboardingDialog"
        role="dialog" aria-modal="true" aria-labelledby="founderOnboardingTitle"
        data-status="${status}">
        ${content}
      </section>
    </div>
  `);
  const firstField = $("#founderOnboardingForm input, #founderOnboardingForm textarea, #founderOnboardingForm select");
  if (firstField) setTimeout(() => firstField.focus(), 50);
}

function showFounderOnboarding({ replace = false } = {}) {
  if (!onboardingRequired()) return;
  const existing = $("#founderOnboardingDialog");
  if (
    !replace &&
    existing &&
    existing.dataset.status === founderOnboarding.status
  ) {
    return;
  }

  if (authState.status !== "authenticated") {
    const sessionUnavailable = authState.status === "error";
    onboardingShell(`
      <h2 id="founderOnboardingTitle">${sessionUnavailable
        ? T("Account session unavailable","अकाउंट सत्र उपलब्ध नहीं है")
        : T("Checking your account","आपका अकाउंट जाँचा जा रहा है")}</h2>
      <p class="muted">${sessionUnavailable
        ? T("We cannot verify your saved profile yet. Retry the session check, or continue browsing. Account-specific features need a verified session; your profile and conversation have not been removed.",
          "सहेजी प्रोफ़ाइल की पुष्टि नहीं हो सकी। सत्र फिर जाँचें या ऐप देखते रहें। अकाउंट की सुविधाओं के लिए सत्यापित सत्र चाहिए; आपकी प्रोफ़ाइल और बातचीत हटाई नहीं गई है।")
        : T("Please wait while we verify your account.",
          "आपका अकाउंट जाँचे जाने तक प्रतीक्षा करें।")}</p>
      <div class="acts">
        <button class="btn" type="button" data-a="authretry">
          ${T("Retry session check","सत्र फिर जाँचें")}
        </button>
        <button class="btn alt" type="button" data-a="logout">
          ${T("Log out","लॉग आउट करें")}
        </button>
        ${sessionUnavailable ? onboardingContinueButton() : onboardingMoneyButton()}
      </div>
    `, founderOnboarding.status);
    return;
  }

  if (founderOnboarding.status === "checking" ||
      founderOnboarding.status === "error") {
    const sessionError = founderOnboarding.error === "session_unavailable";
    onboardingShell(`
      <h2 id="founderOnboardingTitle">${founderOnboarding.status === "checking"
        ? T("Checking your saved profile…","आपकी सहेजी प्रोफ़ाइल जाँची जा रही है…")
        : T("We could not verify your profile","आपकी प्रोफ़ाइल की पुष्टि नहीं हो सकी")}</h2>
      <p class="muted">${sessionError
        ? T("Your account session could not be checked. Retry, or continue browsing. Account features need a verified session.",
          "अकाउंट सत्र नहीं जाँचा जा सका। फिर कोशिश करें या ऐप देखते रहें। अकाउंट सुविधाओं के लिए सत्यापित सत्र चाहिए।")
        : T("Your profile could not be loaded from your account. Check your connection and retry. You will not be logged out automatically.",
          "अकाउंट से प्रोफ़ाइल नहीं मिली। इंटरनेट जाँचकर फिर कोशिश करें। आपको अपने-आप लॉग आउट नहीं किया जाएगा।")}</p>
      <div class="acts">
        <button class="btn" type="button"
          data-a="${sessionError ? "authretry" : "onboardingretry"}">
          ${T("Retry","फिर कोशिश करें")}
        </button>
        <button class="btn alt" type="button" data-a="logout">
          ${T("Log out","लॉग आउट करें")}
        </button>
        ${authState.status === "authenticated" ? `<button class="btn alt" type="button" data-a="passwordreset">${T("Change password","पासवर्ड बदलें")}</button>` : ""}
        ${authState.status === "authenticated" ? onboardingContinueButton() : onboardingMoneyButton()}
      </div>
    `, founderOnboarding.status);
    return;
  }

  const step = Math.max(0, Math.min(2, founderOnboarding.step));
  const dots = `<div class="stepdots" aria-label="${T(
    `Step ${step + 1} of 3`,
    `${step + 1} में से 3 चरण`
  )}">${[0, 1, 2].map(index =>
    `<i class="${index <= step ? "on" : ""}"></i>`
  ).join("")}</div>`;
  const languageButtons = `
    <div class="acts onboarding-language" role="group"
      aria-label="${T("Choose language","भाषा चुनें")}">
      <button class="chip" type="button" data-a="onboardinglang" data-v="en"
        aria-pressed="${S.lang === "en"}">English</button>
      <button class="chip" type="button" data-a="onboardinglang" data-v="hi"
        aria-pressed="${S.lang === "hi"}">हिंदी</button>
    </div>
  `;
  const accountControls = `
    <div class="onboarding-account">
      <span class="muted">${esc(authState.user?.email || "")}</span>
      <button class="btn alt sm" type="button" data-a="passwordreset">
        ${T("Change password","पासवर्ड बदलें")}
      </button>
      <button class="btn alt sm" type="button" data-a="logout">
        ${T("Log out","लॉग आउट करें")}
      </button>
    </div>
  `;
  let fields;
  let heading;
  let description;
  if (step === 0) {
    heading = T("About you","आपके बारे में");
    description = T("Tell us the name you would like us to use.",
      "बताएँ कि हम आपको किस नाम से पुकारें।");
    fields = fld(
      "founder_name",
      T("Full name","पूरा नाम"),
      founderOnboardingValue("name"),
      { attr: 'name="name" required maxlength="1000" autocomplete="name"' }
    );
  } else if (step === 1) {
    heading = T("Your location","आपका स्थान");
    description = T("Enter your city and state separately.",
      "शहर और राज्य अलग-अलग भरें।");
    fields = `<div class="row">
      ${fld(
        "founder_city",
        T("City","शहर"),
        founderOnboardingValue("city"),
        { attr: 'name="city" required maxlength="1000" autocomplete="address-level2"' }
      )}
      ${fld(
        "founder_state",
        T("State","राज्य"),
        founderOnboardingValue("state"),
        { attr: 'name="state" required maxlength="1000" autocomplete="address-level1"' }
      )}
    </div>`;
  } else {
    heading = T("Your business","आपका कारोबार");
    description = T("A short description and an approximate starting budget are enough for now.",
      "अभी कारोबार का छोटा-सा परिचय और शुरुआती बजट का अनुमान काफ़ी है।");
    const stage = founderOnboardingValue("business_stage");
    fields = `
      ${fld(
        "founder_business_idea",
        T("What business do you run or want to start?",
          "आप कौन-सा कारोबार चलाती हैं या शुरू करना चाहती हैं?"),
        founderOnboardingValue("business_idea"),
        { area: 1, rows: 3, attr: 'name="business_idea" required maxlength="1000"' }
      )}
      ${sel(
        "founder_business_stage",
        T("Business stage","कारोबार का चरण"),
        founderStageOptions(stage),
        stage,
        'name="business_stage" required'
      )}
      ${fld(
        "founder_budget",
        T("Approximate starting budget (₹, estimate)",
          "शुरुआती बजट का अनुमान (₹)"),
        founderOnboardingValue("budget"),
        {
          attr: 'name="budget" required maxlength="1000" inputmode="decimal" autocomplete="off"',
          ph: T("An estimate is fine","अनुमानित राशि लिखें")
        }
      )}
      <p class="muted onboarding-budget-hint">${T(
        "This is only an estimate. Enter the amount or range that feels right; there is no fixed range.",
        "यह सिर्फ़ अनुमान है। अपनी राशि या अनुमानित सीमा लिखें; कोई तय सीमा नहीं है।"
      )}</p>
    `;
  }

  onboardingShell(`
    ${dots}
    ${languageButtons}
    <h2 id="founderOnboardingTitle">${heading}</h2>
    <p class="muted">${description}</p>
    ${accountControls}
    <form id="founderOnboardingForm" data-step="${step}" novalidate>
      ${fields}
      <p id="founderOnboardingError" class="note neg auth-error"
        role="alert" hidden></p>
      <div class="acts">
        ${step > 0
          ? `<button class="btn alt" type="button" data-a="onboardingprev">
              ${T("Back","वापस")}
            </button>`
          : ""}
        ${step < 2
          ? `<button class="btn" type="button" data-a="onboardingnext">
              ${T("Next","आगे")}
            </button>`
          :           `<button class="btn" id="founderOnboardingSubmit" type="submit"
            data-a="onboardingsubmit">
              ${T("Save and continue","सेव करके आगे बढ़ें")}
            </button>`}
        ${onboardingContinueButton()}
      </div>
    </form>
  `, "incomplete");
}

function onboardingMoneyButton() {
  return `<button class="btn alt" type="button" data-a="onboardingmoney">
    ${T("Use Money calculators for now","अभी Money कैलकुलेटर इस्तेमाल करें")}
  </button>`;
}

function onboardingContinueButton() {
  return `<button class="btn alt" type="button" data-a="onboardingcontinue">
    ${T("Continue to app for now","अभी ऐप पर जाएँ")}
  </button>`;
}

function setOnboardingFormError(message) {
  const error = $("#founderOnboardingError");
  if (!error) return;
  error.textContent = message;
  error.hidden = false;
}

function captureOnboardingStep(form) {
  if (!form) return;
  for (const field of ONBOARDING_FIELDS) {
    const input = form.elements.namedItem(field);
    if (input) founderOnboarding.draft[field] = input.value.trim();
  }
}

function validateOnboardingStep(form) {
  const blankRequired = Array.from(form.elements).find(input =>
    input.required && !input.value.trim()
  );
  if (blankRequired) {
    setOnboardingFormError(T(
      "Please complete the required field before continuing.",
      "आगे बढ़ने से पहले ज़रूरी जानकारी भरें।"
    ));
    blankRequired.focus();
    return false;
  }
  if (!form.reportValidity()) {
    setOnboardingFormError(T(
      "Please check the highlighted field before continuing.",
      "आगे बढ़ने से पहले चिह्नित जानकारी जाँचें।"
    ));
    return false;
  }
  captureOnboardingStep(form);
  return true;
}

async function submitFounderOnboarding(form) {
  if (
    authState.status !== "authenticated" ||
    founderOnboarding.status !== "incomplete" ||
    !validateOnboardingStep(form)
  ) {
    return;
  }

  const profile = {};
  for (const field of ONBOARDING_FIELDS) {
    const currentValue = founderOnboardingValue(field).trim();
    if (!currentValue) {
      founderOnboarding.step = onboardingStepForMissing([field]);
      showFounderOnboarding({ replace: true });
      setOnboardingFormError(T(
        "Please complete all six required fields.",
        "कृपया सभी छह ज़रूरी जानकारी भरें।"
      ));
      return;
    }
    const existingValue = founderOnboarding.profile?.[field];
    if (String(existingValue ?? "").trim() !== currentValue) {
      profile[field] = currentValue;
    }
  }

  if (!Object.keys(profile).length) {
    setOnboardingFormError(T(
      "No profile changes were available to save. Retry loading your account profile.",
      "सेव करने के लिए नई जानकारी नहीं मिली। अकाउंट प्रोफ़ाइल फिर लोड करें।"
    ));
    return;
  }

  const button = $("#founderOnboardingSubmit");
  if (button) {
    button.disabled = true;
    button.textContent = T("Saving…","सेव हो रहा है…");
  }
  try {
    const response = await sessionFetch(`${AUTH_API}/profile`, {
      method: "PUT",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        profile,
        business_id: founderOnboarding.businessId
      })
    });
    if (response.status === 401) {
      await restoreAuthSession();
      return;
    }
    if (!response.ok) {
      setOnboardingFormError(response.status === 422
        ? T("Please check the required fields and try again.",
          "ज़रूरी जानकारी जाँचकर फिर कोशिश करें।")
        : T("Your profile could not be saved. Please try again.",
          "प्रोफ़ाइल सेव नहीं हो सकी। फिर कोशिश करें।"));
      return;
    }

    const verifiedProfile = await readAuthenticatedProfile();
    if (!verifiedProfile) {
      await restoreAuthSession();
      return;
    }
    setFounderProfileFromApi(verifiedProfile, authState.user.id);
    if (!verifiedProfile.onboarding_complete) {
      founderOnboarding.step = onboardingStepForMissing(
        verifiedProfile.missing_fields
      );
      showFounderOnboarding({ replace: true });
      setOnboardingFormError(T(
        "Your account still reports missing required information. Please review it and save again.",
        "अकाउंट में अभी भी ज़रूरी जानकारी बाकी है। जाँचकर फिर सेव करें।"
      ));
      return;
    }

    founderOnboarding.draft = {};
    closeLayer();
    forceOnboardingRoute();
    route();
    toast(T("Your founder profile is saved.","आपकी संस्थापक प्रोफ़ाइल सेव हो गई है।"));
  } catch {
    setOnboardingFormError(T(
      "Your profile could not be saved or verified. Check your connection and try again.",
      "प्रोफ़ाइल सेव या सत्यापित नहीं हो सकी। इंटरनेट जाँचकर फिर कोशिश करें।"
    ));
  } finally {
    if (button?.isConnected) {
      button.disabled = false;
      button.textContent = T("Save and continue","सेव करके आगे बढ़ें");
    }
  }
}

function authErrorMessage(mode, status) {
  if (status === 401) {
    return T(
      "Email or password is incorrect. Please try again.",
      "ईमेल या पासवर्ड सही नहीं है। फिर कोशिश करें।"
    );
  }
  if (status === 409 && mode === "register") {
    return T(
      "An account already uses this email. Log in instead.",
      "इस ईमेल से अकाउंट पहले से है। लॉग इन करें।"
    );
  }
  if (status === 409) {
    return T(
      "We could not securely claim this guest session. Please try again.",
      "अतिथि सत्र सुरक्षित रूप से अकाउंट से नहीं जुड़ सका। फिर कोशिश करें।"
    );
  }
  if (status === 422) {
    return T(
      "Enter a valid email and a password of 12–128 characters.",
      "सही ईमेल और 12–128 अक्षरों का पासवर्ड भरें।"
    );
  }
  if (status === 429) {
    return T(
      "Too many login attempts. Please wait a little and try again.",
      "लॉग इन के बहुत प्रयास हुए। थोड़ी देर बाद फिर कोशिश करें।"
    );
  }
  return T(
    "Authentication could not be completed. Please try again.",
    "अकाउंट प्रक्रिया पूरी नहीं हो सकी। फिर कोशिश करें।"
  );
}

async function changeAccountPassword() {
  const currentPassword = val("account_current_password");
  const newPassword = val("account_new_password");
  const confirmation = val("account_confirm_password");
  const error = $("#accountPasswordError");
  const button = $("#accountPasswordSubmit");
  const showError = message => {
    if (error) {
      error.textContent = message;
      error.hidden = false;
    } else {
      toast(message);
    }
  };

  if (!currentPassword || currentPassword.length > 128) {
    showError(T("Enter your current password.","मौजूदा पासवर्ड भरें।"));
    return;
  }
  if (
    newPassword.trim().length === 0 ||
    newPassword.length < 12 ||
    newPassword.length > 128
  ) {
    showError(T(
      "The new password must be 12–128 characters and cannot be blank.",
      "नया पासवर्ड 12–128 अक्षरों का हो और खाली न हो।"
    ));
    return;
  }
  if (newPassword !== confirmation) {
    showError(T("The new passwords do not match.","नए पासवर्ड मेल नहीं खाते।"));
    return;
  }
  if (newPassword === currentPassword) {
    showError(T(
      "Choose a password different from your current one.",
      "मौजूदा पासवर्ड से अलग पासवर्ड चुनें।"
    ));
    return;
  }

  if (button) {
    button.disabled = true;
    button.textContent = T("Updating…","अपडेट हो रहा है…");
  }
  if (error) error.hidden = true;
  try {
    const response = await sessionFetch(`${AUTH_API}/password`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        current_password: currentPassword,
        new_password: newPassword
      })
    });
    if (!response.ok) {
      showError(response.status === 401
        ? T("The current password is incorrect or the session expired. Check your session and try again.",
          "मौजूदा पासवर्ड गलत है या सत्र समाप्त हो गया। सत्र जाँचकर फिर कोशिश करें।")
        : response.status === 422
          ? T("The new password is invalid. Use 12–128 characters.",
            "नया पासवर्ड मान्य नहीं है। 12–128 अक्षर इस्तेमाल करें।")
          : T("The password could not be changed. Please try again.",
            "पासवर्ड नहीं बदला जा सका। फिर कोशिश करें।"));
      return;
    }

    const result = await response.json();
    if (result.success !== true) {
      throw new Error("Password change response was incomplete.");
    }
    $("#account_current_password").value = "";
    $("#account_new_password").value = "";
    $("#account_confirm_password").value = "";
    if (!$("#accountProfileForm")) closeLayer();
    toast(T(
      "Password changed. Other signed-in sessions have been logged out.",
      "पासवर्ड बदल गया। अन्य लॉग-इन सत्र बंद कर दिए गए हैं।"
    ));
  } catch (error) {
    console.error("Could not change account password:", error);
    showError(T(
      "The password could not be changed. Check your connection and try again.",
      "पासवर्ड नहीं बदला जा सका। इंटरनेट जाँचकर फिर कोशिश करें।"
    ));
  } finally {
    if (button?.isConnected) {
      button.disabled = false;
      button.textContent = T("Update password","पासवर्ड अपडेट करें");
    }
  }
}

async function submitAuth(form) {
  const authMode = form.dataset.mode;
  const email = val("auth_email").trim();
  const password = val("auth_password");
  const button = $("#authSubmit");

  if (!email || !password || password.trim().length === 0 ||
      password.length < 12 || password.length > 128) {
    showAuthError(T(
      "Enter a valid email and a password of 12–128 characters.",
      "सही ईमेल और 12–128 अक्षरों का पासवर्ड भरें।"
    ));
    return;
  }

  const originalLabel = button.textContent;
  button.disabled = true;
  button.textContent = authMode === "register"
    ? T("Registering…","रजिस्टर हो रहा है…")
    : T("Logging in…","लॉग इन हो रहा है…");
  $("#authError").hidden = true;

  try {
    const response = await fetch(`${AUTH_API}/${authMode}`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password })
    });

    if (!response.ok) {
      showAuthError(authErrorMessage(authMode, response.status));
      return;
    }

    announceSessionChange();
    setAuthState("checking");
    renderAccountControl();
    updGuest();
    try {
      const user = await restoreAuthSession({
        freshLogin: true
      });
      if (!user) {
        showAuthError(T(
          "We could not confirm the new session. Please retry the session check.",
          "नए सत्र की पुष्टि नहीं हो सकी। सत्र फिर जाँचें।"
        ));
        return;
      }
      if (founderOnboarding.status === "complete") {
        closeLayer();
        go("discover");
        toast(T("You are logged in.","आप लॉग इन हो गए हैं।"));
      } else {
        route();
        showFounderOnboarding({ replace: true });
      }
    } catch {
      showAuthError(T(
        "We could not confirm the session. Your conversation is still visible; retry the session check.",
        "सत्र की पुष्टि नहीं हो सकी। आपकी बातचीत अभी भी दिखाई दे रही है; सत्र फिर जाँचें।"
      ));
    }
  } catch {
    showAuthError(T(
      "Could not reach the authentication service. Your conversation has not been changed.",
      "अकाउंट सेवा से संपर्क नहीं हो सका। आपकी बातचीत में कोई बदलाव नहीं किया गया है।"
    ));
  } finally {
    if (button.isConnected) {
      button.disabled = false;
      button.textContent = originalLabel;
    }
  }
}

async function logout() {
  const button = $("#layer [data-a='logout']");
  let logoutConfirmed = false;
  if (button) {
    button.disabled = true;
    button.textContent = T("Logging out…","लॉग आउट हो रहा है…");
  }

  try {
    const response = await fetch(`${AUTH_API}/logout`, {
      method: "POST",
      credentials: "include"
    });
    if (!response.ok) {
      throw new Error("Logout failed.");
    }
    logoutConfirmed = true;
    const data = await response.json();
    if (data.success !== true) {
      throw new Error("Logout failed.");
    }

    // Clear everything first; nothing below may delay hiding the account's information.
    clearSessionData();
    setAuthState("guest");
    closeLayer();
    renderAccountControl();
    render();
    announceSessionChange();

    if (await readCurrentUser()) {
      await restoreAuthSession();
      toast(T(
        "The session is still active. Please try logging out again.",
        "सत्र अभी भी सक्रिय है। फिर लॉग आउट करें।"
      ));
      return;
    }
    await connectDb();
    toast(T("You have logged out.","आप लॉग आउट हो गए हैं।"));
  } catch {
    if (logoutConfirmed) {
      clearSessionData();
      setAuthState("error");
      closeLayer();
      renderAccountControl();
      render();
      toast(T(
        "Your account information has been removed from this screen, but the logout could not be double-checked. Please retry the session check.",
        "आपके अकाउंट की जानकारी इस स्क्रीन से हटा दी गई है, पर लॉग आउट की दोबारा पुष्टि नहीं हो सकी। सत्र फिर जाँचें।"
      ));
      return;
    } else if (button?.isConnected) {
      button.disabled = false;
      button.textContent = T("Log out","लॉग आउट करें");
    }
    toast(T(
      "Logout could not be confirmed. Your account has not been shown as logged out.",
      "लॉग आउट की पुष्टि नहीं हो सकी। आपको लॉग आउट हुआ नहीं दिखाया गया है।"
    ));
  }
}

function setAccountProfileError(message) {
  const error = $("#accountProfileError");
  if (!error) return;
  error.textContent = message;
  error.hidden = false;
}

async function saveAccountProfile() {
  const form = $("#accountProfileForm");
  if (!form || authState.status !== "authenticated") return;

  const values = {
    name: val("pf_name").trim(),
    city: val("pf_city").trim(),
    state: val("pf_state").trim(),
    business_idea: val("pf_type").trim(),
    business_stage: val("pf_stage").trim(),
    budget: val("pf_budget").trim()
  };
  const missing = form.querySelector("[required]:invalid");
  if (missing || !form.reportValidity()) {
    setAccountProfileError(T(
      "Please complete all required fields.",
      "कृपया सभी ज़रूरी जानकारी भरें।"
    ));
    missing?.focus();
    return;
  }

  const profile = {};
  for (const [field, value] of Object.entries(values)) {
    if (String(founderOnboarding.profile?.[field] ?? "").trim() !== value) {
      profile[field] = value;
    }
  }
  const goal = val("pf_goal").trim();
  if (goal && String(founderOnboarding.profile?.goal ?? "").trim() !== goal) {
    profile.goal = goal;
  }

  if (!Object.keys(profile).length) {
    closeLayer();
    toast(T("Your account profile is already up to date.",
      "आपकी अकाउंट प्रोफ़ाइल पहले से अपडेट है।"));
    return;
  }

  const button = $("#accountProfileSubmit");
  if (button) {
    button.disabled = true;
    button.textContent = T("Saving…", "सेव हो रहा है…");
  }
  try {
    const response = await sessionFetch(`${AUTH_API}/profile`, {
      method: "PUT",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        profile,
        business_id: founderOnboarding.businessId
      })
    });
    if (response.status === 401) {
      await restoreAuthSession();
      return;
    }
    if (!response.ok) {
      setAccountProfileError(response.status === 422
        ? T("Please check the required profile fields.",
          "ज़रूरी प्रोफ़ाइल जानकारी जाँचें।")
        : T("Your account profile could not be saved. Please try again.",
          "अकाउंट प्रोफ़ाइल सेव नहीं हो सकी। फिर कोशिश करें।"));
      return;
    }

    const updatedProfile = await readAuthenticatedProfile();
    if (!updatedProfile) {
      await restoreAuthSession();
      return;
    }
    setFounderProfileFromApi(updatedProfile, authState.user.id);
    if (!updatedProfile.onboarding_complete) {
      founderOnboarding.step = onboardingStepForMissing(
        updatedProfile.missing_fields
      );
      closeLayer();
      forceOnboardingRoute();
      route();
      showFounderOnboarding({ replace: true });
      return;
    }

    closeLayer();
    render();
    toast(T("Your account profile has been updated.",
      "आपकी अकाउंट प्रोफ़ाइल अपडेट हो गई है।"));
  } catch {
    setAccountProfileError(T(
      "Your account profile could not be saved or verified. Check your connection and retry.",
      "अकाउंट प्रोफ़ाइल सेव या सत्यापित नहीं हो सकी। इंटरनेट जाँचकर फिर कोशिश करें।"
    ));
  } finally {
    if (button?.isConnected) {
      button.disabled = false;
      button.textContent = T("Save", "सेव करें");
    }
  }
}

/* ---------- Actions ---------- */

const ACT = {
  go: el => go(el.dataset.v),

  tab: el => go(view + "-" + el.dataset.v),

  filter: el => {
    filter = el.dataset.v;
    render();
  },

  clearq: () => {
    q = "";
    $("#q").value = "";
    render();
  },

  pin: el => openPin(el.dataset.v),

  pinask: el => {
    const p = PINS.find(x => x.id === el.dataset.v);
    closeLayer();
    askCofounder(p && p.ask ? L(p.ask) : L(p.t));
  },

  save: el => {
    if (!requireLoginToSave()) return;
    const id = el.dataset.v;
    const i = S.saved.indexOf(id);

    i >= 0 ? S.saved.splice(i, 1) : S.saved.push(id);

    persist();

    if (el.dataset.keep) {
      el.textContent = i >= 0
        ? T("Save", "सेव करें")
        : T("Saved", "सेव");

      if (view === "discover") {
        const b = $("#board");
        if (b) b.innerHTML = pinList().map(pinHTML).join("");
      }
    } else {
      render();
    }
  },

  ovclose: (el, e) => {
    if (el.classList.contains("ov") && e.target !== el) return;
    closeLayer();
  },

  starter: el => {
    const s = el.dataset.v;
    askCofounder(L(STARTERS[s]));
  },

  chatNew: () => {
    if (startNewChat()) {
      $("#chatSide")?.classList.remove("open");
      $("#ci")?.focus();
    }
  },

  chatOpen: el => {
    $("#chatSide")?.classList.remove("open");
    void openConversation(el.dataset.v);
  },

  chatMore: () => { void loadOlderConversations(); },

  chatRetry: () => { void loadConversations(); },

  chatPanel: el => {
    const open = $("#chatSide").classList.toggle("open");
    el.setAttribute("aria-expanded", String(open));
  },

  chatDelete: el => {
    const item = conversations.find(entry => entry.id === el.dataset.v);
    if (!item || chatIsBusy()) return;
    openModal(`<h2>${T("Delete this chat?","यह चैट हटाएँ?")}</h2><p>“${esc(item.title)}”</p><p class="muted">${T("Its messages will be removed permanently. Your other chats and your profile stay as they are.","इसके संदेश हमेशा के लिए हट जाएँगे। आपकी बाकी चैट और प्रोफ़ाइल वैसी ही रहेंगी।")}</p>
      <div class="acts"><button class="btn" type="button" data-a="chatDeleteYes" data-v="${esc(item.id)}">${T("Delete chat","चैट हटाएँ")}</button><button class="btn alt" type="button" data-a="ovclose">${T("Cancel","रद्द करें")}</button></div>`);
  },

  chatDeleteYes: el => {
    closeLayer();
    void deleteConversation(el.dataset.v);
  },

  profile: () => openProfile(),
  passwordreset: () => {
    captureOnboardingStep($("#founderOnboardingForm"));
    openPasswordChangeModal();
  },
  passwordchange: () => { void changeAccountPassword(); },

  account: el => {
    if (onboardingRequired()) {
      showFounderOnboarding();
      return;
    }
    if (authState.status === "error") {
      openAuth();
    } else if (el.dataset.v === "register" && authState.status === "guest") {
      openAuth("register");
    } else {
      openAccountPanel();
    }
  },

  calcHistorySave: el => {
    void saveCalculationHistory(el.dataset.v);
  },

  calcHistoryOpen: el => {
    openCalculationHistoryItem(el.dataset.historyType, el.dataset.v);
  },

  calcHistoryDelete: el => {
    void deleteCalculationHistory(
      el.dataset.historyType,
      el.dataset.v,
      el
    );
  },

  calcHistoryRetry: el => {
    const state = calculationHistoryState(el.dataset.v);
    state.status = "idle";
    void loadCalculationHistory(el.dataset.v, { force: true });
  },

  calcHistoryMore: el => {
    void loadCalculationHistory(el.dataset.v, { append: true });
  },

  dashboardFilter: el => {
    dashboardFilter = el.dataset.v;
    render();
  },

  dashboardDateFilter: el => {
    dashboardDateFilter = el.dataset.v;
    render();
  },

  dashboardInsights: el => {
    const summary = el.dataset.v || T("No saved calculations yet.","अभी कोई गणना सेव नहीं है।");
    askCofounder(T(
      `Please explain these exact saved Selling Price calculation records as per-unit projections, not actual revenue or profit. Use only the record summary below. Compare the records concisely. Treat blank optional inputs as blank, not zero. Do not assume a product category or ask for units sold. Identify excluded or unreported costs and practical next steps. Record summary: ${summary}`,
      `इन सटीक सेव किए Selling Price कैलकुलेशन रिकॉर्ड को प्रति इकाई अनुमान के रूप में समझाएँ, वास्तविक आय या लाभ के रूप में नहीं। केवल नीचे दिए रिकॉर्ड सार का उपयोग करें। रिकॉर्ड की संक्षिप्त तुलना करें। खाली वैकल्पिक इनपुट को शून्य नहीं, खाली मानें। कोई उत्पाद श्रेणी अनुमानित न करें और बिक्री इकाइयाँ न पूछें। ग़ायब या शामिल न हुई लागतें और व्यावहारिक अगले कदम बताएँ। रिकॉर्ड सार: ${summary}`
    ));
  },

  authmode: el => openAuth(el.dataset.v),

  passwordtoggle: el => {
    const input = $("#auth_password");
    if (!input) return;
    const visible = input.type === "password";
    input.type = visible ? "text" : "password";
    el.setAttribute("aria-pressed", String(visible));
    el.textContent = visible
      ? T("Hide","छिपाएँ")
      : T("Show","दिखाएँ");
  },

  authretry: async () => {
    try {
      const user = await restoreAuthSession();
      if (user) {
        if (onboardingRequired()) {
          showFounderOnboarding({ replace: true });
        } else {
          closeLayer();
          toast(T("Session restored.","सत्र बहाल हो गया।"));
        }
      } else {
        closeLayer();
        openAuth("login");
      }
    } catch {
      toast(T(
        "Session is still unavailable. Please try again later.",
        "सत्र अभी भी उपलब्ध नहीं है। बाद में फिर कोशिश करें।"
      ));
    }
  },

  onboardingnext: () => {
    const form = $("#founderOnboardingForm");
    if (!form || !validateOnboardingStep(form)) return;
    founderOnboarding.step = Math.min(2, founderOnboarding.step + 1);
    showFounderOnboarding({ replace: true });
  },

  onboardingprev: () => {
    captureOnboardingStep($("#founderOnboardingForm"));
    founderOnboarding.step = Math.max(0, founderOnboarding.step - 1);
    showFounderOnboarding({ replace: true });
  },

  onboardinglang: el => {
    captureOnboardingStep($("#founderOnboardingForm"));
    S.lang = el.dataset.v;
    persist();
    render();
    showFounderOnboarding({ replace: true });
  },

  onboardingretry: async () => {
    try {
      const user = await restoreAuthSession();
      if (user && founderOnboarding.status === "complete") {
        closeLayer();
        forceOnboardingRoute();
        route();
      } else if (onboardingRequired()) {
        showFounderOnboarding({ replace: true });
      }
    } catch {
      if (onboardingRequired()) showFounderOnboarding({ replace: true });
    }
  },

  onboardingmoney: () => {
    captureOnboardingStep($("#founderOnboardingForm"));
    closeLayer();
    go("money-startup");
  },

  onboardingcontinue: () => {
    captureOnboardingStep($("#founderOnboardingForm"));
    closeLayer();
  },

  onboardingsubmit: (el, e) => {
    e.preventDefault();
    submitFounderOnboarding($("#founderOnboardingForm"));
  },

  logout: () => logout(),

  profsave: () => {
    if (authState.status === "authenticated") {
      saveAccountProfile();
      return;
    }
    Object.assign(S.profile, {
      name: val("pf_name").trim(),
      city: val("pf_city").trim(),
      biz: val("pf_biz").trim(),
      type: val("pf_type").trim(),
      stage: val("pf_stage"),
      goal: val("pf_goal").trim()
    });

    closeLayer();
    render();
    toast(T("Used for this guest session only. Not saved.", "केवल इस अतिथि सत्र के लिए। सेव नहीं हुआ।"));
  },

  mic: el => micToggle(el),

  speak: el => {
    const m = chat[+el.dataset.v];
    if (m) speak(m.t);
  },

  copymsg: el => {
    const m = chat[+el.dataset.v];
    if (m) copy(m.t);
  },

  planWorkflow: el => runPlanWorkflow(el.dataset.v, el.dataset.action),

  planClear: el => {
    const workflow = el.dataset.v;
    if (!S.planWorkspace[workflow] || PLAN_BUSY[workflow]) return;
    if (!armed(el, T("Tap again to clear this form","फ़ॉर्म साफ़ करने के लिए फिर दबाएँ"))) return;
    S.planWorkspace[workflow] = DEFAULT_PLAN_WORKSPACE()[workflow];
    // A cleared pitch form stays empty instead of being filled from the other sections again.
    if (workflow === "pitch") S.planWorkspace.pitch.cleared = true;
    if (workflow === "businessPlan") S.fullPlan = null;
    persist();
    render();
  },

  planClose: el => {
    const workflow = el.dataset.v;
    const state = S.planWorkspace[workflow];
    if (!state || PLAN_BUSY[workflow]) return;
    // A result that could not be saved exists only on screen, so closing it needs a second tap.
    const unsaved = authState.status !== "authenticated" || [state.persistenceStatus, ...Object.values(state.persistence || {})].includes("unsaved");
    if (unsaved && !armed(el, T("Not saved. Tap again to close","सेव नहीं हुआ। बंद करने के लिए फिर दबाएँ"))) return;
    closePlanResult(workflow);
    render();
    if (!unsaved) toast(T(
      "Closed. It is still in your saved history.",
      "बंद कर दिया गया। यह आपके सेव इतिहास में मौजूद है।"
    ));
  },

  planCarriedClear: el => {
    const state = S.planWorkspace[el.dataset.v];
    if (!state?.carriedOver) return;
    const { keys, action } = state.carriedOver;
    for (const key of keys) state.input[key] = "";
    state.carriedOver = null;
    persist();
    // Redraw first: the form is read again when the generation starts.
    render();
    return runPlanWorkflow(el.dataset.v, action);
  },

  planCarriedKeep: el => {
    const state = S.planWorkspace[el.dataset.v];
    if (!state?.carriedOver) return;
    const { idea, action } = state.carriedOver;
    state.keptDetails = idea;
    state.carriedOver = null;
    return runPlanWorkflow(el.dataset.v, action);
  },

  planLegacyImport: el => {
    if (!armed(el, T("Tap again to import","आयात करने के लिए फिर दबाएँ"))) return;
    void importLegacyPlanWorkspace();
  },

  sharedShopImport: el => {
    if (!armed(el, T("Tap again to import","आयात करने के लिए फिर दबाएँ"))) return;
    try {
      if (!importSharedShopData()) return;
      render();
      toast(T("Older shop data added to your account on this device.","पुराना दुकान डेटा इस डिवाइस पर आपके अकाउंट में जोड़ा गया।"));
    } catch (error) {
      console.error("Could not import the older shop data:", error);
      toast(T("The older data could not be imported. Nothing was removed.","पुराना डेटा आयात नहीं हो सका। कुछ भी नहीं हटाया गया।"));
    }
  },

  planHistoryToggle: el => {
    planHistoryClosed[el.dataset.v] = !planHistoryClosed[el.dataset.v];
    render();
  },

  planHistoryRetry: async () => {
    await loadPlanHistory();
    render();
  },

  planHistoryMore: () => loadMorePlanHistory(),

  planHistorySync: async el => {
    const recordId = el.dataset.v;
    if (!recordId || planHistorySyncBusy) return;
    planHistorySyncBusy = recordId;
    render();
    try {
      await syncPlanHistoryRecovery(recordId);
      toast(T("Recovered result saved to your account.","बहाल किया गया नतीजा अकाउंट में सेव हो गया।"));
    } catch (error) {
      console.error("Could not sync recovered Saved Plan:", error);
      toast(T("Recovered result is still on this device. Check the connection and retry.","बहाल नतीजा अभी इस डिवाइस पर है। कनेक्शन जाँचकर फिर प्रयास करें।"));
    } finally {
      planHistorySyncBusy = null;
      render();
    }
  },

  planHistoryOpen: el => {
    const item = planHistoryItems.find(saved => saved.id === el.dataset.v);
    if (!item) {
      toast(T("Saved Plan was not found. Reload the history and retry.","सेव की गई योजना नहीं मिली। इतिहास फिर लोड करें।"));
      return;
    }
    const action = el.dataset.action || planRecordActions(item)[0];
    applyPlanHistoryItem(item, action);
    go("plan-" + ({
      idea: "idea",
      numbers: "numbers",
      businessPlan: "write",
      funding: "funding",
      pitch: "pitch"
    }[planRecordWorkflow(item, action)]));
  },

  planHistoryDelete: async el => {
    if (!armed(el, T("Tap again to delete","हटाने के लिए फिर दबाएँ"))) return;
    try {
      await deletePlanHistoryItem(el.dataset.v, el.dataset.action || "");
      persist();
      render();
      toast(T("Saved Plan deleted.","सेव की गई योजना हटा दी गई।"));
    } catch (error) {
      console.error("Could not delete Saved Plan:", error);
      toast(T("Saved Plan could not be deleted. Please retry.","सेव की गई योजना नहीं हटाई जा सकी। फिर कोशिश करें।"));
    }
  },

  ideaCopy: () => copy(ideaValidationMarkdown()),

  ideaMarkdown: () => saveFile(
    "idea-validation.md",
    ideaValidationMarkdown(),
    "text/markdown"
  ),

  fpcopy: () => copy(fpMarkdown()),

  fpmd: () => saveFile(
    "business-plan.md",
    fpMarkdown(),
    "text/markdown"
  ),

  fpword: () => saveFile(
    "business-plan.doc",
    fpWordHTML(),
    "application/msword"
  ),

  fpdoc: () => makeDoc(
    (S.planWorkspace.businessPlan.input.idea || S.profile.biz || "Business") + " plan",
    fpMarkdown()
  ),

  fpreset: el => {
    if (!armed(el)) return;

    S.fullPlan = null;
    persist();
    render();
  },

  /* ---------- Money ---------- */

  rowadd: () => {
    S.calc.rows.push({ n: "", c: "" });
    S.calc.example = false;
    persist();
    render();
  },

  rowdel: el => {
    S.calc.rows.splice(+el.dataset.v, 1);
    S.calc.example = false;
    persist();
    render();
  },

  toshop: () => {
    const o = calcOut();

    if (!o.has) return;

    S.products.push({
      id: uid(),
      name: S.calc.name || "Product",
      cat: "Food",
      cost: +o.uc.toFixed(2),
      price: Math.ceil(o.price),
      stock: Math.round(num(S.calc.units)),
      unit: "pcs"
    });

    persist();

    toast(T(
      "Added to your shop",
      "दुकान में जोड़ा गया"
    ));

    go("sell-products");
  },

  cashadd: () => {
    const amt = num(val("c_amt"));

    if (amt <= 0) {
      $("#c_amt").focus();
      return;
    }

    S.ledger.push({
      id: uid(),
      date: val("c_date") || today(),
      type: val("c_type") === "out" ? "out" : "in",
      desc: val("c_desc").trim(),
      amt,
      cat: val("c_cat") || "Other",
      paid: $("#c_paid").checked
    });

    persist();
    render();
  },

  cashdel: el => {
    S.ledger = S.ledger.filter(e => e.id !== el.dataset.v);
    persist();
    render();
  },

  cashpaid: el => {
    const e = S.ledger.find(x => x.id === el.dataset.v);

    if (e) {
      e.paid = true;
      persist();
      render();
    }
  },

  cashmonthadd: () => {
    if (!Array.isArray(S.cashFlow.months)) S.cashFlow.months = [];
    S.cashFlow.months.push({
      month: `Month ${S.cashFlow.months.length + 2}`,
      inflows: {
        salesReceipts: "", otherIncome: "", ownerInvestment: "", loansReceived: ""
      },
      outflows: {
        rawMaterials: "", labour: "", rent: "", utilities: "", marketing: "",
        transport: "", loanRepayments: "", otherExpenses: ""
      }
    });
    persist();
    render();
  },

  cashmonthdel: el => {
    const index = Number(el.dataset.v);
    if (!Number.isInteger(index) || index < 0 || index >= S.cashFlow.months.length) {
      toast(T("Could not remove that projection month.", "अनुमानित महीना हटाया नहीं जा सका।"));
      return;
    }
    S.cashFlow.months.splice(index, 1);
    persist();
    render();
  },

  cashcsv: () => saveFile(
    "cash-book.csv",
    csv(),
    "text/csv"
  ),

  priceadd: () => {
    const item = val("m_item").trim();
    const price = num(val("m_price"));

    if (!item || price <= 0) {
      (price <= 0 ? $("#m_price") : $("#m_item")).focus();
      return;
    }

    S.prices.push({
      id: uid(),
      item,
      price,
      unit: val("m_unit").trim() || "unit",
      source: "quote",
      who: val("m_src").trim(),
      note: ""
    });

    persist();
    render();
  },

  pricedel: el => {
    S.prices = S.prices.filter(p => p.id !== el.dataset.v);
    persist();
    render();
  },

  lookup: async el => {
    const item = val("m_item").trim();

    if (!item) {
      $("#m_item").focus();
      return;
    }

    if (lookBusy) return;

    lookBusy = true;
    el.disabled = true;

    try {
      const r = await lookupPrice(item, {
        state: val("m_state").trim(),
        district: val("m_district").trim()
      });

      if (r) {
        S.prices.push(r);
        persist();
        render();
      } else {
        toast(T(
          "No reliable price found. Add a supplier quote instead.",
          "भरोसेमंद भाव नहीं मिला। सप्लायर का भाव जोड़ें।"
        ));
      }
    } catch (e) {
      if (e.code === "off") aiOff();
      else aiFail(e);
    }

    lookBusy = false;

    if (el.isConnected) el.disabled = false;
  },

  /* ---------- Sell ---------- */

  prodedit: el => openProduct(el.dataset.v),

  prodsave: el => {
    const name = val("pn_name").trim();

    if (!name) {
      $("#pn_name").focus();
      return;
    }

    const d = {
      name,
      cat: val("pn_cat"),
      cost: num(val("pn_cost")),
      price: num(val("pn_price")),
      stock: Math.max(0, Math.round(num(val("pn_stock")))),
      unit: val("pn_unit").trim() || "pcs"
    };

    const id = el.dataset.v;

    if (id) {
      const p = S.products.find(x => x.id === id);

      if (p) {
        const diff = d.stock - p.stock;
        Object.assign(p, d, { stock: p.stock });

        if (diff) {
          stockMove(id, diff, T("Edited", "बदला"));
        }
      }
    } else {
      S.products.push(Object.assign({ id: uid() }, d));
    }

    persist();
    closeLayer();
    render();
  },

  proddel: el => {
    if (!armed(el)) return;

    S.products = S.products.filter(p => p.id !== el.dataset.v);
    persist();
    render();
  },

  stock: el => {
    stockMove(
      el.dataset.v,
      +el.dataset.d,
      T("Adjusted", "समायोजित")
    );

    persist();
    render();
  },

  orderadd: () => {
    const p = S.products.find(x => x.id === val("o_pid"));
    const qty = Math.max(1, Math.round(num(val("o_qty")) || 1));

    if (!p) return;

    if (qty > p.stock) {
      toast(T(
        `Only ${p.stock} in stock.`,
        `सिर्फ़ ${p.stock} स्टॉक में हैं।`
      ));
      return;
    }

    const o = {
      id: uid(),
      pid: p.id,
      pname: p.name,
      qty,
      price: p.price,
      cust: val("o_cust").trim() || T("Customer", "ग्राहक"),
      status: "pending",
      pay: "unpaid",
      date: today(),
      logged: false
    };

    S.orders.push(o);

    stockMove(
      p.id,
      -qty,
      T("Order", "ऑर्डर") + ": " + o.cust
    );

    if (val("o_pay") === "paid") {
      setOrderPay(o, "paid");
    }

    persist();
    render();
  },

  orderdel: el => {
    if (!armed(el)) return;

    const o = S.orders.find(x => x.id === el.dataset.v);

    if (o && o.status !== "cancelled") {
      setOrderStatus(o, "cancelled");
    }

    S.orders = S.orders.filter(x => x.id !== el.dataset.v);
    persist();
    render();
  },

  catcopy: () => copy(catalogue()),

  catsave: () => saveFile(
    "catalogue.txt",
    catalogue(),
    "text/plain"
  ),

  /* ---------- Support ---------- */

  schemes: async el => {
    if (schemeBusy) return;

    schemeBusy = true;
    el.disabled = true;

    try {
      schemeRes = await findSchemes(
        val("sc_state"),
        val("sc_sector"),
        val("sc_who")
      );

      $("#schOut").innerHTML = schemeHTML();
    } catch (e) {
      if (e.code === "off") aiOff();
      else aiFail(e);
    }

    schemeBusy = false;

    if (el.isConnected) el.disabled = false;
  },

  gst: async el => {
    if (gstBusy) return;
    const requiredFields = {
      g_state: ["State", "राज्य"],
      g_type: ["You supply", "आप देती हैं"],
      g_turn: ["Yearly sales", "सालाना बिक्री"],
      g_inter: ["Sell to other states?", "दूसरे राज्यों में बेचती हैं?"],
      g_online: ["Sell through online platforms?", "ऑनलाइन प्लेटफ़ॉर्म से बेचती हैं?"],
      g_b2b: ["Your customers are", "आपके ग्राहक हैं"]
    };
    // Look the element up each time: a re-render replaces it while Gemma works.
    const show = html => {
      const out = $("#gstOut");
      if (out) out.innerHTML = html;
    };
    gstRes = null;
    const missing = Object.keys(requiredFields).filter(id => !val(id).trim());
    if (missing.length) {
      show(`<p class="note neg" role="alert">${T(
        "Please complete: ",
        "कृपया यह जानकारी भरें: "
      )}${missing.map(id => T(...requiredFields[id])).join(", ")}</p>`);
      $("#" + missing[0])?.focus();
      return;
    }

    gstBusy = true;
    el.disabled = true;
    show(`<p class="muted" role="status">${T("Checking…", "जाँच हो रही है…")}</p>`);

    try {
      gstRes = await runGstCheck({
        state: val("g_state"),
        type: val("g_type"),
        turn: val("g_turn"),
        inter: val("g_inter"),
        online: val("g_online"),
        b2b: val("g_b2b")
      });

      show(gstHTML());
    } catch (e) {
      show(`<p class="note neg" role="alert">${T(
        "The GST check could not be completed. Your answers are fine; please try again.",
        "GST जाँच पूरी नहीं हो सकी। आपके जवाब ठीक हैं; कृपया फिर कोशिश करें।"
      )}</p>`);
      if (e.code === "off") aiOff();
      else aiFail(e);
    }

    gstBusy = false;

    if (el.isConnected) el.disabled = false;
  },

  /* ---------- Onboarding and Palette ---------- */

  oblang: el => {
    if (onboardingRequired()) {
      showFounderOnboarding();
      return;
    }
    S.profile.name = val("ob_name").trim();
    S.lang = el.dataset.v;

    persist();
    paintNav();
    obStep(0);
  },

  obnext: el => obStep(+el.dataset.v),

  obstage: el => {
    if (onboardingRequired()) {
      showFounderOnboarding();
      return;
    }
    S.profile.stage = el.dataset.v;
    S.onboarded = true;

    persist();
    closeLayer();
    go(nextStep().go);
  },

  obskip: () => {
    if (onboardingRequired()) {
      showFounderOnboarding();
      return;
    }
    S.onboarded = true;
    persist();
    closeLayer();
  },

  pal: () => openPal(),

  palrun: el => runPal(+el.dataset.v)
};

/* ---------- Click Events ---------- */

document.addEventListener("click", e => {
  const el = e.target.closest("[data-a]");

  if (!el) return;

  const f = ACT[el.dataset.a];

  if (f) {
    if (el.tagName === "A") e.preventDefault();
    if (el.dataset.a !== "ovclose") {
      e.stopPropagation();
    }

    f(el, e);
  }
});

/* ---------- Keyboard Events ---------- */

document.addEventListener("keydown", e => {
  if (onboardingRequired() && e.key === "Escape") {
    captureOnboardingStep($("#founderOnboardingForm"));
    closeLayer();
    e.preventDefault();
    return;
  }

  if (
    (e.key === "Enter" || e.key === " ") &&
    e.target.matches('[role="button"][data-a]')
  ) {
    e.preventDefault();
    e.target.click();
    return;
  }

  if (e.key === "Escape" && $("#layer").firstChild) {
    closeLayer();
    return;
  }

  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    if (onboardingRequired()) {
      captureOnboardingStep($("#founderOnboardingForm"));
      closeLayer();
    }
    openPal();
  }

  if (
    e.target.id === "ci" &&
    e.key === "Enter" &&
    !e.shiftKey &&
    !e.isComposing
  ) {
    e.preventDefault();
    $("#composer").requestSubmit();
  }
});

/* ---------- Form Events ---------- */

document.addEventListener("submit", e => {
  e.preventDefault();

  if (e.target.id === "founderOnboardingForm") {
    submitFounderOnboarding(e.target);
  } else if (e.target.id === "authForm") {
    submitAuth(e.target);
  } else if (e.target.id === "accountPasswordForm") {
    void changeAccountPassword();
  } else if (e.target.id === "composer") {
    const ci = $("#ci");
    const t = ci.value;

    ci.value = "";
    ci.style.height = "";

    ask(t);
  } else if (e.target.id === "heroAsk") {
    const t = val("hq").trim();

    if (t) askCofounder(t);
  } else if (e.target.id === "searchForm") {
    q = val("q");
    filter = "all";

    go("discover");
    render();
  }
});

/* ---------- Change Events ---------- */

document.addEventListener("change", e => {
  const t = e.target;

  if (t.form?.id === "founderOnboardingForm") {
    const error = $("#founderOnboardingError");
    if (error) error.hidden = true;
  } else if (t.dataset.wf && t.tagName === "SELECT") {
    const [workflow,key] = t.dataset.wf.split(".");
    if (S.planWorkspace[workflow]) {
      S.planWorkspace[workflow].input[key] = t.value;
      persist();
    }
  } else if (t.dataset.fin === "selling.method") {
    S.selling.method = t.value;
    persist();
    render();
  } else if (t.dataset.ch === "ostatus") {
    const o = S.orders.find(x => x.id === t.dataset.v);

    if (o) {
      setOrderStatus(o, t.value);
      persist();
      render();
    }
  } else if (t.dataset.ch === "opay") {
    const o = S.orders.find(x => x.id === t.dataset.v);

    if (o) {
      setOrderPay(o, t.value);
      persist();
      render();
    }
  } else if (t.dataset.ck) {
    S.checks[t.dataset.ck] = t.checked;
    persist();

    if (view === "support" && tab === "checklist") {
      render();
    }
  } else if (t.dataset.cf) {
    S.cfg[t.dataset.cf] = t.value;
    persist();
    render();
  }
});

/* ---------- Input Events ---------- */

document.addEventListener("input", e => {
  const t = e.target;
  const d = t.dataset;

  if (t.form?.id === "founderOnboardingForm") {
    const error = $("#founderOnboardingError");
    if (error) error.hidden = true;
  } else if (d.wf && t.tagName !== "SELECT") {
    // Kept as it is typed, so redrawing the page never loses unsaved Plan text.
    const [workflow, key] = d.wf.split(".");
    if (S.planWorkspace[workflow]) {
      S.planWorkspace[workflow].input[key] = t.value;
      persist();
    }
  } else if (d.calc) {
    S.calc[d.calc] = t.value;
    S.calc.example = false;

    if (d.calc === "margin") {
      $("#mgv").textContent = t.value + "%";
    }

    persist();
    paintCalc();

    const n = $(".note");

    if (n && n.textContent.includes("example numbers")) {
      n.remove();
    }
  } else if (d.row !== undefined) {
    S.calc.rows[+d.row][d.k] = t.value;
    S.calc.example = false;

    persist();
    paintCalc();
  } else if (d.wf) {
    const [workflow,key] = d.wf.split(".");
    if (S.planWorkspace[workflow]) {
      S.planWorkspace[workflow].input[key] = t.value.trim();
      S.planWorkspace[workflow].error = "";
      persist();
    }
  } else if (d.ue) {
    S.ue[d.ue] = t.value;
    persist();
    paintUE();
    refreshCalculationHistoryPanel("unitEconomics");
  } else if (d.pd) {
    planDraft[d.pd] = t.value;
  } else if (d.fin) {
    const parts=d.fin.split(".");
    let obj=S;
    for(let i=0;i<parts.length-1;i++) obj=obj[parts[i]];
    obj[parts[parts.length-1]]=t.value;
    persist();
    if(view==="money"){
      const painters={startup:paintStartup,price:paintProduction,sellprice:paintSelling,profit:paintProfitLoss,numbers:paintUE,breakeven:paintBreakEven,cash:paintCashFlow,scenarios:paintScenarios};
      if(painters[tab]) painters[tab]();
    }
    refreshCalculationHistoryPanel();
  } else if (d.market) {
    S.marketContext = S.marketContext || { item: "", unit: "", state: "", district: "" };
    S.marketContext[d.market] = t.value;
    persist();
  } else if (d.store) {
    if (d.store === "phone") {
      S.profile.phone = t.value;
    } else {
      S.store[d.store] = t.value;
    }

    persist();

    if (view === "sell") {}
  } else if (t.id === "ci") {
    t.style.height = "auto";
    t.style.height = Math.min(140, t.scrollHeight) + "px";
  }
});

document.addEventListener("focusout", e => {
  if (
    e.target.dataset &&
    e.target.dataset.store &&
    view === "sell" &&
    tab === "store"
  ) {
    render();
  }
});

/* ---------- Header Controls ---------- */

$("#langBtn").onclick = () => {
  S.lang = S.lang === "hi" ? "en" : "hi";
  persist();
  renderAccountControl();
  render();
};

$("#themeBtn").onclick = () => {
  const dark =
    document.documentElement.getAttribute("data-theme") === "dark" ||
    (!S.theme && matchMedia("(prefers-color-scheme: dark)").matches);

  S.theme = dark ? "light" : "dark";

  applyTheme();
  persist();
};

$("#palBtn").onclick = () => openPal();

/* ---------- Command Palette ---------- */

let palItems = [];
let palSel = 0;

function palList() {
  const a = [];

  VIEWS.forEach(v => {
    a.push([
      L(NAME[v]),
      T("Go to", "खोलें"),
      () => go(v)
    ]);
  });

  VIEWS.forEach(v => {
    (TABS[v] || []).forEach(([k, n]) => {
      a.push([
        L(NAME[v]) + " · " + L(n),
        T("Open", "खोलें"),
        () => go(v + "-" + k)
      ]);
    });
  });

  a.push(
    [
      T("Edit my profile", "मेरी प्रोफ़ाइल बदलें"),
      "",
      () => {
        go("cofounder");
        setTimeout(openProfile, 50);
      }
    ],
    [
      T("Switch language", "भाषा बदलें"),
      "",
      () => $("#langBtn").click()
    ],
    [
      T("Switch theme", "थीम बदलें"),
      "",
      () => $("#themeBtn").click()
    ]
  );

  return a;
}

function openPal() {
  openLayer(`
    <div class="pal"
      role="dialog"
      aria-modal="true"
      aria-label="${T("Quick actions", "क्विक एक्शन")}">

      <input
        id="palq"
        placeholder="${esc(T("Type to jump anywhere", "कहीं भी जाने के लिए लिखें"))}"
        autocomplete="off">

      <div class="list" id="pall"></div>
    </div>
  `);

  const inp = $("#palq");

  inp.addEventListener("input", () => {
    palSel = 0;
    drawPal();
  });

  inp.addEventListener("keydown", e => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      palSel = Math.min(palItems.length - 1, palSel + 1);
      drawPal();
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      palSel = Math.max(0, palSel - 1);
      drawPal();
    } else if (e.key === "Enter") {
      e.preventDefault();
      runPal(palSel);
    }
  });

  palSel = 0;
  drawPal();
}

function drawPal() {
  const n = val("palq").trim().toLowerCase();

  palItems = palList().filter(x =>
    !n || x[0].toLowerCase().includes(n)
  );

  $("#pall").innerHTML = palItems.length
    ? palItems.map((x, i) => `
      <button
        class="pi"
        type="button"
        role="option"
        aria-selected="${i === palSel}"
        data-a="palrun"
        data-v="${i}">
        ${esc(x[0])}
        <span>${esc(x[1])}</span>
      </button>
    `).join("")
    : `<p class="muted" style="padding:14px">
        ${T("No match", "कुछ नहीं मिला")}
      </p>`;
}

function runPal(i) {
  const it = palItems[i];

  if (!it) return;

  closeLayer();
  it[2]();
}

/* ---------- Onboarding ---------- */

function obStep(n) {
  const dots = `
    <div class="stepdots">
      ${[0, 1, 2].map(i =>
        `<i class="${i <= n ? "on" : ""}"></i>`
      ).join("")}
    </div>
  `;

  if (n > 0 && n <= 2) {
    Object.assign(
      S.profile,
      n === 1
        ? { name: val("ob_name").trim() }
        : {
            type: val("ob_type").trim(),
            city: val("ob_city").trim()
          }
    );

    persist();
  }

  if (n === 0) {
    openModal(`
      ${dots}

      <h2>${T("Welcome to UdyamAI", "UdyamAI में स्वागत है")}</h2>

      <p class="muted" style="margin-bottom:10px">
        ${T(
          "Your AI co-founder for starting and running a small business. Takes a minute. No sign-up.",
          "छोटा कारोबार शुरू करने और चलाने के लिए आपका AI सह-संस्थापक। एक मिनट लगेगा। साइन-अप नहीं।"
        )}
      </p>

      <div class="acts" style="margin:0 0 14px">
        <button class="chip" type="button"
          aria-pressed="${S.lang === "en"}"
          data-a="oblang" data-v="en">English</button>

        <button class="chip" type="button"
          aria-pressed="${S.lang === "hi"}"
          data-a="oblang" data-v="hi">हिंदी</button>
      </div>

      ${fld(
        "ob_name",
        T("What should we call you?", "हम आपको क्या कहें?"),
        S.profile.name
      )}

      <div class="acts">
        <button class="btn" type="button"
          data-a="obnext" data-v="1">
          ${T("Next", "आगे")}
        </button>

        <button class="btn alt" type="button" data-a="obskip">
          ${T("Skip", "छोड़ें")}
        </button>
      </div>
    `);

  } else if (n === 1) {
    openModal(`
      ${dots}

      <h2>${T("Your business", "आपका कारोबार")}</h2>

      ${fld(
        "ob_type",
        T("What do you sell or plan to sell?", "आप क्या बेचती हैं या बेचना चाहती हैं?"),
        S.profile.type,
        { ph: T("e.g. homemade pickles", "जैसे घर का बना अचार") }
      )}

      ${fld(
        "ob_city",
        T("Town or city", "शहर या गाँव"),
        S.profile.city
      )}

      <div class="acts">
        <button class="btn" type="button"
          data-a="obnext" data-v="2">
          ${T("Next", "आगे")}
        </button>

        <button class="btn alt" type="button" data-a="obskip">
          ${T("Skip", "छोड़ें")}
        </button>
      </div>
    `);

  } else {
    openModal(`
      ${dots}

      <h2>${T("Where are you now?", "अभी आप कहाँ हैं?")}</h2>

      <div class="stages">
        <button type="button" data-a="obstage" data-v="idea">
          <b>${T("Just an idea", "सिर्फ़ विचार")}</b>
          ${T("Not started yet", "अभी शुरू नहीं किया")}
        </button>

        <button type="button" data-a="obstage" data-v="start">
          <b>${T("Starting out", "शुरुआत")}</b>
          ${T("First sales or setup", "पहली बिक्री या सेटअप")}
        </button>

        <button type="button" data-a="obstage" data-v="run">
          <b>${T("Running", "चल रहा है")}</b>
          ${T("Regular customers", "नियमित ग्राहक")}
        </button>

        <button type="button" data-a="obstage" data-v="grow">
          <b>${T("Growing", "बढ़ रहा है")}</b>
          ${T("Ready to expand", "बढ़ने को तैयार")}
        </button>
      </div>
    `);
  }
}

/* ---------- Hero Motion ---------- */

let orbRaf = 0;
let rotT = 0;
let orbStop = null;

function heroStop() {
  cancelAnimationFrame(orbRaf);
  clearInterval(rotT);

  if (orbStop) {
    orbStop();
    orbStop = null;
  }
}

// No scrambling or random character flicker.
function scrambleTo(el, text) {
  if (el) el.textContent = text;
}

function countUp() {
  $$("[data-count]").forEach(el => {
    const to = +el.dataset.count;

    if (reduceMotion() || !isFinite(to) || Math.abs(to) < 2) {
      return;
    }

    const t0 = performance.now();

    const step = t => {
      const k = Math.min(1, (t - t0) / 700);
      const e = 1 - Math.pow(1 - k, 3);

      el.textContent = inr(to * e);

      if (k < 1 && el.isConnected) {
        requestAnimationFrame(step);
      } else {
        el.textContent = inr(to);
      }
    };

    requestAnimationFrame(step);
  });
}

function heroStart() {
  heroStop();
  countUp();

  const rot = $("#rot");

  if (rot) {
    let i = 0;
    const set = WORDS[S.lang === "hi" ? 1 : 0];

    if (set && set.length > 1) {
      rot.textContent = set[0];

      if (!reduceMotion()) {
        rotT = setInterval(() => {
          i = (i + 1) % set.length;

          rot.style.opacity = "0";

          setTimeout(() => {
            if (!rot.isConnected) return;

            rot.textContent = set[i];
            rot.style.opacity = "1";
          }, 450);

        }, 2000);
      }
    }
  }

  const hero = $(".hero");

  if (hero) {
    const mv = e => {
      const r = hero.getBoundingClientRect();

      hero.style.setProperty("--mx", (e.clientX - r.left) + "px");
      hero.style.setProperty("--my", (e.clientY - r.top) + "px");

      px = (e.clientX - r.left) / r.width - 0.5;
      py = (e.clientY - r.top) / r.height - 0.5;
    };

    hero.addEventListener("pointermove", mv);
  }

  startOrb();
}
let px = 0;
let py = 0;

function startOrb() {
  const cv = $("#orb");

  if (!cv) return;

  const ctx = cv.getContext("2d");

  if (!ctx) return;

  let W = 0;
  let H = 0;
  let dpr = 1;

  const N = 380;
  const pts = [];

  for (let i = 0; i < N; i++) {
    const y = 1 - 2 * (i + 0.5) / N;
    const r = Math.sqrt(1 - y * y);
    const a = i * Math.PI * (3 - Math.sqrt(5));

    pts.push([
      Math.cos(a) * r,
      y,
      Math.sin(a) * r
    ]);
  }

  const links = [];

  for (let i = 0; i < N; i += 3) {
    for (let j = i + 1; j < N; j++) {
      const d =
        (pts[i][0] - pts[j][0]) ** 2 +
        (pts[i][1] - pts[j][1]) ** 2 +
        (pts[i][2] - pts[j][2]) ** 2;

      if (d < 0.06) {
        links.push([i, j]);
        break;
      }
    }
  }

  const size = () => {
    const r = cv.getBoundingClientRect();

    dpr = Math.min(2, devicePixelRatio || 1);
    W = r.width;
    H = r.height;

    cv.width = W * dpr;
    cv.height = H * dpr;

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  };

  size();

  const ro = new ResizeObserver(size);
  ro.observe(cv);

  orbStop = () => ro.disconnect();

  let t = 0;

  const proj = (p, ay, ax) => {
    let [x, y, z] = p;

    const c = Math.cos(ay);
    const s = Math.sin(ay);

    [x, z] = [x * c + z * s, -x * s + z * c];

    const c2 = Math.cos(ax);
    const s2 = Math.sin(ax);

    [y, z] = [y * c2 - z * s2, y * s2 + z * c2];

    return [x, y, z];
  };

  const frame = () => {
    t += reduceMotion() ? 0 : 0.006;

    const R = Math.min(W, H) * 0.36;
    const cx = W / 2;
    const cy = H / 2;
    const ay = t + px * 0.8;
    const ax = 0.35 + py * 0.5;

    ctx.clearRect(0, 0, W, H);

    const P = pts.map(p => proj(p, ay, ax));

    ctx.lineWidth = 1;

    for (const [i, j] of links) {
      const a = P[i];
      const b = P[j];

      if (a[2] < -0.2 && b[2] < -0.2) continue;

      ctx.strokeStyle =
        `rgba(120,140,255,${0.12 + 0.28 * ((a[2] + b[2]) / 2 + 1) / 2})`;

      ctx.beginPath();
      ctx.moveTo(cx + a[0] * R, cy + a[1] * R);
      ctx.lineTo(cx + b[0] * R, cy + b[1] * R);
      ctx.stroke();
    }

    for (const p of P) {
      const a = (p[2] + 1) / 2;

      ctx.fillStyle =
        `rgba(${200 + 55 * a | 0},${210 + 20 * a | 0},255,${0.15 + 0.8 * a})`;

      ctx.beginPath();
      ctx.arc(
        cx + p[0] * R,
        cy + p[1] * R,
        0.8 + 1.6 * a,
        0,
        7
      );
      ctx.fill();
    }

    [[1.3, 0.5, 0], [1.5, -0.9, 1.7]].forEach(([k, tilt, ph], ri) => {
      ctx.strokeStyle = "rgba(255,255,255,.22)";
      ctx.beginPath();

      for (let s = 0; s <= 64; s++) {
        const a = s / 64 * Math.PI * 2;

        const q = proj([
          Math.cos(a) * k,
          Math.sin(a) * k * Math.sin(tilt) * 0.4,
          Math.sin(a) * k * 0.9
        ], ay * 0.3 + ph, ax);

        const x = cx + q[0] * R;
        const y = cy + q[1] * R;

        s ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
      }

      ctx.stroke();

      const a = t * (ri ? -1.4 : 1.8) + ph;

      const q = proj([
        Math.cos(a) * k,
        Math.sin(a) * k * Math.sin(tilt) * 0.4,
        Math.sin(a) * k * 0.9
      ], ay * 0.3 + ph, ax);

      ctx.fillStyle = ri ? "#f0506a" : "#f0b44c";

      ctx.beginPath();
      ctx.arc(cx + q[0] * R, cy + q[1] * R, 4, 0, 7);
      ctx.fill();
    });

    orbRaf = requestAnimationFrame(frame);
  };

  frame();
}

/* ---------- Boot ---------- */

loadLocal();

if (!S.theme && !S.updated) {
  S.theme = "dark";
}

applyTheme();
route();
renderAccountControl();
restoreAuthSession({ initial: true });

// Another tab logged in or out, or the browser brought back a page from before a logout.
window.addEventListener("storage", event => {
  if (event.key === SESSION_CHANGED_KEY) restoreAuthSession().catch(() => {});
});
window.addEventListener("pageshow", event => {
  if (event.persisted) restoreAuthSession().catch(() => {});
});
"use strict";

/* =========================================================
   UdyamAI Core
   State, local storage, helpers, finance, charts and utilities.
   Independent application — no Claude runtime dependencies.
========================================================= */

/* ---------- Helpers ---------- */

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];

const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({
  "&": "&amp;",
  "<": "&lt;",
  ">": "&gt;",
  '"': "&quot;",
  "'": "&#39;"
}[c]));

const uid = () => Math.random().toString(36).slice(2, 9);

const inr = n => "₹" +
  (Math.round((+n || 0) * 100) / 100)
    .toLocaleString("en-IN", { maximumFractionDigits: 2 });

const today = () => {
  const d = new Date();
  return d.getFullYear() + "-" +
    String(d.getMonth() + 1).padStart(2, "0") + "-" +
    String(d.getDate()).padStart(2, "0");
};

const num = v => {
  const n = parseFloat(String(v ?? "").replace(/,/g, ""));
  return isFinite(n) ? n : 0;
};

const reduceMotion = () =>
  matchMedia("(prefers-reduced-motion: reduce)").matches;

function toast(m) {
  $$(".toast").forEach(t => t.remove());

  const t = document.createElement("div");
  t.className = "toast";
  t.setAttribute("role", "status");
  t.textContent = m;

  document.body.appendChild(t);
  setTimeout(() => t.remove(), 3200);
}

/* ---------- State ---------- */

const DEFAULT_CALC = () => ({
  name: "",
  units: "",
  rows: [{ n: "", c: "" }],
  labour: "",
  over: "",
  margin: "",
  fixed: "",
  example: false
});

const DEFAULT_PLAN_WORKSPACE = () => ({
  idea: {
    input: {}, outputInputs: {}, result: null, error: "",
    generation: { status: "idle", error: "" }
  },
  numbers: {
    input: {}, outputInputs: {}, calculations: null, result: null, error: "",
    generation: { status: "idle", error: "" }
  },
  businessPlan: {
    input: {}, outputInputs: {}, result: null, error: "",
    generation: { status: "idle", error: "" }
  },
  funding: {
    input: {},
    outputInputs: {},
    assessment: null,
    error: "",
    generation: { assessment: { status: "idle", error: "" } }
  },
  pitch: {
    input: {},
    outputInputs: {},
    concisePitch: null,
    error: "",
    generation: { concisePitch: { status: "idle", error: "" } }
  }
});

let S = {
  lang: "en",
  updated: 0,
  theme: "",
  onboarded: false,
  aiCount: 0,

  profile: {
    name: "",
    biz: "",
    type: "",
    city: "",
    stage: "",
    goal: "",
    phone: ""
  },

  saved: [],
  ledger: [],
  products: [],
  prices: [],
  orders: [],
  moves: [],
  checks: {},
  steps: [],
  plan: null,
  fullPlan: null,
  planWorkspace: DEFAULT_PLAN_WORKSPACE(),

  store: {
    desc: "",
    email: "",
    addr: "",
    logo: ""
  },

  calc: DEFAULT_CALC(),

  ue: {
    price: "",
    vc: "",
    fixed: "",
    units: "",
    cac: "",
    unitsPerCustomer: ""
  },

  startup: {
    availableBudget: "",
    equipment: "",
    tools: "",
    rawMaterials: "",
    packaging: "",
    registrations: "",
    rentDeposit: "",
    marketing: "",
    transport: "",
    technology: "",
    other: "",
    workingCapital: ""
  },

  production: {
    productName: "",
    rawMaterial: "",
    labour: "",
    packaging: "",
    transport: "",
    utilities: "",
    rentAllocation: "",
    otherOverhead: "",
    units: ""
  },

  selling: {
    costPerUnit: "",
    currentPrice: "",
    method: "markup",
    markup: "",
    targetMargin: ""
  },

  profitLoss: {
    unitsSold: "",
    sellingPrice: "",
    costPerUnit: "",
    rent: "",
    salaries: "",
    utilities: "",
    marketing: "",
    transport: "",
    other: ""
  },

  breakeven: {
    fixedCosts: "",
    sellingPrice: "",
    variableCost: ""
  },

  cashFlow: {
    openingCash: "",
    salesReceipts: "",
    otherIncome: "",
    ownerInvestment: "",
    loansReceived: "",
    rawMaterials: "",
    labour: "",
    rent: "",
    utilities: "",
    marketing: "",
    transport: "",
    loanRepayments: "",
    otherExpenses: "",
    months: []
  },

  scenarios: {
    plannedUnits: "",
    conservative: { units: "", price: "", costPerUnit: "", fixedCosts: "" },
    expected: { units: "", price: "", costPerUnit: "", fixedCosts: "" },
    optimistic: { units: "", price: "", costPerUnit: "", fixedCosts: "" }
  },

  calculatedResults: {},
  marketContext: { item: "", unit: "", state: "", district: "" },

  cfg: {
    cat: "",
    prem: "",
    pack: "",
    online: ""
  }
};

// Only these belong to the device. Everything else in S belongs to one founder.
const DEVICE_STATE_KEYS = ["lang", "updated", "theme", "onboarded", "aiCount"];
const PRIVATE_STATE_DEFAULTS = JSON.stringify(Object.fromEntries(
  Object.entries(S).filter(([key]) => !DEVICE_STATE_KEYS.includes(key))
));
const privateStateDefaults = () => JSON.parse(PRIVATE_STATE_DEFAULTS);

const authState = {
  status: "checking",
  user: null,
  error: null
};
let founderOnboarding = {
  status: "not_required",
  userId: null,
  businessId: "default",
  profile: null,
  missingFields: [],
  step: 0,
  draft: {},
  error: null
};
let guestUsageStatus = "checking";

// Whose private data is in S right now: an account ID, or null for a guest.
let sessionUserId = null;
// Changes whenever the founder changes, so late answers for the previous one are dropped.
let sessionEpoch = 0;
let sessionAbort = new AbortController();

function assertSession(epoch) {
  if (epoch === sessionEpoch) return;
  const error = new Error("The session changed before this request finished.");
  error.code = "session_changed";
  throw error;
}

const isSessionChange = error =>
  error?.code === "session_changed" || error?.name === "AbortError";

// For every request that carries or returns one founder's data.
async function sessionFetch(url, options = {}) {
  const epoch = sessionEpoch;
  const response = await fetch(url, { ...options, signal: sessionAbort.signal });
  assertSession(epoch);
  return response;
}

function cancelSessionRequests() {
  sessionEpoch += 1;
  sessionAbort.abort();
  sessionAbort = new AbortController();
}

function setAuthState(status, user = null, error = null) {
  authState.status = status;
  authState.user = status === "authenticated" ? user : null;
  authState.error = error;
  guestUsageStatus = status === "guest" || status === "checking"
    ? "checking"
    : "not_applicable";
}

const L = a => Array.isArray(a)
  ? (a[S.lang === "hi" ? 1 : 0] ?? a[0])
  : a;

/* ---------- Local Storage ---------- */

const KEY = "udyamai.v2";
const LEGACY_PLAN_WORKSPACE_KEY = "udyamai.plan-legacy.v1";
const DEVICE_LEGACY_KEY = "udyamai.device-legacy.v1";
const ACCOUNT_STATE_PREFIX = "udyamai.state.account.v1.";
const FINANCIAL_INPUT_ACCOUNT_PREFIX = "udyamai.finance-inputs.account.";
const ACCOUNT_STATE_KEYS = [
  "profile", "saved", "ledger", "products", "prices", "orders", "moves",
  "checks", "steps", "plan", "store", "calc", "marketContext", "cfg"
];
let deviceStateWritable = true;

let dbRef = null;
let saveTimer = 0;

function hasPlanWorkspaceContent(workspace) {
  if (!workspace || typeof workspace !== "object" || Array.isArray(workspace)) {
    return false;
  }
  return Object.values(workspace).some(state => {
    if (!state || typeof state !== "object" || Array.isArray(state)) return false;
    const hasInput = state.input &&
      typeof state.input === "object" &&
      Object.values(state.input).some(value =>
        value !== null && value !== undefined && String(value).trim() !== ""
      );
    const hasOutput = [
      state.result,
      state.calculations,
      state.assessment,
      state.concisePitch,
      state.detailedPitch
    ].some(value => value !== null && value !== undefined);
    return hasInput || hasOutput;
  });
}

function financialInputDefaults() {
  return {
    ue: { price: "", vc: "", fixed: "", units: "", cac: "", unitsPerCustomer: "" },
    startup: {
      availableBudget: "", equipment: "", tools: "", rawMaterials: "", packaging: "",
      registrations: "", rentDeposit: "", marketing: "", transport: "", technology: "",
      other: "", workingCapital: ""
    },
    production: {
      productName: "", rawMaterial: "", labour: "", packaging: "", transport: "",
      utilities: "", rentAllocation: "", otherOverhead: "", units: ""
    },
    selling: { costPerUnit: "", currentPrice: "", method: "markup", markup: "", targetMargin: "" },
    profitLoss: {
      unitsSold: "", sellingPrice: "", costPerUnit: "", rent: "", salaries: "",
      utilities: "", marketing: "", transport: "", other: ""
    },
    breakeven: { fixedCosts: "", sellingPrice: "", variableCost: "" },
    cashFlow: {
      openingCash: "", salesReceipts: "", otherIncome: "", ownerInvestment: "",
      loansReceived: "", rawMaterials: "", labour: "", rent: "", utilities: "",
      marketing: "", transport: "", loanRepayments: "", otherExpenses: "", months: []
    },
    scenarios: {
      plannedUnits: "",
      conservative: { units: "", price: "", costPerUnit: "", fixedCosts: "" },
      expected: { units: "", price: "", costPerUnit: "", fixedCosts: "" },
      optimistic: { units: "", price: "", costPerUnit: "", fixedCosts: "" }
    },
    calculatedResults: {}
  };
}

function financialInputStorageKey(userId) {
  return `${FINANCIAL_INPUT_ACCOUNT_PREFIX}${encodeURIComponent(userId)}.v1`;
}

const accountStateKey = userId => ACCOUNT_STATE_PREFIX + encodeURIComponent(userId);

function snapshotFinancialInputs(state = S) {
  return Object.fromEntries([
    "ue", "startup", "production", "selling", "profitLoss",
    "breakeven", "cashFlow", "scenarios", "calculatedResults"
  ].map(key => [key, state[key]]));
}

function applyFinancialInputs(state, snapshot) {
  const defaults = financialInputDefaults();
  for (const [key, value] of Object.entries(defaults)) {
    state[key] = key === "calculatedResults"
      ? (snapshot[key] && typeof snapshot[key] === "object" && !Array.isArray(snapshot[key])
        ? snapshot[key]
        : {})
      : Object.assign({}, value, snapshot[key] || {});
  }
  state.cashFlow.months = Array.isArray(state.cashFlow.months)
    ? state.cashFlow.months.filter(month => month && typeof month === "object")
    : [];
  state.scenarios = Object.assign(defaults.scenarios, state.scenarios);
  for (const name of ["conservative", "expected", "optimistic"]) {
    state.scenarios[name] = Object.assign(
      {}, defaults.scenarios[name], state.scenarios[name] || {}
    );
  }
}

function readStored(key) {
  const saved = JSON.parse(localStorage.getItem(key) || "null");
  return saved && typeof saved === "object" && !Array.isArray(saved) ? saved : null;
}

// Forgets everything that belongs to the current founder. Saved records are not touched.
function resetPrivateState() {
  clearTimeout(saveTimer);
  sessionUserId = null;
  Object.assign(S, privateStateDefaults());
}

function applyAccountState(saved) {
  const defaults = privateStateDefaults();
  for (const key of ACCOUNT_STATE_KEYS) {
    const value = saved[key];
    if (value === undefined || value === null) continue;
    if (Array.isArray(defaults[key])) {
      if (Array.isArray(value)) S[key] = value;
    } else if (defaults[key] === null) {
      S[key] = value;
    } else if (typeof value === "object" && !Array.isArray(value)) {
      S[key] = Object.assign({}, defaults[key], value);
    }
  }
}

// Loads what this browser keeps for one account. Guests never load or store any of it.
function loadAccountState(userId) {
  resetPrivateState();
  sessionUserId = userId;
  try {
    applyFinancialInputs(S, readStored(financialInputStorageKey(userId)) || financialInputDefaults());
    applyAccountState(readStored(accountStateKey(userId)) || {});
  } catch (error) {
    console.error("Could not load this account's data from the browser:", error);
  }
}

// Before accounts were separated, one browser record held the profile, shop, prices and
// checklist of whoever used it. Its owner is unknown, so it is set aside and never shown.
function setAsideSharedState(saved) {
  const defaults = privateStateDefaults();
  const shared = Object.fromEntries(Object.entries(saved).filter(([key, value]) =>
    key in defaults && JSON.stringify(value) !== JSON.stringify(defaults[key])
  ));
  if (Object.keys(shared).length && localStorage.getItem(DEVICE_LEGACY_KEY) === null) {
    localStorage.setItem(DEVICE_LEGACY_KEY, JSON.stringify(shared));
  }
}

function sharedShopData() {
  try {
    const shared = readStored(DEVICE_LEGACY_KEY) || {};
    const lists = ["products", "orders", "moves", "ledger", "prices"]
      .filter(key => Array.isArray(shared[key]) && shared[key].length);
    return lists.length ? Object.fromEntries(lists.map(key => [key, shared[key]])) : null;
  } catch (error) {
    console.error("Could not read the older shop data:", error);
    return null;
  }
}

// Only after a signed-in founder confirms that the older records are theirs.
function importSharedShopData() {
  const shared = sharedShopData();
  if (!shared || !sessionUserId) return false;
  for (const [key, records] of Object.entries(shared)) {
    const known = new Set(S[key].map(record => record.id).filter(Boolean));
    S[key] = S[key].concat(records.filter(record => record && !known.has(record.id)));
  }
  // Store the account copy first; the older copy goes only when that worked.
  localStorage.setItem(accountStateKey(sessionUserId), JSON.stringify(snapshotAccountState()));
  const rest = readStored(DEVICE_LEGACY_KEY);
  for (const key of Object.keys(shared)) delete rest[key];
  localStorage.setItem(DEVICE_LEGACY_KEY, JSON.stringify(rest));
  return true;
}

const snapshotAccountState = () =>
  Object.fromEntries(ACCOUNT_STATE_KEYS.map(key => [key, S[key]]));

function loadLocal() {
  try {
    const saved = readStored(KEY);
    if (!saved) return;
    for (const key of DEVICE_STATE_KEYS) {
      if (saved[key] !== undefined) S[key] = saved[key];
    }
    S.aiCount = Math.min(GUEST_AI_LIMIT, Math.max(0, parseInt(S.aiCount || 0, 10) || 0));

    deviceStateWritable = false;
    if (
      !localStorage.getItem(LEGACY_PLAN_WORKSPACE_KEY) &&
      hasPlanWorkspaceContent(saved.planWorkspace)
    ) {
      localStorage.setItem(
        LEGACY_PLAN_WORKSPACE_KEY,
        JSON.stringify(saved.planWorkspace)
      );
    }
    setAsideSharedState(saved);
    deviceStateWritable = true;
    // Rewrites the shared record with device settings only.
    void flush();
  } catch (error) {
    console.error("Could not load UdyamAI data:", error);
  }
}

function persist() {
  S.updated = Date.now();

  clearTimeout(saveTimer);
  saveTimer = setTimeout(flush, 400);
}

async function flush() {
  clearTimeout(saveTimer);
  try {
    if (sessionUserId) {
      localStorage.setItem(
        financialInputStorageKey(sessionUserId),
        JSON.stringify(snapshotFinancialInputs())
      );
      localStorage.setItem(
        accountStateKey(sessionUserId),
        JSON.stringify(snapshotAccountState())
      );
    }
    // Guest data stays in memory. If older data could not be set aside, do not overwrite it.
    if (deviceStateWritable) {
      localStorage.setItem(KEY, JSON.stringify(
        Object.fromEntries(DEVICE_STATE_KEYS.map(key => [key, S[key]]))
      ));
    }
  } catch (error) {
    console.error("Local save failed:", error);
    toast(L([
      "Could not save data on this device.",
      "इस डिवाइस पर डेटा सेव नहीं हो सका।"
    ]));
  }
}

function recordCalculatedResult(calculator, values) {
  S.calculatedResults = S.calculatedResults || {};
  if (!values || values.valid === false || values.ok === false) {
    delete S.calculatedResults[calculator];
    return;
  }
  S.calculatedResults[calculator] = {
    values,
    provenance: "Calculated",
    updatedAt: Date.now()
  };
}

async function connectDb() {
  dbRef = null;
  guestUsageStatus = authState.status === "guest"
    ? "checking"
    : "not_applicable";
  try {
    const response = await sessionFetch("http://127.0.0.1:8000/api/ai/usage", {
      credentials: "include"
    });
    if (!response.ok) {
      throw new Error("Could not retrieve guest AI usage.");
    }
    const usage = await response.json();
    if (
      authState.status === "guest" &&
      usage.authenticated === false &&
      usage.guest_limit_applies === true &&
      Number.isInteger(usage.guest_answers_used)
    ) {
      guestUsageStatus = "ready";
      S.aiCount = Math.min(
        GUEST_AI_LIMIT,
        Math.max(0, usage.guest_answers_used)
      );
      persist();
    } else if (authState.status === "guest") {
      guestUsageStatus = "error";
    }
  } catch (error) {
    if (isSessionChange(error)) return;
    if (authState.status === "guest") guestUsageStatus = "error";
    console.warn("Could not synchronize guest AI usage with the backend:", error);
  }

  paintSync();
  updGuest();
}

function paintSync() {
  const e = $("#syncNote");

  if (e) {
    e.textContent = sessionUserId
      ? L(["Saved on this device.", "इस डिवाइस पर सेव है।"])
      : L([
          "Guest mode: nothing you enter is saved.",
          "अतिथि मोड: आपकी भरी कोई जानकारी सेव नहीं होती।"
        ]);
  }
}

function applyTheme() {
  if (S.theme) {
    document.documentElement.setAttribute("data-theme", S.theme);
  } else {
    document.documentElement.removeAttribute("data-theme");
  }
}

/* ---------- Guest Limit ---------- */

const GUEST_AI_LIMIT = 20;

function guestLimited() {
  return authState.status === "guest" &&
    guestUsageStatus === "ready" &&
    (S.aiCount || 0) >= GUEST_AI_LIMIT;
}

function bumpGuestAnswer() {
  if (authState.status !== "guest" || guestUsageStatus !== "ready") return;

  const count = Math.min(GUEST_AI_LIMIT, (S.aiCount || 0) + 1);
  if (count === (S.aiCount || 0)) return;

  S.aiCount = count;
  persist();
  updGuest();
}

function guestPromptHTML() {
  if (
    authState.status !== "guest" ||
    guestUsageStatus !== "ready"
  ) return "";

  const left = Math.max(0, GUEST_AI_LIMIT - (S.aiCount || 0));

  if (left > 0) return "";

  return `<div class="guest-lock" role="alert">
    <b>${T("You have used all 20 free AI answers.", "आपके 20 मुफ़्त AI जवाब पूरे हो गए हैं।")}</b>
    <span>${T("Register or log in to continue your business journey.", "अपना कारोबार आगे बढ़ाने के लिए रजिस्टर करें या लॉग इन करें।")}</span>
    <button class="btn sm" type="button" data-a="account" data-v="register">${T("Register or log in","रजिस्टर करें या लॉग इन करें")}</button>
  </div>`;
}

function updGuest() {
  const g = $("#gn");
  if (!g) return;

  if (authState.status === "checking") {
    g.textContent = L([
      "Checking your session…",
      "आपका सत्र जाँचा जा रहा है…"
    ]);
    syncGuestPrompt();
    return;
  }

  if (authState.status === "error") {
    g.textContent = L([
      "Your session could not be checked. AI access will be verified by the server.",
      "आपका सत्र जाँचा नहीं जा सका। AI पहुँच की पुष्टि सर्वर करेगा।"
    ]);
    syncGuestPrompt();
    return;
  }

  if (authState.status === "authenticated") {
    g.textContent = L([
      "Account mode: guest answer limit does not apply.",
      "अकाउंट मोड: अतिथि जवाब सीमा लागू नहीं है।"
    ]);
    syncGuestPrompt();
    return;
  }

  if (guestUsageStatus === "checking") {
    g.textContent = L([
      "Checking guest AI usage…",
      "अतिथि AI उपयोग जाँचा जा रहा है…"
    ]);
    syncGuestPrompt();
    return;
  }

  if (guestUsageStatus === "error") {
    g.textContent = L([
      "Guest usage could not be checked. The server will verify access.",
      "अतिथि उपयोग की जाँच नहीं हो सकी। सर्वर पहुँच की पुष्टि करेगा।"
    ]);
    syncGuestPrompt();
    return;
  }

  const used = Math.min(GUEST_AI_LIMIT, S.aiCount || 0);
  const left = GUEST_AI_LIMIT - used;

  g.textContent = L([
    left > 0
      ? `Guest mode: ${left} of 20 free AI answers left.`
      : "Guest mode: 20 of 20 free AI answers used.",
    left > 0
      ? `अतिथि मोड: 20 में से ${left} मुफ़्त AI जवाब बचे हैं।`
      : "अतिथि मोड: 20 में से 20 मुफ़्त AI जवाब पूरे हुए।"
  ]);
  syncGuestPrompt();
}

function syncGuestPrompt() {
  const prompt = $("#guestPrompt");
  if (prompt) prompt.innerHTML = guestPromptHTML();
}

/* ---------- Icons ---------- */

const IC = {
  discover: '<path d="M4 11l8-7 8 7M6 10v10h12V10"/>',

  cofounder:
    '<path d="M21 12a8 8 0 0 1-11.5 7.2L4 20l1-4.5A8 8 0 1 1 21 12z"/>',

  plan:
    '<path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3z"/>',

  money:
    '<rect x="3" y="6" width="18" height="12" rx="2"/><circle cx="12" cy="12" r="2.5"/>',

  sell:
    '<path d="M4 9l1.5-5h13L20 9M4 9v11h16V9M4 9a2.7 2.7 0 0 0 5.3 0 2.7 2.7 0 0 0 5.4 0A2.7 2.7 0 0 0 20 9M10 20v-5h4v5"/>',

  support:
    '<path d="M3 21h18M5 21V10M19 21V10M9 21V10M15 21V10M2 10l10-6 10 6z"/>',

  mic:
    '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>',

  send:
    '<path d="M5 12h14M13 6l6 6-6 6"/>',

  speak:
    '<path d="M4 9v6h4l5 4V5L8 9zM16.5 8.5a5 5 0 0 1 0 7"/>',

  copy:
    '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',

  user:
    '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>'
};

const icon = n =>
  `<svg class="i" viewBox="0 0 24 24" aria-hidden="true">${IC[n] || ""}</svg>`;

const badge = k => `<span class="badge b-${k}">${esc(L({
  verified: ["Verified", "सत्यापित"],
  sourced: ["Sourced", "स्रोत सहित"],
  yours: ["Your data", "आपका डेटा"],
  quote: ["Quote", "कोटेशन"],
  estimate: ["Estimate", "अनुमान"]
}[k]))}</span>`;

/* ---------- Clipboard and File Downloads ---------- */

async function copy(text) {
  try {
    await navigator.clipboard.writeText(text);
    toast(L(["Copied", "कॉपी हो गया"]));
  } catch {
    toast(L([
      "Could not copy. Select the text and copy it.",
      "कॉपी नहीं हुआ। टेक्स्ट चुनकर कॉपी करें।"
    ]));
  }
}

async function saveFile(name, text, mime = "text/plain") {
  try {
    const blob = new Blob([text], { type: mime });
    const url = URL.createObjectURL(blob);

    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();

    setTimeout(() => URL.revokeObjectURL(url), 1000);

    toast(L(["File downloaded", "फ़ाइल डाउनलोड हुई"]));
  } catch (error) {
    console.error("Download failed:", error);
    copy(text);
  }
}

/* ---------- Finance Maths ---------- */

const roundMoney = (value) => {
  const n = Number(value);
  if (!Number.isFinite(n)) return 0;
  return Math.round((n + Number.EPSILON) * 100) / 100;
};

const finiteNonNegative = (value) => {
  const n = num(value);
  return Number.isFinite(n) ? Math.max(0, n) : 0;
};

const hasInput = value =>
  value !== undefined && value !== null && String(value).trim() !== "";

const negativeInputKeys = (input, keys) =>
  keys.filter(key => hasInput(input[key]) && num(input[key]) < 0);

function startupBudgetCalculator(input = {}) {
  const keys = [
    "equipment", "tools", "rawMaterials", "packaging", "registrations",
    "rentDeposit", "marketing", "transport", "technology", "other"
  ];
  if (![...keys, "workingCapital"].some(key => hasInput(input[key]))) {
    return { valid: false, error: "Enter at least one startup cost or working capital amount." };
  }
  if (negativeInputKeys(input, [...keys, "workingCapital", "availableBudget"]).length) {
    return { valid: false, error: "Startup amounts cannot be negative." };
  }
  const values = Object.fromEntries(keys.map(k => [k, finiteNonNegative(input[k])]));
  const availableBudget = finiteNonNegative(input.availableBudget);
  const workingCapital = finiteNonNegative(input.workingCapital);
  const oneTimeKeys = keys;
  const oneTimeCosts = oneTimeKeys.reduce((sum, k) => sum + values[k], 0);
  const initialInvestment = roundMoney(oneTimeCosts);
  const totalProjected = roundMoney(initialInvestment + workingCapital);

  return {
    valid: true,
    values,
    availableBudget,
    workingCapital: roundMoney(workingCapital),
    oneTimeCosts: roundMoney(oneTimeCosts),
    initialInvestment,
    totalProjected,
    remainingBudget: roundMoney(availableBudget - totalProjected),
    utilisationPercent: availableBudget > 0
      ? roundMoney(totalProjected / availableBudget * 100)
      : null,
    overBudget: totalProjected > availableBudget && availableBudget > 0
  };
}

function productionCostCalculator(input = {}) {
  if (negativeInputKeys(input, [
    "rawMaterial", "labour", "packaging", "transport",
    "utilities", "rentAllocation", "otherOverhead"
  ]).length) {
    return { valid: false, error: "Cost components cannot be negative." };
  }
  const rawMaterial = finiteNonNegative(input.rawMaterial);
  const labour = finiteNonNegative(input.labour);
  const packaging = finiteNonNegative(input.packaging);
  const transport = finiteNonNegative(input.transport);
  const utilities = finiteNonNegative(input.utilities);
  const rentAllocation = finiteNonNegative(input.rentAllocation);
  const otherOverhead = finiteNonNegative(input.otherOverhead);
  const units = num(input.units);

  if (![
    "rawMaterial", "labour", "packaging", "transport",
    "utilities", "rentAllocation", "otherOverhead"
  ].some(key => hasInput(input[key]))) {
    return { valid: false, error: "Enter at least one cost component." };
  }
  if (units <= 0) {
    return { valid: false, error: "Units produced must be greater than zero." };
  }

  const fixedCosts = roundMoney(rentAllocation);
  const variableCosts = roundMoney(rawMaterial + labour + packaging + transport + utilities + otherOverhead);
  const totalBatchCost = roundMoney(variableCosts + fixedCosts);

  return {
    valid: true,
    units,
    rawMaterial: roundMoney(rawMaterial),
    labour: roundMoney(labour),
    packaging: roundMoney(packaging),
    transport: roundMoney(transport),
    utilities: roundMoney(utilities),
    rentAllocation: fixedCosts,
    otherOverhead: roundMoney(otherOverhead),
    fixedCosts,
    variableCosts,
    totalBatchCost,
    costPerUnit: roundMoney(totalBatchCost / units)
  };
}

function sellingPriceCalculator(input = {}) {
  if (negativeInputKeys(input, [
    "costPerUnit", "currentPrice", "markup", "targetMargin"
  ]).length) {
    return { valid: false, error: "Prices and percentages cannot be negative." };
  }
  const costPerUnit = finiteNonNegative(input.costPerUnit);
  const method = input.method === "margin" ? "margin" : "markup";
  const markup = finiteNonNegative(input.markup);
  const targetMargin = finiteNonNegative(input.targetMargin);

  if (costPerUnit <= 0) {
    return { valid: false, error: "Cost per unit must be greater than zero." };
  }

  if (method === "markup") {
    if (!hasInput(input.markup)) {
      return { valid: false, error: "Enter a markup percentage." };
    }
    if (markup > 1000) return { valid: false, error: "Markup percentage is too large." };
    const sellingPrice = roundMoney(costPerUnit * (1 + markup / 100));
    const profit = roundMoney(sellingPrice - costPerUnit);
    const actualMarkup = sellingPrice > 0 ? roundMoney(profit / costPerUnit * 100) : 0;
    const margin = sellingPrice > 0 ? roundMoney(profit / sellingPrice * 100) : 0;
    return { valid: true, method, costPerUnit, sellingPrice, profitPerUnit: profit, markupPercent: actualMarkup, marginPercent: margin };
  }

  if (!hasInput(input.targetMargin)) {
    return { valid: false, error: "Enter a target margin percentage." };
  }
  if (targetMargin >= 100) {
    return { valid: false, error: "Target margin must be below 100%." };
  }

  const sellingPrice = roundMoney(costPerUnit / (1 - targetMargin / 100));
  const profit = roundMoney(sellingPrice - costPerUnit);
  return {
    valid: true,
    method,
    costPerUnit,
    sellingPrice,
    profitPerUnit: profit,
    markupPercent: costPerUnit > 0 ? roundMoney(profit / costPerUnit * 100) : 0,
    marginPercent: targetMargin
  };
}

function profitLossCalculator(input = {}) {
  const missing = ["unitsSold", "sellingPrice", "costPerUnit"]
    .filter(key => !hasInput(input[key]));
  if (missing.length) {
    return { valid: false, error: `Enter ${missing.join(", ")}.` };
  }
  if (negativeInputKeys(input, [
    "unitsSold", "sellingPrice", "costPerUnit",
    "rent", "salaries", "utilities", "marketing", "transport", "other"
  ]).length) {
    return { valid: false, error: "Sales, prices and expenses cannot be negative." };
  }
  const unitsSold = num(input.unitsSold);
  const sellingPrice = finiteNonNegative(input.sellingPrice);
  const costPerUnit = finiteNonNegative(input.costPerUnit);
  if (unitsSold < 0) return { valid: false, error: "Units sold cannot be negative." };

  const revenue = roundMoney(unitsSold * sellingPrice);
  const variableCosts = roundMoney(unitsSold * costPerUnit);
  const grossProfit = roundMoney(revenue - variableCosts);
  const operatingExpenses = roundMoney([
    "rent", "salaries", "utilities", "marketing", "transport", "other"
  ].reduce((sum, k) => sum + finiteNonNegative(input[k]), 0));
  const operatingProfit = roundMoney(grossProfit - operatingExpenses);

  return {
    valid: true,
    revenue,
    variableCosts,
    grossProfit,
    operatingExpenses,
    operatingProfit,
    profitMargin: revenue > 0 ? roundMoney(operatingProfit / revenue * 100) : null,
    loss: operatingProfit < 0
  };
}

function breakEvenCalculator(input = {}) {
  const missing = ["fixedCosts", "sellingPrice", "variableCost"]
    .filter(key => !hasInput(input[key]));
  if (missing.length) {
    return { valid: false, error: `Enter ${missing.join(", ")}.` };
  }
  if (negativeInputKeys(input, ["fixedCosts", "sellingPrice", "variableCost"]).length) {
    return { valid: false, error: "Costs and selling price cannot be negative." };
  }
  const fixedCosts = finiteNonNegative(input.fixedCosts);
  const sellingPrice = finiteNonNegative(input.sellingPrice);
  const variableCost = finiteNonNegative(input.variableCost);

  if (sellingPrice <= 0) return { valid: false, error: "Selling price must be greater than zero." };
  if (variableCost < 0) return { valid: false, error: "Variable cost cannot be negative." };

  const contributionPerUnit = roundMoney(sellingPrice - variableCost);
  if (contributionPerUnit <= 0) {
    return { valid: false, error: "Contribution per unit must be greater than zero." };
  }

  const units = Math.ceil(fixedCosts / contributionPerUnit);
  return {
    valid: true,
    fixedCosts: roundMoney(fixedCosts),
    sellingPrice: roundMoney(sellingPrice),
    variableCost: roundMoney(variableCost),
    contributionPerUnit,
    contributionMargin: roundMoney(contributionPerUnit / sellingPrice * 100),
    breakEvenUnits: units,
    breakEvenRevenue: roundMoney(units * sellingPrice)
  };
}

function cashFlowCalculator(input = {}) {
  if (!hasInput(input.openingCash)) {
    return { valid: false, error: "Enter opening cash." };
  }
  const inflowKeys = ["salesReceipts", "otherIncome", "ownerInvestment", "loansReceived"];
  const outflowKeys = ["rawMaterials", "labour", "rent", "utilities", "marketing", "transport", "loanRepayments", "otherExpenses"];
  const hasMonthlyFlow = [...inflowKeys, ...outflowKeys]
    .some(key => hasInput(input[key]));
  const hasProjectedFlow = (Array.isArray(input.months) ? input.months : []).some(month =>
    [...inflowKeys, ...outflowKeys].some(key =>
      hasInput(month?.inflows?.[key]) || hasInput(month?.outflows?.[key])
    )
  );
  if (!hasMonthlyFlow && !hasProjectedFlow) {
    return { valid: false, error: "Enter at least one cash inflow or outflow." };
  }
  const cashKeys = [
    "salesReceipts", "otherIncome", "ownerInvestment", "loansReceived",
    "rawMaterials", "labour", "rent", "utilities", "marketing", "transport",
    "loanRepayments", "otherExpenses"
  ];
  const hasNegativeCashInput = negativeInputKeys(input, ["openingCash", ...cashKeys]).length > 0 ||
    (Array.isArray(input.months) && input.months.some(month =>
      [...cashKeys].some(key =>
        hasInput(month?.inflows?.[key]) && num(month.inflows[key]) < 0 ||
        hasInput(month?.outflows?.[key]) && num(month.outflows[key]) < 0
      )
    ));
  if (hasNegativeCashInput) {
    return { valid: false, error: "Cash amounts cannot be negative." };
  }
  const openingCash = finiteNonNegative(input.openingCash);
  const totalInflows = roundMoney(inflowKeys.reduce((sum, k) => sum + finiteNonNegative(input[k]), 0));
  const totalOutflows = roundMoney(outflowKeys.reduce((sum, k) => sum + finiteNonNegative(input[k]), 0));
  const netCashFlow = roundMoney(totalInflows - totalOutflows);
  const closingCash = roundMoney(openingCash + netCashFlow);
  let runningCash = closingCash;
  const projection = [{
    month: "Month 1",
    openingCash: roundMoney(openingCash),
    totalInflows,
    totalOutflows,
    netCashFlow,
    closingCash
  }];
  const projectionInflows = ["salesReceipts", "otherIncome", "ownerInvestment", "loansReceived"];
  const projectionOutflows = ["rawMaterials", "labour", "rent", "utilities", "marketing", "transport", "loanRepayments", "otherExpenses"];
  (Array.isArray(input.months) ? input.months : []).forEach((source, index) => {
    const month = source && typeof source === "object" ? source : {};
    const inflows = month?.inflows || {};
    const outflows = month?.outflows || {};
    const monthInflows = roundMoney(projectionInflows.reduce(
      (sum, key) => sum + finiteNonNegative(inflows[key]), 0
    ));
    const monthOutflows = roundMoney(projectionOutflows.reduce(
      (sum, key) => sum + finiteNonNegative(outflows[key]), 0
    ));
    const monthOpening = runningCash;
    const monthNet = roundMoney(monthInflows - monthOutflows);
    runningCash = roundMoney(monthOpening + monthNet);
    projection.push({
      month: month.month || `Month ${index + 2}`,
      openingCash: monthOpening,
      totalInflows: monthInflows,
      totalOutflows: monthOutflows,
      netCashFlow: monthNet,
      closingCash: runningCash
    });
  });

  return {
    valid: true,
    openingCash: roundMoney(openingCash),
    totalInflows,
    totalOutflows,
    netCashFlow,
    closingCash,
    deficit: closingCash < 0,
    surplus: closingCash >= openingCash,
    projection: projection.length > 1 ? projection : []
  };
}

const paid = e => e.paid !== false;

function calcOut(c = S.calc) {
  const rows = Array.isArray(c.rows) ? c.rows : [];

  const mat = rows.reduce((a, r) => a + num(r.c), 0);
  const units = Math.max(1, num(c.units));

  const batch = mat + num(c.labour) + num(c.over);
  const uc = batch / units;

  const mg = Math.min(90, Math.max(0, num(c.margin)));
  const price = uc / (1 - mg / 100);
  const pr = price - uc;

  return {
    batch,
    uc,
    price,
    pr,
    be: pr > 0 ? Math.ceil(num(c.fixed) / pr) : 0,
    has: batch > 0
  };
}

function unitEconomics(o) {
  const missing = ["price", "vc", "fixed", "units"]
    .filter(key => !hasInput(o[key]));
  if (missing.length) {
    return {
      ok: false,
      cm: 0,
      margin: 0,
      beQ: null,
      beQAfterCac: null,
      beR: null,
      rev: 0,
      profit: 0,
      profitAfterCac: 0,
      error: `Enter ${missing.join(", ")}.`
    };
  }
  if (negativeInputKeys(o, [
    "price", "vc", "fixed", "units", "cac", "unitsPerCustomer"
  ]).length) {
    return {
      ok: false,
      cm: 0,
      margin: 0,
      beQ: null,
      beQAfterCac: null,
      beR: null,
      rev: 0,
      profit: 0,
      profitAfterCac: 0,
      error: "Prices, costs and sales amounts cannot be negative."
    };
  }
  if (hasInput(o.cac) && !hasInput(o.unitsPerCustomer)) {
    return {
      ok: false,
      cm: 0,
      margin: 0,
      beQ: null,
      beQAfterCac: null,
      beR: null,
      rev: 0,
      profit: 0,
      profitAfterCac: 0,
      error: "Enter units purchased per customer when providing CAC."
    };
  }
  const price = num(o.price);
  const vc = num(o.vc);
  const fixed = num(o.fixed);
  const units = num(o.units);
  const cacProvided = hasInput(o.cac);
  const cac = num(o.cac);
  const unitsPerCustomer = o.unitsPerCustomer === "" ||
    o.unitsPerCustomer == null
    ? 1
    : num(o.unitsPerCustomer);

  if (price <= 0 || unitsPerCustomer <= 0) {
    return {
      ok: false, cm: price - vc, margin: 0, beQ: null,
      beQAfterCac: null, beR: null, rev: 0, profit: 0,
      profitAfterCac: 0,
      error: unitsPerCustomer <= 0
        ? "Units purchased per customer must be greater than zero."
        : "Selling price must be greater than zero."
    };
  }

  const cm = price - vc;
  const margin = cm / price * 100;
  const cacPerUnit = cac / unitsPerCustomer;
  const profitAfterCac = cm - cacPerUnit;
  const beQ = cm > 0 ? Math.ceil(fixed / cm) : null;
  const beQAfterCac = profitAfterCac > 0
    ? Math.ceil(fixed / profitAfterCac)
    : null;
  const customerCount = units / unitsPerCustomer;

  return {
    ok: true,
    cm,
    margin,
    cac,
    cacProvided,
    cacPerUnit,
    unitsPerCustomer,
    profitAfterCac,
    beQ,
    beQAfterCac,
    beR: beQ != null ? beQ * price : null,
    rev: price * units,
    profit: cm * units - cac * customerCount - fixed
  };
}

function scenarioCalculator(input = S.scenarios) {
  const names = ["conservative", "expected", "optimistic"];
  const required = ["units", "price", "costPerUnit", "fixedCosts"];
  const missing = [];
  const negative = [];
  for (const name of names) {
    const scenario = input?.[name] || {};
    for (const field of required) {
      if (!hasInput(scenario[field])) missing.push(`${name} ${field}`);
      else if (num(scenario[field]) < 0) negative.push(`${name} ${field}`);
    }
  }
  if (missing.length) {
    return {
      valid: false,
      error: "Complete units, selling price, variable cost and operating expenses for each scenario.",
      missing
    };
  }
  if (negative.length) {
    return { valid: false, error: "Scenario amounts cannot be negative.", invalid: negative };
  }

  return {
    valid: true,
    scenarios: names.map(name => {
      const scenario = input[name];
      const units = num(scenario.units);
      const price = num(scenario.price);
      const costPerUnit = num(scenario.costPerUnit);
      const fixedCosts = num(scenario.fixedCosts);
      const revenue = roundMoney(units * price);
      const contribution = roundMoney(units * (price - costPerUnit));
      const profit = roundMoney(contribution - fixedCosts);
      return {
        scenario: name,
        units,
        price,
        costPerUnit,
        fixedCosts,
        revenue,
        contribution,
        profit,
        breakEvenUnits: price > costPerUnit
          ? Math.ceil(fixedCosts / (price - costPerUnit))
          : null
      };
    })
  };
}

function monthSeries() {
  const now = new Date();
  const arr = [];

  for (let i = 5; i >= 0; i--) {
    const d = new Date(now.getFullYear(), now.getMonth() - i, 1);

    arr.push({
      k: d.getFullYear() + "-" +
        String(d.getMonth() + 1).padStart(2, "0"),
      lab: d.toLocaleString("en-IN", { month: "short" }),
      in: 0,
      out: 0
    });
  }

  S.ledger.filter(paid).forEach(e => {
    const m = arr.find(x => x.k === e.date.slice(0, 7));
    if (m) m[e.type] += e.amt;
  });

  return arr;
}

function cashTotals() {
  const sum = f =>
    S.ledger.filter(f).reduce((a, e) => a + e.amt, 0);

  return {
    in: sum(e => paid(e) && e.type === "in"),
    out: sum(e => paid(e) && e.type === "out"),
    rec: sum(e => !paid(e) && e.type === "in"),
    pay: sum(e => !paid(e) && e.type === "out")
  };
}

/* ---------- Inventory and Orders ---------- */

function stockMove(pid, d, reason) {
  const p = S.products.find(x => x.id === pid);
  if (!p) return 0;

  const before = p.stock;
  p.stock = Math.max(0, p.stock + d);

  const real = p.stock - before;

  if (real) {
    S.moves.unshift({
      id: uid(),
      pid,
      name: p.name,
      d: real,
      reason,
      date: today()
    });
  }

  S.moves = S.moves.slice(0, 80);
  return real;
}

function setOrderStatus(o, st) {
  const was = o.status;
  o.status = st;

  const p = S.products.find(x => x.id === o.pid);

  if (st === "cancelled" && was !== "cancelled" && o.logged) {
    S.ledger.push({
      id: uid(),
      date: today(),
      type: "out",
      desc: `Refund: ${o.cust} · ${o.pname}`,
      amt: o.qty * o.price,
      cat: "Sales",
      paid: true
    });

    o.logged = false;
  }

  if (p && st === "cancelled" && was !== "cancelled") {
    stockMove(
      p.id,
      o.qty,
      L(["Order cancelled", "ऑर्डर रद्द"])
    );
  }

  if (p && was === "cancelled" && st !== "cancelled") {
    stockMove(
      p.id,
      -o.qty,
      L(["Order reinstated", "ऑर्डर फिर चालू"])
    );
  }
}

function setOrderPay(o, v) {
  o.pay = v;

  if (v === "paid" && !o.logged) {
    S.ledger.push({
      id: uid(),
      date: today(),
      type: "in",
      desc: `Order: ${o.cust} · ${o.pname}`,
      amt: o.qty * o.price,
      cat: "Sales",
      paid: true
    });

    o.logged = true;
  }
}

function govUrl(u) {
  try {
    const x = new URL(String(u || ""));

    return x.protocol === "https:" &&
      /(^|\.)(gov\.in|nic\.in)$/.test(x.hostname);
  } catch {
    return false;
  }
}

/* ---------- Compliance Rules ---------- */

function complianceItems(c) {
  const it = [];

  const add = (id, n, why, who, link, next) =>
    it.push({ id, n, why, who, link, next });

  add(
    "r1",
    ["Business bank account", "बिज़नेस बैंक खाता"],
    [
      "Keeps business and personal money apart and is asked for by almost every lender, scheme and marketplace.",
      "कारोबार और निजी पैसे को अलग रखता है और लगभग हर ऋणदाता, योजना और मार्केटप्लेस इसे माँगता है।"
    ],
    ["Every business.", "हर कारोबार।"],
    null,
    [
      "Ask your bank about a current or business savings account.",
      "अपने बैंक से चालू या बिज़नेस बचत खाते के बारे में पूछें।"
    ]
  );

  add(
    "r2",
    ["Udyam Registration", "उद्यम रजिस्ट्रेशन"],
    [
      "Gives your enterprise an official MSME identity that many schemes and lenders ask for. It is voluntary.",
      "आपके उद्यम को MSME पहचान देता है जिसे कई योजनाएँ और ऋणदाता माँगते हैं। यह स्वैच्छिक है।"
    ],
    [
      "Any micro, small or medium enterprise that wants MSME benefits.",
      "कोई भी MSME जो MSME लाभ चाहता है।"
    ],
    "https://udyamregistration.gov.in",
    [
      "Register free on the official portal.",
      "सरकारी पोर्टल पर मुफ़्त रजिस्टर करें।"
    ]
  );

  add(
    "k_gst",
    ["GST registration", "GST रजिस्ट्रेशन"],
    [
      "May be required depending on turnover, what you supply, your state and whether you sell across states or online.",
      "आपके टर्नओवर, आपूर्ति, राज्य और अंतर्राज्यीय या ऑनलाइन बिक्री के आधार पर ज़रूरी हो सकता है।"
    ],
    [
      "Businesses above the applicable limit, and some who must register regardless. Not everyone.",
      "लागू सीमा से ऊपर के कारोबार, और कुछ जिन्हें हर हाल में करना होता है। सभी नहीं।"
    ],
    "https://www.gst.gov.in",
    [
      "Use the GST page here, then confirm on the portal.",
      "यहाँ GST पेज इस्तेमाल करें, फिर पोर्टल पर पुष्टि करें।"
    ]
  );

  if (c.cat === "food" || c.cat === "agri") {
    add(
      "k_fssai",
      ["FSSAI registration or licence", "FSSAI रजिस्ट्रेशन या लाइसेंस"],
      [
        "Food businesses need registration or a licence depending on size and activity.",
        "खाद्य कारोबार को आकार और गतिविधि के अनुसार रजिस्ट्रेशन या लाइसेंस चाहिए।"
      ],
      [
        "Anyone making, packing, storing or selling food.",
        "खाना बनाने, पैक करने, रखने या बेचने वाले।"
      ],
      "https://foscos.fssai.gov.in",
      [
        "Check which category fits your turnover on FoSCoS.",
        "FoSCoS पर देखें आपके टर्नओवर पर कौन सी श्रेणी लागू है।"
      ]
    );
  }

  if (c.cat === "beauty") {
    add(
      "k_cosm",
      ["Cosmetics manufacturing licence", "कॉस्मेटिक निर्माण लाइसेंस"],
      [
        "Making cosmetics is regulated under the drugs and cosmetics rules and may need a licence from the state licensing authority.",
        "कॉस्मेटिक बनाना ड्रग्स और कॉस्मेटिक नियमों के अंतर्गत है और राज्य लाइसेंसिंग प्राधिकरण से लाइसेंस चाहिए हो सकता है।"
      ],
      [
        "Those who manufacture, not only resell.",
        "जो निर्माण करते हैं, सिर्फ़ दोबारा बेचने वाले नहीं।"
      ],
      "https://cdsco.gov.in",
      [
        "Ask your state drugs control office what applies to your product.",
        "अपने राज्य के औषधि नियंत्रण कार्यालय से पूछें कि आपके उत्पाद पर क्या लागू है।"
      ]
    );
  }

  if (c.pack === "yes" && c.cat !== "service") {
    add(
      "k_lm",
      [
        "Packaged goods labelling (Legal Metrology)",
        "पैकेज्ड सामान की लेबलिंग (वैध माप-विज्ञान)"
      ],
      [
        "Pre-packed goods usually must carry declarations such as net quantity, price and maker details.",
        "पहले से पैक सामान पर आमतौर पर शुद्ध मात्रा, कीमत और निर्माता की जानकारी लिखनी होती है।"
      ],
      [
        "Sellers of packaged commodities.",
        "पैकेज्ड सामान के विक्रेता।"
      ],
      "https://consumeraffairs.gov.in",
      [
        "Check the packaged commodity rules before printing labels.",
        "लेबल छपवाने से पहले पैकेज्ड कमोडिटी नियम देखें।"
      ]
    );
  }

  if (c.prem === "yes") {
    add(
      "k_shop",
      [
        "Shops and Establishments registration",
        "दुकान एवं प्रतिष्ठान रजिस्ट्रेशन"
      ],
      [
        "Most states ask commercial premises to register. Rules and limits differ by state.",
        "अधिकतर राज्य व्यावसायिक परिसर के रजिस्ट्रेशन माँगते हैं। नियम और सीमाएँ राज्य के अनुसार अलग हैं।"
      ],
      [
        "Businesses operating from a shop, office or workshop.",
        "दुकान, दफ़्तर या कार्यशाला से चलने वाले कारोबार।"
      ],
      null,
      [
        "Search your state labour department's portal.",
        "अपने राज्य के श्रम विभाग का पोर्टल देखें।"
      ]
    );

    add(
      "k_trade",
      ["Local trade licence", "स्थानीय ट्रेड लाइसेंस"],
      [
        "Municipal bodies and panchayats may ask for a licence for certain trades or premises.",
        "नगर निकाय और पंचायत कुछ व्यवसायों या परिसरों के लिए लाइसेंस माँग सकते हैं।"
      ],
      [
        "Depends on the trade and your local body.",
        "व्यवसाय और आपके स्थानीय निकाय पर निर्भर।"
      ],
      null,
      [
        "Ask your municipal office or gram panchayat.",
        "अपने नगर निगम कार्यालय या ग्राम पंचायत से पूछें।"
      ]
    );
  }

  if (c.cat === "handicraft" || c.cat === "textile") {
    add(
      "k_art",
      ["Artisan or weaver identity card", "कारीगर या बुनकर पहचान पत्र"],
      [
        "Government programmes for artisans and weavers often start with an identity card or enrolment.",
        "कारीगरों और बुनकरों की सरकारी योजनाएँ अक्सर पहचान पत्र या नामांकन से शुरू होती हैं।"
      ],
      [
        "Craftspeople and handloom weavers.",
        "शिल्पकार और हथकरघा बुनकर।"
      ],
      "https://handicrafts.nic.in",
      [
        "Ask the Development Commissioner (Handicrafts) or handloom office in your district.",
        "अपने ज़िले में हस्तशिल्प विकास आयुक्त या हथकरघा कार्यालय से पूछें।"
      ]
    );
  }

  if (c.cat === "agri") {
    add(
      "k_agri",
      ["Agricultural marketing rules", "कृषि विपणन नियम"],
      [
        "Selling through mandis may need licences, and rules vary by state. Selling your own produce is often treated differently.",
        "मंडी में बेचने के लिए लाइसेंस लग सकते हैं और नियम राज्य के अनुसार अलग हैं। अपनी उपज बेचने पर अक्सर अलग नियम होते हैं।"
      ],
      [
        "Traders and some producers selling through regulated markets.",
        "विनियमित बाज़ारों में बेचने वाले व्यापारी और कुछ उत्पादक।"
      ],
      "https://enam.gov.in",
      [
        "Check your state agricultural marketing board and e-NAM.",
        "अपने राज्य के कृषि विपणन बोर्ड और e-NAM को देखें।"
      ]
    );
  }

  if (c.online === "yes") {
    add(
      "k_ecom",
      [
        "Online marketplace seller onboarding",
        "ऑनलाइन मार्केटप्लेस विक्रेता पंजीकरण"
      ],
      [
        "Marketplaces usually ask for PAN, a bank account and GST details or an exemption declaration, plus category approvals.",
        "मार्केटप्लेस आमतौर पर PAN, बैंक खाता और GST विवरण या छूट घोषणा, और श्रेणी अनुमोदन माँगते हैं।"
      ],
      [
        "Anyone selling through a platform.",
        "प्लेटफ़ॉर्म से बेचने वाले।"
      ],
      null,
      [
        "Read the seller onboarding page of the platform you choose.",
        "जो प्लेटफ़ॉर्म चुनें उसका विक्रेता पंजीकरण पेज पढ़ें।"
      ]
    );
  }

  return it;
}

function complianceProgress() {
  const it = complianceItems(S.cfg);

  return {
    done: it.filter(i => S.checks[i.id]).length,
    total: it.length
  };
}

/* ---------- Business Health and Next Steps ---------- */

function health() {
  const p = S.profile;
  const cp = complianceProgress();

  const parts = [
    [p.name, p.biz, p.type, p.city, p.goal].filter(Boolean).length / 5,
    Math.min(1, S.ledger.length / 5),
    Math.min(1, S.products.length / 2),
    cp.total ? cp.done / cp.total : 0,
    Math.min(1, S.prices.length / 3)
  ];

  return Math.round(parts.reduce((a, b) => a + b, 0) / 5 * 100);
}

function nextStep() {
  const p = S.profile;

  if (!(p.biz || p.type)) {
    return {
      go: "cofounder",
      t: ["Tell us about your business", "अपने कारोबार के बारे में बताएँ"],
      d: ["Two minutes. Every answer gets sharper.", "दो मिनट। हर जवाब ज़्यादा सटीक होगा।"]
    };
  }

  if (!S.products.length) {
    return {
      go: "money-price",
      t: ["Price your first product", "अपना पहला प्रोडक्ट प्राइस करें"],
      d: ["Find a price that earns a profit.", "ऐसी कीमत निकालें जिसमें मुनाफ़ा हो।"]
    };
  }

  if (!S.ledger.length) {
    return {
      go: "money-cash",
      t: ["Add your first sale or expense", "पहली बिक्री या ख़र्च जोड़ें"],
      d: ["Start your cash book today.", "आज ही कैश बुक शुरू करें।"]
    };
  }

  if (!S.checks.r2) {
    return {
      go: "support-checklist",
      t: ["Register on Udyam", "उद्यम पर रजिस्टर करें"],
      d: ["Free, online, and opens doors to schemes.", "मुफ़्त, ऑनलाइन, और योजनाओं का रास्ता।"]
    };
  }

  if (S.prices.length < 3) {
    return {
      go: "money-market",
      t: ["Compare 3 supplier quotes", "3 सप्लायर के भाव की तुलना करें"],
      d: ["Small savings on materials add up.", "कच्चे माल पर छोटी बचत भी जुड़ती है।"]
    };
  }

  return {
    go: "cofounder",
    t: ["Ask for a growth plan", "ग्रोथ प्लान माँगें"],
    d: ["Your basics are in place.", "आपकी बुनियाद तैयार है।"]
  };
}

function readyItems() {
  const p = S.profile;

  const months = new Set(
    S.ledger.filter(paid).map(e => e.date.slice(0, 7))
  ).size;

  const priced = S.products.filter(x =>
    x.cost > 0 &&
    x.price > 0 &&
    (x.price - x.cost) / x.price >= 0.15
  ).length;

  return [
    [
      ["Business profile filled in", "कारोबार प्रोफ़ाइल भरी है"],
      [p.name, p.biz, p.type, p.city].filter(Boolean).length >= 3,
      ["Add your name, business, what you sell and place in Co-founder.", "Co-founder में नाम, कारोबार, उत्पाद और जगह भरें।"]
    ],
    [
      ["Cash book covers 3 or more months", "कैश बुक में 3+ महीने"],
      months >= 3,
      ["Lenders like steady records. Add entries each week.", "ऋणदाता नियमित रिकॉर्ड देखना चाहते हैं। हर हफ़्ते एंट्री जोड़ें।"]
    ],
    [
      ["A product priced with at least 15% margin", "कम से कम 15% मुनाफ़े वाला प्रोडक्ट"],
      priced >= 1,
      ["Price a product in Money and add it to your shop.", "Money में कीमत निकालकर दुकान में जोड़ें।"]
    ],
    [
      ["Business bank account", "बिज़नेस बैंक खाता"],
      !!S.checks.r1,
      ["Tick it in the Support checklist once done.", "पूरा होने पर Support चेकलिस्ट में टिक करें।"]
    ],
    [
      ["Udyam registration", "उद्यम रजिस्ट्रेशन"],
      !!S.checks.r2,
      ["Free and online. See Support.", "मुफ़्त और ऑनलाइन। Support देखें।"]
    ],
    [
      ["Some sales recorded", "कुछ बिक्री दर्ज है"],
      S.orders.length > 0 || S.ledger.some(e => e.type === "in"),
      ["Record orders or income so you can show traction.", "ऑर्डर या आय दर्ज करें ताकि प्रगति दिखा सकें।"]
    ],
    [
      ["A business plan drafted", "बिज़नेस प्लान का मसौदा"],
      !!(S.plan || S.fullPlan),
      ["Generate one in Plan.", "Plan में बनाएँ।"]
    ]
  ];
}

/* ---------- Charts and Visuals ---------- */

function ring(p, size = 72, col = "var(--teal)") {
  const r = size / 2 - 7;
  const c = 2 * Math.PI * r;
  const h = size / 2;

  const value = Math.min(100, Math.max(0, p));

  return `<svg width="${size}" height="${size}" viewBox="0 0 ${size} ${size}" role="img" aria-label="${Math.round(value)}%" style="flex:none">
    <circle cx="${h}" cy="${h}" r="${r}" fill="none" stroke="var(--line)" stroke-width="7"/>
    <circle cx="${h}" cy="${h}" r="${r}" fill="none" stroke="${col}" stroke-width="7" stroke-linecap="round" stroke-dasharray="${c.toFixed(1)}" stroke-dashoffset="${(c * (1 - value / 100)).toFixed(1)}" transform="rotate(-90 ${h} ${h})"/>
    <text x="50%" y="50%" text-anchor="middle" dominant-baseline="central" font-family="Bricolage Grotesque,sans-serif" font-weight="800" font-size="${(size / 3.2).toFixed(0)}" fill="var(--ink)">${Math.round(value)}</text>
  </svg>`;
}

function spark(v, w = 130, h = 36) {
  if (!v || v.length < 2) return "";

  const mn = Math.min(...v);
  const mx = Math.max(...v);
  const rg = mx - mn || 1;

  const pts = v.map((x, i) =>
    [
      (i / (v.length - 1)) * (w - 8) + 4,
      h - 5 - ((x - mn) / rg) * (h - 10)
    ]
  ).map(p => p.map(n => n.toFixed(1)).join(","));

  const last = pts[pts.length - 1].split(",");

  return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" role="img" aria-label="trend">
    <polygon points="4,${h} ${pts.join(" ")} ${w - 4},${h}" fill="var(--teal)" opacity=".14"/>
    <polyline points="${pts.join(" ")}" fill="none" stroke="var(--teal)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>
    <circle cx="${last[0]}" cy="${last[1]}" r="3.5" fill="var(--teal)"/>
  </svg>`;
}

function radar(items) {
  items = (items || []).slice(0, 7);
  if (items.length < 3) return "";

  const cx = 120, cy = 100, R = 58, n = items.length;
  const val = { high: 1, medium: 0.66, low: 0.33 };

  const pt = (i, f) => {
    const a = -Math.PI / 2 + i * 2 * Math.PI / n;
    return [
      cx + Math.cos(a) * R * f,
      cy + Math.sin(a) * R * f
    ];
  };

  const poly = f => items.map((_, i) =>
    pt(i, f).map(x => x.toFixed(1)).join(",")
  ).join(" ");

  const data = items.map((x, i) =>
    pt(i, val[x.rating] || 0.5).map(x => x.toFixed(1)).join(",")
  ).join(" ");

  const lab = items.map((x, i) => {
    const [px, py] = pt(i, 1.3);
    const c = Math.cos(-Math.PI / 2 + i * 2 * Math.PI / n);

    return `<text x="${px.toFixed(1)}" y="${py.toFixed(1)}" font-size="10" fill="var(--muted)" text-anchor="${c > 0.3 ? "start" : c < -0.3 ? "end" : "middle"}" dominant-baseline="central">${esc(String(x.area).slice(0, 14))}</text>`;
  }).join("");

  return `<svg viewBox="0 0 240 200" width="100%" role="img" aria-label="feasibility">
    ${[0.33, 0.66, 1].map(f =>
      `<polygon points="${poly(f)}" fill="none" stroke="var(--line)"/>`
    ).join("")}
    ${items.map((_, i) => {
      const p = pt(i, 1);
      return `<line x1="${cx}" y1="${cy}" x2="${p[0].toFixed(1)}" y2="${p[1].toFixed(1)}" stroke="var(--line)"/>`;
    }).join("")}
    <polygon points="${data}" fill="var(--accent)" fill-opacity=".25" stroke="var(--accent)" stroke-width="2" stroke-linejoin="round"/>
    ${lab}
  </svg>`;
}

function chartSVG() {
  const a = monthSeries();
  const mx = Math.max(1, ...a.flatMap(x => [x.in, x.out]));

  const W = 420, H = 190, pad = 34, bw = (W - pad) / a.length;
  const y = v => H - 26 - (v / mx) * (H - 48);

  let g = [0, 0.5, 1].map(f =>
    `<line x1="${pad}" x2="${W}" y1="${y(mx * f)}" y2="${y(mx * f)}" stroke="var(--line)"/>
     <text x="${pad - 5}" y="${y(mx * f) + 4}" text-anchor="end" font-size="10" fill="var(--muted)">${mx * f >= 1000 ? Math.round(mx * f / 1000) + "k" : Math.round(mx * f)}</text>`
  ).join("");

  a.forEach((x, i) => {
    const cx = pad + i * bw + bw / 2;

    g += `<rect x="${cx - 14}" y="${y(x.in)}" width="13" height="${H - 26 - y(x.in)}" rx="3" fill="var(--teal)"/>
      <rect x="${cx + 1}" y="${y(x.out)}" width="13" height="${H - 26 - y(x.out)}" rx="3" fill="var(--accent)"/>
      <text x="${cx}" y="${H - 8}" text-anchor="middle" font-size="11" fill="var(--muted)">${esc(x.lab)}</text>`;
  });

  return `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="${esc(L([
    "Money in and out, last 6 months",
    "पिछले 6 महीने आया और गया पैसा"
  ]))}">${g}</svg>`;
}

/* ---------- Product Artwork ---------- */

function rng(seed) {
  let s = seed * 9301 + 49297;

  return () => {
    s = (s * 9301 + 49297) % 233280;
    return s / 233280;
  };
}

function coverSVG(seed, h) {
  const [bg, fg] = PAL[seed % PAL.length];
  const r = rng(seed + 3);

  let sh = "";

  for (let i = 0; i < 7; i++) {
    const x = r() * 100;
    const y = r() * h;
    const s = 12 + r() * 34;
    const k = Math.floor(r() * 3);
    const op = (0.18 + r() * 0.5).toFixed(2);

    if (k === 0) {
      sh += `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${s.toFixed(1)}" fill="${fg}" opacity="${op}"/>`;
    } else if (k === 1) {
      sh += `<rect x="${(x - s / 2).toFixed(1)}" y="${(y - s / 2).toFixed(1)}" width="${s.toFixed(1)}" height="${(s * 1.3).toFixed(1)}" rx="${(s / 4).toFixed(1)}" fill="${fg}" opacity="${op}" transform="rotate(${Math.floor(r() * 60 - 30)} ${x.toFixed(1)} ${y.toFixed(1)})"/>`;
    } else {
      sh += `<path d="M${(x - s).toFixed(1)} ${(y + s / 2).toFixed(1)}a${s.toFixed(1)} ${s.toFixed(1)} 0 0 1 ${(s * 2).toFixed(1)} 0z" fill="${fg}" opacity="${op}"/>`;
    }
  }

  const gid = "g" + seed + "_" + h;

  return `<svg viewBox="0 0 100 ${h}" preserveAspectRatio="xMidYMid slice" role="img" aria-hidden="true">
    <defs>
      <linearGradient id="${gid}" x1="0" y1="0" x2="1" y2="1">
        <stop offset="0" stop-color="#fff" stop-opacity=".55"/>
        <stop offset="1" stop-color="${fg}" stop-opacity=".35"/>
      </linearGradient>
    </defs>
    <rect width="100" height="${h}" fill="${bg}"/>
    <rect width="100" height="${h}" fill="url(#${gid})"/>
    ${sh}
  </svg>`;
}

/* ---------- AI Text Helpers ---------- */

function md(s) {
  const h = esc(s).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");

  const out = [];
  let ul = false;
  let para = [];

  const flush = () => {
    if (para.length) {
      out.push("<p>" + para.join("<br>") + "</p>");
      para = [];
    }
  };

  for (const ln of h.split("\n")) {
    const m = ln.match(/^\s*(?:[-*•]|\d+\.)\s+(.*)/);

    if (m) {
      flush();

      if (!ul) {
        out.push("<ul>");
        ul = true;
      }

      out.push("<li>" + m[1] + "</li>");
    } else {
      if (ul) {
        out.push("</ul>");
        ul = false;
      }

      if (ln.trim()) {
        para.push(ln);
      } else {
        flush();
      }
    }
  }

  flush();

  if (ul) out.push("</ul>");

  return out.join("").replace(
    /\[(Verified|Your data|Estimate)\]/g,
    (_, k) => badge(
      k === "Verified"
        ? "verified"
        : k === "Your data"
          ? "yours"
          : "estimate"
    )
  );
}
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const viewsSource = fs.readFileSync(
  path.join(__dirname, "../frontend/js/views.js"),
  "utf8"
);
const mainSource = fs.readFileSync(
  path.join(__dirname, "../frontend/js/main.js"),
  "utf8"
);

function extract(source, start, end) {
  const startAt = source.indexOf(start);
  const endAt = source.indexOf(end, startAt);
  assert.notEqual(startAt, -1, `missing marker: ${start}`);
  assert.notEqual(endAt, -1, `missing marker: ${end}`);
  return source.slice(startAt, endAt);
}

function dashboardContext(authStatus = "authenticated") {
  const types = [
    "startupBudget", "productCosting", "sellingPrice", "profitLoss",
    "unitEconomics", "breakEven", "cashFlow", "scenarios"
  ];
  const states = Object.create(null);
  for (const type of types) {
    states[type] = { status: "ready", items: [] };
  }
  return {
    authState: { status: authStatus, user: authStatus === "authenticated"
      ? { id: "founder-1" } : null },
    dashboardLoading: false,
    dashboardFilter: "all",
    dashboardDateFilter: "all",
    DASHBOARD_CALCULATOR_TYPES: types,
    CALCULATOR_HISTORY_TITLES: {
      startupBudget: ["Startup Budget", "शुरुआती बजट"],
      productCosting: ["Product Costing", "उत्पादन लागत"],
      sellingPrice: ["Selling Price", "बिक्री मूल्य"],
      profitLoss: ["Profit & Loss", "लाभ-हानि"],
      unitEconomics: ["Unit Economics", "प्रति इकाई"],
      breakEven: ["Break-even", "ब्रेक-ईवन"],
      cashFlow: ["Cash Flow", "नकद प्रवाह"],
      scenarios: ["Scenario Analysis", "परिदृश्य"]
    },
    S: { lang: "en" },
    T: (en, hi) => en,
    L: value => value,
    esc: value => String(value ?? "").replace(/[&<>"']/g, char => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    })[char]),
    calculationHistoryState: type => states[type],
    dashboardRecords: () => [],
    formatCalculationHistoryDate: () => "1 Jan 2026",
    askCofounder: () => {}
  };
}

test("dashboard rejects guest access and does not expose account history", () => {
  const context = dashboardContext("guest");
  const view = vm.runInNewContext(
    `${viewsSource}\n({ vFinancialDashboard })`,
    context
  );
  const markup = view.vFinancialDashboard();
  assert.match(markup, /available only to signed-in founders/);
  assert.doesNotMatch(markup, /dashboard-stats/);
});

test("dashboard distinguishes projections from actual revenue and supports empty state", () => {
  const context = dashboardContext("authenticated");
  context.dashboardLoading = false;
  const view = vm.runInNewContext(
    `${viewsSource}\n({ vFinancialDashboard })`,
    context
  );
  const markup = view.vFinancialDashboard();
  assert.match(markup, /Saved projections and calculations only/);
  assert.doesNotMatch(markup, /Actual revenue/);
  assert.match(markup, /No saved calculation records yet/);
  assert.match(markup, /Financial history/);
});

test("dashboard opens existing record through the existing calculation history modal action", () => {
  const context = dashboardContext("authenticated");
  context.dashboardRecords = () => [{
    type: "unitEconomics",
    item: {
      id: "unit-1",
      created_at: "2026-01-01T10:00:00Z",
      inputs: { price: "100" },
      results: { valid: true }
    }
  }];
  context.calculationHistoryState("unitEconomics").items = [
    context.dashboardRecords()[0].item
  ];
  context.formatCalculationHistoryDate = () => "1 Jan 2026";
  const view = vm.runInNewContext(
    `${viewsSource}\n({ vFinancialDashboard })`,
    context
  );
  const markup = view.vFinancialDashboard();
  assert.match(markup, /data-a="calcHistoryOpen"/);
  assert.match(markup, /data-history-type="unitEconomics"/);
});

test("dashboard filter actions update in-memory filters and AI insight routes to Co-Founder", () => {
  const actSource = extract(
    mainSource,
    "const ACT = {",
    "\n};\n\n/* ---------- Click Events ---------- */"
  ) + "\n};";
  let asked = "";
  const context = {
    dashboardFilter: "all",
    dashboardDateFilter: "all",
    render() {},
    askCofounder(text) { asked = text; },
    T: (en, hi) => en
  };
  const act = vm.runInNewContext(`${actSource}\nACT`, context);
  act.dashboardFilter({ dataset: { v: "cashFlow" } });
  act.dashboardDateFilter({ dataset: { v: "30" } });
  act.dashboardInsights({ dataset: { v: "cashFlow: saved projection" } });
  assert.equal(context.dashboardFilter, "cashFlow");
  assert.equal(context.dashboardDateFilter, "30");
  assert.match(asked, /saved calculation records as projections/);
});

test("dashboard history loads once per visit instead of rerendering in a loop", async () => {
  const loaderSource = extract(
    mainSource,
    "async function loadFinancialDashboard() {",
    "\nfunction dashboardRecords()"
  );
  let historyLoads = 0;
  let renderCalls = 0;
  const context = {
    sessionEpoch: 0,
    authState: { status: "authenticated", user: { id: "founder-1" } },
    dashboardLoading: false,
    dashboardLoadedOwner: null,
    view: "money",
    tab: "dashboard",
    DASHBOARD_CALCULATOR_TYPES: ["startupBudget", "cashFlow"],
    syncCalculationHistoryOwner: () => "account:founder-1",
    loadCalculationHistory: async () => { historyLoads += 1; }
  };
  const loadDashboard = vm.runInNewContext(
    `${loaderSource}\nloadFinancialDashboard`,
    context
  );
  context.render = () => {
    renderCalls += 1;
    void loadDashboard();
  };

  await loadDashboard();
  await loadDashboard();

  assert.equal(historyLoads, 2);
  assert.equal(renderCalls, 1);
  assert.equal(context.dashboardLoadedOwner, "account:founder-1");
});

test("leaving the Money Dashboard invalidates its visit cache", () => {
  const routeSource = extract(
    mainSource,
    "function route() {",
    "\nlet pendingAsk = \"\";"
  );
  const context = {
    parseHash: () => ({ v: "sell", t: "products" }),
    view: "money",
    tab: "dashboard",
    dashboardLoadedOwner: "account:founder-1",
    closeLayer() {},
    render() {},
    window: { scrollTo() {} },
    location: { hash: "#sell-products" },
    pendingAsk: "",
    ask() {}
  };
  vm.runInNewContext(`${routeSource}\nroute()`, context);

  assert.equal(context.view, "sell");
  assert.equal(context.dashboardLoadedOwner, null);
});

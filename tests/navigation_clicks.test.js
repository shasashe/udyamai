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
const stylesSource = fs.readFileSync(
  path.join(__dirname, "../frontend/css/style.css"),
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

test("primary navigation links dispatch the explicit route action", () => {
  const nav = { innerHTML: "" };
  const context = {
    NAV_VIEWS: ["discover", "cofounder", "plan", "money", "sell", "support"],
    view: "discover",
    NAME: Object.fromEntries(
      ["discover", "cofounder", "plan", "money", "sell", "support"]
        .map(value => [value, [value, value]])
    ),
    L: value => value,
    esc: value => value,
    icon: () => "",
    $: selector => selector === "#nav" ? nav : { placeholder: "", textContent: "" },
    document: { documentElement: {}, title: "" },
    S: { lang: "en" },
    T: value => value
  };
  vm.runInNewContext(
    `${extract(viewsSource, "function paintNav(){", "\nfunction render(")}\npaintNav()`,
    context
  );

  assert.match(nav.innerHTML, /href="#sell" data-a="go" data-v="sell"/);
  assert.match(nav.innerHTML, /href="#support" data-a="go" data-v="support"/);
});

test("navigation and section tabs route through their click actions", () => {
  const actionsSource = extract(
    mainSource,
    "const ACT = {",
    "\n};\n\n/* ---------- Click Events ---------- */"
  ) + "\n};";
  const paths = [];
  let onboardingDraftCaptured = false;
  let layerClosed = false;
  const context = {
    go: value => paths.push(value),
    view: "money",
    captureOnboardingStep: form => {
      onboardingDraftCaptured = Boolean(form);
    },
    closeLayer: () => { layerClosed = true; },
    $: selector => selector === "#founderOnboardingForm" ? {} : null
  };
  const actions = vm.runInNewContext(`${actionsSource}\nACT`, context);

  actions.go({ dataset: { v: "sell" } });
  actions.go({ dataset: { v: "support" } });
  actions.tab({ dataset: { v: "startup" } });
  actions.onboardingmoney();
  actions.onboardingcontinue();

  assert.deepEqual(paths, ["sell", "support", "money-startup", "money-startup"]);
  assert.equal(onboardingDraftCaptured, true);
  assert.equal(layerClosed, true);
});

test("Money tabs and dashboard explanation route independently", () => {
  const actionsSource = extract(
    mainSource,
    "const ACT = {",
    "\n};\n\n/* ---------- Click Events ---------- */"
  ) + "\n};";
  const paths = [];
  const context = {
    go: value => paths.push(value),
    view: "money",
    T: value => value,
    askCofounder: prompt => paths.push(`explain:${prompt}`)
  };
  const actions = vm.runInNewContext(`${actionsSource}\nACT`, context);
  const mainViews = ["cofounder", "discover", "plan", "sell", "support"];
  const moneyTabs = [
    "dashboard", "startup", "price", "sellprice", "profit",
    "numbers", "breakeven", "cash", "scenarios"
  ];

  for (const destination of mainViews) {
    actions.go({ dataset: { v: destination } });
  }
  for (const destination of moneyTabs) {
    actions.tab({ dataset: { v: destination } });
  }
  actions.dashboardInsights({ dataset: { v: "saved-records" } });

  assert.deepEqual(paths.slice(0, mainViews.length), mainViews);
  assert.deepEqual(
    paths.slice(mainViews.length, mainViews.length + moneyTabs.length),
    moneyTabs.map(destination => `money-${destination}`)
  );
  assert.match(paths.at(-1), /^explain:Please explain these saved calculation records/);
  assert.match(paths.at(-1), /saved-records/);
});

test("profile overlay layers navigation and Money actions above its backdrop", () => {
  assert.match(
    stylesSource,
    /body:has\(#founderOnboardingDialog\)\s+\.rail\s*\{z-index:52\}/
  );
  assert.match(
    stylesSource,
    /body:has\(#founderOnboardingDialog\)\s+#view \.ph,\s*body:has\(#founderOnboardingDialog\)\s+#view \.dashboard\{position:relative;z-index:51\}/
  );
  assert.match(stylesSource, /\.ov\{[^}]*z-index:50/);
});

test("pending onboarding does not redirect routes away from requested sections", () => {
  const routeSource = extract(
    mainSource,
    "function route() {",
    "\nlet pendingAsk = \"\";"
  );
  const calls = { closed: 0, rendered: 0, forced: 0, onboarding: 0 };
  const routes = {
    discover: { v: "discover", t: "" },
    cofounder: { v: "cofounder", t: "" },
    plan: { v: "plan", t: "" },
    money: { v: "money", t: "startup" },
    sell: { v: "sell", t: "" },
    support: { v: "support", t: "" }
  };
  let requestedRoute = routes.discover;
  const context = {
    parseHash: () => requestedRoute,
    onboardingRequired: () => true,
    forceOnboardingRoute: () => { calls.forced += 1; },
    showFounderOnboarding: () => { calls.onboarding += 1; },
    view: "discover",
    tab: "",
    closeLayer: () => { calls.closed += 1; },
    render: () => { calls.rendered += 1; },
    window: { scrollTo: () => {} },
    location: { hash: "#discover" }
  };
  vm.runInNewContext(`${routeSource}\nlet pendingAsk = \"\";\nroute()`, context);

  for (const [name, route] of Object.entries(routes)) {
    requestedRoute = route;
    context.route();
    assert.equal(context.view, route.v, `${name} route should remain accessible`);
    assert.equal(context.tab, route.t);
  }
  assert.equal(calls.closed, Object.keys(routes).length + 1);
  assert.equal(calls.rendered, Object.keys(routes).length + 1);
  assert.equal(calls.forced, 0);
  assert.equal(calls.onboarding, 0);
});

test("delegated navigation clicks remain active while onboarding is incomplete", () => {
  const clickSource = extract(
    mainSource,
    'document.addEventListener("click", e => {',
    "\n});\n\n/* ---------- Keyboard Events ---------- */"
  ) + "\n});";
  let listener;
  const actions = [];
  let onboardingPrompts = 0;
  const context = {
    onboardingRequired: () => true,
    showFounderOnboarding: () => { onboardingPrompts += 1; },
    ACT: {
      tab: element => actions.push(`tab:${element.dataset.v}`),
      go: element => actions.push(`go:${element.dataset.v}`)
    },
    document: { addEventListener: (_type, callback) => { listener = callback; } }
  };
  vm.runInNewContext(clickSource, context);

  const dispatch = element => {
    let prevented = false;
    listener({
      target: { closest: () => element },
      preventDefault: () => { prevented = true; },
      stopPropagation: () => {}
    });
    return prevented;
  };
  const tab = {
    tagName: "BUTTON",
    dataset: { a: "tab", v: "startup" }
  };
  const moneyLink = {
    tagName: "A",
    dataset: { a: "go", v: "money" }
  };
  const sellLink = {
    tagName: "A",
    dataset: { a: "go", v: "sell" }
  };

  assert.equal(dispatch(tab), false);
  assert.equal(dispatch(moneyLink), true);
  assert.equal(dispatch(sellLink), true);
  assert.deepEqual(actions, ["tab:startup", "go:money", "go:sell"]);
  assert.equal(onboardingPrompts, 0);
});

test("delegated clicks prevent native anchor navigation and execute the route action", () => {
  const clickSource = extract(
    mainSource,
    'document.addEventListener("click", e => {',
    "\n});\n\n/* ---------- Keyboard Events ---------- */"
  ) + "\n});";
  let listener;
  let routed = "";
  const anchor = {
    tagName: "A",
    dataset: { a: "go", v: "sell" },
    closest: () => null
  };
  const context = {
    document: { addEventListener: (_type, callback) => { listener = callback; } },
    onboardingRequired: () => false,
    ACT: { go: element => { routed = element.dataset.v; } }
  };
  vm.runInNewContext(clickSource, context);

  let prevented = false;
  let stopped = false;
  listener({
    target: { closest: () => anchor },
    preventDefault: () => { prevented = true; },
    stopPropagation: () => { stopped = true; }
  });

  assert.equal(routed, "sell");
  assert.equal(prevented, true);
  assert.equal(stopped, true);
});

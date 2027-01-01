"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const root = path.join(__dirname, "..");
const mainSource = fs.readFileSync(
  path.join(root, "frontend/js/main.js"),
  "utf8"
);
const coreSource = fs.readFileSync(
  path.join(root, "frontend/js/core.js"),
  "utf8"
);
const viewsSource = fs.readFileSync(
  path.join(root, "frontend/js/views.js"),
  "utf8"
);

function defaultWorkspace() {
  return {
    idea: { input: {}, outputInputs: {}, result: null, error: "" },
    numbers: { input: {}, outputInputs: {}, calculations: null, result: null, error: "" },
    businessPlan: { input: {}, outputInputs: {}, result: null, error: "" },
    funding: {
      input: {}, outputInputs: {}, assessment: null, error: ""
    },
    pitch: { input: {}, outputInputs: {}, concisePitch: null, error: "" }
  };
}

function extract(source, start, end) {
  const startAt = source.indexOf(start);
  const endAt = source.indexOf(end, startAt);
  assert.notEqual(startAt, -1, `missing source marker: ${start}`);
  assert.notEqual(endAt, -1, `missing source marker: ${end}`);
  return source.slice(startAt, endAt);
}

const historySource = extract(
  mainSource, "const PLAN_FUNDING_ACTIONS =", "\nasync function loadPlanHistory()"
);

test("Saved Plans list identifies workflow/date and exposes open/delete actions", () => {
  let hasLegacy = false;
  const context = {
    L: values => values[0],
    esc: value => String(value ?? "").replace(/[&<>"']/g, char => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    })[char]),
    S: { lang: "en", planWorkspace: { idea: { result: { summary: "Open" } } } },
    planHistorySyncBusy: null,
    planHistoryItems: [{
      id: "saved-1",
      workflow: "idea",
      action: "assessment",
      inputs: { idea: "<Handmade soap>" },
      state: {},
      created_at: "2026-03-01T10:00:00+00:00"
    }],
    planHistoryClosed: {}, planHistoryStatus: "ready",
    planHistoryHasMore: false,
    planHistoryLoadingMore: false,
    PLAN_BUSY: { idea: false, numbers: false, businessPlan: false, funding: false, pitch: false },
    planHistoryLegacyImporting: false,
    legacyPlanAvailable: () => hasLegacy,
    currentPlanHistoryOwner: () => "account:founder-1"
  };
  const views = vm.runInNewContext(
    `${historySource}\n${viewsSource}\n({ planHistoryMarkup, wfManageActions })`,
    context
  );
  const markup = views.planHistoryMarkup();
  assert.match(markup, /Saved Plans/);
  assert.match(markup, /Test Idea/);
  assert.match(markup, /Open/);
  assert.match(markup, /Delete/);
  assert.match(markup, /&lt;Handmade soap&gt;/);
  assert.doesNotMatch(markup, /<Handmade soap>/);
  for (const workflow of ["idea", "numbers", "businessPlan", "funding", "pitch"]) {
    assert.match(views.wfManageActions(workflow), /data-a="planClear"/);
    assert.match(views.wfManageActions(workflow), new RegExp(`data-v="${workflow}"`));
    assert.doesNotMatch(views.wfManageActions(workflow), /planClose|Close/);
  }
  hasLegacy = true;
  assert.match(views.planHistoryMarkup(), /Import older Plan data/);
  assert.match(views.planHistoryMarkup(), /only if it belongs to you/);
});

test("legacy Plan detection ignores empty state and preserves populated work for explicit import", () => {
  const source = extract(
    coreSource,
    "function hasPlanWorkspaceContent(workspace)",
    "\nfunction financialInputDefaults()"
  );
  const detect = vm.runInNewContext(`${source}\nhasPlanWorkspaceContent`);
  assert.equal(detect(defaultWorkspace()), false);
  assert.equal(detect({
    idea: { input: { idea: "Saved draft" }, result: null }
  }), true);
  assert.equal(detect({
    businessPlan: { input: {}, result: { sections: [] } }
  }), true);
});

test("opening a saved Plan restores only its workflow and output state", () => {
  const source = extract(
    mainSource,
    "const PLAN_FUNDING_ACTIONS =",
    "\nasync function loadPlanHistory()"
  );
  const context = {
    S: { planWorkspace: defaultWorkspace(), fullPlan: null },
    DEFAULT_PLAN_WORKSPACE: defaultWorkspace,
    persist() {}
  };
  const record = {
    id: "record-42",
    workflow: "funding",
    action: "assessment",
    inputs: { idea: "Local catering", budget: "15000" },
    state: {
      assessment: { summary: "More customer validation is needed." },
      concisePitch: { sections: [{ h: "Intro", body: "Founder-provided idea." }] },
      outputInputs: { assessment: { idea: "Local catering" } },
      generation: {
        assessment: { status: "completed", error: "" },
        concisePitch: { status: "failed", error: "Malformed response" }
      },
      persistenceStatus: "local_recovery"
    }
  };
  const open = vm.runInNewContext(`${source}\napplyPlanHistoryItem`, context);
  open(record, "assessment");
  assert.equal(context.S.planWorkspace.funding.input.idea, "Local catering");
  assert.equal(context.S.planWorkspace.funding.assessment.summary,
    "More customer validation is needed.");
  assert.equal(context.S.planWorkspace.funding.recordIds.assessment, "record-42");
  assert.equal(context.S.planWorkspace.pitch.concisePitch, null);
  assert.equal(context.S.planWorkspace.funding.generation.assessment.status, "completed");
  assert.equal(context.S.planWorkspace.funding.generation.concisePitch, undefined);
  assert.equal(context.S.planWorkspace.funding.persistence.assessment, "local_recovery");
  open(record, "concisePitch");
  assert.equal(context.S.planWorkspace.pitch.generation.concisePitch.status, "failed");
  assert.equal(context.S.planWorkspace.funding.assessment.summary, "More customer validation is needed.");
  assert.deepEqual(context.S.planWorkspace.idea.input, {});
});

test("local Plan recovery is bound to the current owner and record", () => {
  const recoverySource = extract(
    mainSource,
    "function planRecoveryKey(owner, recordId)",
    "\nfunction validPlanHistoryItem(item)"
  );
  const values = new Map();
  const storage = {
    getItem(key) { return values.get(key) || null; },
    setItem(key, value) { values.set(key, value); },
    removeItem(key) { values.delete(key); }
  };
  const helpers = vm.runInNewContext(
    `${recoverySource}\n({ writePlanRecovery, readPlanRecovery, clearPlanRecovery })`,
    {
      PLAN_RECOVERY_PREFIX: "udyamai.plan-recovery.v1:",
      localStorage: storage,
      console
    }
  );
  const owner = "account:founder-1";
  const item = {
    id: "recovery-1",
    workflow: "idea",
    inputs: { idea: "Homemade pickle" },
    state: {},
    created_at: "2026-03-01T10:00:00+00:00"
  };
  const recoveredState = {
    result: { recommendation: "investigate_before_investing" },
    generation: { status: "completed", error: "" }
  };
  helpers.writePlanRecovery(item, owner, recoveredState);
  const recovered = helpers.readPlanRecovery(item, owner);
  assert.equal(recovered.localRecovery, true);
  assert.equal(recovered.state.persistenceStatus, "local_recovery");
  assert.equal(recovered.state.result.recommendation, "investigate_before_investing");

  const otherOwner = helpers.readPlanRecovery(item, "account:founder-2");
  assert.equal(otherOwner.localRecovery, undefined);
  assert.equal(otherOwner.state.result, undefined);
  helpers.clearPlanRecovery(item, owner);
  assert.equal(helpers.readPlanRecovery(item, owner).localRecovery, undefined);
});

test("Funding readiness and Pitch are separate pages with one generate button each", () => {
  const context = planPage(defaultWorkspace(), resultRecords());
  const { page, ACT } = context.page;
  const buttons = text => [...text.matchAll(/data-a="planWorkflow" data-v="(\w+)" data-action="(\w+)"/g)]
    .map(match => `${match[1]}.${match[2]}`);
  assert.deepEqual(buttons(page("funding")), ["funding.assessment"]);
  assert.deepEqual(buttons(page("pitch")), ["pitch.concisePitch"]);
  for (const record of resultRecords()) ACT.planHistoryOpen({ dataset: { v: record.id, action: record.action } });
  assert.match(page("funding"), /SHOWN-assessment/);
  assert.doesNotMatch(page("funding"), /SHOWN-concise|pitch/i);
  assert.match(page("pitch"), /SHOWN-concise/);
  assert.doesNotMatch(page("pitch"), /SHOWN-assessment/);
  for (const name of ["idea", "numbers", "write", "funding", "pitch"]) {
    assert.doesNotMatch(page(name), /presentation|detailedPitch/i);
  }
});

test("the Plan navigation has five sections in order", () => {
  const data = fs.readFileSync(path.join(root, "frontend/js/data.js"), "utf8");
  const tabs = vm.runInNewContext(`${data}\nTABS.plan`);
  assert.deepEqual([...tabs].map(([key, label]) => `${key}:${label[0]}`), [
    "idea:Test idea", "numbers:Numbers", "write:Business plan", "funding:Funding ready?", "pitch:Pitch"
  ]);
});

test("clear requires a second confirmation and preserves saved history", () => {
  const actSource = extract(
    mainSource,
    "const ACT = {",
    "\n};\n\n/* ---------- Click Events ---------- */"
  ) + "\n};";
  const workspace = defaultWorkspace();
  workspace.idea.input = { idea: "Unsaved change" };
  workspace.numbers.input = { idea: "Keep this workflow" };
  let confirms = 0;
  let persisted = 0;
  const context = {
    S: { planWorkspace: workspace, fullPlan: null },
    DEFAULT_PLAN_WORKSPACE: defaultWorkspace,
    PLAN_BUSY: { idea: false, numbers: false, businessPlan: false, funding: false, pitch: false },
    armed(element) {
      confirms += 1;
      return element.dataset.armed === "1";
    },
    T: value => value,
    persist() { persisted += 1; },
    render() {},
    planHistoryItems: [{ id: "older-plan" }]
  };
  const actions = vm.runInNewContext(`${actSource}\nACT`, context);
  const button = { dataset: { v: "idea" } };
  actions.planClear(button);
  assert.equal(context.S.planWorkspace.idea.input.idea, "Unsaved change");
  button.dataset.armed = "1";
  actions.planClear(button);
  assert.deepEqual(context.S.planWorkspace.idea.input, {});
  assert.equal(context.S.planWorkspace.numbers.input.idea, "Keep this workflow");
  assert.equal(context.planHistoryItems.length, 1);
  assert.equal(confirms, 2);
  assert.equal(persisted, 1);
});

test("saved Plan deletion happens only after confirmation", async () => {
  const actSource = extract(
    mainSource,
    "const ACT = {",
    "\n};\n\n/* ---------- Click Events ---------- */"
  ) + "\n};";
  const removed = [];
  const context = {
    S: { planWorkspace: defaultWorkspace(), fullPlan: null },
    DEFAULT_PLAN_WORKSPACE: defaultWorkspace,
    PLAN_BUSY: { idea: false, numbers: false, businessPlan: false, funding: false, pitch: false },
    planHistoryItems: [],
    armed: element => element.dataset.armed === "1",
    T: value => value,
    async deletePlanHistoryItem(id) { removed.push(id); },
    persist() {},
    render() {},
    toast() {},
    console
  };
  const actions = vm.runInNewContext(`${actSource}\nACT`, context);
  const button = { dataset: { v: "record-1" } };
  await actions.planHistoryDelete(button);
  assert.deepEqual(removed, []);
  button.dataset.armed = "1";
  await actions.planHistoryDelete(button);
  assert.deepEqual(removed, ["record-1"]);
});

test("legacy unscoped Plan data requires an explicit confirmed import", () => {
  const actSource = extract(
    mainSource,
    "const ACT = {",
    "\n};\n\n/* ---------- Click Events ---------- */"
  ) + "\n};";
  let importCalls = 0;
  const context = {
    S: { planWorkspace: defaultWorkspace(), fullPlan: null },
    DEFAULT_PLAN_WORKSPACE: defaultWorkspace,
    PLAN_BUSY: { idea: false, numbers: false, businessPlan: false, funding: false, pitch: false },
    armed: element => element.dataset.armed === "1",
    T: value => value,
    importLegacyPlanWorkspace() { importCalls += 1; }
  };
  const actions = vm.runInNewContext(`${actSource}\nACT`, context);
  const button = { dataset: {} };
  actions.planLegacyImport(button);
  assert.equal(importCalls, 0);
  button.dataset.armed = "1";
  actions.planLegacyImport(button);
  assert.equal(importCalls, 1);
});

test("reloading during generation ends the pending state without losing completed work", () => {
  const source = extract(
    mainSource,
    "function settleInterruptedPlan(item)",
    "\nconst PLAN_FUNDING_ACTIONS ="
  );
  let active = false;
  const settle = vm.runInNewContext(`${source}\nsettleInterruptedPlan`, {
    T: value => value,
    planRunActive: () => active
  });
  const funding = {
    id: "record-1", workflow: "funding",
    state: {
      assessment: { summary: "Done" }, concisePitch: null, detailedPitch: null,
      generation: {
        assessment: { status: "completed", error: "" },
        concisePitch: { status: "pending", error: "" },
        detailedPitch: { status: "idle", error: "" }
      }
    }
  };
  const settled = settle(funding).state;
  assert.equal(settled.generation.assessment.status, "completed");
  assert.equal(settled.generation.concisePitch.status, "failed");
  assert.match(settled.generation.concisePitch.error, /interrupted/);
  assert.equal(settled.generation.detailedPitch.status, "idle");
  assert.equal(settled.assessment.summary, "Done");

  const plan = {
    id: "record-2", workflow: "businessPlan",
    state: { result: { sections: [] }, generation: { status: "pending", error: "" } }
  };
  assert.equal(settle(plan).state.generation.status, "completed");
  active = true;
  assert.equal(settle(plan).state.generation.status, "pending");
});

test("Funding and Pitch histories each list only their own records, old and new", () => {
  const record = (id, action, minute) => ({
    id, action, workflow: "funding", inputs: { idea: `Idea ${id}` },
    created_at: `2026-03-01T10:0${minute}:00+00:00`,
    state: { [action]: { summary: "x" }, outputInputs: {}, generation: { [action]: { status: "completed" } } }
  });
  const context = {
    L: values => values[0], esc: value => String(value ?? ""), S: { lang: "en", planWorkspace: {} },
    planHistoryItems: [
      record("old-pitch", "concisePitch", 1), record("assess", "assessment", 2),
      record("new-pitch", "concisePitch", 3), record("slides", "detailedPitch", 4),
      { ...record("own-pitch", "concisePitch", 6), workflow: "pitch" },
      { ...record("idea", "assessment", 5), workflow: "idea", state: { result: {}, generation: {} } }
    ],
    planHistoryClosed: {}, planHistoryStatus: "ready", planHistoryHasMore: false, planHistoryLoadingMore: false,
    planHistorySyncBusy: null, legacyPlanAvailable: () => false,
    currentPlanHistoryOwner: () => "account:founder-1"
  };
  const markup = vm.runInNewContext(`${historySource}\n${viewsSource}\nplanHistoryMarkup`, context);
  const ids = text => [...text.matchAll(/data-a="planHistoryOpen" data-v="([^"]+)" data-action="([^"]+)"/g)]
    .map(match => `${match[1]}:${match[2]}`);
  assert.match(markup("funding"), /Funding Readiness Assessments/);
  assert.match(markup("pitch"), /Concise Pitches/);
  assert.deepEqual(ids(markup("funding")), ["assess:assessment"]);
  assert.deepEqual(ids(markup("pitch")),
    ["own-pitch:concisePitch", "new-pitch:concisePitch", "old-pitch:concisePitch"]);
  for (const name of ["idea", "funding", "pitch"]) assert.doesNotMatch(markup(name), /Presentation|slides/);
});

test("carried-over details are cleared or kept only by the founder's choice", async () => {
  const actSource = extract(
    mainSource, "const ACT = {", "\n};\n\n/* ---------- Click Events ---------- */"
  ) + "\n};";
  const workspace = defaultWorkspace();
  const runs = [];
  const context = {
    S: { planWorkspace: workspace, fullPlan: null }, PLAN_BUSY: {}, T: value => value,
    persist() {}, render() {}, toast() {},
    runPlanWorkflow: (workflow, action) => runs.push(`${workflow}.${action}`)
  };
  const actions = vm.runInNewContext(`${actSource}\nACT`, context);
  const button = { dataset: { v: "idea" } };
  workspace.idea.input = { idea: "Pickle", problem: "Small entrepreneurs need tools", location: "Jaipur" };
  workspace.idea.carriedOver = { idea: "Pickle", action: "assessment", keys: ["problem"] };
  await actions.planCarriedClear(button);
  assert.equal(workspace.idea.input.problem, "");
  assert.equal(workspace.idea.input.location, "Jaipur");
  workspace.idea.input.problem = "Kept";
  workspace.idea.carriedOver = { idea: "Pickle", action: "assessment", keys: ["problem"] };
  await actions.planCarriedKeep(button);
  assert.equal(workspace.idea.input.problem, "Kept");
  assert.equal(workspace.idea.keptDetails, "Pickle");
  assert.deepEqual(runs, ["idea.assessment", "idea.assessment"]);
});

test("Close History hides and reopens only its own section and changes nothing", () => {
  const actSource = extract(
    mainSource, "const ACT = {", "\n};\n\n/* ---------- Click Events ---------- */"
  ) + "\n};";
  const record = (id, workflow, action) => ({
    id, workflow, action, inputs: { idea: `Idea ${id}` }, created_at: "2026-03-01T10:00:00+00:00",
    state: { [["funding", "pitch"].includes(workflow) ? action : "result"]: { summary: "x" }, generation: {} }
  });
  const workspace = defaultWorkspace();
  workspace.idea.input = { idea: "Typed but not saved" };
  workspace.funding.assessment = { summary: "Open result" };
  let renders = 0;
  const forbidden = name => () => assert.fail(`${name} must not be called`);
  const context = {
    L: values => values[0], T: value => value, esc: value => String(value ?? ""),
    S: { lang: "en", planWorkspace: workspace, fullPlan: null }, PLAN_BUSY: {},
    planHistoryItems: [
      record("i", "idea", "assessment"), record("n", "numbers", "assessment"),
      record("b", "businessPlan", "generate"), record("a", "funding", "assessment"),
      record("c", "pitch", "concisePitch")
    ],
    planHistoryClosed: {}, planHistoryStatus: "ready", planHistoryHasMore: false,
    planHistoryLoadingMore: false, planHistorySyncBusy: null, legacyPlanAvailable: () => false,
    authState: { status: "authenticated", user: { id: "u1" } },
    currentPlanHistoryOwner: () => "account:u1", countRender: () => { renders += 1; },
    persist: forbidden("persist"), go: forbidden("go"), fetch: forbidden("fetch")
  };
  const { ACT, markup } = vm.runInNewContext(
    `${historySource}\n${viewsSource}\n${actSource}\nrender = countRender;\n({ ACT, markup: planHistoryMarkup })`, context
  );
  const workflows = ["idea", "numbers", "businessPlan", "funding", "pitch"];
  const count = (text, pattern) => (text.match(pattern) || []).length;
  const before = JSON.stringify([context.S, context.planHistoryItems]);
  const opened = workflows.map(workflow => markup(workflow));
  for (const text of opened) {
    assert.equal(count(text, /data-a="planHistoryToggle"/g), 1);
    assert.match(text, /aria-expanded="true">Close History</);
  }
  for (const text of opened) assert.equal(count(text, /data-a="planHistoryOpen"/g), 1);

  for (const [index, workflow] of workflows.entries()) {
    ACT.planHistoryToggle({ dataset: { v: workflow } });
    for (const later of workflows.slice(index + 1)) {
      assert.match(markup(later), /aria-expanded="true">Close History</);
    }
    const text = markup(workflow);
    assert.equal(count(text, /data-a="/g), 1);
    assert.match(text, /aria-expanded="false">Open History</);
    assert.doesNotMatch(text, /plan-history-row/);
  }
  for (const workflow of workflows) ACT.planHistoryToggle({ dataset: { v: workflow } });
  assert.deepEqual(workflows.map(workflow => markup(workflow)), opened);
  assert.equal(JSON.stringify([context.S, context.planHistoryItems]), before);
  assert.equal(renders, workflows.length * 2);
});

// Real views, buttons and history code together; only the page itself is a stand-in.
function planPage(workspace, planHistoryItems) {
  const context = {
    console, hasInput: value => value != null && String(value).trim() !== "",
    L: values => Array.isArray(values) ? values[0] : values, T: value => value,
    esc: value => String(value ?? ""), md: value => String(value ?? ""), inr: value => `₹${value}`,
    empty: text => `EMPTY:${text}`, sel: () => "", NAME: { plan: ["Plan"] }, SUB: { plan: ["Plan"] }, TABS: {},
    fld: (_id, _label, value, options) => `<input ${options.attr} value="${value}">`,
    S: { lang: "en", planWorkspace: workspace, fullPlan: { sections: [] } },
    PLAN_BUSY: {}, PLAN_RUNS: [], PLAN_FIELDS: {}, planMismatchedDetails: () => [], planHistoryItems, tab: "idea",
    planInput: workflow => context.S.planWorkspace[workflow].input,
    samePlanInputs: (left, right) => JSON.stringify(left) === JSON.stringify(right),
    planRunsOnScreen: () => [], DEFAULT_PLAN_WORKSPACE: defaultWorkspace,
    planHistoryClosed: {}, planHistoryStatus: "ready", planHistoryHasMore: false,
    planHistoryLoadingMore: false, planHistorySyncBusy: null, legacyPlanAvailable: () => false,
    authState: { status: "authenticated", user: { id: "u1" } },
    currentPlanHistoryOwner: () => "account:u1", persist() {}, toasts: [], went: [], armedOnce: false,
    armed: () => { const ready = context.armedOnce; context.armedOnce = true; return ready; },
    fetch: () => assert.fail("closing must not call the server")
  };
  context.toast = text => context.toasts.push(text);
  context.go = path => context.went.push(path);
  const actSource = extract(
    mainSource, "const ACT = {", "\n};\n\n/* ---------- Click Events ---------- */"
  ) + "\n};";
  context.page = vm.runInNewContext(
    `${historySource}\n${viewsSource}\n${actSource}\nrender = () => {};\n` +
    `({ ACT, page: name => { tab = name; return vPlan(); } })`, context
  );
  return context;
}

const resultRecords = () => {
  const idea = {
    recommendation: "proceed_pilot", recommendation_reason: "SHOWN-idea", concept_problem: "", target_segments: [],
    demand_validation: "", competitor_categories: [], revenue_models: [], startup_financial_considerations: "",
    operational_compliance_risks: [], experiments: [], immediate_steps: [], founder_facts: [],
    estimates_and_assumptions: [], unknowns: []
  };
  const pitch = name => ({ sections: [{ h: "Opening", body: `SHOWN-${name}` }] });
  const assessment = { readiness_level: "not_ready", summary: "SHOWN-assessment", areas: [], missing_documents: [], next_steps: [] };
  return [
    ["idea", "idea", "assessment", "result", idea],
    ["numbers", "numbers", "assessment", "result", { interpretation: "SHOWN-numbers", missing_inputs: [], what_to_check: [], next_steps: [] }],
    ["write", "businessPlan", "generate", "result", { sections: [{ h: "Executive summary", body: "SHOWN-plan" }] }],
    ["funding", "funding", "assessment", "assessment", assessment],
    ["pitch", "pitch", "concisePitch", "concisePitch", pitch("concise")]
  ].map(([page, workflow, action, field, output]) => ({
    page, id: `${workflow}-${action}`, workflow, action, inputs: { idea: "Saved idea" },
    created_at: "2026-03-01T10:00:00+00:00",
    state: { [field]: output, outputInputs: { [action]: { idea: "Saved idea" } }, generation: {} }
  }));
};

test("one Close hides any of the five results and keeps its record, the form and the page", async () => {
  for (const record of resultRecords()) {
    const context = planPage(defaultWorkspace(), resultRecords());
    const { ACT, page } = context.page;
    const closes = text => (text.match(/data-a="planClose"/g) || []).length;
    const target = { dataset: { v: record.id, action: record.action } };
    assert.equal(closes(page(record.page)), 0, "nothing to close before a result is shown");
    ACT.planHistoryOpen(target);
    const shown = page(record.page);
    assert.match(shown, /SHOWN-/);
    assert.equal(closes(shown), 1, record.id);
    // Close comes first in the result panel, not in the form.
    assert.match(shown, /<div class="stack"><div class="rw" style="justify-content:flex-end"><button[^>]*planClose/);
    assert.doesNotMatch(shown, /Close Previous/);

    context.S.planWorkspace[record.workflow].input.location = "Typed, not generated";
    const history = JSON.stringify(context.planHistoryItems);
    const form = JSON.stringify(context.S.planWorkspace[record.workflow].input);
    context.went.length = 0;
    await ACT.planClose({ dataset: { v: record.workflow } });
    const closed = page(record.page);
    assert.doesNotMatch(closed, /SHOWN-/);
    assert.equal(closes(closed), 0);
    assert.match(closed, /value="Typed, not generated"/);
    assert.equal(JSON.stringify(context.S.planWorkspace[record.workflow].input), form);
    assert.equal(JSON.stringify(context.planHistoryItems), history);
    assert.ok(closed.includes(`data-v="${record.id}"`), "still listed in history");
    assert.deepEqual(context.went, []);

    ACT.planHistoryOpen(target);
    assert.match(page(record.page), /SHOWN-/);
  }
});

test("Close waits for a running result and closing one section keeps the other open", async () => {
  const workspace = defaultWorkspace();
  for (const record of resultRecords().filter(item => ["funding", "pitch"].includes(item.workflow))) {
    workspace[record.workflow][record.action] = record.state[record.action];
  }
  const context = planPage(workspace, resultRecords());
  const { ACT, page } = context.page;
  context.PLAN_BUSY.pitch = "concisePitch";
  assert.match(page("pitch"), /data-a="planClose"[^>]* disabled>/);
  await ACT.planClose({ dataset: { v: "pitch" } });
  assert.match(page("pitch"), /SHOWN-concise/);
  assert.doesNotMatch(page("funding"), /data-a="planClose"[^>]* disabled>/);
  context.PLAN_BUSY.pitch = false;
  await ACT.planClose({ dataset: { v: "pitch" } });
  assert.doesNotMatch(page("pitch"), /SHOWN-/);
  assert.match(page("funding"), /SHOWN-assessment/);
});

test("a result that could not be saved needs a second tap to close", async () => {
  const workspace = defaultWorkspace();
  workspace.pitch.concisePitch = { sections: [] };
  workspace.pitch.persistence = { concisePitch: "unsaved" };
  const context = planPage(workspace, []);
  const button = { dataset: { v: "pitch" } };
  await context.page.ACT.planClose(button);
  assert.ok(context.S.planWorkspace.pitch.concisePitch);
  await context.page.ACT.planClose(button);
  assert.ok(!context.S.planWorkspace.pitch.concisePitch);
  assert.deepEqual(context.toasts, []);
});

test("Plan text is kept as it is typed, so a redraw cannot lose it", () => {
  const source = extract(mainSource, 'document.addEventListener("input", e => {', "\n});") + "\n});";
  let handler;
  let saves = 0;
  const workspace = defaultWorkspace();
  vm.runInNewContext(source, {
    document: { addEventListener: (_type, listener) => { handler = listener; } },
    S: { planWorkspace: workspace }, persist: () => { saves += 1; }, $: () => null
  });
  handler({ target: { tagName: "TEXTAREA", value: "Lemon pickle", dataset: { wf: "idea.idea" } } });
  handler({ target: { tagName: "INPUT", value: "10000", dataset: { wf: "funding.budget" } } });
  assert.equal(workspace.idea.input.idea, "Lemon pickle");
  assert.equal(workspace.funding.input.budget, "10000");
  assert.equal(workspace.numbers.input.budget, undefined);
  assert.equal(saves, 2);
});

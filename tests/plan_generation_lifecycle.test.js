"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const sessionCore = require("./session_core.js");

const source = fs.readFileSync(
  path.join(__dirname, "../frontend/js/ai.js"),
  "utf8"
);
const mainSource = fs.readFileSync(path.join(__dirname, "../frontend/js/main.js"), "utf8");
const between = (text, start, end) => {
  const from = text.indexOf(start);
  const to = text.indexOf(end, from);
  assert.ok(from >= 0 && to > from, `missing source marker: ${start}`);
  return text.slice(from, to);
};
// The real history code, so these tests cover saving and reopening together.
const historySource = between(mainSource, "const PLAN_FUNDING_ACTIONS =", "\nasync function loadPlanHistory()") +
  between(mainSource, "// A record stores one output only", "\nfunction legacyPlanAvailable()") +
  between(mainSource, "async function deletePlanHistoryItem(", "\nfunction calculationHistoryState(type)");
const defaultsSource = between(
  fs.readFileSync(path.join(__dirname, "../frontend/js/core.js"), "utf8"),
  "const DEFAULT_PLAN_WORKSPACE = () =>", "\nlet S = {"
);
const lifecycleSource = source.slice(
  source.indexOf("async function ensurePlanGenerationAllowed()"),
  source.indexOf("\nconst fpMarkdown =")
);

function createContext({
  guestAnswersUsed = 0,
  calculationResult = null,
  workflowResult = null,
  updatePlan = async (id, workflow, inputs, state, items) => {
    const item = items.find(saved => saved.id === id);
    if (item) Object.assign(item, { workflow, inputs: { ...inputs }, state });
  },
  recovery = {},
  generate = null,
  createPlan = null,
  owner = "account:u1"
} = {}) {
  const input = {
    idea: "Homemade mango pickle",
    budget: "10000"
  };
  const state = {
    input: { ...input },
    outputInputs: {},
    result: null,
    calculations: null,
    assessment: null,
    error: "",
    generation: { status: "idle", error: "" },
    persistenceStatus: ""
  };
  const numberState = {
    ...state,
    input: { ...input },
    outputInputs: {},
    result: null,
    calculations: null,
    generation: { status: "idle", error: "" }
  };
  const businessPlanState = {
    ...state,
    input: { ...input },
    outputInputs: {},
    result: null,
    generation: { status: "idle", error: "" }
  };
  const fundingState = {
    ...state,
    input: { ...input },
    outputInputs: {},
    result: null,
    calculations: null,
    assessment: null,
    generation: { assessment: { status: "idle", error: "" } }
  };
  const pitchState = {
    ...state,
    input: { ...input },
    outputInputs: {},
    concisePitch: null,
    generation: { concisePitch: { status: "idle", error: "" } }
  };
  const workspaces = {
    idea: state,
    numbers: numberState,
    businessPlan: businessPlanState,
    funding: fundingState,
    pitch: pitchState
  };
  const events = [];
  const planHistoryItems = [];
  let createCalls = 0;
  const context = {
    console,
    Object,
    JSON,
    Number,
    String,
    Math,
    encodeURIComponent,
    AbortController,
    owner,
    authState: owner === "guest"
      ? { status: "guest", user: null }
      : { status: "authenticated", user: { id: owner.split(":")[1] } },
    guestUsageStatus: "ready",
    GUEST_AI_LIMIT: 20,
    S: { aiCount: guestAnswersUsed, fullPlan: null, planWorkspace: workspaces },
    PLAN_BUSY: { idea: false, numbers: false, businessPlan: false, funding: false, pitch: false },
    planHistoryItems,
    PLAN_HISTORY_API: "/history",
    async putPlanHistoryState(id, savedInputs, savedState) {
      events.push("put");
      context.planHistoryItems = context.planHistoryItems.map(item =>
        item.id === id ? { ...item, inputs: savedInputs, state: savedState } : item);
    },
    async fetch(url, options) {
      if (options?.method === "DELETE") {
        events.push(`delete ${url}`);
        return { ok: true };
      }
      events.push("usage");
      return {
        ok: true,
        async json() {
          return {
            authenticated: false,
            guest_limit_applies: true,
            guest_answers_used: guestAnswersUsed
          };
        }
      };
    },
    async createPlanHistoryItem(workflow, action, savedInputs, savedState) {
      events.push("create");
      if (createPlan) await createPlan();
      createCalls += 1;
      const item = {
        id: `saved-${createCalls}`,
        workflow,
        action,
        inputs: { ...savedInputs },
        state: savedState,
        created_at: `2026-03-01T10:00:${String(createCalls).padStart(2, "0")}+00:00`
      };
      context.planHistoryItems.unshift(item);
      return item;
    },
    async updatePlanHistoryItem(id, workflow, savedInputs, savedState) {
      events.push("update");
      await updatePlan(id, workflow, savedInputs, savedState, context.planHistoryItems);
      const saved = context.planHistoryItems.find(item => item.id === id);
      if (saved) {
        context.planHistoryItems = context.planHistoryItems.map(item =>
          item.id === id
            ? Object.assign({}, item, {
                workflow,
                inputs: { ...savedInputs },
                state: savedState,
                localRecovery: false
              })
            : item
        );
      }
    },
    planEarlierRecords: () => context.planHistoryItems,
    planCarriedOver: () => context.carriedOver || null,
    capturePlanInput: () => ({ ...(context.formInput || input) }),
    hasInput: value => value !== null && value !== undefined && String(value).trim() !== "",
    async planCalculations() {
      events.push("calculate");
      return calculationResult;
    },
    planWorkflowPrompt: () => "structured prompt",
    async requestPlanWorkflowResult(workflow, action, prompt, options) {
      events.push("generate");
      if (generate) return generate(workflow, action, options.workflowInput);
      return workflowResult;
    },
    currentPlanHistoryOwner: () => context.owner,
    writePlanRecovery(item, owner, savedState) {
      events.push("recover");
      recovery.write?.(item, owner, savedState);
    },
    clearPlanRecovery(item, owner) {
      events.push("clear-recovery");
      recovery.clear?.(item, owner);
    },
    persist() {},
    updGuest() {},
    render() {},
    L: values => values[0]
  };
  vm.runInNewContext(`${sessionCore}\n${defaultsSource}\n${historySource}\n${lifecycleSource}
Object.assign(this, {
  runPlanWorkflow, planBusyState, planRunActive, applyPlanHistoryItem, planHistoryRecords,
  planRecordActions, restoreLatestPlans, closePlanResult, deletePlanHistoryItem
});`, context);
  return {
    context,
    events,
    get planHistoryItems() { return context.planHistoryItems; },
    states: workspaces,
    get createCalls() { return createCalls; }
  };
}

test("guest limit is verified before a Plan record is created", async () => {
  const setup = createContext({ guestAnswersUsed: 20, owner: "guest" });
  await setup.context.runPlanWorkflow("idea", "assessment");

  assert.deepEqual(setup.events, ["usage"]);
  assert.equal(setup.createCalls, 0);
  assert.equal(setup.planHistoryItems.length, 0);
  assert.equal(setup.context.S.planWorkspace.idea.generation.status, "failed");
  assert.match(setup.context.S.planWorkspace.idea.error, /20 free AI answers/);
  assert.equal(setup.context.PLAN_BUSY.idea, false);
});

test("failed generation updates the existing pending record and retry does not duplicate it", async () => {
  const setup = createContext({
    guestAnswersUsed: 19,
    calculationResult: { validationErrors: ["selling price must be valid"] }
  });
  await setup.context.runPlanWorkflow("numbers", "assessment");
  await setup.context.runPlanWorkflow("numbers", "assessment");

  assert.equal(setup.createCalls, 1);
  assert.equal(setup.planHistoryItems.length, 1);
  assert.equal(setup.planHistoryItems[0].state.generation.status, "failed");
  assert.match(setup.states.numbers.error, /selling price must be valid/);
  assert.equal(setup.events.filter(event => event === "generate").length, 0);
});

test("generated result is recoverable locally if account persistence fails, then syncs on retry", async () => {
  let updateCalls = 0;
  const writes = [];
  const setup = createContext({
    workflowResult: {
      concept_problem: "The customer problem is not yet verified.",
      target_segments: ["Founder-selected customers; unverified."],
      demand_validation: "Demand needs validation.",
      competitor_categories: [{ category: "Alternatives", differentiation: "Unverified." }],
      revenue_models: ["Direct sales, subject to validation."],
      startup_financial_considerations: "Costs are not supplied; obtain quotes.",
      operational_compliance_risks: ["Confirm applicable requirements."],
      experiments: [{
        test: "Ask likely customers about the need.",
        cost: "No cost supplied.",
        success_signal: "Record feedback without assuming demand."
      }],
      recommendation: "investigate_before_investing",
      recommendation_reason: "Demand and costs remain unknown.",
      immediate_steps: ["Define the test and gather customer feedback."],
      founder_facts: ["The founder supplied the business idea."],
      estimates_and_assumptions: [],
      unknowns: ["Demand and costs are unverified."]
    },
    updatePlan: async (id, workflow, inputs, state, items) => {
      updateCalls += 1;
      if (updateCalls === 1) throw new Error("Temporary account save failure");
      const item = items.find(saved => saved.id === id);
      Object.assign(item, {
        workflow,
        inputs: { ...inputs },
        state,
        localRecovery: false
      });
    },
    recovery: {
      write: (item, owner, state) => writes.push({ item, owner, state }),
      clear: () => {}
    }
  });

  await setup.context.runPlanWorkflow("idea", "assessment");
  const state = setup.states.idea;
  assert.equal(setup.createCalls, 1);
  assert.equal(state.generation.status, "completed");
  assert.equal(state.persistenceStatus, "local_recovery");
  assert.equal(state.result.recommendation, "investigate_before_investing");
  assert.equal(setup.planHistoryItems[0].localRecovery, true);
  assert.ok(writes.length >= 2);

  await setup.context.runPlanWorkflow("idea", "assessment");
  assert.equal(setup.createCalls, 1);
  assert.equal(state.generation.status, "completed");
  assert.equal(state.persistenceStatus, "");
  assert.equal(setup.planHistoryItems[0].localRecovery, false);
  assert.ok(setup.events.includes("clear-recovery"));
});

const settle = () => new Promise(resolve => setImmediate(resolve));
function heldGeneration() {
  const waiting = [];
  return {
    waiting,
    generate: (workflow, action, input) => new Promise((resolve, reject) => {
      waiting.push({
        action, input, reject,
        finish: () => resolve({ sections: [], madeFor: input.idea, action })
      });
    })
  };
}
function openRecord(setup, workflow, item) {
  setup.context.S.planWorkspace[workflow] = {
    ...item.state, input: { ...item.inputs }, outputInputs: { ...item.state.outputInputs },
    generation: JSON.parse(JSON.stringify(item.state.generation)), recordId: item.id
  };
}

test("Plan A finishes into its own record while Plan B is open", async () => {
  const held = heldGeneration();
  const setup = createContext({ generate: held.generate });
  const { context } = setup;
  context.formInput = { idea: "Plan A pickles", budget: "10000" };
  const runA = context.runPlanWorkflow("businessPlan", "generate");
  for (let turn = 0; turn < 500 && (!held.waiting.length); turn += 1) await settle();

  const planB = {
    id: "plan-b", workflow: "businessPlan", action: "generate",
    inputs: { idea: "Plan B tailoring" },
    state: {
      result: { sections: [], madeFor: "Plan B tailoring" },
      outputInputs: { generate: { idea: "Plan B tailoring" } },
      generation: { status: "completed", error: "" }
    }
  };
  context.planHistoryItems.push(planB);
  openRecord(setup, "businessPlan", planB);
  context.S.fullPlan = { owner: "B" };
  assert.equal(context.planBusyState("businessPlan"), false);

  held.waiting[0].finish();
  await runA;
  const saved = id => context.planHistoryItems.find(item => item.id === id);
  assert.equal(saved("saved-1").inputs.idea, "Plan A pickles");
  assert.equal(saved("saved-1").state.result.madeFor, "Plan A pickles");
  assert.equal(saved("plan-b").state.result.madeFor, "Plan B tailoring");
  assert.equal(context.S.planWorkspace.businessPlan.result.madeFor, "Plan B tailoring");
  assert.deepEqual(context.S.fullPlan, { owner: "B" });
});

test("reopening Plan A while it is generating still shows its finished result", async () => {
  const held = heldGeneration();
  const setup = createContext({ generate: held.generate });
  const { context } = setup;
  const run = context.runPlanWorkflow("idea", "assessment");
  for (let turn = 0; turn < 500 && (!held.waiting.length); turn += 1) await settle();
  openRecord(setup, "idea", context.planHistoryItems[0]);
  assert.equal(context.planBusyState("idea"), true);
  held.waiting[0].finish();
  await run;
  assert.equal(context.S.planWorkspace.idea.result.madeFor, "Homemade mango pickle");
  assert.equal(context.S.planWorkspace.idea.generation.status, "completed");
});

test("changed inputs start a clean record and keep the earlier completed one", async () => {
  const setup = createContext({
    generate: async (workflow, action, input) => ({ madeFor: input.idea, action })
  });
  const { context } = setup;
  context.formInput = { idea: "Pickles", budget: "10000" };
  await context.runPlanWorkflow("funding", "assessment");
  await context.runPlanWorkflow("pitch", "concisePitch");
  assert.equal(setup.createCalls, 2);
  context.formInput = { idea: "Candles", budget: "3000" };
  await context.runPlanWorkflow("funding", "assessment");
  assert.equal(setup.createCalls, 3);

  assert.equal(context.S.planWorkspace.funding.assessment.madeFor, "Candles");
  // The pitch on screen belongs to another section, so it is not touched.
  assert.equal(context.S.planWorkspace.pitch.concisePitch.madeFor, "Pickles");
  const saved = id => context.planHistoryItems.find(item => item.id === id).state;
  assert.equal(saved("saved-1").assessment.madeFor, "Pickles");
  assert.equal(saved("saved-1").concisePitch, null);
  assert.equal(saved("saved-2").concisePitch.madeFor, "Pickles");
  assert.equal(saved("saved-2").assessment, null);
  assert.equal(saved("saved-3").assessment.madeFor, "Candles");
  assert.equal(saved("saved-3").concisePitch, null);
});

test("Funding readiness and Pitch take turns, save separately and report their own status", async () => {
  const held = heldGeneration();
  const setup = createContext({ generate: held.generate });
  const { context } = setup;
  const assessment = context.runPlanWorkflow("funding", "assessment");
  const pitch = context.runPlanWorkflow("pitch", "concisePitch");
  const repeated = context.runPlanWorkflow("funding", "assessment");
  for (let turn = 0; turn < 500 && (!held.waiting.length); turn += 1) await settle();
  await settle();
  assert.equal(held.waiting.length, 1);
  assert.equal(context.planBusyState("funding"), "assessment");
  assert.equal(context.planBusyState("pitch"), "concisePitch");
  held.waiting[0].reject(new Error("Model stopped"));
  await assessment;
  for (let turn = 0; turn < 500 && (held.waiting.length < 2); turn += 1) await settle();
  held.waiting[1].finish();
  await Promise.all([pitch, repeated]);

  const { funding, pitch: open } = context.S.planWorkspace;
  assert.equal(setup.createCalls, 2);
  assert.equal(funding.generation.assessment.status, "failed");
  assert.equal(open.generation.concisePitch.status, "completed");
  assert.equal(open.concisePitch.action, "concisePitch");
  const record = action => context.planHistoryRecords(action === "assessment" ? "funding" : "pitch", action);
  assert.equal(record("assessment").length, 1);
  assert.equal(record("assessment")[0].state.generation.assessment.status, "failed");
  assert.equal(record("assessment")[0].state.concisePitch, null);
  assert.equal(record("concisePitch").length, 1);
  assert.equal(record("concisePitch")[0].state.generation.concisePitch.status, "completed");
  assert.equal(record("concisePitch")[0].state.generation.assessment, undefined);
  assert.equal(context.planBusyState("funding"), false);
});

test("nothing is generated or claimed when the Plan record cannot be created", async () => {
  const setup = createContext({
    createPlan: async () => { throw new Error("Submitted inputs could not be saved."); }
  });
  await setup.context.runPlanWorkflow("idea", "assessment");
  assert.ok(!setup.events.includes("generate"));
  assert.equal(setup.states.idea.generation.status, "failed");
  assert.equal(setup.planHistoryItems.length, 0);
  assert.equal(setup.context.planBusyState("idea"), false);
});

test("a result that cannot be saved anywhere is shown but not reported as saved", async () => {
  const setup = createContext({
    workflowResult: { summary: "Result" },
    updatePlan: async () => { throw new Error("Save failed"); },
    recovery: { write: () => { throw new Error("Storage full"); } }
  });
  await setup.context.runPlanWorkflow("idea", "assessment");
  assert.equal(setup.states.idea.result.summary, "Result");
  assert.equal(setup.states.idea.persistenceStatus, "unsaved");
  assert.match(setup.states.idea.error, /could not be saved/);
});

test("a result is not written into a different account's history", async () => {
  const held = heldGeneration();
  const setup = createContext({ generate: held.generate });
  const run = setup.context.runPlanWorkflow("idea", "assessment");
  for (let turn = 0; turn < 500 && (!held.waiting.length); turn += 1) await settle();
  setup.context.owner = "account:someone-else";
  held.waiting[0].finish();
  await run;
  assert.ok(!setup.events.includes("update"));
  assert.ok(!setup.events.includes("recover"));
});

// ---- Separate saved histories
const HISTORIES = [
  ["idea", "assessment"], ["numbers", "assessment"], ["businessPlan", "generate"],
  ["funding", "assessment"], ["pitch", "concisePitch"]
];
const outputOf = (item, action) =>
  ["funding", "pitch"].includes(item.workflow) ? item.state[action] : item.state.result;
const echo = async (workflow, action, input) => ({ sections: [], madeFor: input.idea, by: `${workflow}.${action}` });

test("each section generates and saves only its own result and leaves the others alone", async () => {
  for (const [workflow, action] of HISTORIES) {
    const calls = [];
    const setup = createContext({
      generate: async (name, made, input) => { calls.push(`${name}.${made}`); return echo(name, made, input); }
    });
    const others = Object.keys(setup.context.S.planWorkspace).filter(name => name !== workflow);
    const before = JSON.stringify(others.map(name => setup.context.S.planWorkspace[name]));
    await setup.context.runPlanWorkflow(workflow, action);
    assert.deepEqual(calls, [`${workflow}.${action}`]);
    assert.equal(setup.planHistoryItems.length, 1);
    const [record] = setup.planHistoryItems;
    assert.equal(`${record.workflow}.${record.action}`, `${workflow}.${action}`);
    assert.equal(JSON.stringify(others.map(name => setup.context.S.planWorkspace[name])), before);
    for (const [other, made] of HISTORIES) {
      assert.equal(setup.context.planHistoryRecords(other, made).length, other === workflow ? 1 : 0);
    }
  }
});

test("Funding readiness cannot make a pitch and presentation pitches cannot be made at all", async () => {
  const setup = createContext({ generate: echo });
  for (const [workflow, action] of [
    ["funding", "concisePitch"], ["funding", "detailedPitch"],
    ["pitch", "detailedPitch"], ["pitch", "assessment"], ["businessPlan", "concisePitch"]
  ]) await setup.context.runPlanWorkflow(workflow, action);
  assert.deepEqual(setup.events, []);
  assert.equal(setup.createCalls, 0);
});

test("the histories each hold only their own kind, newest first, and keep earlier results", async () => {
  const setup = createContext({ generate: echo });
  const { context } = setup;
  for (const idea of ["Older pickles", "Newer pickles"]) {
    context.formInput = { idea, budget: "10000" };
    for (const [workflow, action] of HISTORIES) await context.runPlanWorkflow(workflow, action);
  }
  assert.equal(setup.planHistoryItems.length, 10);
  assert.equal(new Set(setup.planHistoryItems.map(item => item.id)).size, 10);
  for (const [workflow, action] of HISTORIES) {
    const records = context.planHistoryRecords(workflow, action);
    assert.deepEqual([...records].map(item => item.inputs.idea), ["Newer pickles", "Older pickles"]);
    for (const item of records) {
      assert.equal(outputOf(item, action).by, `${workflow}.${action}`);
      assert.equal(outputOf(item, action).madeFor, item.inputs.idea);
    }
  }
  // Generating again with the same inputs adds a record and never replaces the finished one.
  await context.runPlanWorkflow("pitch", "concisePitch");
  assert.equal(context.planHistoryRecords("pitch", "concisePitch").length, 3);
  assert.equal(context.planHistoryRecords("funding", "assessment").length, 2);
});

test("opening a record shows that record and leaves the other sections as they are", async () => {
  const setup = createContext({ generate: echo });
  const { context } = setup;
  context.formInput = { idea: "Pickles", budget: "10000" };
  await context.runPlanWorkflow("funding", "assessment");
  await context.runPlanWorkflow("pitch", "concisePitch");
  context.formInput = { idea: "Candles", budget: "3000" };
  await context.runPlanWorkflow("pitch", "concisePitch");
  const funding = JSON.stringify(context.S.planWorkspace.funding);
  context.applyPlanHistoryItem(context.planHistoryRecords("pitch", "concisePitch")[1], "concisePitch");
  const { pitch } = context.S.planWorkspace;
  assert.equal(pitch.input.idea, "Pickles");
  assert.equal(pitch.input.budget, "10000");
  assert.equal(pitch.concisePitch.madeFor, "Pickles");
  assert.deepEqual(Object.keys(pitch.recordIds), ["concisePitch"]);
  assert.equal(JSON.stringify(context.S.planWorkspace.funding), funding);
});

test("a late pitch does not appear in a different record opened meanwhile", async () => {
  const held = heldGeneration();
  const setup = createContext({ generate: held.generate });
  const { context } = setup;
  const other = {
    id: "other", workflow: "funding", action: "concisePitch",
    inputs: { idea: "Candles" }, created_at: "2026-02-01T10:00:00+00:00",
    state: { concisePitch: { madeFor: "Candles" }, outputInputs: {}, generation: {} }
  };
  context.planHistoryItems.push(other);
  const run = context.runPlanWorkflow("pitch", "concisePitch");
  for (let turn = 0; turn < 500 && (!held.waiting.length); turn += 1) await settle();
  context.applyPlanHistoryItem(other, "concisePitch");
  assert.equal(context.planBusyState("pitch"), false);
  held.waiting[0].finish();
  await run;
  assert.equal(context.S.planWorkspace.pitch.concisePitch.madeFor, "Candles");
  const records = context.planHistoryRecords("pitch", "concisePitch");
  assert.deepEqual([...records].map(item => item.state.concisePitch.madeFor), ["Homemade mango pickle", "Candles"]);
});

test("reload restores the newest record of every section separately", async () => {
  const setup = createContext({ generate: echo });
  const { context } = setup;
  context.formInput = { idea: "Candles", budget: "3000" };
  await context.runPlanWorkflow("pitch", "concisePitch");
  context.formInput = { idea: "Pickles", budget: "10000" };
  for (const [workflow, action] of HISTORIES.filter(([name]) => !["numbers", "pitch"].includes(name))) {
    await context.runPlanWorkflow(workflow, action);
  }
  const defaults = vm.runInNewContext(`${defaultsSource}\nDEFAULT_PLAN_WORKSPACE()`);
  context.S.planWorkspace = JSON.parse(JSON.stringify(defaults));
  context.restoreLatestPlans();
  const { funding, idea, numbers, pitch, businessPlan } = context.S.planWorkspace;
  assert.equal(idea.result.madeFor, "Pickles");
  assert.equal(businessPlan.result.madeFor, "Pickles");
  assert.equal(numbers.result, null);
  assert.equal(funding.assessment.madeFor, "Pickles");
  assert.equal(pitch.input.idea, "Candles");
  assert.equal(pitch.concisePitch.madeFor, "Candles");
  assert.equal(pitch.generation.concisePitch.status, "completed");
});

const combinedRecord = () => ({
  id: "legacy", workflow: "funding", action: "concisePitch",
  inputs: { idea: "Homemade pickles" }, created_at: "2026-02-01T10:00:00+00:00",
  state: {
    assessment: { madeFor: "assessment" }, concisePitch: { madeFor: "concise" }, detailedPitch: { madeFor: "detailed" },
    outputInputs: {
      assessment: { idea: "Homemade pickles" }, concisePitch: { idea: "Homemade pickles" },
      detailedPitch: { idea: "Homemade pickles", budget: "9000" }
    },
    generation: {
      assessment: { status: "completed", error: "" }, concisePitch: { status: "completed", error: "" },
      detailedPitch: { status: "completed", error: "" }
    }
  }
});

test("an older combined Funding record is listed by its real contents and never rewritten", async () => {
  const setup = createContext({ generate: echo });
  const { context } = setup;
  const before = JSON.stringify(combinedRecord());
  context.planHistoryItems.push(combinedRecord());
  const ids = (workflow, action) => [...context.planHistoryRecords(workflow, action)].map(item => item.id);
  assert.deepEqual(ids("funding", "assessment"), ["legacy"]);
  assert.deepEqual(ids("pitch", "concisePitch"), ["legacy"]);
  assert.deepEqual(ids("funding", "concisePitch"), []);
  context.applyPlanHistoryItem(context.planHistoryItems[0], "concisePitch");
  const open = context.S.planWorkspace.pitch;
  assert.equal(open.concisePitch.madeFor, "concise");
  assert.equal(context.S.planWorkspace.funding.assessment, null);
  // Generating again from it creates a new record.
  context.formInput = { ...open.input };
  await context.runPlanWorkflow("pitch", "concisePitch");
  assert.equal(setup.createCalls, 1);
  assert.equal(context.planHistoryItems[0].workflow, "pitch");
  assert.equal(JSON.stringify(context.planHistoryItems.find(item => item.id === "legacy")), before);

  // A record saved with inputs but no output stays under the action it was saved for.
  const empty = { ...combinedRecord(), id: "empty", action: "assessment", state: { outputInputs: {}, generation: {} } };
  assert.deepEqual([...context.planRecordActions(empty)], ["assessment"]);
});

test("deleting one record keeps the others, including inside an older combined record", async () => {
  const setup = createContext({ generate: echo });
  const { context } = setup;
  context.formInput = { idea: "Pickles", budget: "10000" };
  await context.runPlanWorkflow("funding", "assessment");
  await context.runPlanWorkflow("pitch", "concisePitch");
  context.planHistoryItems.push(combinedRecord());
  const pitch = context.planHistoryRecords("pitch", "concisePitch")[0];
  await context.deletePlanHistoryItem(pitch.id, "concisePitch");
  assert.ok(setup.events.includes(`delete /history/${pitch.id}`));
  assert.equal(context.S.planWorkspace.pitch.concisePitch, null);
  let open = context.S.planWorkspace.funding;
  assert.equal(open.assessment.madeFor, "Pickles");
  assert.equal(open.input.idea, "Pickles");
  assert.equal(context.planHistoryRecords("funding", "assessment").length, 2);

  await context.deletePlanHistoryItem("legacy", "assessment");
  assert.ok(!setup.events.includes("delete /history/legacy"));
  const legacy = context.planHistoryItems.find(item => item.id === "legacy");
  assert.equal(legacy.state.assessment, null);
  assert.equal(legacy.state.concisePitch.madeFor, "concise");
  assert.equal(legacy.state.detailedPitch.madeFor, "detailed");
  assert.deepEqual([...context.planRecordActions(legacy)], ["concisePitch", "detailedPitch"]);
  open = context.S.planWorkspace.funding;
  assert.equal(open.assessment.madeFor, "Pickles");
});

test("Close puts the result away, keeps the form and deletes nothing", async () => {
  const setup = createContext({ generate: echo });
  const { context } = setup;
  context.formInput = { idea: "Pickles", budget: "10000", location: "Jaipur" };
  for (const [workflow, action] of HISTORIES) await context.runPlanWorkflow(workflow, action);
  const saved = JSON.stringify(context.planHistoryItems);
  for (const workflow of ["idea", "numbers", "businessPlan", "funding", "pitch"]) {
    context.closePlanResult(workflow);
    const state = context.S.planWorkspace[workflow];
    assert.deepEqual({ ...state.input }, context.formInput);
    for (const field of ["result", "assessment", "concisePitch", "detailedPitch", "recordId", "recordIds"]) {
      assert.ok(!state[field], `${workflow}.${field}`);
    }
  }
  assert.equal(context.S.fullPlan, null);
  assert.equal(JSON.stringify(context.planHistoryItems), saved);
  assert.ok(!setup.events.some(event => event.startsWith("delete") || event === "put"));
});

test("details from another business stop the run until the founder decides", async () => {
  const setup = createContext({ generate: echo });
  const { context } = setup;
  context.carriedOver = { from: "Digital templates", idea: "Homemade mango pickle", keys: ["problem"] };
  await context.runPlanWorkflow("idea", "assessment");
  assert.deepEqual(setup.events, []);
  assert.equal(context.S.planWorkspace.idea.carriedOver.action, "assessment");
  context.S.planWorkspace.idea.keptDetails = "Homemade mango pickle";
  await context.runPlanWorkflow("idea", "assessment");
  assert.equal(context.S.planWorkspace.idea.result.madeFor, "Homemade mango pickle");
  assert.equal(context.planHistoryItems[0].state.keptDetails, "Homemade mango pickle");
});

"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const sessionCore = require("./session_core.js");

const read = file => fs.readFileSync(path.join(__dirname, "../frontend/js", file), "utf8");
const mainSource = read("main.js");
const aiSource = read("ai.js");
const viewsSource = read("views.js");

function slice(source, start, end) {
  const from = source.indexOf(start);
  const to = source.indexOf(end, from);
  assert.ok(from >= 0 && to > from, `missing marker: ${start}`);
  return source.slice(from, to);
}

const answers = {
  g_state: "Bihar", g_type: "goods", g_turn: "under 20 lakh",
  g_inter: "no", g_online: "no", g_b2b: "both"
};

function gstForm(values, runGstCheck) {
  const out = { innerHTML: "" };
  const focused = [];
  const context = {
    gstBusy: false,
    gstRes: null,
    out,
    focused,
    failures: 0,
    val: id => values[id] || "",
    T: en => en,
    $: selector => selector === "#gstOut"
      ? context.out
      : { focus: () => focused.push(selector) },
    gstHTML: () => "RESULT",
    runGstCheck,
    aiOff() {},
    aiFail() { context.failures += 1; }
  };
  const actions = vm.runInNewContext(
    `${slice(mainSource, "const ACT = {", "\n};\n\n/* ---------- Click Events")}\n};\nACT`,
    context
  );
  return { context, check: () => actions.gst({ isConnected: true }) };
}

test("GST check names the missing fields and focuses the first", async () => {
  let calls = 0;
  const { context, check } = gstForm(
    { ...answers, g_state: "  ", g_turn: "" },
    async () => { calls += 1; }
  );
  await check();
  assert.match(context.out.innerHTML, /Please complete: State, Yearly sales</);
  assert.deepEqual(context.focused, ["#g_state"]);
  assert.equal(calls, 0);
});

test("a failed GST check replaces the earlier missing-field message", async () => {
  const values = { ...answers, g_state: "" };
  const { context, check } = gstForm(values, async () => { throw new Error("AI failed"); });
  await check();
  assert.match(context.out.innerHTML, /Please complete/);
  values.g_state = "Bihar";
  await check();
  assert.doesNotMatch(context.out.innerHTML, /Please complete/);
  assert.match(context.out.innerHTML, /could not be completed/);
  assert.equal(context.failures, 1);
  assert.equal(context.gstBusy, false);
});

test("a completed GST check shows progress and then the result", async () => {
  let during = "";
  const form = gstForm(answers, async () => { during = form.context.out.innerHTML; return {}; });
  await form.check();
  assert.match(during, /Checking/);
  assert.equal(form.context.out.innerHTML, "RESULT");
});

test("leaving the GST page during a check does not raise an error", async () => {
  const form = gstForm(answers, async () => { form.context.out = null; return {}; });
  await form.check();
  assert.equal(form.context.failures, 0);
});

test("GST uses the stateless route with a null Plan workflow and tolerates loose JSON", async () => {
  let body;
  let reply = { summary: "Rules vary.", points: [{ topic: "A", answer: "B" }, {}], toVerify: "Threshold" };
  const context = vm.createContext({
    console, AbortController,
    MODES: [],
    S: { lang: "en", profile: {} },
    authState: { status: "guest" },
    guestLimited: () => false,
    persist() {},
    updGuest() {},
    today: () => "2026-12-31",
    L: values => values[0],
    fetch: async (_url, options) => {
      body = JSON.parse(options.body);
      return { ok: true, json: async () => ({ reply: JSON.stringify(reply) }) };
    }
  });
  const run = vm.runInContext(`${sessionCore}\n${aiSource}\nrunGstCheck`, context);
  const result = JSON.parse(JSON.stringify(await run({ state: "Bihar", type: "goods" })));
  assert.equal(body.stateless_workflow, true);
  assert.equal(body.plan_workflow, null);
  assert.match(result.d.toVerify[0], /goods in Bihar/);
  assert.equal(result.d.points.length, 1);
  assert.equal(result.d.nextSteps.length, 2);

  reply = { points: [] };
  await assert.rejects(run({ state: "Bihar" }), /incomplete/);
});

test("a zero selling price renders the financial summary without crashing", () => {
  const render = vm.runInNewContext(
    `${slice(viewsSource, "function wfCalculatedSummary(", "\nfunction pIdea()")}\nwfCalculatedSummary`,
    { T: en => en, esc: String, inr: value => `₹${value}`, hasInput: Boolean, planPricingNote: () => "" }
  );
  const unit = { contribution_before_cac_per_unit: -90, break_even_units_excluding_cac: null };
  assert.match(
    render({ unitEconomics: { ...unit, contribution_margin_percent: null } }, {}),
    /Contribution margin: —/
  );
  assert.match(
    render({ unitEconomics: { ...unit, contribution_margin_percent: 40 } }, {}),
    /Contribution margin: 40\.0%/
  );
});

test("GST result drops registration verdicts and keeps neutral guidance", () => {
  const normalize = vm.runInNewContext(
    `${slice(aiSource, "const GST_VERDICT", "async function runGstCheck")}\nnormalizeGstResult`,
    { L: values => values[0] }
  );
  const result = normalize({
    summary: "GST applies to goods and services. You do not need to register.",
    points: [
      { topic: "Turnover", answer: "Turnover is a key factor. Registration becomes mandatory if you exceed this limit." },
      { topic: "Online", answer: "Online sales does not automatically trigger GST registration." },
      { topic: "Customers", answer: "Selling to consumers affects your invoices." }
    ],
    toVerify: ["Confirm whether registration is mandatory in Bihar."],
    nextSteps: ["Check whether you must register on gst.gov.in."]
  });
  assert.equal(result.summary, "GST applies to goods and services.");
  assert.equal(result.points[0].answer, "Turnover is a key factor.");
  assert.match(result.points[1].answer, /Confirm the current rule on gst\.gov\.in/);
  assert.equal(result.points[2].answer, "Selling to consumers affects your invoices.");
  assert.equal(result.toVerify.length, 1);
  assert.equal(result.nextSteps[0], "Check whether you must register on gst.gov.in.");
});

function gstContext() {
  const context = vm.createContext({ L: values => values[0], sysText: () => "", today: () => "" });
  vm.runInContext(slice(aiSource, "const GST_VERDICT", "/* ---------- external connectors"), context);
  context.askJson = async prompt => {
    context.prompt = prompt;
    return { data: context.reply };
  };
  return context;
}

const rajasthan = {
  state: "Rajasthan", type: "goods", turn: "40 lakh to 1.5 crore",
  inter: "yes", online: "yes", b2b: "both"
};

test("GST prompt carries all six answers and open questions are specific", async () => {
  const context = gstContext();
  context.reply = { summary: "Your yearly sales matter most.", points: [], nextSteps: [] };
  const { d } = await context.runGstCheck(rajasthan);
  for (const line of [
    "State: Rajasthan", "Business type: goods", "Turnover: 40 lakh to 1.5 crore",
    "Interstate sales: yes", "Online sales: yes", "Customer type: both"
  ]) assert.ok(context.prompt.includes(line), line);
  assert.equal(d.toVerify.length, 3);
  assert.match(d.toVerify[0], /goods in Rajasthan/);
  assert.match(d.toVerify[1], /from Rajasthan to other states/);
  assert.match(d.toVerify[2], /online platform/);

  const local = await context.runGstCheck({
    ...rajasthan, state: "Kerala", inter: "no", online: "no", turn: "not sure"
  });
  assert.equal(local.d.toVerify.length, 2);
  assert.match(local.d.toVerify[1], /last 12 months/);
  assert.doesNotMatch(context.prompt, /Rajasthan|separate registration conditions/);
});

test("a removed GST verdict is replaced by the explanation for that topic", async () => {
  const context = gstContext();
  context.reply = {
    summary: "Your yearly sales matter most.",
    points: ["Turnover", "Supply", "Interstate", "Online", "Customers", "Extra"].map(topic => ({
      topic, answer: topic === "Interstate" ? "These have different tax rates." : "You must register."
    }))
  };
  const { d } = await context.runGstCheck(rajasthan);
  assert.match(d.points[0].answer, /total yearly sales/);
  assert.match(d.points[2].answer, /IGST instead of CGST and SGST/);
  assert.match(d.points[3].answer, /online platforms/);
});

test("GST next steps are always two or three separate actions", async () => {
  const context = gstContext();
  const stepsFor = async nextSteps => {
    context.reply = { summary: "Your yearly sales matter most.", points: [], nextSteps };
    return [...(await context.runGstCheck(rajasthan)).d.nextSteps];
  };
  assert.deepEqual(await stepsFor(["1. Visit gst.gov.in. 2. Keep records. 3. Ask a CA."]),
    ["Visit gst.gov.in.", "Keep records.", "Ask a CA."]);
  const filled = await stepsFor(["Visit gst.gov.in."]);
  assert.equal(filled.length, 3);
  assert.match(filled[1], /seller terms/);
  const safe = await stepsFor(["Visit gst.gov.in.", "You must register now."]);
  assert.equal(safe.length, 3);
  assert.ok(safe.every(step => typeof step === "string" && !/must register/.test(step)));
});

test("the GST glossary keeps all eight explained terms", () => {
  const context = vm.createContext({ console });
  const terms = vm.runInContext(`${read("data.js")}\nGLOSS.map(item => [item[0], item[1], item[2]])`, context);
  assert.deepEqual(
    [...terms].map(item => item[0]),
    ["CGST", "SGST", "IGST", "UTGST", "ITC", "HSN / SAC", "Composition scheme", "E-way bill"]
  );
  for (const term of terms) assert.ok(term[1] && term[2], term[0]);
  assert.match(viewsSource, /GST words explained[\s\S]*GLOSS\.map/);
});

test("GST check retries one broken Gemma answer and strips leaked JSON", async () => {
  const context = gstContext();
  let calls = 0;
  const failWith = message => {
    calls = 0;
    context.askJson = async () => {
      calls += 1;
      if (calls === 1) throw new Error(message);
      return { data: {
        summary: "Your yearly sales matter most.",
        points: [{ topic: "Customers", answer: "Keep invoices.”}]," }]
      } };
    };
    return context.runGstCheck(rajasthan);
  };
  const { d } = await failWith("Gemma repeated content and could not complete the Plan response.");
  assert.equal(calls, 2);
  assert.equal(d.points[0].answer, "Keep invoices.");
  await assert.rejects(failWith("Guest AI answer limit reached"), /limit/);
  assert.equal(calls, 1);
});

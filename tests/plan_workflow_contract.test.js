"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const source = fs.readFileSync(
  path.join(__dirname, "../frontend/js/ai.js"),
  "utf8"
);
const dataSource = fs.readFileSync(
  path.join(__dirname, "../frontend/js/data.js"),
  "utf8"
);
const sectionSource = dataSource.match(/const SEC15=(\[[^;]+\]);/);
assert.ok(sectionSource, "business plan section list should exist");
const planSections = vm.runInNewContext(sectionSource[1]);
const planState = {
  lang: "en",
  fields: [],
  profile: {},
  planWorkspace: {
    idea: { input: {} }, numbers: { input: {} },
    businessPlan: { input: {} }, funding: { input: {} }, pitch: { input: {} }
  }
};
const plan = vm.runInNewContext(
  `${source}\n({
    parsePlanJsonResponse,
    normalizePlanIdeaResult,
    planIdeaResultIssues,
    sanitizePlanIdeaUnsupportedClaims,
    planStructuredResultIssues,
    normalizePlanWorkflowResult,
    requestPlanWorkflowResult,
    planPromptRules,
    planWorkflowPrompt,
    planInput,
    capturePlanInput,
    planFundingStatus,
    planPricingNote,
    repairPlanResult,
    planSentenceProblem, softenPlanClaims, planFallbackText, addPlanFigures,
    planCarriedOver,
    planMismatchedDetails,
    applyPlanRecord,
    addPlanFigures,
    PLAN_FUNDING_AREAS,
    PLAN_PITCH_SECTIONS,
    sysText,
    validWorkflowResult
  })`,
  vm.createContext({
    console,
    MODES: [],
    SEC15: planSections,
    S: planState,
    authState: { status: "authenticated", user: { id: "u1" } },
    founderOnboarding: { profile: null },
    langName: () => "English",
    L: value => Array.isArray(value) ? value[0] : value,
    $$: () => planState.fields,
    hasInput: value => value !== null && value !== undefined && String(value).trim() !== ""
  })
);

function plain(value) {
  return JSON.parse(JSON.stringify(value));
}

function validIdea(overrides = {}) {
  return {
    concept_problem: "The specific problem is not yet confirmed.",
    target_segments: ["Founder-selected customers; segment is unverified."],
    demand_validation: "Demand is unknown until customer interviews are completed.",
    competitor_categories: [{
      category: "Existing alternatives",
      differentiation: "No differentiation is verified yet."
    }],
    revenue_models: ["Direct sale, if customers confirm willingness to pay."],
    startup_financial_considerations: "No costs were supplied; obtain quotes before spending.",
    operational_compliance_risks: ["Confirm applicable requirements with official sources."],
    experiments: [{
      test: "Ask prospective customers about the problem.",
      cost: "No cost estimate supplied.",
      success_signal: "Record customer responses without assuming demand."
    }],
    recommendation: "investigate_before_investing",
    recommendation_reason: "The idea needs customer validation before investment.",
    immediate_steps: ["Define the product and interview potential customers."],
    founder_facts: ["Business idea supplied by the founder."],
    estimates_and_assumptions: [],
    unknowns: ["Customer demand and local alternatives are unverified."],
    ...overrides
  };
}

function validNumbers(overrides = {}) {
  return {
    interpretation: "Current costs and demand need confirmation before expansion.",
    what_to_check: ["Confirm complete per-unit costs."],
    missing_inputs: ["Selling price"],
    priority_question: "What price will customers pay?",
    next_steps: ["Record a small test batch and its actual costs."],
    ...overrides
  };
}

function validFundingAssessment() {
  return {
    readiness_level: "developing",
    summary: "Several core details remain unverified; no funding outcome is implied.",
    areas: [
      ["Business model clarity", "Clarify how the business will earn revenue."],
      ["Customer problem and solution", "Confirm the problem with intended customers."],
      ["Demand and customer validation", "No validation evidence was provided."],
      ["Revenue model", "Pricing and repeat sales are unknown."],
      ["Supported financial assumptions and projections", "No financial projection is supported yet."],
      ["Founder capability and operational readiness", "Relevant experience and operating capacity are not provided."],
      ["Risks and compliance", "Check applicable requirements with official sources."],
      ["Funding requirement and intended use", "No request amount or use of funds is provided."],
      ["Missing information and documents", "Documents and missing evidence need to be listed."]
    ].map(([area, reason]) => ({ area, reason, status: "partial" })),
    missing_documents: ["Not provided."],
    next_steps: ["Document validation evidence and costs."]
  };
}

function validPitch(overrides = {}) {
  return {
    sections: [
      "Opening and business introduction",
      "Customer problem",
      "Proposed solution",
      "Target market and customer",
      "Business model",
      "Differentiation",
      "Evidence of validation",
      "Financial overview",
      "Funding amount requested",
      "Use of funds",
      "Milestones",
      "Closing statement"
    ].map(h => ({
      h,
      body: h === "Funding amount requested"
        ? "Not provided by the founder; no amount is assumed."
        : "Founder-provided details are limited; validate this point before relying on it."
    })),
    ...overrides
  };
}

function validBusinessPlan() {
  return {
    sections: planSections.map(h => ({
      h,
      body: `${h}: use only confirmed founder details and verify unknown requirements before acting.`
    }))
  };
}

test("Plan prompts do not inherit the short conversational answer limit", () => {
  assert.match(plan.sysText(), /Keep answers normally under 220 words/);
  assert.match(plan.planPromptRules(), /Follow the requested structured output and coverage/);
  assert.doesNotMatch(plan.planPromptRules(), /Keep answers normally under 220 words/);
});

test("accepts a valid structured idea assessment without retrying", async () => {
  let calls = 0;
  const result = await plan.requestPlanWorkflowResult(
    "idea",
    "assessment",
    "original prompt",
    {},
    async () => {
      calls += 1;
      return { data: validIdea() };
    }
  );

  assert.equal(calls, 1);
  assert.equal(result.recommendation, "investigate_before_investing");
  assert.equal(plan.validWorkflowResult("idea", "assessment", result), true);
});

test("rejects placeholder fields and repeated-token generation loops", () => {
  const issues = plan.planIdeaResultIssues(validIdea({
    concept_problem: "The problem is unclear. “”, “”, “”, “”, “”,",
    target_segments: ["..."],
    experiments: [{
      test: "...",
      cost: "Unknown",
      success_signal: "..."
    }]
  }));

  assert.ok(issues.includes("concept_problem"));
  assert.ok(issues.includes("target_segments"));
  assert.ok(issues.includes("experiments[].test/cost/success_signal"));
});

test("rejects unsupported cost figures but allows the stated budget as founder data", () => {
  const input = { idea: "Digital Products", budget: "10000" };
  const unsupported = plan.planIdeaResultIssues(validIdea({
    startup_financial_considerations: "Startup costs are estimated at INR 10,000.",
    experiments: [{
      test: "Offer a free sample to 5 prospective customers.",
      cost: "₹2,000 for design and marketing.",
      success_signal: "Record customer responses."
    }]
  }), input);

  assert.ok(unsupported.includes(
    "unverified monetary amount in startup_financial_considerations"
  ));
  assert.ok(unsupported.includes("unverified monetary amount in experiments[0].cost"));
  assert.ok(unsupported.includes(
    "unsupported numeric claim in experiments[0].test"
  ));
  assert.ok(unsupported.includes(
    "unsupported numeric claim in experiments[0].cost"
  ));
  assert.equal(plan.planIdeaResultIssues(validIdea({
    startup_financial_considerations:
      "With the available budget of ₹10,000, costs remain unknown until quoted."
  }), input).length, 0);
});

test("repairs an incomplete response and reports any fields still missing", async () => {
  let calls = 0;
  let repairPrompt = "";
  const result = await plan.requestPlanWorkflowResult(
    "idea",
    "assessment",
    "original prompt",
    {},
    async prompt => {
      calls += 1;
      if (calls === 1) {
        return {
          data: validIdea({
            recommendation: "consider",
            unknowns: []
          })
        };
      }
      repairPrompt = prompt;
      return { data: validIdea() };
    }
  );

  assert.equal(calls, 2);
  assert.match(repairPrompt, /recommendation/);
  assert.match(repairPrompt, /unknowns/);
  assert.equal(result.recommendation, "investigate_before_investing");

  await assert.rejects(
    plan.requestPlanWorkflowResult(
      "idea",
      "assessment",
      "original prompt",
      {},
      async () => ({ data: validIdea({ recommendation: "unclear" }) })
    ),
    error => error.code === "incomplete_plan_response" &&
      /recommendation/.test(error.message)
  );
});

test("retries unsupported cost claims without forwarding founder inputs as API options", async () => {
  const input = { idea: "Digital Products", budget: "10000" };
  let calls = 0;
  let repairPrompt = "";
  const result = await plan.requestPlanWorkflowResult(
    "idea",
    "assessment",
    "original prompt",
    { planIdeaInput: input, planWorkflow: "idea" },
    async (prompt, options) => {
      calls += 1;
      assert.equal(options.planIdeaInput, undefined);
      if (calls === 1) {
        return {
          data: validIdea({
            startup_financial_considerations: "Startup costs are estimated at ₹2,000."
          })
        };
      }
      repairPrompt = prompt;
      return {
        data: validIdea({
          startup_financial_considerations: "Startup costs are estimated at ₹2,000.",
          experiments: [{
            test: "Offer a sample for INR 500.",
            cost: "₹500 for design.",
            success_signal: "5 downloads within one month."
          }]
        })
      };
    }
  );

  assert.equal(calls, 2);
  assert.match(repairPrompt, /unverified monetary amount/);
  assert.equal(result.recommendation, "investigate_before_investing");
  assert.match(result.startup_financial_considerations, /No verified startup cost was supplied/);
  assert.match(result.experiments[0].cost, /No verified cost estimate was supplied/);
  assert.match(result.experiments[0].success_signal, /set a threshold only after collecting evidence/);
  assert.equal(plan.validWorkflowResult("idea", "assessment", result, input), true);
});

test("keeps a useful idea assessment in one call when Gemma suggests unpriced costs and sample sizes", async () => {
  const input = { idea: "Mango pickle", budget: "20000", fixedCosts: "5000" };
  let calls = 0;
  const result = await plan.requestPlanWorkflowResult(
    "idea", "assessment", "prompt", { planIdeaInput: input },
    async () => {
      calls += 1;
      return { data: validIdea({
        startup_financial_considerations: "Work out how many jars you can make with your ₹20,000 budget.",
        experiments: [
          { test: "Let 5-10 people taste the pickle. Cost: ₹500.", cost: "₹500 (ingredients)", success_signal: "People ask to buy a jar." }
        ],
        immediate_steps: ["1. Buy a few jars - this takes 2 days.", "Research local rules - cost: ₹300."],
        estimates_and_assumptions: ["Mangoes will cost about ₹5,000."]
      }) };
    }
  );
  assert.equal(calls, 1);
  assert.match(result.startup_financial_considerations, /₹20,000 budget/);
  assert.equal(result.experiments[0].test, "Let a few people taste the pickle.");
  assert.match(result.experiments[0].cost, /pay for ingredients/);
  assert.deepEqual([...result.immediate_steps], ["Buy a few jars - this takes a few days.", "Research local rules."]);
  assert.doesNotMatch(JSON.stringify(result), /₹(?:500|300|5,000)/);
});

test("removes advice that would mislead a founder, in English and Hindi", () => {
  const base = { idea: "Home cleaning", budget: "30000", stage: "run" };
  const wrong = [
    ["funding", "Gather three months of sales data, even if it's just estimates."],
    ["funding", "Check GDPR requirements for your website."],
    ["funding", "You have a budget of ₹30,000 for fixed costs."],
    ["businessPlan", "Your customers may be aged 25 to 35."],
    ["businessPlan", "You are just starting this business."],
    ["numbers", "This means you can cover your fixed costs with each sale."],
    ["numbers", "priority question"],
    ["businessPlan", "आपको अपने व्यवसाय के लिए GST पंजीकरण प्राप्त करना होगा।"],
    ["businessPlan", "आपको स्थानीय नगरपालिका कार्यालय से भी अनुमति प्राप्त करनी होगी।"],
    ["funding", "FSSAI लाइसेंस के लिए आवेदन करें।"]
  ];
  for (const [workflow, sentence] of wrong) {
    assert.notEqual(plan.planSentenceProblem(sentence, workflow, base, {}), "", sentence);
  }
  const fine = [
    "Your available budget is ₹30,000.",
    "Ask the GST portal whether registration applies to you.",
    "GST पोर्टल से पूछें कि क्या पंजीकरण आप पर लागू है।",
    "Keep your sales records in one notebook."
  ];
  for (const sentence of fine) {
    assert.equal(plan.planSentenceProblem(sentence, "businessPlan", base, {}), "", sentence);
  }
});

test("a pitch reports customer evidence only in the founder's words", () => {
  const input = { idea: "Mango pickle", validation: "15 neighbours tasted samples", fundingAmount: "50000", useOfFunds: "Jars" };
  const result = plan.addPlanFigures("pitch", "concisePitch", {
    sections: [{ h: "Evidence of validation", body: "Fifteen neighbours gave positive feedback." }]
  }, input, null);
  assert.equal(result.sections[0].body, "So far: 15 neighbours tasted samples.");
  for (const sentence of [
    "I have spoken to fifteen neighbours who liked the samples I made.",
    "This means each sale covers my fixed costs and leaves a profit.",
    "Not provided: Any investor interest or approval."
  ]) assert.notEqual(plan.planSentenceProblem(sentence, "funding", input, {}), "", sentence);
  assert.equal(plan.planSentenceProblem("My neighbours liked the samples.", "funding",
    { ...input, validation: "15 neighbours liked my samples" }, {}), "");
});

test("a pitch with no funding amount makes no request and does not turn the budget into one", () => {
  const result = plan.addPlanFigures("pitch", "concisePitch", {
    sections: [
      { h: "Funding amount requested", body: "I am not requesting any money." },
      { h: "Use of funds", body: "I will use the ₹3,000 for wax." },
      { h: "Closing statement", body: "Thank you." }
    ]
  }, { idea: "Candles", budget: "3000" }, null);
  assert.deepEqual(plain(result.sections), [{ h: "Closing statement", body: "Thank you." }]);
});

test("retries malformed JSON once and preserves a clear parse error if it repeats", async () => {
  const malformed = new Error("AI returned invalid JSON.");
  malformed.code = "invalid_json";
  let calls = 0;
  let repairPrompt = "";
  const result = await plan.requestPlanWorkflowResult(
    "idea",
    "assessment",
    "original prompt",
    {},
    async prompt => {
      calls += 1;
      if (calls === 1) throw malformed;
      repairPrompt = prompt;
      return { data: validIdea() };
    }
  );

  assert.equal(calls, 2);
  assert.match(repairPrompt, /not valid JSON/);
  assert.equal(result.concept_problem, validIdea().concept_problem);
  assert.throws(
    () => plan.parsePlanJsonResponse("```json\n{ broken }\n```"),
    error => error.code === "invalid_json"
  );
  assert.throws(
    () => plan.parsePlanJsonResponse('{"value":"smart quote\u201d}'),
    error => error.code === "invalid_json"
  );
});

test("validates each Plan workflow against its own required output contract", () => {
  assert.equal(plan.validWorkflowResult("numbers", "assessment", validNumbers()), true);
  assert.equal(plan.validWorkflowResult("businessPlan", "generate", validBusinessPlan()), true);
  assert.equal(plan.validWorkflowResult("funding", "assessment", validFundingAssessment()), true);
  assert.equal(plan.validWorkflowResult("pitch", "concisePitch", validPitch()), true);

  assert.equal(plan.validWorkflowResult("numbers", "assessment", validNumbers({
    interpretation: ""
  })), false);
  assert.equal(plan.validWorkflowResult("businessPlan", "generate", {
    sections: validBusinessPlan().sections.slice(1)
  }), false);
  assert.equal(plan.validWorkflowResult("funding", "assessment", {
    ...validFundingAssessment(),
    areas: validFundingAssessment().areas.slice(0, 8)
  }), false);
  assert.equal(plan.validWorkflowResult("pitch", "concisePitch", validPitch({
    sections: validPitch().sections.map((section, index) =>
      index === 8 ? { ...section, body: "Funding requested: ₹10,000." } : section
    )
  })), false);
});

test("retries an incomplete structured response for non-Idea workflows", async () => {
  let calls = 0;
  let repairPrompt = "";
  const response = await plan.requestPlanWorkflowResult(
    "numbers",
    "assessment",
    "numbers prompt",
    { workflowInput: { idea: "Pickles" } },
    async prompt => {
      calls += 1;
      if (calls === 1) {
        return { data: validNumbers({ next_steps: [] }) };
      }
      repairPrompt = prompt;
      return { data: validNumbers() };
    }
  );
  assert.equal(calls, 2);
  assert.match(repairPrompt, /next_steps/);
  assert.deepEqual(plain(response.next_steps), validNumbers().next_steps);

  await assert.rejects(
    plan.requestPlanWorkflowResult(
      "numbers",
      "assessment",
      "numbers prompt",
      {},
      async () => ({ data: validNumbers({ interpretation: "" }) })
    ),
    error => error.code === "incomplete_plan_response" &&
      /interpretation/.test(error.message)
  );
});

test("retries malformed structured JSON for non-Idea workflows", async () => {
  const malformed = new Error("Invalid JSON");
  malformed.code = "invalid_json";
  let calls = 0;
  const result = await plan.requestPlanWorkflowResult(
    "numbers",
    "assessment",
    "numbers prompt",
    {},
    async () => {
      calls += 1;
      if (calls === 1) throw malformed;
      return { data: validNumbers() };
    }
  );
  assert.equal(calls, 2);
  assert.deepEqual(plain(result), validNumbers());
});

test("funding pitch uses its own contract and rejects inferred request amounts", () => {
  const input = { idea: "Pickle business", budget: "10000", fundingAmount: "" };
  const inventedAsk = validPitch({
    sections: validPitch().sections.map((section, index) =>
      index === 8 ? { ...section, body: "Funding requested: ₹10,000." } : section
    )
  });
  const issues = plan.planStructuredResultIssues(
    "pitch", "concisePitch", inventedAsk, input, {}
  );
  assert.ok(issues.includes("funding request must not be inferred from another amount"));
});

test("business plan rejects invented costs and budget-as-startup-cost confusion", () => {
  const input = { idea: "Pickle business", budget: "10000", startupCost: "" };
  const planData = validBusinessPlan();
  planData.sections[10].body =
    "The startup cost is ₹10,000; confirm the available budget before proceeding.";
  const issues = plan.planStructuredResultIssues(
    "businessPlan", "generate", planData, input, {}
  );
  assert.ok(issues.includes("available budget is presented as a startup cost"));
});

test("maps alternate field names and recommendation labels without inventing facts", () => {
  const wrapped = plan.parsePlanJsonResponse(`\`\`\`json
${JSON.stringify({ assessment: {
    concept_and_problem: "Problem not confirmed.",
    target_customers: "Founder-selected customers; unverified.",
    demand_and_validation: "Demand remains unknown.",
    competitors: ["Existing alternatives"],
    revenue_model: "Direct sale, if validated.",
    financial_considerations: "Costs not provided.",
    risks: ["Confirm relevant requirements."],
    validation_experiments: [{
      experiment: "Interview potential customers.",
      estimated_cost: "Not estimated.",
      success_metric: "Document responses."
    }],
    recommendation: "Investigate further before investing",
    rationale: "Demand has not been tested.",
    next_steps: "Define a customer interview question.",
    founder_provided_facts: ["Digital products"],
    assumptions_and_estimates: [],
    missing_information: ["Demand is unverified."]
  } })}
\`\`\``);
  const mapped = plain(plan.normalizePlanIdeaResult(wrapped));

  assert.equal(mapped.concept_problem, "Problem not confirmed.");
  assert.deepEqual(mapped.target_segments, ["Founder-selected customers; unverified."]);
  assert.equal(mapped.competitor_categories[0].category, "Existing alternatives");
  assert.match(mapped.competitor_categories[0].differentiation, /Not provided/);
  assert.equal(mapped.experiments[0].test, "Interview potential customers.");
  assert.equal(mapped.experiments[0].cost, "Not estimated.");
  assert.equal(mapped.recommendation, "investigate_before_investing");
  assert.deepEqual(mapped.immediate_steps, ["Define a customer interview question."]);
  assert.deepEqual(plain(plan.planIdeaResultIssues(mapped)), []);
});

test("maps equivalent Numbers, funding assessment, and pitch field names", () => {
  const numbers = plain(plan.normalizePlanWorkflowResult("numbers", "assessment", {
    explanation: "Costs and customer demand need validation.",
    checks: "Confirm the complete unit cost.",
    missing_information: ["Selling price"],
    most_important_question: "What price will customers pay?",
    actions: ["Record pilot costs."]
  }));
  assert.deepEqual(numbers.what_to_check, ["Confirm the complete unit cost."]);
  assert.deepEqual(numbers.missing_inputs, ["Selling price"]);
  assert.equal(numbers.priority_question, "What price will customers pay?");

  const funding = plain(plan.normalizePlanWorkflowResult("funding", "assessment", {
    funding_readiness: {
      readiness: "Developing",
      assessment_summary: "Demand evidence is incomplete.",
      assessment_areas: validFundingAssessment().areas.map(area => ({
        name: area.area,
        status: "In progress",
        evidence: area.reason
      })),
      documents_missing: ["Not provided."],
      actions: ["Collect validation evidence."]
    }
  }));
  assert.equal(funding.readiness_level, "developing");
  assert.equal(funding.areas[0].status, "partial");
  assert.equal(funding.areas[0].area, "Business model clarity");

  const pitch = plain(plan.normalizePlanWorkflowResult("pitch", "concisePitch", {
    pitch_sections: validPitch().sections.map(section => ({
      title: section.h,
      content: section.body
    }))
  }));
  assert.equal(pitch.sections.length, 12);
  assert.equal(pitch.sections[0].h, "Opening and business introduction");
});

const pickle = {
  idea: "Homemade mango pickle", problem: "Families miss homemade taste",
  customers: "Working families", location: "Jaipur", budget: "20000", stage: "idea",
  price: "150", variableCost: "90", monthlyFixed: "1500", monthlyUnits: "100"
};
const pickleResults = {
  unitEconomics: {
    contribution_before_cac_per_unit: 60, contribution_margin_percent: 40,
    break_even_units_excluding_cac: 25
  },
  monthlyProfitLoss: { revenue: 15000, operating_profit: 4500 }
};
const keyedPlan = overrides => Object.assign(
  Object.fromEntries(validBusinessPlan().sections.map(section => [section.h, section.body])),
  overrides
);
const keyedFunding = overrides => ({
  summary: "You can explain the product. Customer proof is the biggest gap.",
  areas: Object.fromEntries(plan.PLAN_FUNDING_AREAS.map(area =>
    [area, `${area}: gather the missing record and keep it in one folder.`]
  )),
  missing_documents: ["Bank statement", "PAN card", "Supplier quotes"],
  next_steps: ["Test with customers.", "Record each sale.", "Collect quotes."],
  ...overrides
});

test("the current idea replaces an unrelated saved profile in the form and the prompt", () => {
  planState.profile = {
    biz: "PixelCraft", type: "Digital Products", target_customers: "Startups needing logos",
    equipment: "MacBook", city: "Jaipur", budget: "75000", goal: "Sell logo templates"
  };
  planState.planWorkspace.businessPlan.input = { idea: "Homemade mango pickle", budget: "20000" };
  const input = plan.planInput("businessPlan");
  assert.equal(input.customers, "");
  assert.equal(input.equipment, "");
  assert.equal(input.location, "Jaipur");
  assert.equal(input.budget, "20000");
  for (const [workflow, action] of [
    ["idea", "assessment"], ["numbers", "assessment"], ["businessPlan", "generate"],
    ["funding", "assessment"], ["pitch", "concisePitch"]
  ]) {
    const prompt = plan.planWorkflowPrompt(workflow, action, input, {});
    assert.match(prompt, /Homemade mango pickle/);
    assert.doesNotMatch(prompt, /PixelCraft|Digital Products|logo|MacBook|75,?000/);
  }

  planState.planWorkspace.businessPlan.input = { idea: "Digital planner templates" };
  assert.equal(plan.planInput("businessPlan").customers, "Startups needing logos");
});

test("an untouched prefilled field is not saved as something the founder typed", () => {
  planState.planWorkspace.idea.input = { idea: "Homemade mango pickle" };
  planState.fields = [
    { dataset: { wf: "idea.idea" }, value: "Homemade mango pickle", defaultValue: "Digital Products" },
    { dataset: { wf: "idea.customers" }, value: "Startups needing logos", defaultValue: "Startups needing logos" },
    { dataset: { wf: "idea.problem" }, value: "Families miss homemade taste", defaultValue: "" }
  ];
  const input = plan.capturePlanInput("idea");
  planState.fields = [];
  assert.equal(input.customers, "");
  assert.equal(input.problem, "Families miss homemade taste");
});

test("missing figures are listed and asked for instead of assumed", async () => {
  const result = await plan.requestPlanWorkflowResult(
    "numbers", "assessment", "prompt",
    { workflowInput: { idea: "Home cleaning", budget: "30000", monthlyFixed: "12000" } },
    async () => ({ data: validNumbers({ missing_inputs: [], priority_question: "" }) })
  );
  assert.ok(result.missing_inputs.includes("Selling price per unit"));
  assert.ok(result.missing_inputs.includes("Known one-time startup cost"));
  assert.ok(!result.missing_inputs.includes("Monthly fixed costs"));
  assert.match(result.priority_question, /price/);
});

test("calculated results are stated by the app and model figures are not repeated", async () => {
  const result = await plan.requestPlanWorkflowResult(
    "numbers", "assessment", "prompt",
    { workflowInput: pickle, authoritativeCalculations: pickleResults },
    async () => ({ data: validNumbers({
      interpretation: "Your profit is INR 4,500 before fixed costs. Jar and oil costs matter most."
    }) })
  );
  assert.match(result.interpretation, /₹60 after its own cost/);
  assert.match(result.interpretation, /25 units a month to cover/);
  assert.match(result.interpretation, /profit of ₹4,500/);
  assert.doesNotMatch(result.interpretation, /before fixed costs/);
  assert.match(result.interpretation, /Jar and oil costs matter most/);
});

test("zero, at-cost and below-cost prices are explained without a break-even figure", () => {
  assert.match(plan.planPricingNote({ price: "0", variableCost: "90" }), /earn nothing.*cannot be calculated/);
  assert.match(plan.planPricingNote({ price: "90", variableCost: "90" }), /only covers the cost.*cannot be calculated/);
  assert.match(plan.planPricingNote({ price: "60", variableCost: "90" }), /₹30 below.*increase the loss/);
  assert.equal(plan.planPricingNote({ price: "150", variableCost: "90" }), "");
  assert.equal(plan.planPricingNote({ price: "", variableCost: "90" }), "");
});

test("business plan returns all 15 sections in order and separates budget from other figures", async () => {
  const reversed = Object.fromEntries(Object.entries(keyedPlan()).reverse());
  const result = await plan.requestPlanWorkflowResult(
    "businessPlan", "generate", "prompt",
    { workflowInput: { idea: "Homemade mango pickle", budget: "20000" } },
    async () => ({ data: reversed })
  );
  assert.deepEqual(plain(result.sections.map(section => section.h)), plain(planSections));
  const finance = result.sections[10].body;
  assert.match(finance, /Available starting budget \(the most you can spend\): ₹20,000/);
  assert.match(finance, /Estimated one-time startup cost: Not provided/);
  assert.match(finance, /External funding requested: Not provided/);
  assert.match(finance, /Possible monthly profit or loss: Cannot be calculated yet/);
  assert.match(finance, /Still needed: .*selling price per unit/);
});

test("business plan rejects missing, repeated and placeholder sections within two attempts", async () => {
  const incomplete = keyedPlan();
  delete incomplete["Risk assessment"];
  const same = "Speak to customers and write down exactly what they tell you.";
  const repeated = keyedPlan(Object.fromEntries(planSections.slice(0, 3).map(h => [h, same])));
  const placeholder = keyedPlan({ "Executive summary": "[Insert business name] will sell pickle to local families." });
  for (const bad of [incomplete, repeated, placeholder]) {
    let calls = 0;
    await assert.rejects(
      plan.requestPlanWorkflowResult("businessPlan", "generate", "prompt", { workflowInput: pickle },
        async () => { calls += 1; return { data: bad }; }),
      error => error.code === "incomplete_plan_response"
    );
    assert.equal(calls, 2);
  }
});

test("one unsupported sentence is removed without spending another answer", async () => {
  let calls = 0;
  const result = await plan.requestPlanWorkflowResult(
    "businessPlan", "generate", "prompt",
    { workflowInput: pickle, authoritativeCalculations: pickleResults },
    async () => {
      calls += 1;
      return { data: keyedPlan({
        "Market and competition assessment":
          "There is strong demand for pickles in Jaipur. Compare the jar sizes sold in nearby shops before you decide yours.",
        "Operations and sourcing":
          "Oil will cost ₹4,000 a month. Buy firm raw mangoes in season and dry them fully before mixing."
      }) };
    }
  );
  assert.equal(calls, 1);
  assert.equal(result.sections[5].body, "Compare the jar sizes sold in nearby shops before you decide yours.");
  assert.equal(result.sections[9].body, "Buy firm raw mangoes in season and dry them fully before mixing.");
});

test("supplied values cannot be contradicted and the budget is never a cost or a loan", () => {
  const problem = (sentence, input = pickle) => plan.planSentenceProblem(sentence, "businessPlan", input, {});
  assert.match(problem("Your selling price is not provided."), /contradicts/);
  assert.match(problem("Startup costs will be ₹20,000."), /budget is presented/);
  assert.match(problem("You need a loan of ₹20,000 beyond the budget."), /budget is presented/);
  assert.equal(problem("Your available budget is ₹20,000."), "");
  assert.match(problem("Each jar makes a profit of one hundred and fifty rupees."), /in words/);
  assert.equal(problem("The selling price is ₹150 per jar."), "");
  assert.match(problem("You are fully eligible for a loan."), /eligibility/);
  assert.match(problem("Your business is highly funding ready."), /readiness/);
  assert.equal(problem("Confirm whether you are eligible with the bank."), "");
});

test("prompts ask for risks and milestones specific to the submitted business", () => {
  const prompt = plan.planWorkflowPrompt("businessPlan", "generate", pickle, pickleResults);
  assert.match(prompt, /Risk assessment: three different things that could go wrong .*this exact product/);
  assert.match(prompt, /Implementation roadmap: ordered stages/);
  assert.match(prompt, /no dates/);
  assert.doesNotMatch(prompt, /\[Your data\]|undefined|null/);
});

test("funding status comes from supplied evidence, not from the model", async () => {
  const bare = plan.planFundingStatus({ idea: "Handmade candles", budget: "10000", stage: "idea" }, {});
  assert.equal(bare.readiness, "not_ready");
  assert.equal(bare.areas[7], "missing");
  assert.equal(plan.planFundingStatus({ validation: "None yet", revenue: "0" }, {}).areas[2], "missing");
  assert.equal(plan.planFundingStatus({ validation: "I haven't asked anyone" }, {}).areas[2], "missing");
  assert.equal(plan.planFundingStatus({ validation: "No survey, but 15 neighbours tasted it" }, {}).areas[2], "partial");

  const result = await plan.requestPlanWorkflowResult(
    "funding", "assessment", "prompt",
    { workflowInput: { idea: "Handmade candles", budget: "10000", documents: "Aadhaar, PAN" } },
    async () => ({ data: keyedFunding({
      readiness_level: "ready_to_discuss",
      summary: "Your business is highly funding ready. Start by testing with customers."
    }) })
  );
  assert.equal(result.readiness_level, "not_ready");
  assert.equal(result.summary, "Start by testing with customers.");
  assert.match(result.areas[7].reason, /Funding requested: not decided yet\. Your own available budget: ₹10,000/);
  assert.deepEqual(plain(result.missing_documents), ["Bank statement", "Supplier quotes"]);

  const strong = plan.planFundingStatus({
    ...pickle, experience: "10 years", skills: "Pickling", validation: "40 repeat buyers",
    revenue: "₹18,000 a month", fundingAmount: "50000", useOfFunds: "Sealing machine",
    documents: "PAN, FSSAI registration"
  }, pickleResults);
  assert.equal(strong.readiness, "ready_to_discuss");
});

test("pitches use the business record and never the readiness assessment", () => {
  planState.planWorkspace.funding = {
    input: {}, outputInputs: { assessment: pickle }, assessment: { summary: "ASSESSMENT TEXT" }
  };
  const prompt = plan.planWorkflowPrompt("pitch", "concisePitch", pickle, {});
  assert.doesNotMatch(prompt, /ASSESSMENT TEXT|readiness assessment/i);
  assert.match(prompt, /write "Not provided" and no amount/);
});

test("registrations stay things to confirm and food rules appear only for food", () => {
  const candles = { idea: "Handmade scented candles", budget: "3000" };
  const problem = (sentence, input) => plan.planSentenceProblem(sentence, "businessPlan", input, {});
  assert.match(problem("You must register on the GST portal.", candles), /legal requirement/);
  assert.match(problem("Udyam registration is mandatory.", candles), /legal requirement/);
  assert.match(problem("You need to obtain GST registration, which you can do online.", candles), /legal requirement/);
  assert.match(problem("Aim to grow sales by 10% each month.", { ...candles, budget: "3100" }), /percentage/);
  assert.match(problem("Register your business with the Udyam portal.", candles), /legal requirement/);
  assert.equal(problem("Check whether Udyam registration applies to you.", candles), "");
  assert.equal(problem("Ask the municipal office whether you need a licence.", candles), "");
  assert.match(problem("Confirm labels with FSSAI.", candles), /not food/);
  assert.equal(problem("Confirm labels with FSSAI.", pickle), "");
  assert.match(plan.planWorkflowPrompt("businessPlan", "generate", pickle, {}), /FSSAI for food safety/);
  assert.doesNotMatch(plan.planWorkflowPrompt("businessPlan", "generate", candles, {}), /FSSAI/);
});

test("the funding assessment repeats supplied evidence and cannot deny it", async () => {
  const input = { ...pickle, validation: "15 neighbours tasted samples" };
  const result = await plan.requestPlanWorkflowResult(
    "funding", "assessment", "prompt",
    { workflowInput: input, authoritativeCalculations: pickleResults },
    async () => ({ data: keyedFunding({ areas: {
      ...keyedFunding().areas,
      "Demand and customer validation":
        "The record doesn't say how many people tried it. Ask each taster whether they would pay for a jar."
    } }) })
  );
  assert.equal(result.areas[2].status, "partial");
  assert.match(result.areas[2].reason, /^You reported: Customer validation so far: 15 neighbours tasted samples\./);
  assert.doesNotMatch(result.areas[2].reason, /how many people/);
});

test("a below-cost price is explained as a loss without implying that more sales help", async () => {
  const result = await plan.requestPlanWorkflowResult(
    "numbers", "assessment", "prompt",
    {
      workflowInput: { ...pickle, price: "60" },
      authoritativeCalculations: {
        unitEconomics: { contribution_before_cac_per_unit: -30, break_even_units_excluding_cac: null },
        monthlyProfitLoss: { revenue: 6000, operating_profit: -4500 }
      }
    },
    async () => ({ data: validNumbers() })
  );
  assert.match(result.interpretation, /₹30 below the cost of each unit/);
  assert.match(result.interpretation, /loss of ₹4,500/);
  assert.doesNotMatch(result.interpretation, /fewer sales would lower|cover your monthly fixed costs/);
});

test("the compliance section keeps official sources when every model sentence is unsafe", async () => {
  let calls = 0;
  const result = await plan.requestPlanWorkflowResult(
    "businessPlan", "generate", "prompt", { workflowInput: pickle },
    async () => {
      calls += 1;
      return { data: keyedPlan({
        "Registrations and compliance considerations": "You must obtain GST registration. FSSAI registration is mandatory."
      }) };
    }
  );
  assert.equal(calls, 1);
  assert.match(result.sections[12].body, /FSSAI about food safety.*GST portal.*Udyam portal/);
  assert.match(result.sections[12].body, /record of every sale/);
  assert.doesNotMatch(result.sections[12].body, /must obtain|mandatory/);
});

test("suggested head counts become plain advice while invented figures are dropped", async () => {
  let calls = 0;
  const result = await plan.requestPlanWorkflowResult(
    "idea", "assessment", "prompt", { planIdeaInput: { idea: "Candles", budget: "3000" } },
    async () => {
      calls += 1;
      return { data: validIdea({
        immediate_steps: ["Talk to 10 local customers.", "Spend 500 on adverts.", "Compare wax suppliers."],
        experiments: [
          { test: "Give 5-8 sample candles to neighbours.", cost: "Wax and wicks only.", success_signal: "They ask to buy." },
          { test: "Reach 2000 followers online.", cost: "Free.", success_signal: "People share it." }
        ]
      }) };
    }
  );
  assert.equal(calls, 1);
  assert.deepEqual(plain(result.immediate_steps), ["Talk to a few local customers.", "Compare wax suppliers."]);
  assert.equal(result.experiments.length, 1);
  assert.equal(result.experiments[0].test, "Give a few sample candles to neighbours.");
});

// ---- Jaipur pickle regression: the exact values saved during browser testing.
const digitalPlan = {
  idea: "Digital templates and business planning tools for small women-led businesses",
  problem: "Small entrepreneurs need affordable, easy-to-use tools to manage and promote their businesses.",
  customers: "Women entrepreneurs, home-based businesses and first-time founders",
  location: "Jaipur", budget: "10000", stage: "idea", experience: "First-time entrepreneur"
};
const jaipurPickle = {
  idea: "Homemade mango and lemon pickles",
  problem: "Convenient, homemade-style pickles with consistent quality",
  customers: "Jaipur households, working professionals and pickle enthusiasts",
  location: "Jaipur", budget: "10000", stage: "idea", experience: "First-time entrepreneur",
  skills: "Home food preparation; marketing skills to be developed",
  equipment: "Existing home kitchen; equipment availability to be confirmed",
  validation: "No confirmed customers or sales yet",
  revenue: "No revenue; business not yet launched",
  useOfFunds: "Initial ingredients, packaging, production equipment and marketing"
};

test("details left over from another business are caught before a Plan uses them", () => {
  const records = [{ inputs: digitalPlan, state: {} }];
  const changedOnlyTheIdea = { ...digitalPlan, idea: "Pickle", skills: "Making pickle" };
  const carried = plan.planCarriedOver("idea", changedOnlyTheIdea, records, {});
  assert.deepEqual(plain(carried.keys), ["problem", "customers"]);
  assert.equal(carried.from, digitalPlan.idea);

  // Location, budget, stage and experience belong to the founder, not to one business.
  assert.equal(plan.planCarriedOver("idea", jaipurPickle, records, {}), null);
  // The same business under a longer name is not a different business.
  assert.equal(plan.planCarriedOver("idea", { ...jaipurPickle, idea: "Pickle" },
    [{ inputs: jaipurPickle, state: {} }], {}), null);
  // A contaminated record saved earlier does not count as confirmation; the founder's answer does.
  const saved = { inputs: changedOnlyTheIdea, state: {} };
  assert.ok(plan.planCarriedOver("idea", changedOnlyTheIdea, [saved, ...records], {}));
  saved.state.keptDetails = "Pickle";
  assert.equal(plan.planCarriedOver("idea", changedOnlyTheIdea, [saved, ...records], {}), null);
  // Customers from a saved profile for another business are caught in the same way.
  assert.deepEqual(plain(plan.planCarriedOver("idea",
    { idea: "Pickle", customers: "Startups needing logos" }, [],
    { business_idea: "Digital logo design", target_customers: "Startups needing logos" }
  ).keys), ["customers"]);
  // One equal price is a coincidence; several equal figures are not.
  const priced = { inputs: { ...digitalPlan, price: "150", variableCost: "90" }, state: {} };
  assert.equal(plan.planCarriedOver("numbers", { idea: "Pickle", price: "150" }, [priced], {}), null);
  assert.ok(plan.planCarriedOver("numbers", { idea: "Pickle", price: "150", variableCost: "90" }, [priced], {}));
});

test("the Test Idea request holds only the current business", () => {
  const prompt = plan.planWorkflowPrompt("idea", "assessment", jaipurPickle, null);
  assert.match(prompt, /mango and lemon pickles/);
  assert.match(prompt, /Jaipur households/);
  assert.match(prompt, /similar business are not customers\./);
  assert.match(plan.planWorkflowPrompt("idea", "assessment", digitalPlan, null), /not customers, unless the record says/);
  assert.doesNotMatch(prompt, /Digital|templates|manage and promote/);
});

test("business owners are not presented as pickle buyers", () => {
  const problem = (text, input = jaipurPickle) => plan.planSentenceProblem(text, "idea", null, null, input);
  for (const text of [
    "Women entrepreneurs in Jaipur looking for a simple business opportunity.",
    "Home-based businesses needing a product to sell.",
    "Offer samples of your pickles to a few local women entrepreneurs."
  ]) assert.match(problem(text), /business owners/, text);
  for (const text of [
    "As a first-time entrepreneur, talk to customers before you spend.",
    "Jaipur households looking for convenient food items",
    "Working professionals seeking tasty snacks"
  ]) assert.equal(problem(text), "", text);
  // A founder who really sells to businesses may say so.
  assert.equal(problem("Women entrepreneurs who need templates", digitalPlan), "");
});

test("a Plan does not cite price records or popularity the founder did not supply", () => {
  const problem = text => plan.planSentenceProblem(text, "businessPlan", jaipurPickle, {});
  assert.match(problem("You will source mangoes based on the recorded market prices."), /price records/);
  assert.match(problem("Create a pricing strategy based on the AGMARKNET data."), /price records/);
  assert.match(problem("You have a good idea because homemade pickles are popular!"), /market claim/);
  assert.equal(problem("Ask two suppliers for a written quote."), "");
});

test("a Business Plan with no figures keeps 15 sections and leaves them unknown", () => {
  const sections = planSections.map(h => ({ h, body: `Talk to households in Jaipur about ${h.toLowerCase()} first.` }));
  const result = plan.addPlanFigures("businessPlan", "generate", { sections }, jaipurPickle, {});
  assert.deepEqual(plain(result.sections.map(section => section.h)), plain(planSections));
  const budget = result.sections[10].body;
  assert.match(budget, /most you can spend\): ₹10,000/);
  for (const name of ["one-time startup cost", "Working capital needed", "Selling price per unit", "Cost per unit", "External funding requested"]) {
    assert.match(budget, new RegExp(`${name}: Not provided`));
  }
  assert.match(budget, /Possible monthly profit or loss: Cannot be calculated yet/);
  assert.doesNotMatch(budget.replace("₹10,000", ""), /₹/);
});

function pitchWith(bodies = {}) {
  return { sections: plan.PLAN_PITCH_SECTIONS.map(h => ({ h, body: bodies[h] || "I plan to start small." })) };
}

test("a malformed or overclaiming pitch is corrected into clean spoken sentences", () => {
  const spoken = plain(plan.applyPlanRecord("pitch", "concisePitch", pitchWith({
    "Opening and business introduction": "My name is Asha. Score: 8/10.",
    "Customer problem": "People want pickles like you make at home.",
    "Proposed solution": '{"body": "I will make pickles"}',
    "Differentiation": "My “homemade” pickles have a style that is hard to find elsewhere.",
    "Evidence of validation": "I have already sold many jars.",
    "Financial overview": "I have a starting budget of ₹10,000. This will cover ingredients, packaging and equipment.",
    "Funding amount requested": "I am requesting ₹10,000.",
    "Closing statement": "I believe there’s a demand for quality pickles in Jaipur. Thank you for listening."
  }), jaipurPickle, {}));
  const body = name => spoken.sections.find(section => section.h === name).body;
  const all = spoken.sections.map(section => section.body).join(" ");
  assert.equal(body("Opening and business introduction"), "My name is Asha.");
  assert.match(body("Customer problem"), /Convenient, homemade-style pickles/);
  assert.match(body("Proposed solution"), /What I plan to offer is: Homemade mango and lemon pickles/);
  assert.match(body("Financial overview"), /^I have an available starting budget of ₹10,000\. .*will not guess at sales or profit/);
  assert.equal(body("Closing statement"), "Thank you for listening.");
  assert.doesNotMatch(all, /[{}"“”]|8\/10|hard to find|already sold|there.s a demand|will cover/);
  assert.equal(spoken.sections.length, plan.PLAN_PITCH_SECTIONS.length);
});

test("a missing funding amount is never fabricated and a supplied one is stated exactly", () => {
  const ask = input => {
    const data = plan.applyPlanRecord("pitch", "concisePitch", pitchWith({
      "Funding amount requested": "I am requesting ₹50,000 from investors."
    }), input, {});
    return plan.addPlanFigures("pitch", "concisePitch", data, input, {})
      .sections.find(section => section.h === "Funding amount requested")?.body;
  };
  assert.equal(ask(jaipurPickle), undefined);
  assert.equal(ask({ ...jaipurPickle, fundingAmount: "75000" }), "I am requesting ₹75,000.");
});

test("a success signal run into a test cost does not become something to buy", () => {
  const data = validIdea({ experiments: [
    { test: "Offer a few jars to friends. Cost: ₹500 (ingredients).", cost: "₹500, success signal: they buy some jars", success_signal: "They buy some jars" },
    { test: "Post pictures of your pickles. (free).", cost: "₹0, success signal: people comment", success_signal: "People comment" }
  ] });
  const fixed = plan.applyPlanRecord("idea", "assessment", data, jaipurPickle, null).experiments;
  assert.doesNotMatch(JSON.stringify(fixed.map(item => item.cost)), /success signal|₹/i);
  assert.equal(fixed[1].cost, "No cost.");
  assert.equal(fixed[1].test, "Post pictures of your pickles.");
});

test("a pitch from a nearly empty record never says 'Not provided' for the problem or customer", () => {
  const candles = { idea: "Handmade scented candles", location: "Shillong", budget: "3000" };
  const spoken = Object.fromEntries(plain(plan.applyPlanRecord("pitch", "concisePitch", pitchWith({
    "Customer problem": "Not provided.",
    "Differentiation": "Not provided.",
    "Target market and customer": "The people who would use these candles are those who would use the product or service themselves."
  }), candles, null)).sections.map(section => [section.h, section.body]));
  for (const heading of ["Customer problem", "Differentiation"]) {
    assert.equal(spoken[heading], "I still need to confirm this with customers.");
  }
  assert.equal(spoken["Target market and customer"],
    "The customers I hope to reach are people in Shillong who would use this themselves. I have not confirmed them yet.");
});

test("leftovers seen in live answers are corrected", () => {
  const spoken = Object.fromEntries(plain(plan.applyPlanRecord("pitch", "concisePitch", pitchWith({
    "Target market and customer": "People who might start or run a similar business are not customers, unless the offer is made for businesses.",
    "Differentiation": "My pickles will be made with a traditional home recipe.",
    "Financial overview": "I plan to manage my finances carefully.",
    "Closing statement": "I am confident my pickle will be popular in Jaipur. I am excited to begin."
  }), jaipurPickle, null)).sections.map(section => [section.h, section.body]));
  assert.match(spoken["Target market and customer"], /^My intended customers are: Jaipur households/);
  assert.doesNotMatch(spoken.Differentiation, /traditional/);
  assert.match(spoken["Financial overview"], /₹10,000/);
  assert.equal(spoken["Closing statement"], "I am excited to begin.");

  const idea = plan.applyPlanRecord("idea", "assessment", validIdea({
    recommendation_reason: "The idea has potential given the demand for convenient homemade products.",
    estimates_and_assumptions: [
      "Ingredient costs are based on current market prices. Sales may vary.",
      "The cost of ingredients is estimated to be relatively low.",
      "Ingredient costs are within a reasonable range for local produce."
    ],
    operational_compliance_risks: ["GST registration: Register for Goods and Services Tax (action: visit the GST portal)."]
  }), jaipurPickle, null);
  assert.equal(idea.recommendation_reason, "The idea has potential if there is demand for convenient homemade products.");
  assert.equal(idea.estimates_and_assumptions[0], "Costs are not known until you get real prices. Sales may vary.");
  assert.equal(idea.estimates_and_assumptions[1], "Costs are not known until you get real prices.");
  assert.equal(idea.estimates_and_assumptions.filter(line => line === "Costs are not known until you get real prices.").length, 1);
  assert.match(idea.operational_compliance_risks[0], /^GST: check on the GST portal whether it applies/);
});

// The form kept in the browser test on 1 January 2027.
const keptPickle = {
  idea: "Homemade mango and lemon pickles",
  problem: "Small entrepreneurs need affordable, easy-to-use tools to manage and promote their businesses.",
  customers: "Women entrepreneurs, home-based businesses and first-time founders",
  location: "Jaipur", budget: "10000", stage: "idea", skills: "Making pickle"
};

test("kept details that do not fit the product are questioned, not used", async () => {
  assert.deepEqual(plain(plan.planMismatchedDetails(keptPickle)), ["problem", "customers"]);
  const prompt = plan.planWorkflowPrompt("idea", "assessment", keptPickle, null);
  assert.doesNotMatch(prompt, /entrepreneurs need affordable|Women entrepreneurs/);
  assert.match(prompt, /NOT SUPPLIED: [^\n]*Customer problem/);
  assert.match(prompt, /local households, families/);

  const result = plain(await plan.requestPlanWorkflowResult("idea", "assessment", prompt, {
    planIdeaInput: keptPickle
  }, async () => ({ data: validIdea({
    target_segments: ["Local households who buy pickles"],
    competitor_categories: [
      { category: "Packaged brands from shops", differentiation: "Small batches with a homemade taste" },
      { category: "Pickles made at home", differentiation: "Saves the time of making them" }
    ],
    operational_compliance_risks: [
      "GST Registration: Understanding GST implications - Action: Register on the GST portal to comply with tax regulations.",
      "Municipal License - Risk: Operating without necessary permits.",
      "Spoilage: jars may leak. Action: check each seal."
    ],
    immediate_steps: ["Register on the GST portal to comply with tax regulations.", "Ask five neighbours to taste a sample."]
  }) })));
  assert.match(result.recommendation_reason, /^First check your form: the customer problem and intended customers/);
  assert.match(result.unknowns[0], /tools to manage and promote.*What do your buyers find hard/);
  assert.match(result.unknowns[1], /They run businesses/);
  assert.equal(result.unknowns.filter(item => /^(Customer problem|Intended customers): not supplied/.test(item)).length, 0);
  assert.match(result.founder_facts.find(item => item.startsWith("Intended customers")), /needs confirmation for this product/);
  assert.match(result.demand_validation, /^The groups above are possible buyers to check, not confirmed customers\./);
  assert.ok(result.competitor_categories.every(item => item.differentiation.startsWith("To test: ")));
  const rules = JSON.stringify([result.operational_compliance_risks, result.immediate_steps]);
  assert.doesNotMatch(rules, /Register on|necessary permits|comply/);
  assert.match(rules, /whether it applies to what you sell/);
  assert.match(rules, /whether your activity needs any permission/);
});

test("details that can fit the product are left alone", () => {
  for (const input of [
    jaipurPickle,
    { idea: "Homemade pickles", customers: "Local shops, restaurants and hotels" },
    { idea: "Homemade pickles", customers: "Jaipur households and home-based businesses" },
    { idea: "Logo templates", customers: "First-time founders", problem: "Small businesses need design tools" },
    { idea: "Tiffin service", customers: "", problem: "Startup founders have no time to cook lunch" }
  ]) assert.deepEqual(plain(plan.planMismatchedDetails(input)), [], input.idea);
});

// ---- The pickle example, with the faults seen in saved answers
const oldProblem = "Small entrepreneurs need affordable, easy-to-use tools to manage and promote their businesses.";
const oldCustomers = "Women entrepreneurs, home-based businesses and first-time founders";
const pickleIdea = {
  idea: "Homemade mango and lemon pickles", location: "Jaipur", budget: "10000", stage: "idea",
  experience: "First-time entrepreneur", skills: "Making pickles", equipment: "Not fully confirmed"
};

test("details from an unrelated business are left out of every Plan prompt", () => {
  const mixed = { ...pickleIdea, problem: oldProblem, customers: oldCustomers };
  for (const [workflow, action] of [
    ["idea", "assessment"], ["businessPlan", "generate"], ["funding", "assessment"], ["pitch", "concisePitch"]
  ]) {
    const prompt = plan.planWorkflowPrompt(workflow, action, mixed, {});
    assert.doesNotMatch(prompt, /Small entrepreneurs need|Women entrepreneurs, home-based/, workflow);
    assert.match(prompt, /Homemade mango and lemon pickles/);
  }
});

test("Funding readiness keeps wishes, approvals and the budget apart from evidence", async () => {
  const raw = {
    summary: "You know people want convenient pickles. You still need to confirm demand with customers.",
    areas: Object.fromEntries(plan.PLAN_FUNDING_AREAS.map(name => [name, "This still has to be checked with real buyers in Jaipur."])),
    missing_documents: ["Confirmation of FSSAI approval for your home kitchen", "Supplier quotes for mangoes and jars", "Notes from buyers"],
    next_steps: ["Talk to possible buyers in Jaipur.", "Get quotes from suppliers.", "Register with FSSAI for your kitchen."]
  };
  raw.areas["Risks and compliance"] = "Spoilage is a risk. Confirm you will get FSSAI approval for your kitchen.";
  raw.areas["Funding requirement and intended use"] = "You have a budget of ₹10,000, so explain to lenders how this money will be used.";
  const mixed = { ...pickleIdea, customers: oldCustomers };
  const result = plain(await plan.requestPlanWorkflowResult(
    "funding", "assessment", "prompt", { workflowInput: mixed, authoritativeCalculations: {} }, async () => ({ data: raw })
  ));
  const area = name => result.areas.find(item => item.area === name);
  const all = JSON.stringify(result);
  assert.match(result.summary, /^Check your form: the intended customers/);
  assert.doesNotMatch(all, /You know people|will get FSSAI approval|explain to lenders|Register with FSSAI/);
  assert.match(area("Funding requirement and intended use").reason, /not decided yet.*First work out your real costs/);
  assert.match(area("Supported financial assumptions and projections").reason, /nothing has been calculated/);
  assert.equal(area("Founder capability and operational readiness").status, "partial");
  assert.ok(result.missing_documents.includes("FSSAI registration papers, if they apply to your business"));
  assert.equal(result.sections, undefined);
});

test("the Business Plan does not claim a kitchen, suppliers, finished work or a registration", () => {
  const body = "You will work in small batches and keep a written record each time.";
  const sections = planSections.map(h => ({ h, body: `${body} (${h})` }));
  sections[1].body = `You will cook using your existing home kitchen. ${body}`;
  sections[2].body = `You’ve identified a need for homemade pickles. ${body}`;
  sections[9].body = `${body} You should confirm your kitchen by registering with FSSAI.`;
  sections[12].body = "You should register with the Udyam portal. Keep receipts for every sale and purchase you make.";
  const fixed = plain(plan.applyPlanRecord("businessPlan", "generate", { sections }, pickleIdea, {})).sections;
  assert.match(fixed[1].body, /cook using a suitable kitchen/);
  assert.match(fixed[2].body, /^You believe there is a need for/);
  assert.equal(fixed[9].body, body);
  assert.match(fixed[12].body, /^Keep receipts/);
  for (const claim of ["You already have the equipment for this.", "You have reliable suppliers in Jaipur.", "You have tested the recipe."]) {
    assert.notEqual(plan.planSentenceProblem(claim, "businessPlan", pickleIdea, {}), "", claim);
  }
  for (const fine of ["You have not confirmed your equipment yet.", "Check whether you have the tools you need."]) {
    assert.equal(plan.planSentenceProblem(fine, "businessPlan", pickleIdea, {}), "", fine);
  }
  assert.equal(plan.planSentenceProblem("You have a kitchen at home.", "businessPlan",
    { ...pickleIdea, equipment: "Home kitchen and steel utensils" }, {}), "");
});

test("a pitch before launch speaks of plans and possible customers", () => {
  const said = plain(plan.applyPlanRecord("pitch", "concisePitch", pitchWith({
    "Proposed solution": "I make mango and lemon pickles.",
    "Target market and customer": "My customers will be households in Jaipur."
  }), pickleIdea, {})).sections;
  const body = name => said.find(section => section.h === name).body;
  assert.equal(body("Proposed solution"), "I plan to make mango and lemon pickles.");
  assert.equal(body("Target market and customer"), "The customers I hope to reach are households in Jaipur. I still have to confirm that they would buy.");
});

test("a pitch form starts from the same business and never from unrelated details", () => {
  const before = planState.planWorkspace;
  planState.planWorkspace = {
    idea: { input: { ...pickleIdea, customers: oldCustomers } }, numbers: { input: { idea: "Candles", price: "90" } },
    businessPlan: { input: { idea: pickleIdea.idea, problem: "Families want small jars" } },
    funding: { input: { idea: pickleIdea.idea, validation: "None yet" } }, pitch: { input: {} }
  };
  try {
    const shared = plan.planInput("pitch");
    assert.equal(shared.idea, pickleIdea.idea);
    assert.equal(shared.budget, "10000");
    assert.equal(shared.problem, "Families want small jars");
    assert.equal(shared.validation, "None yet");
    assert.equal(shared.price, "");
    assert.equal(shared.customers, "");
    assert.deepEqual(plain(planState.planWorkspace.pitch.input), {});
    planState.planWorkspace.pitch.cleared = true;
    assert.equal(plan.planInput("pitch").validation, "");
  } finally {
    planState.planWorkspace = before;
  }
});

test("wording faults seen in live pickle answers are corrected", () => {
  const spoken = plain(plan.applyPlanRecord("pitch", "concisePitch", pitchWith({
    "Opening and business introduction": "I plan to offer these delicious pickles in Jaipur.",
    "Target market and customer": "I hope to sell to people who run similar businesses – unless they confirm a business purchase."
  }), pickleIdea, {})).sections;
  const body = name => spoken.find(section => section.h === name).body;
  assert.equal(body("Opening and business introduction"), "I plan to offer these pickles in Jaipur.");
  assert.equal(body("Target market and customer"),
    "The customers I hope to reach are households and people in Jaipur who would use this themselves. I have not confirmed them yet.");
  assert.equal(
    plan.softenPlanClaims("You can focus on creating high-quality pickles that people will enjoy. Check whether you can make a simple budget. Check whether you need to get FSSAI registration.", pickleIdea),
    "You can focus on creating pickles that people may enjoy. Make a simple budget. Check whether you need to get FSSAI registration."
  );
});

test("a pitch adds no personal story and keeps untested needs open", () => {
  const spoken = plain(plan.applyPlanRecord("pitch", "concisePitch", pitchWith({
    "Customer problem": "I believe many people enjoy pickles with their meals. It's something I personally use, and I will check whether others have the same need.",
    "Target market and customer": "My first customers will be households in Jaipur, as potential customers I have not confirmed."
  }), pickleIdea, {})).sections;
  const body = name => spoken.find(section => section.h === name).body;
  assert.equal(body("Customer problem"), "I believe many people enjoy pickles with their meals. I will check this with possible buyers.");
  assert.equal(body("Target market and customer"), "The customers I hope to reach are households in Jaipur. I still have to confirm that they would buy.");
  assert.equal(plan.softenPlanClaims("Confirm the label meets basic rules (check with local municipal office).", pickleIdea),
    "Confirm the label meets basic rules (check on the FSSAI website).");
});

test("equipment the founder has not confirmed is never stated as available", () => {
  const text = "You have access to basic kitchen equipment.";
  assert.equal(plan.softenPlanClaims(text, pickleIdea), "Which equipment you already have still needs to be confirmed.");
  assert.equal(plan.softenPlanClaims(text, { ...pickleIdea, equipment: "Kitchen equipment and steel utensils" }), text);
});

test("a market gap nobody checked is not stated, and missing information is named", () => {
  assert.equal(
    plan.softenPlanClaims("You’ve noticed that people may want homemade food products, but there isn't a readily available option for mango pickles in Jaipur. Talk to at least five people first.", pickleIdea),
    "You believe that people may want homemade food products. Talk to a few people first."
  );
  const areas = plan.PLAN_FUNDING_AREAS.map(area => ({ area, status: "missing", reason: plan.planFallbackText() }));
  const last = plain(plan.addPlanFigures("funding", "assessment", { summary: "x", areas, missing_documents: [], next_steps: [] }, pickleIdea, {})).areas[8];
  assert.match(last.reason, /^Not given yet: .*funding amount/i);
  const papers = plan.applyPlanRecord("funding", "assessment", { summary: "x", areas, next_steps: [], missing_documents: [
    "Notes from at least five potential customers", "A cost breakdown for a small batch (e.g., 20 jars)"
  ] }, pickleIdea, {}).missing_documents;
  assert.deepEqual(plain(papers), ["Notes from a few potential customers", "A cost breakdown for a small batch"]);
});

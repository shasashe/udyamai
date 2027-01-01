"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const coreSource = fs.readFileSync(
  path.join(__dirname, "../frontend/js/core.js"),
  "utf8"
);

function extract(source, start, end) {
  const startAt = source.indexOf(start);
  const endAt = source.indexOf(end, startAt);
  assert.notEqual(startAt, -1, `missing marker: ${start}`);
  assert.notEqual(endAt, -1, `missing marker: ${end}`);
  return source.slice(startAt, endAt);
}

test("fresh calculator defaults leave numeric inputs for the founder to choose", () => {
  const context = {};
  vm.runInNewContext(
    `${extract(coreSource, "const DEFAULT_CALC =", "\nconst DEFAULT_PLAN_WORKSPACE")}
    ${extract(coreSource, "function financialInputDefaults() {", "\nfunction financialInputStorageKey")}
    this.calc = DEFAULT_CALC();
    this.inputs = financialInputDefaults();`,
    context
  );

  assert.equal(context.calc.margin, "");
  assert.equal(context.inputs.ue.unitsPerCustomer, "");
  assert.equal(context.inputs.ue.price, "");
  assert.equal(context.inputs.ue.vc, "");
});

test("all eight calculator forms render blank for a fresh guest", () => {
  const viewsSource = fs.readFileSync(path.join(__dirname, "../frontend/js/views.js"), "utf8");
  const context = { document: { querySelector: () => null }, calculationHistoryMarkup: () => "" };
  const forms = vm.runInNewContext(
    `const esc = s => String(s ?? "");
    const L = a => Array.isArray(a) ? a[0] : a;
    ${extract(coreSource, "function financialInputDefaults() {", "\nfunction financialInputStorageKey")}
    const S = financialInputDefaults();
    ${viewsSource}
    [mStartup, mProduction, mSelling, mProfitLoss, mUnitEconomics, mBreakEven, mCashFlow, mScenarios]
      .map(form => form());`,
    context
  );
  assert.equal(forms.length, 8);
  for (const html of forms) {
    const values = [...html.matchAll(/<input [^>]*?value="([^"]*)"/g)].map(match => match[1]);
    assert.ok(values.length > 0);
    assert.deepEqual(values.filter(Boolean), []);
  }
});

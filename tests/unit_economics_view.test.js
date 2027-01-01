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

test("Money Unit Economics tab renders its own calculator, not Plan Numbers", () => {
  const context = {
    tab: "numbers",
    TABS: { money: [] },
    T: value => value,
    ph: () => "",
    mProduction: () => "production",
    mSelling: () => "selling",
    mProfitLoss: () => "profit-loss",
    mBreakEven: () => "break-even",
    mCashFlow: () => "cash-flow",
    mScenarios: () => "scenarios",
    mMarket: () => "market",
    pNumbers: () => "plan-numbers",
    mUnitEconomics: () => "unit-economics",
    mStartup: () => "startup"
  };
  vm.runInNewContext(
    `${extract(viewsSource, "function vMoney(){", "\nfunction vFinancialDashboard(")}\nthis.output = vMoney()`,
    context
  );

  assert.match(context.output, /unit-economics/);
  assert.doesNotMatch(context.output, /plan-numbers/);
});

test("Unit Economics view renders inputs, deterministic results and optional CAC", () => {
  const output = { innerHTML: "" };
  const calculations = [];
  const context = {
    S: {
      ue: {
        price: "600",
        vc: "250",
        fixed: "2000",
        units: "20",
        cac: "",
        unitsPerCustomer: "1"
      }
    },
    T: value => value,
    fld: (_id, label, value, options = {}) =>
      `<label>${label}<input value="${value}" ${options.attr || ""}></label>`,
    calcHistoryHost: type => `<div data-history="${type}"></div>`,
    $: selector => selector === "#ueOut" ? output : null,
    inr: value => `₹${Number(value).toFixed(2)}`,
    esc: value => String(value),
    recordCalculatedResult: (type, value) => calculations.push({ type, value })
  };

  const calculationHelpers = `
    const num = value => {
      const parsed = parseFloat(String(value ?? "").replace(/,/g, ""));
      return Number.isFinite(parsed) ? parsed : 0;
    };
    const hasInput = value =>
      value !== undefined && value !== null && String(value).trim() !== "";
    const negativeInputKeys = (input, keys) =>
      keys.filter(key => hasInput(input[key]) && num(input[key]) < 0);
  `;
  vm.runInNewContext(
    `${calculationHelpers}
    ${extract(coreSource, "function unitEconomics(o) {", "\nfunction scenarioCalculator(")}
    ${extract(viewsSource, "function mUnitEconomics(){", "\nfunction paintUE(")}
    ${extract(viewsSource, "function paintUE(){", "\nfunction mPrice(")}
    this.form = mUnitEconomics();
    paintUE();`,
    context
  );

  assert.match(context.form, /data-ue="price"/);
  assert.match(context.form, /data-ue="unitsPerCustomer"/);
  assert.match(context.form, /data-history="unitEconomics"/);
  assert.match(output.innerHTML, /₹350\.00/);
  assert.match(output.innerHTML, /₹12000\.00/);
  assert.doesNotMatch(output.innerHTML, /CAC/);
  assert.equal(calculations.at(-1).type, "unitEconomics");
  assert.equal(calculations.at(-1).value.profit, 5000);

  context.S.ue.cac = "30";
  vm.runInNewContext("paintUE()", context);
  assert.match(output.innerHTML, /CAC/);
});

test("Unit Economics renderer explains incomplete inputs instead of throwing", () => {
  const output = { innerHTML: "" };
  const context = {
    S: { ue: { price: "", vc: "", fixed: "", units: "" } },
    T: value => value,
    $: () => output,
    esc: value => String(value),
    recordCalculatedResult: () => {}
  };
  const calculationHelpers = `
    const num = value => Number(value) || 0;
    const hasInput = value =>
      value !== undefined && value !== null && String(value).trim() !== "";
    const negativeInputKeys = (input, keys) =>
      keys.filter(key => hasInput(input[key]) && num(input[key]) < 0);
  `;
  vm.runInNewContext(
    `${calculationHelpers}
    ${extract(coreSource, "function unitEconomics(o) {", "\nfunction scenarioCalculator(")}
    ${extract(viewsSource, "function paintUE(){", "\nfunction mPrice(")}
    paintUE();`,
    context
  );

  assert.match(output.innerHTML, /Enter price, vc, fixed, units\./);
});

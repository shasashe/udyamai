"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const js = name => fs.readFileSync(path.join(__dirname, "../frontend/js", name), "utf8");

function browser(store = new Map(), fetch = async () => assert.fail("no request expected")) {
  const context = vm.createContext({
    console, AbortController, setTimeout, clearTimeout, fetch,
    GUEST_AI_LIMIT: 20, matchMedia: () => ({ matches: true }),
    document: { querySelector: () => null, querySelectorAll: () => [], addEventListener() {} },
    localStorage: {
      getItem: key => store.get(key) ?? null,
      setItem: (key, value) => store.set(key, String(value)),
      removeItem: key => store.delete(key)
    }
  });
  context.window = context;
  vm.runInContext(js("core.js"), context);
  const run = code => vm.runInContext(code, context);
  return { run, store, state: () => JSON.parse(run("JSON.stringify(S)")) };
}

test("a guest never sees what an earlier founder left in the browser", async () => {
  const old = {
    lang: "hi", aiCount: 7,
    profile: { name: "Meera", biz: "Fire crackers", type: "Agriculture" },
    cfg: { cat: "agri" }, ue: { price: "500" }, products: [{ id: "p1", n: "Rocket" }],
    planWorkspace: { idea: { input: { idea: "fire crackers" } } }
  };
  const store = new Map([
    ["udyamai.v2", JSON.stringify(old)],
    ["udyamai.finance-inputs.guest.v1", JSON.stringify({ ue: { price: "500" } })]
  ]);
  const app = browser(store);
  const blank = JSON.parse(app.run("JSON.stringify(privateStateDefaults())"));
  app.run("loadLocal()");
  const state = app.state();
  assert.equal(state.lang, "hi");
  assert.equal(state.aiCount, 7);
  for (const key of Object.keys(blank)) assert.deepEqual(state[key], blank[key], key);
  assert.doesNotMatch(store.get("udyamai.v2"), /Meera|crackers|agri|Rocket|500/);
  // The older records are set aside, not destroyed.
  assert.match(store.get("udyamai.device-legacy.v1"), /Meera/);
});

test("what a guest enters is never written to the browser", async () => {
  const app = browser();
  app.run('S.profile.name = "Guest person"; S.ue.price = "321"; S.planWorkspace.idea.input.idea = "secret idea"');
  await app.run("flush()");
  assert.doesNotMatch(JSON.stringify([...app.store]), /Guest person|321|secret idea/);
});

test("each account gets only its own browser data back", async () => {
  const app = browser();
  app.run('loadAccountState("a"); S.ue.price = "111"; S.products = [{ id: "pa" }]');
  await app.run("flush()");
  app.run("resetPrivateState()");
  assert.equal(app.state().ue.price, "");
  app.run('loadAccountState("b")');
  assert.equal(app.state().ue.price, "");
  assert.deepEqual(app.state().products, []);
  app.run('loadAccountState("a")');
  assert.equal(app.state().ue.price, "111");
  assert.deepEqual(app.state().products, [{ id: "pa" }]);
});

test("an answer that arrives after logout is dropped", async () => {
  let answer;
  const app = browser(new Map(), () => new Promise(resolve => { answer = resolve; }));
  const request = app.run('sessionFetch("/private").then(() => "used", error => isSessionChange(error) ? "dropped" : "error")');
  app.run("cancelSessionRequests()");
  answer({ ok: true });
  assert.equal(await request, "dropped");
});

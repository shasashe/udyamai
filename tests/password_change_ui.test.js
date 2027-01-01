"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const sessionCore = require("./session_core.js");

const mainSource = fs.readFileSync(
  path.join(__dirname, "../frontend/js/main.js"),
  "utf8"
);
const viewsSource = fs.readFileSync(
  path.join(__dirname, "../frontend/js/views.js"),
  "utf8"
);

function extract(source, start, end) {
  const startAt = source.indexOf(start);
  const endAt = source.indexOf(end, startAt);
  assert.notEqual(startAt, -1, `missing marker: ${start}`);
  assert.notEqual(endAt, -1, `missing marker: ${end}`);
  return source.slice(startAt, endAt);
}

test("profile password form requires current, new and matching confirmation fields", () => {
  const context = {
    T: value => value,
    fld: (id, label, value, options) =>
      `<input id="${id}" type="${options.type}" value="${value}" ${options.attr}>`
  };
  vm.runInNewContext(
    `${extract(viewsSource, "function passwordChangeFormHTML(){", "\nfunction openProfile(){")}
    this.html = passwordChangeFormHTML();`,
    context
  );

  assert.match(context.html, /id="account_current_password".*autocomplete="current-password"/);
  assert.match(context.html, /id="account_new_password".*minlength="12"/);
  assert.match(context.html, /id="account_confirm_password".*autocomplete="new-password"/);
  assert.match(context.html, /data-a="passwordchange"/);
});

test("password form submits to the authenticated endpoint and clears secrets on success", async () => {
  const fields = {
    "#account_current_password": { value: "current-password-value" },
    "#account_new_password": { value: "new-password-value-12" },
    "#account_confirm_password": { value: "new-password-value-12" },
    "#accountPasswordError": { hidden: false, textContent: "" },
    "#accountPasswordSubmit": {
      disabled: false,
      textContent: "Update password",
      isConnected: true
    },
    "#accountProfileForm": {}
  };
  let request;
  const messages = [];
  const context = {
    AbortController,
    AUTH_API: "http://127.0.0.1:8000/api/auth",
    val: id => fields[`#${id}`]?.value || "",
    $: selector => fields[selector] || null,
    T: value => value,
    toast: message => messages.push(message),
    console: { error: () => {} },
    fetch: async (url, options) => {
      request = { url, options };
      return { ok: true, json: async () => ({ success: true }) };
    }
  };
  vm.runInNewContext(
    `${sessionCore}
    ${extract(mainSource, "async function changeAccountPassword() {", "\nasync function submitAuth(")}
    this.change = changeAccountPassword;`,
    context
  );

  await context.change();

  assert.equal(request.url, "http://127.0.0.1:8000/api/auth/password");
  assert.equal(request.options.method, "POST");
  assert.equal(request.options.credentials, "include");
  assert.deepEqual(JSON.parse(request.options.body), {
    current_password: "current-password-value",
    new_password: "new-password-value-12"
  });
  assert.equal(fields["#account_current_password"].value, "");
  assert.equal(fields["#account_new_password"].value, "");
  assert.equal(fields["#account_confirm_password"].value, "");
  assert.equal(fields["#accountPasswordError"].hidden, true);
  assert.match(messages[0], /Password changed/);
});

test("password form rejects mismatched confirmation without sending credentials", async () => {
  const fields = {
    "#account_current_password": { value: "current-password-value" },
    "#account_new_password": { value: "new-password-value-12" },
    "#account_confirm_password": { value: "different-password-value" },
    "#accountPasswordError": { hidden: true, textContent: "" },
    "#accountPasswordSubmit": { disabled: false, isConnected: true }
  };
  let requests = 0;
  const context = {
    AbortController,
    val: id => fields[`#${id}`]?.value || "",
    $: selector => fields[selector] || null,
    T: value => value,
    toast: () => {},
    fetch: async () => { requests += 1; },
    console: { error: () => {} }
  };
  vm.runInNewContext(
    `${sessionCore}
    ${extract(mainSource, "async function changeAccountPassword() {", "\nasync function submitAuth(")}
    this.change = changeAccountPassword;`,
    context
  );

  await context.change();

  assert.equal(requests, 0);
  assert.equal(fields["#accountPasswordError"].hidden, false);
  assert.match(fields["#accountPasswordError"].textContent, /do not match/i);
});

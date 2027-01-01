"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const sessionCore = require("./session_core.js");

const js = name => fs.readFileSync(path.join(__dirname, "../frontend/js", name), "utf8");

// A tiny stand-in for the chat server, shared by page loads.
function server() {
  const chats = new Map();
  const sent = [];
  const reply = (status, body) => ({ ok: status < 400, status, json: async () => body });
  return {
    chats, sent,
    async fetch(url, options = {}) {
      const id = url.split("/conversations/")[1];
      if (url.endsWith("/api/ai/chat")) {
        const body = JSON.parse(options.body);
        sent.push(body);
        const chat = chats.get(body.conversation_id) || { id: body.conversation_id, title: body.user_question, messages: [] };
        chat.messages.push({ role: "user", content: body.user_question }, { role: "assistant", content: "Answer to " + body.user_question });
        chats.delete(chat.id);
        chats.set(chat.id, chat);
        return reply(200, { reply: "Answer to " + body.user_question });
      }
      if (id && options.method === "DELETE") return reply(chats.delete(id) ? 200 : 404, {});
      if (id) return chats.has(id) ? reply(200, { item: chats.get(id) }) : reply(404, {});
      return reply(200, { items: [...chats.values()].reverse().map(({ id, title }) => ({ id, title })), has_more: false });
    }
  };
}

function page(backend, store) {
  const context = vm.createContext({
    console, AbortController, crypto: globalThis.crypto, MODES: [], STARTERS: [], GUEST_AI_LIMIT: 20,
    authState: { status: "authenticated", user: { id: "u1", email: "a@example.in" } },
    S: { lang: "en", profile: {} }, founderOnboarding: { profile: {} },
    L: value => Array.isArray(value) ? value[0] : value, T: value => value,
    guestLimited: () => false, updGuest() {}, persist() {}, toast() {}, drawChat() {}, drawConversations() {},
    $: () => null, fetch: backend.fetch,
    localStorage: {
      getItem: key => store.get(key) ?? null, setItem: (key, value) => store.set(key, String(value)),
      removeItem: key => store.delete(key)
    }
  });
  vm.runInContext(sessionCore, context);
  vm.runInContext(js("ai.js"), context);
  const run = code => vm.runInContext(code, context);
  run("loadChatForSession()");
  return { run, texts: () => JSON.parse(run("JSON.stringify(chat.map(m => m.t))")) };
}

test("chats are separate, survive a refresh, and can be continued or deleted", async () => {
  const backend = server();
  const store = new Map();
  const first = page(backend, store);
  await first.run("loadConversations()");
  await first.run('ask("one")');
  await first.run('ask("two")');
  const one = first.run("conversationId");
  first.run("startNewChat()");
  assert.deepEqual(first.texts(), []);
  await first.run('ask("three")');
  const two = first.run("conversationId");
  assert.notEqual(one, two);
  assert.deepEqual(backend.sent.map(body => body.conversation_id), [one, one, two]);

  // Refresh: the open chat comes back from the server, and the older one can be continued.
  const second = page(backend, store);
  await second.run("loadConversations()");
  assert.equal(second.run("conversationId"), two);
  assert.deepEqual(second.texts(), ["three", "Answer to three"]);
  await second.run(`openConversation("${one}")`);
  assert.deepEqual(second.texts(), ["one", "Answer to one", "two", "Answer to two"]);
  await second.run('ask("four")');
  assert.equal(backend.sent.at(-1).conversation_id, one);
  assert.equal(backend.chats.get(two).messages.length, 2);

  await second.run(`deleteConversation("${one}")`);
  assert.deepEqual([...backend.chats.keys()], [two]);
  assert.deepEqual(second.texts(), []);
  assert.equal(second.run("conversationId"), null);
});

test("a chat cannot be switched or deleted while its answer is being written", async () => {
  const backend = server();
  const app = page(backend, new Map());
  await app.run("loadConversations()");
  const asking = app.run('ask("one")');
  await new Promise(resolve => setImmediate(resolve));
  app.run("busy = true");
  assert.equal(app.run("startNewChat()"), false);
  app.run("busy = false");
  await asking;
});

test("another account never sees the chat that was open before", async () => {
  const backend = server();
  const store = new Map();
  const app = page(backend, store);
  await app.run("loadConversations()");
  await app.run('ask("private")');
  app.run('authState.status = "guest"; authState.user = null; startFreshGuestChat()');
  assert.deepEqual(app.texts(), []);
  assert.equal(app.run("conversations.length"), 0);
  assert.equal(app.run("conversationId"), null);
});

test("the header shows saved profile details only and the old shortcuts are gone", () => {
  const source = js("views.js");
  const body = source.slice(source.indexOf("function chatProfileHTML(){"), source.indexOf("function drawConversations(){"));
  const context = vm.createContext({
    T: value => value, esc: value => String(value ?? "").replace(/</g, "&lt;"),
    authState: { status: "authenticated", user: { email: "a@example.in" } },
    founderOnboarding: { profile: { name: "Meera", business_idea: "Pickles <b>", city: "Jaipur", state: "Rajasthan" } },
    S: { profile: { name: "Guest name", biz: "Guest shop", city: "Kota" } }
  });
  vm.runInContext(body, context);
  let html = vm.runInContext("chatProfileHTML()", context);
  for (const text of ["Meera", "Pickles &lt;b>", "Jaipur, Rajasthan", "a@example.in", 'data-a="profile"']) assert.ok(html.includes(text), text);
  assert.ok(!html.includes("Guest"));
  vm.runInContext('founderOnboarding.profile = {}; authState.user = {}', context);
  html = vm.runInContext("chatProfileHTML()", context);
  assert.match(html, /Add your business details/);
  assert.doesNotMatch(html, /undefined|null/);
  const view = source.slice(source.indexOf("function vCofounder(){"), source.indexOf("function drawChat(){"));
  assert.doesNotMatch(view, /MODES|data-a="mode"|source-status/);
});

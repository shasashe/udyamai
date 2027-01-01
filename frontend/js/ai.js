
"use strict";
/* UdyamAI AI layer — local FastAPI + Ollama/Gemma */

let sampleFn = null;
let mode = "";
let chat = [];
let busy = false;
let ttsH = null;


// Account chats are saved by the server. The browser only remembers which one was open.
// Guest chats exist only in memory on this page and are never stored anywhere.
// (Older browser-only copies under udyamai.chat.* are left untouched.)
const CONVERSATIONS_API = "http://127.0.0.1:8000/api/ai/conversations";
const ACTIVE_CHAT_PREFIX = "udyamai.chat.active.v1.";
const ACCOUNT_CHAT_PREFIX = ACTIVE_CHAT_PREFIX + "account.";
let chatStorageKey = null;
let conversationId = null;
let conversations = [];
let conversationsHasMore = false;
let conversationsStatus = "loading";
let conversationsRequest = null;
let chatSwitch = 0;

function rememberConversation() {
  try {
    if (!chatStorageKey) return;
    if (conversationId) localStorage.setItem(chatStorageKey, conversationId);
    else localStorage.removeItem(chatStorageKey);
  } catch (error) {
    console.error("Could not remember the open chat:", error);
  }
}

function accountChatKey(user) {
  return user?.id ? ACCOUNT_CHAT_PREFIX + encodeURIComponent(user.id) : null;
}

function resetChats(key) {
  chatStorageKey = key;
  chatSwitch += 1;
  chat = [];
  busy = false;
  conversationId = null;
  conversations = [];
  conversationsHasMore = false;
  conversationsStatus = key ? "loading" : "ready";
  conversationsRequest = null;
}

// Used on a page refresh, where an account's open chat comes back.
function loadChatForSession() {
  if (authState.status === "authenticated") resetChats(accountChatKey(authState.user));
  else if (authState.status === "guest") resetChats(null);
}

// A login always starts an empty chat. Earlier account chats stay in the list.
function startFreshAccountChat(user) {
  resetChats(accountChatKey(user));
  rememberConversation();
}

function startFreshGuestChat() {
  resetChats(null);
}

async function conversationsFetch(path = "", options = {}) {
  const response = await sessionFetch(CONVERSATIONS_API + path, {
    credentials: "include",
    cache: "no-store",
    ...options
  });
  if (!response.ok) {
    const error = new Error("Chat history request failed.");
    error.status = response.status;
    throw error;
  }
  return response.json();
}

async function readConversation(id) {
  const { item } = await conversationsFetch("/" + encodeURIComponent(id));
  if (!item || !Array.isArray(item.messages)) throw new Error("Invalid chat response.");
  return item.messages.map(m => ({
    r: m.role === "user" ? "u" : "a",
    t: String(m.content ?? ""),
    src: []
  }));
}

// Loads the list and, after a page refresh, the chat that was open.
function loadConversations() {
  if (!chatStorageKey) return Promise.resolve();
  if (conversationsRequest) return conversationsRequest;
  const owner = chatStorageKey;
  const current = () => owner === chatStorageKey;
  const request = (async () => {
    try {
      const data = await conversationsFetch("?limit=50");
      if (!Array.isArray(data.items)) throw new Error("Invalid chat list response.");
      if (!current()) return;
      const firstLoad = conversationsStatus !== "ready";
      conversations = data.items;
      conversationsHasMore = data.has_more === true;
      if (firstLoad && !conversationId && !chat.length) {
        const started = chatSwitch;
        const saved = localStorage.getItem(owner);
        if (saved) {
          try {
            const messages = await readConversation(saved);
            if (current() && started === chatSwitch) {
              conversationId = saved;
              chat = messages;
            }
          } catch (error) {
            if (error.status !== 404) throw error;
            if (current() && started === chatSwitch) rememberConversation();
          }
        }
      }
      else if (firstLoad && conversationId && !busy && !conversationsHasMore &&
               !conversations.some(item => item.id === conversationId)) {
        // The open chat was never saved for this founder, so it cannot be continued.
        chat = [];
        conversationId = null;
        rememberConversation();
      }
      if (current()) conversationsStatus = "ready";
    } catch (error) {
      if (isSessionChange(error)) return;
      console.error("Could not load chats:", error);
      if (current()) conversationsStatus = "error";
    } finally {
      if (conversationsRequest === request) conversationsRequest = null;
      if (current()) drawChat();
    }
  })();
  conversationsRequest = request;
  return request;
}

async function loadOlderConversations() {
  const owner = chatStorageKey;
  try {
    const data = await conversationsFetch(`?limit=50&offset=${conversations.length}`);
    if (owner !== chatStorageKey) return;
    const known = new Set(conversations.map(item => item.id));
    conversations = [...conversations, ...data.items.filter(item => !known.has(item.id))];
    conversationsHasMore = data.has_more === true;
    drawConversations();
  } catch (error) {
    if (isSessionChange(error)) return;
    console.error("Could not load older chats:", error);
    toast(L(["Older chats could not be loaded. Please retry.", "पुरानी चैट लोड नहीं हो सकीं। फिर कोशिश करें।"]));
  }
}

function chatIsBusy() {
  if (!busy) return false;
  toast(L(["Please wait for this answer to finish.", "कृपया यह जवाब पूरा होने तक रुकें।"]));
  return true;
}

function startNewChat() {
  if (chatIsBusy()) return false;
  chatSwitch += 1;
  chat = [];
  conversationId = null;
  rememberConversation();
  drawChat();
  return true;
}

async function openConversation(id) {
  if (chatIsBusy() || id === conversationId) return;
  const started = ++chatSwitch;
  const owner = chatStorageKey;
  try {
    const messages = await readConversation(id);
    if (started !== chatSwitch || owner !== chatStorageKey || busy) return;
    conversationId = id;
    chat = messages;
    rememberConversation();
    drawChat();
    const box = $("#msgs");
    if (box) box.scrollTop = box.scrollHeight;
  } catch (error) {
    if (isSessionChange(error)) return;
    console.error("Could not open the chat:", error);
    toast(L(["This chat could not be opened. Please retry.", "यह चैट नहीं खुल सकी। फिर कोशिश करें।"]));
  }
}

async function deleteConversation(id) {
  if (chatIsBusy()) return;
  try {
    await conversationsFetch("/" + encodeURIComponent(id), { method: "DELETE" });
  } catch (error) {
    if (isSessionChange(error)) return;
    if (error.status !== 404) {
      console.error("Could not delete the chat:", error);
      toast(L(["The chat could not be deleted. Please retry.", "चैट नहीं हटाई जा सकी। फिर कोशिश करें।"]));
      return;
    }
  }
  conversations = conversations.filter(item => item.id !== id);
  if (id === conversationId) startNewChat();
  else drawConversations();
  toast(L(["Chat deleted.", "चैट हटा दी गई।"]));
}

function parsePlanJsonResponse(reply) {
  const cleaned = reply.trim()
    .replace(/^```(?:json)?\s*/i, "")
    .replace(/\s*```$/, "")
    .trim();

  try {
    return JSON.parse(cleaned);
  } catch {
    const start = cleaned.indexOf("{");
    const end = cleaned.lastIndexOf("}");
    if (start >= 0 && end > start) {
      try {
        return JSON.parse(cleaned.slice(start, end + 1));
      } catch {}
    }
    const error = new Error("AI returned invalid JSON. Please try again.");
    error.code = "invalid_json";
    throw error;
  }
}

async function getSample() {
  if (guestLimited()) return null;
  if (sampleFn !== null) return sampleFn || null;

  const callBackend = async (
    messages,
    userQuestion = "",
    financialContextText = "",
    responseTokens = 1800,
    statelessWorkflow = false,
    planFinancialInputs = null,
    planWorkflow = "",
    planAction = "",
    chatId = null
  ) => {
    const latestQuestion = userQuestion ||
      [...messages].reverse().find(item => item.role === "user")?.content ||
      "";
    const isConfirmedGuest = authState.status === "guest";
    const requestMessages = isConfirmedGuest
      ? messages
      : [{ role: "user", content: latestQuestion }];
    const response = await sessionFetch(
      "http://127.0.0.1:8000/api/ai/chat",
      {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          messages: requestMessages,
          user_question: latestQuestion,
          financial_context_text: isConfirmedGuest ? financialContextText : "",
          business_id: "default",
          ...(chatId ? { conversation_id: chatId } : {}),
          advisor_mode: mode || "",
          response_tokens: responseTokens,
          stateless_workflow: statelessWorkflow,
          plan_workflow: statelessWorkflow ? planWorkflow || null : null,
          ...(statelessWorkflow && planAction ? { plan_action: planAction } : {}),
          plan_financial_inputs: statelessWorkflow
            ? planFinancialInputs || {}
            : {},
          founder_profile: isConfirmedGuest
            ? {
                name: S.profile.name,
                preferred_language: S.lang,
                location: S.profile.city,
                business_idea: S.profile.biz,
                industry: S.profile.type,
                business_stage: S.profile.stage,
                budget: S.profile.budget,
                skills: S.profile.skills,
                equipment: S.profile.equipment,
                target_customers: S.profile.target_customers,
                goal: S.profile.goal
              }
            : statelessWorkflow
              ? {
                  name: planFounderProfile().name,
                  preferred_language: S.lang,
                  location: planFounderProfile().location || planFounderProfile().city,
                  business_idea: planFounderProfile().business_idea || planFounderProfile().type,
                  industry: planFounderProfile().industry || planFounderProfile().type,
                  business_stage: planFounderProfile().business_stage || planFounderProfile().stage,
                  budget: planFounderProfile().budget,
                  skills: planFounderProfile().skills,
                  equipment: planFounderProfile().equipment,
                  target_customers: planFounderProfile().target_customers,
                  goal: planFounderProfile().goal
                }
              : { preferred_language: S.lang }
        })
      }
    );

    const data = await response.json();

    if (!response.ok) {
      if (
        authState.status === "guest" &&
        data.detail?.guest_answers_used >= 20
      ) {
        guestUsageStatus = "ready";
        S.aiCount = data.detail.guest_answers_used;
        persist();
        updGuest();
      }
      const message = typeof data.detail === "string"
        ? data.detail
        : data.detail?.message || "AI server request failed.";
      const error = new Error(message);
      if (
        authState.status === "guest" &&
        (response.status === 429 || data.detail?.guest_answers_used >= 20)
      ) {
        error.code = "guest_limit";
      }
      throw error;
    }

    if (typeof data.reply !== "string") {
      throw new Error("Invalid AI server response.");
    }

    if (!data.reply.trim()) {
      throw new Error("AI server returned an empty response.");
    }

    if (
      authState.status === "guest" &&
      data.guest_limit_applies === true &&
      Number.isInteger(data.guest_answers_used)
    ) {
      guestUsageStatus = "ready";
      S.aiCount = Math.min(
        GUEST_AI_LIMIT,
        Math.max(0, data.guest_answers_used)
      );
      persist();
      updGuest();
    } else if (
      authState.status === "guest" &&
      data.authenticated === false &&
      data.guest_limit_applies === true
    ) {
      guestUsageStatus = "ready";
      bumpGuestAnswer();
    }
    return data.reply;
  };

  const sample = async (messages, userQuestion = "", financialContextText = "") => ({
    text: await callBackend(
      messages, userQuestion, financialContextText, 1800, false, null, "", "", conversationId
    ),
    sources: []
  });

  sample.json = async (
    prompt,
    {
      responseTokens = 1800,
      statelessWorkflow = false,
      planFinancialInputs = null,
      planWorkflow = "",
      planAction = ""
    } = {}
  ) => {
    const reply = await callBackend([
      {
        role: "user",
        content:
          prompt +
          "\n\nReturn only valid JSON. Do not include Markdown fences."
      }
    ], "", "", responseTokens, statelessWorkflow, planFinancialInputs, planWorkflow, planAction);
    return parsePlanJsonResponse(reply);
  };

  sampleFn = sample;
  return sampleFn;
}

const aiOff = () => toast(L([
  "AI is not available right now. Please try again later.",
  "अभी AI उपलब्ध नहीं है। कृपया बाद में कोशिश करें।"
]));

const aiFail = error => {
  if (isSessionChange(error)) return;
  if (error?.code === "guest_limit") {
    toast(L([
      "You have used all 20 free AI answers. Register or log in to continue.",
      "आपके 20 मुफ़्त AI जवाब पूरे हो गए हैं। आगे बढ़ने के लिए रजिस्टर करें या लॉग इन करें।"
    ]));
    updGuest();
    return;
  }
  toast(L([
    "Could not get an answer. Check that the AI server is running.",
    "जवाब नहीं मिला। जाँचें कि AI सर्वर चल रहा है।"
  ]));
};

const langName = () =>
  S.lang === "hi" ? "Hindi (Devanagari)" : "English";

const webOK = async () => false;

function ctxText() {
  const p = S.profile;
  const t = cashTotals();

  return `Founder profile: name=${p.name || "not provided"};
Business=${p.biz || "not provided"};
Activity=${p.type || "not provided"};
Location=${p.city || "not provided"};
Stage=${p.stage || "idea"};
Goal=${p.goal || "not provided"}.

Cash book totals (founder-entered, paid only):
Income ₹${t.in}, expenses ₹${t.out}.

Products: ${
    S.products.map(x =>
      `${x.name}: cost ₹${x.cost}, price ₹${x.price}`
    ).join("; ") || "none"
  }.

Price book: ${
    S.prices.slice(0, 12).map(x =>
      `${x.item}: ₹${x.price}/${x.unit} (${x.source})`
    ).join("; ") || "none"
  }.`;
}

function modeLine() {
  const m = MODES.find(x => x[0] === mode);
  return m
    ? ` Current mode: ${m[1][0]}. Focus on: ${m[2]}.`
    : "";
}

function sysText({ structured = false } = {}) {
  return `You are UdyamAI, a practical and trustworthy AI business co-founder
for women entrepreneurs, first-time founders and small businesses in India.

Reply in ${langName()} unless the founder uses another language.
Use simple language, Indian context and INR.

Never invent founder history, personal details, locations or previous decisions.
Never claim to have searched or verified information unless an actual source
was retrieved and checked.
Label founder-provided information [Your data].
Label illustrative figures [Estimate].
Do not invent market prices, official URLs, government schemes or eligibility.
Distinguish wholesale mandi prices from retail prices and supplier quotations.
Explain assumptions behind financial estimates.
For legal, GST, FSSAI and government scheme guidance, explain what needs
confirmation on the relevant official portal.
Give practical next actions and ask concise questions when information is missing.
${structured
    ? "Follow the requested structured output and coverage, even when it exceeds 220 words."
    : "Keep answers normally under 220 words."}
${modeLine()}`;
}

async function askJson(prompt, {
  web = false,
  responseTokens = 1800,
  statelessWorkflow = false,
  planFinancialInputs = null,
  planWorkflow = "",
  planAction = ""
} = {}) {
  if (guestLimited()) {
    const e = new Error("Guest AI answer limit reached");
    e.code = "guest_limit";
    throw e;
  }

  const s = await getSample();

  if (!s) {
    const e = new Error("AI unavailable");
    e.code = "off";
    throw e;
  }

  const data = await s.json(prompt, {
    responseTokens,
    statelessWorkflow,
    planFinancialInputs,
    planWorkflow,
    planAction
  });

  if (!data || typeof data !== "object") {
    throw new Error("AI returned an invalid response.");
  }

  return { data, web: false };
}

function govLinks(arr, n = 5) {
  return (arr || [])
    .filter(x => x && govUrl(x.url))
    .slice(0, n);
}

/* ---------- voice ---------- */

async function speak(text) {
  if (!("speechSynthesis" in window)) {
    toast(L([
      "Voice is not available in this browser.",
      "इस ब्राउज़र में आवाज़ उपलब्ध नहीं है।"
    ]));
    return;
  }

  window.speechSynthesis.cancel();

  const utterance = new SpeechSynthesisUtterance(
    text.replace(/\*\*/g, "")
      .replace(/\[(Verified|Your data|Estimate)\]/g, "")
      .slice(0, 1900)
  );

  utterance.lang = S.lang === "hi" ? "hi-IN" : "en-IN";
  window.speechSynthesis.speak(utterance);
}

/* ---------- chat ---------- */

async function ask(text) {
  if (busy || !text.trim()) return;
  const epoch = sessionEpoch;
  if (conversationsStatus === "loading") await loadConversations();
  if (epoch !== sessionEpoch) return;

  if (guestLimited()) {
    chat.push({ r: "a", failed: true, t: L([
      "You have used all 20 free AI answers. Register or log in to continue.",
      "आपके 20 मुफ़्त AI जवाब पूरे हो गए हैं। आगे बढ़ने के लिए रजिस्टर करें या लॉग इन करें।"
    ]) });
    drawChat();
    updGuest();
    return;
  }

  const s = await getSample();
  if (busy || epoch !== sessionEpoch) return;
  chatSwitch += 1;
  if (s && chatStorageKey && !conversationId) {
    conversationId = crypto.randomUUID();
    rememberConversation();
    conversations = [{ id: conversationId, title: text.trim().slice(0, 48) }, ...conversations];
  }
  chat.push({ r: "u", t: text });

  if (!s) {
    chat.push({
      r: "a",
      t: L([
        "AI is not available right now.",
        "अभी AI उपलब्ध नहीं है।"
      ])
    });
    drawChat();
    return;
  }

  // The server keeps no guest chat, so a guest's whole conversation goes with each question.
  const hist = chat.slice(0, -1).filter(c => c.t && !c.failed).map(c => ({
    role: c.r === "u" ? "user" : "assistant",
    content: c.t
  }));

  while (hist.length && hist[0].role !== "user") {
    hist.shift();
  }

  const msgs = [
    ...hist,
    {
      role: "user",
      content: text
    }
  ];
  const answer = { r: "a", t: "", live: true };
  chat.push(answer);

  busy = true;
  drawChat();

  try {
    const financialContextText = chat
      .slice(0, -2)
      .filter(message => message.r === "u")
      .map(message => message.t)
      .join("\n");
    const result = await s(msgs, text, financialContextText);
    const successfulReply = typeof result?.text === "string"
      ? result.text.trim()
      : "";

    if (!successfulReply) {
      throw new Error("AI returned an empty response.");
    }

    answer.t = successfulReply;

    answer.src = result.sources || [];
  } catch (e) {
    if (epoch !== sessionEpoch) return;
    answer.failed = true;
    if (e.code === "guest_limit") {
      answer.t = L([
        "You have used all 20 free AI answers. Register or log in to continue.",
        "आपके 20 मुफ़्त AI जवाब पूरे हो गए हैं। आगे बढ़ने के लिए रजिस्टर करें या लॉग इन करें।"
      ]);
      if (authState.status === "guest") {
        S.aiCount = GUEST_AI_LIMIT;
        persist();
      }
      updGuest();
    } else {
      answer.t = L([
        "Could not get an answer. Please try again.",
        "जवाब नहीं मिला। कृपया फिर कोशिश करें।"
      ]);
      aiFail(e);
    }
  }

  if (epoch !== sessionEpoch) return;
  answer.live = false;
  busy = false;
  void loadConversations();

  if (typeof view !== "undefined" && view === "cofounder") {
    drawChat();
  }
}

/* ---------- Structured Plan workspace ---------- */

// Describes only the Plan open on screen: false, true, or the running action.
const PLAN_BUSY = {
  get idea() { return planBusyState("idea"); },
  get numbers() { return planBusyState("numbers"); },
  get businessPlan() { return planBusyState("businessPlan"); },
  get funding() { return planBusyState("funding"); },
  get pitch() { return planBusyState("pitch"); }
};

function planInput(workflow) {
  const saved = S.planWorkspace[workflow].input || {};
  const profile = planFounderProfile();
  // Guest forms start blank, so a guest's other forms are not copied in either.
  const testedIdea = workflow !== "idea" && authState.status === "authenticated"
    ? S.planWorkspace.idea.input?.idea || "" : "";
  const typedIdea = saved.idea || testedIdea;
  // Details saved for one business must not fill in a plan for a different one.
  const sameBusiness = planIdeaMatchesProfile(typedIdea, profile);
  // A pitch is about a business already described in the other sections, so the same
  // business's details are offered there. Nothing is written back to those sections.
  const shared = {};
  if (workflow === "pitch" && authState.status === "authenticated" && !S.planWorkspace.pitch.cleared) {
    const plainIdea = value => String(value || "").trim().toLowerCase();
    for (const name of ["idea", "numbers", "businessPlan", "funding"]) {
      const other = S.planWorkspace[name]?.input || {};
      if (!hasInput(other.idea) || (typedIdea && plainIdea(other.idea) !== plainIdea(typedIdea))) continue;
      if (shared.idea && plainIdea(other.idea) !== plainIdea(shared.idea)) continue;
      for (const [key, value] of Object.entries(planCheckedInput(other))) {
        if (PLAN_WORKFLOW_FIELDS.pitch.includes(key) && hasInput(value)) shared[key] = value;
      }
    }
  }
  const idea = typedIdea || shared.idea ||
    profile.industry || profile.business_idea || profile.type || profile.biz || "";
  return Object.assign({
    idea,
    problem: "",
    customers: sameBusiness ? profile.target_customers || "" : "",
    location: profile.location || profile.city || "",
    budget: profile.budget || "",
    stage: profile.business_stage || profile.stage || "",
    experience: profile.experience || "",
    skills: profile.skills || "",
    equipment: sameBusiness ? profile.equipment || "" : "",
    product: "",
    marketing: "",
    sourcing: "",
    startupCost: "",
    price: "",
    variableCost: "",
    monthlyFixed: "",
    monthlyUnits: "",
    conservativeUnits: "",
    optimisticUnits: "",
    workingCapital: "",
    validation: "",
    revenue: "",
    fundingAmount: "",
    useOfFunds: "",
    documents: ""
  }, shared, saved);
}

const PLAN_GENERIC_WORDS = new Set((
  "a an and the of for in at on to from by with my our your new small home homemade handmade online local " +
  "business businesses women shop store startup sell selling products product service services work making make based"
).split(" "));

const planIdeaWords = text => String(text || "").toLowerCase()
  .match(/[\p{L}\p{M}\p{N}]+/gu)?.filter(word => word.length > 2 && !PLAN_GENERIC_WORDS.has(word))
  .map(word => word.slice(0, 5)) || [];

function planSameBusiness(first, second) {
  const words = new Set(planIdeaWords(first));
  const others = planIdeaWords(second);
  return !words.size || !others.length || others.some(word => words.has(word));
}

function planIdeaMatchesProfile(idea, profile) {
  return planSameBusiness(
    [profile.biz, profile.business_name, profile.type, profile.business_idea, profile.industry].join(" "),
    idea
  );
}

function planFounderProfile() {
  if (authState.status !== "authenticated") return {};
  return Object.assign({}, S.profile || {}, founderOnboarding.profile || {});
}

const PLAN_BUSINESS_TEXT_FIELDS = [
  "problem", "customers", "equipment", "product", "marketing", "sourcing",
  "validation", "revenue", "useOfFunds"
];
const PLAN_BUSINESS_NUMBER_FIELDS = [
  "startupCost", "workingCapital", "price", "variableCost", "monthlyFixed", "monthlyUnits",
  "conservativeUnits", "optimisticUnits", "fundingAmount"
];

// The form reopens with the last saved Plan. When only the idea is changed, the rest still
// describes the old business, so ask before it is used. Nothing is removed silently.
function planCarriedOver(workflow, input, records = planHistoryItems, profile = planFounderProfile()) {
  const idea = input.idea;
  if (records.some(item =>
    item.state?.keptDetails && samePlanInputs({ idea: item.state.keptDetails }, { idea })
  )) return null;
  const shown = PLAN_WORKFLOW_FIELDS[workflow];
  const same = (left, right) => hasInput(left) &&
    String(left).trim().toLowerCase() === String(right ?? "").trim().toLowerCase();
  const sources = [
    ...records.map(item => item.inputs),
    {
      idea: [profile.biz, profile.type, profile.business_idea, profile.industry].filter(Boolean).join(" "),
      customers: profile.target_customers,
      equipment: profile.equipment
    }
  ];
  let best = null;
  for (const source of sources) {
    if (!hasInput(source?.idea) || planSameBusiness(source.idea, idea)) continue;
    const match = fields => fields.filter(key => shown.includes(key) && same(input[key], source[key]));
    const text = match(PLAN_BUSINESS_TEXT_FIELDS);
    const numbers = match(PLAN_BUSINESS_NUMBER_FIELDS);
    // One equal price can be a coincidence; equal wording or several equal figures is not.
    if (!text.length && numbers.length < 2) continue;
    const keys = [...text, ...numbers];
    if (!best || keys.length > best.keys.length) best = { from: String(source.idea), idea, keys };
  }
  return best;
}

function capturePlanInput(workflow) {
  const state = S.planWorkspace[workflow];
  $$("#view [data-wf]").forEach(field => {
    const [scope, key] = field.dataset.wf.split(".");
    if (scope !== workflow) return;
    // An untouched prefilled value is not something the founder typed for this idea.
    if (
      state.input[key] === undefined &&
      typeof field.defaultValue === "string" &&
      field.value === field.defaultValue
    ) return;
    state.input[key] = field.value.trim();
  });
  return planInput(workflow);
}

const PLAN_FIELDS = {
  idea: ["Business idea", "व्यवसाय का विचार"],
  problem: ["Customer problem", "ग्राहक की समस्या"],
  customers: ["Intended customers", "इच्छित ग्राहक"],
  location: ["Location", "स्थान"],
  stage: ["Business stage", "कारोबार का चरण"],
  experience: ["Relevant experience", "संबंधित अनुभव"],
  skills: ["Skills", "कौशल"],
  equipment: ["Equipment already available", "उपलब्ध उपकरण"],
  product: ["Products or services", "उत्पाद या सेवाएँ"],
  marketing: ["Marketing ideas", "मार्केटिंग के विचार"],
  sourcing: ["Operations or sourcing details", "संचालन या स्रोत"],
  budget: ["Available starting budget", "शुरुआती उपलब्ध बजट"],
  startupCost: ["Known one-time startup cost", "ज्ञात एकमुश्त शुरुआती लागत"],
  workingCapital: ["Working capital needed", "ज़रूरी कार्यशील पूँजी"],
  price: ["Selling price per unit", "प्रति इकाई बिक्री मूल्य"],
  variableCost: ["Cost per unit", "प्रति इकाई लागत"],
  monthlyFixed: ["Monthly fixed costs", "मासिक स्थायी खर्च"],
  monthlyUnits: ["Expected units sold per month", "हर महीने अनुमानित बिक्री इकाइयाँ"],
  validation: ["Customer validation so far", "अब तक ग्राहक जाँच"],
  revenue: ["Current sales or revenue", "मौजूदा बिक्री या आय"],
  fundingAmount: ["Funding amount requested", "माँगी गई फ़ंडिंग राशि"],
  useOfFunds: ["Intended use of funds", "राशि का उपयोग"],
  documents: ["Documents already available", "पहले से उपलब्ध दस्तावेज़"]
};
const PLAN_MONEY_FIELDS = [
  "budget", "startupCost", "workingCapital", "price", "variableCost", "monthlyFixed", "fundingAmount"
];
const PLAN_COMMON_FIELDS = [
  "idea", "problem", "customers", "location", "stage", "experience", "skills", "equipment", "budget"
];
const PLAN_COST_FIELDS = [
  "price", "variableCost", "monthlyFixed", "monthlyUnits", "startupCost", "workingCapital"
];
const PLAN_WORKFLOW_FIELDS = {
  idea: PLAN_COMMON_FIELDS,
  numbers: ["idea", "location", "stage", "budget", ...PLAN_COST_FIELDS],
  businessPlan: [...PLAN_COMMON_FIELDS, "product", "marketing", "sourcing", ...PLAN_COST_FIELDS],
  funding: [
    ...PLAN_COMMON_FIELDS, ...PLAN_COST_FIELDS,
    "validation", "revenue", "fundingAmount", "useOfFunds", "documents"
  ],
  pitch: [
    ...PLAN_COMMON_FIELDS, ...PLAN_COST_FIELDS,
    "validation", "revenue", "fundingAmount", "useOfFunds"
  ]
};
const PLAN_STAGES = {
  idea: ["Idea stage, not started yet", "विचार, अभी शुरू नहीं"],
  start: ["Just starting", "शुरुआत"],
  run: ["Already operating", "चल रहा है"],
  grow: ["Operating and growing", "बढ़ रहा है"]
};

function planFieldValue(key, input) {
  const raw = String(input?.[key] ?? "").trim();
  if (!raw) return "";
  if (key === "stage") return PLAN_STAGES[raw] ? L(PLAN_STAGES[raw]) : raw;
  if (PLAN_MONEY_FIELDS.includes(key)) return planRupees(raw);
  return raw;
}

function planRupees(value) {
  const number = Number(value);
  return Number.isFinite(number)
    ? `${number < 0 ? "-" : ""}₹${Math.abs(number).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`
    : String(value);
}

function planMissingFields(input, workflow) {
  return PLAN_WORKFLOW_FIELDS[workflow].filter(key => !hasInput(input?.[key]));
}

function planFounderFacts(input, workflow) {
  return PLAN_WORKFLOW_FIELDS[workflow]
    .filter(key => hasInput(input?.[key]))
    .map(key => `${L(PLAN_FIELDS[key])}: ${planFieldValue(key, input)}`);
}

// Only what the founder supplied for this idea. The saved profile's business is left out.
function planContext(input, workflow) {
  const missing = planMissingFields(input, workflow).map(key => PLAN_FIELDS[key][0]);
  return `FACTS THE FOUNDER SUPPLIED
${planFounderFacts(input, workflow).map(line => `- ${line}`).join("\n")}
NOT SUPPLIED: ${missing.join("; ") || "nothing"}.`;
}

// Offers that are normally made for businesses, so business owners really can be the buyers.
const PLAN_BUSINESS_OFFER = /\b(?:templates?|software|apps?|websites?|design(?:s|ing)?|logos?|branding|digital|marketing|advertising|consult\w*|account\w*|bookkeeping|tax|training|coach\w*|courses?|workshops?|tools?|platforms?|packaging|printing|machines?|equipment|wholesale|corporate|stationery)\b|सॉफ्टवेयर|डिज़ाइन|मार्केटिंग|प्रशिक्षण|पैकेजिंग|मशीन/i;
const PLAN_BUSINESS_OWNERS = /\b(?:entrepreneurs?|founders?|business owners?|(?:home[- ]based|small) businesses|startups?)\b|उद्यमी|उद्यमियों|संस्थापक|कारोबारी/i;
const PLAN_BUSINESS_NEED = /\b(?:tools?|software|apps?|websites?|templates?|design|manag\w*|promot\w*|market\w*|bookkeeping|accounts?)\b|टूल|प्रचार|प्रबंध|मार्केटिंग|डिज़ाइन/i;

// Details that describe people who run businesses while the product is for everyday buyers.
// The founder may have chosen to keep them, so they are questioned, never silently used.
function planMismatchedDetails(input) {
  if (!hasInput(input?.idea) || PLAN_BUSINESS_OFFER.test(`${input.idea} ${input.product || ""}`)) return [];
  const groups = String(input.customers || "").split(/[,;/]|\band\b|और/i).filter(part => part.trim());
  return [
    ...(PLAN_BUSINESS_OWNERS.test(input.problem || "") && PLAN_BUSINESS_NEED.test(input.problem) ? ["problem"] : []),
    ...(groups.length && groups.every(part => PLAN_BUSINESS_OWNERS.test(part)) ? ["customers"] : [])
  ];
}

// What a result may reason from: the founder's record without the details in question.
function planCheckedInput(input) {
  const cleared = planMismatchedDetails(input).map(key => [key, ""]);
  return cleared.length ? Object.assign({}, input, Object.fromEntries(cleared)) : input;
}

// Tells the founder which of their details were left out of a result, and why.
function planMismatchNote(input) {
  const keys = planMismatchedDetails(input);
  if (!keys.length) return "";
  return L([
    `Check your form: the ${keys.map(key => key === "problem" ? "customer problem" : "intended customers").join(" and ")} you gave may not fit “${String(input.idea).trim()}”, so this result does not rely on ${keys.length > 1 ? "them" : "it"}.`,
    `अपना फ़ॉर्म जाँचें: आपकी दी हुई जानकारी (${keys.map(key => L(PLAN_FIELDS[key])).join(", ")}) शायद “${String(input.idea).trim()}” से मेल नहीं खाती, इसलिए यह नतीजा उस पर आधारित नहीं है।`
  ]);
}

// Says in plain words what the calculators returned, so amounts never change meaning.
function planFinancialReading(input, calculations) {
  const lines = [];
  const unit = calculations?.unitEconomics;
  const month = calculations?.monthlyProfitLoss;
  const startup = calculations?.startupBudget;
  const pricing = planPricingNote(input);
  if (pricing) lines.push(pricing);
  else if (unit) {
    const left = planRupees(unit.contribution_before_cac_per_unit);
    lines.push(L([
      `Each unit sold leaves ${left} after its own cost, to pay fixed costs first and then profit.`,
      `हर इकाई की बिक्री पर उसकी लागत के बाद ${left} बचते हैं, जिनसे पहले स्थायी खर्च और फिर लाभ निकलता है।`
    ]));
    if (hasInput(input.monthlyFixed) && unit.break_even_units_excluding_cac != null) {
      const units = unit.break_even_units_excluding_cac;
      lines.push(L([
        `You would need to sell ${units} units a month to cover your monthly fixed costs.`,
        `मासिक स्थायी खर्च निकालने के लिए महीने में ${units} इकाइयाँ बेचनी होंगी।`
      ]));
    }
  }
  if (!pricing && !unit && hasInput(input?.monthlyFixed)) {
    lines.push(L([
      `You pay ${planRupees(input.monthlyFixed)} in fixed costs every month, even with no sales. The selling price and the cost of one unit or job will show how many sales cover that.`,
      `बिक्री न होने पर भी हर महीने ${planRupees(input.monthlyFixed)} स्थायी खर्च देना होगा। एक इकाई या काम की कीमत और लागत से पता चलेगा कि इसे निकालने के लिए कितनी बिक्री चाहिए।`
    ]));
  }
  if (month) {
    const profit = month.operating_profit;
    const units = Number(input.monthlyUnits).toLocaleString("en-IN");
    lines.push(L([
      `If you sell ${units} units a month, sales would be ${planRupees(month.revenue)} and the result after unit and fixed costs would be a ${profit < 0 ? "loss" : "profit"} of ${planRupees(Math.abs(profit))}.`,
      `अगर महीने में ${units} इकाइयाँ बिकें तो बिक्री ${planRupees(month.revenue)} होगी और इकाई व स्थायी खर्च के बाद ${planRupees(Math.abs(profit))} का ${profit < 0 ? "घाटा" : "लाभ"} होगा।`
    ]));
    if (!pricing && Number(input.monthlyUnits) > 0) lines.push(L([
      `Every ₹1 increase in cost per unit would lower that monthly result by ${planRupees(input.monthlyUnits)}, and fewer sales would lower it too.`,
      `प्रति इकाई लागत ₹1 बढ़ने पर यह मासिक नतीजा ${planRupees(input.monthlyUnits)} घटेगा; कम बिक्री से भी घटेगा।`
    ]));
  }
  if (startup?.total_projected != null && startup.remaining_budget != null) {
    lines.push(startup.over_budget
      ? L([
          `Startup cost plus working capital is ${planRupees(startup.total_projected)}, which is ${planRupees(Math.abs(startup.remaining_budget))} more than your available budget.`,
          `शुरुआती लागत और कार्यशील पूँजी मिलाकर ${planRupees(startup.total_projected)} है, जो उपलब्ध बजट से ${planRupees(Math.abs(startup.remaining_budget))} अधिक है।`
        ])
      : L([
          `Startup cost plus working capital is ${planRupees(startup.total_projected)}, leaving ${planRupees(startup.remaining_budget)} of your available budget.`,
          `शुरुआती लागत और कार्यशील पूँजी मिलाकर ${planRupees(startup.total_projected)} है; उपलब्ध बजट में से ${planRupees(startup.remaining_budget)} बचेंगे।`
        ]));
  }
  if (lines.length) {
    lines.push(L([
      "These are calculations from your own figures, not a forecast.",
      "यह आपके आँकड़ों की गणना है, पूर्वानुमान नहीं।"
    ]));
  }
  return lines;
}

function planPricingNote(input) {
  if (!hasInput(input?.price) || !hasInput(input?.variableCost)) return "";
  const price = Number(input.price);
  const cost = Number(input.variableCost);
  if (!Number.isFinite(price) || !Number.isFinite(cost) || price > cost) return "";
  const noBreakEven = L([
    "A break-even point cannot be calculated until the price is higher than the cost per unit.",
    "जब तक कीमत प्रति इकाई लागत से ज़्यादा न हो, ब्रेक-ईवन नहीं निकाला जा सकता।"
  ]);
  if (price === 0) {
    return `${L([
      `At a selling price of ₹0 you earn nothing, and each unit costs you ${planRupees(cost)}. That can work for a free sample or trial, but it is not a selling price yet.`,
      `₹0 कीमत पर कोई कमाई नहीं होती और हर इकाई पर ${planRupees(cost)} खर्च होता है। यह मुफ़्त नमूने के लिए ठीक हो सकता है, पर यह बिक्री मूल्य नहीं है।`
    ])} ${noBreakEven}`;
  }
  if (price === cost) {
    return `${L([
      `Your price of ${planRupees(price)} only covers the cost of making each unit. Nothing is left for fixed costs or profit.`,
      `आपकी कीमत ${planRupees(price)} केवल हर इकाई की लागत निकालती है। स्थायी खर्च या लाभ के लिए कुछ नहीं बचता।`
    ])} ${noBreakEven}`;
  }
  return `${L([
    `Your price of ${planRupees(price)} is ${planRupees(cost - price)} below the cost of each unit, so selling more would increase the loss. Review the price or the cost before you sell at volume.`,
    `आपकी कीमत ${planRupees(price)} हर इकाई की लागत से ${planRupees(cost - price)} कम है, इसलिए ज़्यादा बेचने पर घाटा बढ़ेगा। बड़ी मात्रा में बेचने से पहले कीमत या लागत देखें।`
  ])} ${noBreakEven}`;
}

function ideaValidationMarkdown() {
  const state = S.planWorkspace.idea;
  const input = planInput("idea");
  const result = state.result;
  if (!result) return "";
  return `# Business idea validation

Idea: ${input.idea}

## Recommendation
${result.recommendation}: ${result.recommendation_reason}

## Concept and problem
${result.concept_problem}

## Target customers
${(result.target_segments || []).map(item => `- ${item}`).join("\n")}

## Demand validation
${result.demand_validation}

## Competitor categories and differentiation
${(result.competitor_categories || []).map(item =>
    `- ${item.category}: ${item.differentiation}`
  ).join("\n")}

## Revenue model
${(result.revenue_models || []).map(item => `- ${item}`).join("\n")}

## Startup finances
${result.startup_financial_considerations}

${[["Materials and equipment", "materials_and_equipment"], ["Packaging", "packaging"], ["Operations", "operations"], ["Safety and compliance", "compliance"]]
    .filter(([, key]) => result[key]).map(([title, key]) => `## ${title}\n${result[key]}\n\n`).join("")}## Risks
${(result.operational_compliance_risks || []).map(item => `- ${item}`).join("\n")}

## Low-cost experiments
${(result.experiments || []).map(item =>
    `- ${item.test} (cost: ${item.cost}; success signal: ${item.success_signal})`
  ).join("\n")}

## Immediate next steps
${(result.immediate_steps || []).map(item => `- ${item}`).join("\n")}

## Founder-provided facts
${(result.founder_facts || []).map(item => `- ${item}`).join("\n")}

## Estimates and assumptions
${(result.estimates_and_assumptions || []).map(item => `- ${item}`).join("\n")}

## Unknown or unverified
${(result.unknowns || []).map(item => `- ${item}`).join("\n")}
`;
}

const PLAN_FOOD = /\b(?:food|pickles?|achaa?r|snacks?|namkeen|bak(?:ery|ing|ed)|cakes?|cook(?:ing|ed)?|tiffin|meals?|sweets?|mithai|spices?|masala|juices?|tea|coffee|catering|restaurant|cafe|canteen|papad|dairy|milk|ghee|honey|jam|chocolates?|biscuits?)\b|अचार|खाना|खाद्य|मिठाई|मसाल|नमकीन|टिफ़िन|टिफिन|पापड़|दूध|बेकरी/i;

const planIsFood = input => PLAN_FOOD.test(`${input?.idea || ""} ${input?.product || ""}`);

function planPromptRules(input = null, pitch = false) {
  return `You are UdyamAI, a practical business co-founder for first-time entrepreneurs, women founders and small businesses in India.
Follow the requested structured output and coverage. Write in ${langName()} for someone with no business training: short sentences, everyday words. ${pitch
    ? 'These words will be spoken by the founder, so write only as "I" and "my". Never write "you".'
    : 'Address them as "you" and "your" throughout, not "we" or "the founder".'}
FACTS:
- The people who buy are those who would use the product or service themselves. People who might start or run a similar business are not customers${input && PLAN_SELLS_TO_BUSINESS.test(`${input.idea || ""} ${input.customers || ""}`) ? ", unless the record says the offer is made for businesses" : ""}.
- Use only the facts in the record below. Every other detail about this founder or business is unknown. Say so instead of filling it in. Do not add claims such as natural, organic, best or trusted.
- No market research was done. Write demand, customer behaviour and competition as things to check ("may", "check whether"), never as established. Name competitor types, not companies.
- Do not claim the founder is eligible for, or will get, any loan, scheme, licence or investment. Write registrations, licences and taxes only as things to confirm, never as required or not required. Official sources: ${planIsFood(input) ? "FSSAI for food safety, " : ""}the GST portal for tax, the Udyam portal for small-business registration, the local municipal office for premises.
MONEY:
- The available budget is the most the founder can spend. It is not a startup cost, not money already spent and not a loan request.
- Do not write any amount, price, percentage or sales figure that is not in the record.
${input?.stage === "idea" || !hasInput(input?.stage) ? `- Nothing has been made, tested or sold yet. Write every activity as a plan, never as done.
` : ""}- Mention equipment, a kitchen or workspace, recipes and suppliers only as something to arrange or confirm, unless the record lists them as available.
ADVICE:
- Make every point specific to this product or service, its location and its stage. Leave out points that would fit any business.
- Suggest steps one person can take cheaply, using what the founder already has.
Return only valid JSON: no Markdown, no square brackets inside text, no placeholders.${S.lang === "hi"
    ? "\nLANGUAGE: Write every sentence in simple Hindi, in Devanagari script. Only the headings, area names and codes given below stay in English."
    : ""}`;
}

const PLAN_PITCH_GUIDE = [
  "who I am, what I plan to make or offer, and where",
  "the everyday need this product or service could meet in daily life, as something I believe and will check",
  "what I plan to offer and how I plan to make or deliver it, without repeating the opening",
  "one or two everyday groups who would use it themselves, such as households, adding that I still have to confirm they would buy",
  "how I plan to sell and earn",
  "one specific thing I want to do differently and will test with buyers. Do not claim better quality",
  "what has been tested so far",
  "what money I have available and what I still need to find out",
  "the amount asked for, or Not provided",
  "what the requested money is for, or Not provided",
  "the next two or three things I will do, in order, such as talking to buyers, collecting quotes and a small trial",
  "a short, sincere ending that asks for feedback or advice"
];

const PLAN_SECTION_GUIDE = [
  "what is sold, to whom, where, the current stage and the next thing to prove",
  "what the business sells, how it will operate day to day and its current stage",
  "the customer's problem as the founder describes it, how the offer helps, and what still needs confirming",
  "each product or service, what affects its price and its main cost drivers",
  "who is most likely to buy first, when they would buy, and how to reach and question them",
  "labelled as assumptions to check: likely alternatives customers use now, and how to compare their price and quality locally",
  "why a customer might choose this founder, using the founder's real skills, and how to test that",
  "how money comes in, for example per item, per order or repeat orders, and what must be true for it to work",
  "two or three free or low-cost ways to reach first customers in this location",
  "materials, equipment, type of supplier, steps to make or deliver it, quality checks, and packaging or delivery",
  "what usually costs money when starting this exact type of business, which quotes to collect, and what most affects profit. Write no amounts and do not mention the budget",
  "three different things that could go wrong when making, storing, delivering or selling this exact product or service, each followed by one practical action to reduce it",
  "which registrations or rules may apply and which official source to ask about each, what records to keep from the first sale, and labels or safety information customers may expect",
  "ordered stages: preparation, testing with customers, first customers, operational setup, first sales, review. One concrete action each, no dates",
  "four things to record every week or month, what each one tells the founder, and what result would mean it is time to change something"
];

function planCalculationText(input, calculations) {
  const lines = planFinancialReading(input, calculations);
  return lines.length
    ? `CALCULATED RESULTS (already shown to the founder; explain, never recalculate or repeat the amounts)
${lines.map(line => `- ${line}`).join("\n")}`
    : "CALCULATED RESULTS: none, because the needed figures were not supplied.";
}

function planWorkflowPrompt(workflow, action, input, calculations) {
  if (workflow !== "numbers") input = planCheckedInput(input);
  const record = planContext(input, workflow);
  if (workflow === "idea") {
    const food = planIsFood(input);
    return `${planPromptRules(input)}

${record}

TASK: Help the founder decide whether this idea deserves a small, cheap test. Do not call it a success or a failure.
Do not invent numbers: say "a few" or "several" instead.
Return one JSON object with these fields:
- concept_problem: what is being offered and the problem it may solve.
- target_segments: two or three specific groups of people who may buy and use this exact product or service themselves${food ? ", such as local households, families, or people who already buy this item regularly" : ""}. They must fit the problem and the product. Leave out people who like making it themselves.
- demand_validation: what is not yet known about demand and the clearest sign that would show it.
- competitor_categories: two or three items. category is what those buyers use today instead of this exact product${food ? ", such as packaged brands from shops, local makers of the same item, or what families make at home" : ""}; name types only. differentiation is one idea to test that is specific to this product. Do not call it better, unique, fresher or higher quality.
- revenue_models: one to three ways this business could earn.
- startup_financial_considerations: which costs to find out first and why, for this type of business.
- materials_and_equipment: the kinds of ingredients or materials and basic tools this product needs, and what to check is already available. No quantities or recipe.
- packaging: what suits this exact product and what its label should say. No shelf life.
- operations: how one person could make, check, store and deliver it in small batches, and what to write down each time.
- operational_compliance_risks: three risks of making, storing, delivering or selling this offer, each with an action that reduces it. At most one may be about registrations or rules, and only as something to check.
- experiments: two or three cheap tests of this exact product with those buyers, such as ${food ? "a small tasting followed by asking who will pay for a pack, or taking a few pre-orders" : "showing a sample and asking who will pay, or taking a few pre-orders"}. test is what to do and with whom; cost is what the founder would need to spend on, or say it can be done free; success_signal is what customers would do, such as paying, pre-ordering or coming back.
- recommendation: ${hasInput(input.customers) || hasInput(input.problem)
      ? "the offer and who it is for are described, so choose proceed_pilot for a small cheap test, or investigate_before_investing if safety, rules or costs must be checked before any test"
      : "the customers and their problem are not described yet, so choose investigate_before_investing, or revise_idea if the offer itself is unclear"}.
- recommendation_reason: why, based only on the record, and what is still unproven.
- immediate_steps: three actions for this week, in order.
- estimates_and_assumptions: what you assumed.
- unknowns: the most important open questions.`;
  }
  if (workflow === "numbers") {
    return `${planPromptRules(input)}

${record}
${planCalculationText(input, calculations)}

TASK: Help the founder understand and improve these numbers. The app shows the figures and lists missing ones itself, so do not repeat any amount or unit count, and do not ask for a figure that is already in the record. ${["run", "grow"].includes(input.stage)
      ? "The figures are the founder's own estimates, not audited results."
      : "Nothing has been sold yet. The figures are plans, so say what would happen, not what is happening."}
Return one JSON object with these fields:
- interpretation: two or three sentences on what the numbers mean for this business, or what cannot be judged yet, and which assumption matters most.
- what_to_check: two or three costs or assumptions that are easy to miss in this type of business, and how to check each.
- priority_question: the single most useful question to answer next, or an empty string.
- next_steps: two or three practical actions to make the figures more reliable.`;
  }
  if (workflow === "businessPlan") {
    return `${planPromptRules(input)}

${record}
${planCalculationText(input, calculations)}

TASK: Write a practical business plan the founder can act on. Write each of the 15 sections in four or five full sentences, naming the actual materials, tasks, customers and places involved. Each section must add something new; do not repeat sentences.
${SEC15.map((heading, index) => `${index + 1}. ${heading}: ${PLAN_SECTION_GUIDE[index]}.`).join("\n")}
Write to the founder as "you" in every section. The app adds the figures to the budget section itself.
Return one JSON object with exactly these 15 headings as keys, in this order, each with its text as a string.`;
  }

  if (workflow === "pitch") {
    return `${planPromptRules(input, true)}

${record}
${planCalculationText(input, calculations)}

TASK: Write a concise spoken pitch of 60 to 90 seconds: one or two sentences per section, 170 to 210 words in total. It should sound like one honest person talking to an audience: each section leads into the next, and no idea or phrase is repeated. Do not add quantities, reactions or results that are not in the record.
${PLAN_PITCH_SECTIONS.map((heading, index) => `${index + 1}. ${heading}: ${PLAN_PITCH_GUIDE[index]}.`).join("\n")}
Plans are plans: say "I plan to" for anything not done yet. Do not say that customers want it, that there is demand, or that it is hard to find elsewhere. Do not say what the budget will cover.
Say "Not provided" for absent validation, revenue, requested amount or use of funds. ${hasInput(input.fundingAmount)
      ? `In "Funding amount requested", state ${planFieldValue("fundingAmount", input)}.`
      : 'In "Funding amount requested", write "Not provided" and no amount.'} Do not imply approval or investor interest.
Return one JSON object with exactly these 12 section names as keys, in this order, each with its text as a string.`;
  }
  const status = planFundingStatus(input, calculations);
  return `${planPromptRules(input)}

${record}
${planCalculationText(input, calculations)}

TASK: Assess how ready this founder is to talk to a lender or funder. Be honest and encouraging. Praise only what the record shows.
The app has already set each status from the record. Your reason must fit its status:
${PLAN_FUNDING_AREAS.map((area, index) => `- ${area}: ${status.areas[index]}`).join("\n")}
Speak to the founder as "you", never by name or as she or he. For each reason write two or three sentences: what you have told us, using the supplied detail; what evidence is still missing; and one practical way to fix it.
In "Risks and compliance", name two risks specific to this product or service and what to confirm. The funding requested and the available budget are different amounts; do not compare them.
Return one JSON object with these fields:
- summary: three sentences covering the real strengths, the biggest gap and the first thing to do.
- areas: an object with exactly the nine area names above as keys, each with its reason as a string.
- missing_documents: four to six records to prepare for a funding conversation, such as sales records, bank statements, supplier quotes or customer feedback notes, chosen for this business. For a registration or licence add: if it applies. Leave out ones already available.
- next_steps: three to five actions in order of importance.`;
}

async function requestPlanCalculation(calculation, inputs) {
  const response = await sessionFetch("http://127.0.0.1:8000/api/business/financial-calculate", {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ calculation, inputs })
  });
  const data = await response.json();
  if (!response.ok) {
    const message = typeof data.detail === "string"
      ? data.detail
      : "Financial calculation failed.";
    throw new Error(message);
  }
  if (!data.success || !data.result || typeof data.result !== "object") {
    throw new Error("Financial calculation returned an invalid response.");
  }
  return data.result;
}

async function planCalculations(input) {
  const validationErrors = [];
  const amountFields = {
    budget: "available budget",
    startupCost: "startup cost",
    workingCapital: "working capital",
    price: "selling price",
    variableCost: "variable cost",
    monthlyFixed: "monthly fixed costs",
    monthlyUnits: "monthly sales units",
    conservativeUnits: "lower sales units",
    optimisticUnits: "higher sales units"
  };
  for (const [key,label] of Object.entries(amountFields)) {
    if (!hasInput(input[key])) continue;
    const value = Number(input[key]);
    if (!Number.isFinite(value) || value < 0) {
      validationErrors.push(`${label} must be a finite non-negative number.`);
    }
  }
  if (validationErrors.length) return { validationErrors };
  const calculations = {};

  if (hasInput(input.price) && hasInput(input.variableCost)) {
    calculations.unitEconomics = await requestPlanCalculation("unit_economics", {
      price: input.price,
      vc: input.variableCost,
      fixed: input.monthlyFixed || undefined,
      units: input.monthlyUnits || undefined,
      unitsPerCustomer: "1"
    });
  }

  if (
    hasInput(input.price) &&
    hasInput(input.variableCost) &&
    hasInput(input.monthlyFixed) &&
    hasInput(input.monthlyUnits)
  ) {
    calculations.monthlyProfitLoss = await requestPlanCalculation("profit_loss", {
      units_sold: input.monthlyUnits,
      selling_price: input.price,
      cost_per_unit: input.variableCost,
      operating_expenses: { fixed: input.monthlyFixed }
    });
  }

  if (hasInput(input.startupCost) || hasInput(input.workingCapital)) {
    calculations.startupBudget = await requestPlanCalculation("startup", {
      other: input.startupCost || undefined,
      working_capital: input.workingCapital || undefined,
      available_budget: input.budget || undefined
    });
    const startup = calculations.startupBudget;
    if (!hasInput(input.startupCost)) startup.initial_investment = null;
    if (!hasInput(input.workingCapital)) startup.working_capital = null;
    if (!hasInput(input.startupCost) || !hasInput(input.workingCapital)) {
      startup.total_projected = null;
      startup.remaining_budget = null;
      startup.utilisation_percent = null;
      startup.over_budget = null;
    }
    if (!hasInput(input.budget)) {
      startup.available_budget = null;
      startup.remaining_budget = null;
      startup.utilisation_percent = null;
      startup.over_budget = null;
    }
  }

  if (
    hasInput(input.conservativeUnits) &&
    hasInput(input.monthlyUnits) &&
    hasInput(input.optimisticUnits) &&
    hasInput(input.price) &&
    hasInput(input.variableCost) &&
    hasInput(input.monthlyFixed)
  ) {
    calculations.scenarios = await requestPlanCalculation("scenario_comparison", {
      scenarios: {
        conservative: {
          units: input.conservativeUnits,
          price: input.price,
          costPerUnit: input.variableCost,
          fixedCosts: input.monthlyFixed
        },
        expected: {
          units: input.monthlyUnits,
          price: input.price,
          costPerUnit: input.variableCost,
          fixedCosts: input.monthlyFixed
        },
        optimistic: {
          units: input.optimisticUnits,
          price: input.price,
          costPerUnit: input.variableCost,
          fixedCosts: input.monthlyFixed
        }
      }
    });
  }
  return calculations;
}

function normalizePlanIdeaResult(data) {
  if (!data || typeof data !== "object" || Array.isArray(data)) return data;
  if (data.assessment && typeof data.assessment === "object") {
    return normalizePlanIdeaResult(data.assessment);
  }
  if (data.result && typeof data.result === "object") {
    return normalizePlanIdeaResult(data.result);
  }
  const normalized = Object.assign({}, data);
  const aliases = {
    concept_problem: ["concept_and_problem", "business_concept_and_problem"],
    target_segments: ["target_customer_segments", "target_customers"],
    demand_validation: ["potential_demand_and_validation", "demand_and_validation"],
    competitor_categories: ["competitor_categories_and_differentiation", "competitors"],
    revenue_models: ["possible_revenue_models", "revenue_model"],
    startup_financial_considerations: [
      "startup_costs_and_financial_considerations",
      "financial_considerations"
    ],
    operational_compliance_risks: ["operational_and_compliance_risks", "risks"],
    experiments: ["low_cost_validation_experiments", "validation_experiments"],
    recommendation_reason: ["recommendation_rationale", "rationale"],
    immediate_steps: ["immediate_practical_next_steps", "next_steps"],
    founder_facts: ["founder_provided_facts"],
    estimates_and_assumptions: ["assumptions_and_estimates"],
    unknowns: ["missing_information", "unknown_or_unverified"]
  };
  for (const [field, candidates] of Object.entries(aliases)) {
    if (normalized[field] !== undefined) continue;
    const alias = candidates.find(key => data[key] !== undefined);
    if (alias) normalized[field] = data[alias];
  }

  const recommendation = typeof normalized.recommendation === "string"
    ? normalized.recommendation.trim().toLowerCase().replace(/[^a-z0-9]+/g, "_")
    : "";
  const recommendations = {
    proceed: "proceed_pilot",
    proceed_with_pilot: "proceed_pilot",
    proceed_with_small_pilot: "proceed_pilot",
    proceed_with_a_small_pilot: "proceed_pilot",
    revise: "revise_idea",
    revise_the_idea: "revise_idea",
    investigate: "investigate_before_investing",
    investigate_further: "investigate_before_investing",
    investigate_further_before_investing: "investigate_before_investing"
  };
  if (recommendations[recommendation]) {
    normalized.recommendation = recommendations[recommendation];
  }

  for (const field of [
    "target_segments",
    "revenue_models",
    "operational_compliance_risks",
    "immediate_steps",
    "founder_facts",
    "estimates_and_assumptions",
    "unknowns"
  ]) {
    if (typeof normalized[field] === "string") normalized[field] = [normalized[field]];
  }
  if (Array.isArray(normalized.competitor_categories)) {
    normalized.competitor_categories = normalized.competitor_categories.map(item =>
      typeof item === "string"
        ? {
            category: item,
            differentiation: "Not provided; validate before relying on a differentiation claim."
          }
        : item && typeof item === "object"
          ? Object.assign({}, item, {
              category: item.category ?? item.competitor_category,
              differentiation: item.differentiation ?? item.differentiator
            })
          : item
    );
  }
  if (Array.isArray(normalized.experiments)) {
    normalized.experiments = normalized.experiments.map(item =>
      item && typeof item === "object"
        ? Object.assign({}, item, {
            test: item.test ?? item.experiment,
            cost: item.cost ?? item.estimated_cost,
            success_signal: item.success_signal ?? item.success_metric
          })
        : item
    );
  }
  return normalized;
}

const PLAN_CURRENCY_AMOUNT = /(?:₹\s*|INR\s*|Rs\.?\s*|rupees?\s+)(\d[\d,]*(?:\.\d+)?)/giu;
const PLAN_NUMERIC_LITERAL = /[\p{N}][\p{N},]*(?:\.[\p{N}]+)?/gu;

function normalizePlanNumber(value) {
  return [...String(value)].map(character => {
    const code = character.codePointAt(0);
    return code >= 0x0966 && code <= 0x096f
      ? String(code - 0x0966)
      : character;
  }).join("").replace(/,/g, "");
}

function planIdeaResultIssues(data, founderInput = null) {
  if (!data || typeof data !== "object" || Array.isArray(data)) {
    return ["response must be a JSON object"];
  }
  const usableText = value => {
    if (typeof value !== "string") return false;
    const text = value.trim();
    if (!text || /^(?:\.{2,}|…+|n\/?a|tbd|unknown)$/i.test(text)) return false;
    const tokens = text.match(/[\p{L}\p{N}]+|[^\s\p{L}\p{N}]/gu) || [];
    for (let width = 1; width <= 4; width += 1) {
      for (let start = 0; start + width * 5 <= tokens.length; start += 1) {
        const repeated = tokens.slice(start, start + width).join("\0");
        let count = 1;
        for (let offset = start + width; offset + width <= tokens.length; offset += width) {
          if (tokens.slice(offset, offset + width).join("\0") !== repeated) break;
          count += 1;
        }
        if (count >= 5) return false;
      }
    }
    return true;
  };
  const issues = [];
  const requiredText = [
    "concept_problem",
    "demand_validation",
    "startup_financial_considerations",
    "recommendation_reason"
  ];
  for (const field of requiredText) {
    if (!usableText(data[field])) {
      issues.push(field);
    }
  }
  const requiredLists = [
    "target_segments",
    "competitor_categories",
    "revenue_models",
    "operational_compliance_risks",
    "experiments",
    "immediate_steps",
    "founder_facts",
    "estimates_and_assumptions",
    "unknowns"
  ];
  for (const field of requiredLists) {
    if (!Array.isArray(data[field])) {
      issues.push(field);
    } else if (
      ["target_segments", "competitor_categories", "revenue_models",
        "operational_compliance_risks", "experiments", "immediate_steps",
        "unknowns"].includes(field) &&
      (!data[field].length || data[field].some(item =>
        typeof item === "string" ? !usableText(item) : !item
      ))
    ) {
      issues.push(field);
    }
  }
  for (const field of [
    "target_segments",
    "revenue_models",
    "operational_compliance_risks",
    "immediate_steps",
    "founder_facts",
    "estimates_and_assumptions",
    "unknowns"
  ]) {
    if (Array.isArray(data[field]) && data[field].some(item =>
      !usableText(item)
    )) {
      issues.push(field);
    }
  }
  if (Array.isArray(data.competitor_categories) && data.competitor_categories.some(item =>
    !item || !usableText(item.category) || !usableText(item.differentiation)
  )) {
    issues.push("competitor_categories[].category/differentiation");
  }
  if (Array.isArray(data.experiments) && data.experiments.some(item =>
    !item || !usableText(item.test) || !usableText(item.cost) ||
    !usableText(item.success_signal)
  )) {
    issues.push("experiments[].test/cost/success_signal");
  }
  if (![
    "proceed_pilot",
    "revise_idea",
    "investigate_before_investing"
  ].includes(data.recommendation)) {
    issues.push("recommendation");
  }
  if (founderInput && typeof founderInput === "object") {
    const founderNumbers = new Set(
      [...JSON.stringify(founderInput).matchAll(PLAN_NUMERIC_LITERAL)]
        .map(match => normalizePlanNumber(match[0]))
    );
    const founderAmounts = new Set(
      [...JSON.stringify(founderInput).matchAll(PLAN_CURRENCY_AMOUNT)]
        .map(match => normalizePlanNumber(match[1]))
    );
    const budget = normalizePlanNumber(founderInput.budget);
    const hasBudget = founderInput.budget !== undefined &&
      founderInput.budget !== null &&
      String(founderInput.budget).trim() !== "";
    const inspectAmounts = (value, field) => {
      if (typeof value === "string") {
        for (const match of value.matchAll(PLAN_NUMERIC_LITERAL)) {
          if (!founderNumbers.has(normalizePlanNumber(match[0]))) {
            issues.push(`unsupported numeric claim in ${field}`);
          }
        }
        for (const match of value.matchAll(PLAN_CURRENCY_AMOUNT)) {
          const amount = normalizePlanNumber(match[1]);
          const precedingText = value.slice(Math.max(0, match.index - 45), match.index);
          const followingText = value.slice(match.index + match[0].length, match.index + match[0].length + 20);
          const isSuppliedBudget = hasBudget && amount === budget &&
            /(?:\bbudget\b|बजट)/iu.test(`${precedingText} ${followingText}`);
          if (!founderAmounts.has(amount) && !isSuppliedBudget) {
            issues.push(`unverified monetary amount in ${field}`);
          }
        }
      } else if (Array.isArray(value)) {
        value.forEach((item, index) => inspectAmounts(item, `${field}[${index}]`));
      } else if (value && typeof value === "object") {
        Object.entries(value).forEach(([key, item]) =>
          inspectAmounts(item, field ? `${field}.${key}` : key)
        );
      }
    };
    inspectAmounts(data, "");
  }
  return [...new Set(issues)];
}

function sanitizePlanIdeaUnsupportedClaims(data, issues) {
  const sanitized = JSON.parse(JSON.stringify(data));
  const paths = new Set(issues.map(issue =>
    issue.replace(/^(?:unverified monetary amount|unsupported numeric claim) in /, "")
  ));
  const replace = (value, path) => {
    if (paths.has(path)) {
      if (path === "startup_financial_considerations") {
        return "No verified startup cost was supplied. Treat the available budget as a cap, not as an estimate, and obtain quotes before spending.";
      }
      if (/^experiments\[\d+\]\.cost$/.test(path)) {
        return "No verified cost estimate was supplied; confirm the cost before spending.";
      }
      if (/^experiments\[\d+\]\.success_signal$/.test(path)) {
        return "Record customer responses and whether they take the intended action; set a threshold only after collecting evidence.";
      }
      if (/^experiments\[\d+\]\.test$/.test(path)) {
        return "Offer a low-cost test and confirm any required cost before spending.";
      }
      if (/^immediate_steps\[\d+\]$/.test(path)) {
        return "Set numeric milestones only after collecting customer and cost evidence.";
      }
      if (path === "demand_validation") {
        return "Demand is unverified; gather customer feedback and distinguish interest from a paid commitment.";
      }
      if (/^estimates_and_assumptions\[\d+\]$/.test(path)) {
        return "No verified numeric estimate was supplied; confirm inputs before relying on one.";
      }
      return planFallbackText();
    }
    if (Array.isArray(value)) {
      return value.map((item, index) => replace(item, `${path}[${index}]`));
    }
    if (value && typeof value === "object") {
      return Object.fromEntries(Object.entries(value).map(([key, item]) => [
        key,
        replace(item, path ? `${path}.${key}` : key)
      ]));
    }
    return value;
  };
  return replace(sanitized, "");
}

const PLAN_PITCH_SECTIONS = [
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
];

const PLAN_FUNDING_AREAS = [
  "Business model clarity",
  "Customer problem and solution",
  "Demand and customer validation",
  "Revenue model",
  "Supported financial assumptions and projections",
  "Founder capability and operational readiness",
  "Risks and compliance",
  "Funding requirement and intended use",
  "Missing information and documents"
];

function planHasEvidence(value) {
  const text = String(value ?? "").trim();
  if (text.length > 60 || /[1-9]/.test(text)) return true;
  return !!text && !/^(?:0|no|none|nil|na|n\/a|nothing|not|(?:i |we )?(?:have not|haven['’]?t|did not|didn['’]?t)|zero|नहीं|कुछ नहीं|अभी नहीं|शून्य)(?:\b|[\s.,।]|$)/i.test(text);
}

const PLAN_NEW_FOUNDER = /\bfirst[- ]time\b|\bbeginner\b|\bno (?:\w+ ){0,2}experience\b|पहली बार|अनुभव नहीं/i;
const PLAN_UNCONFIRMED = /\b(?:to be|not (?:\w+ )?|un)confirmed\b|\bnot sure\b|पुष्टि (?:बाकी|नहीं)/i;

function planFundingStatus(input, calculations) {
  const has = key => hasInput(input?.[key]);
  const rate = (full, some) => full ? "supported" : some ? "partial" : "missing";
  const tested = planHasEvidence(input?.validation);
  const sales = planHasEvidence(input?.revenue);
  const figures = ["price", "variableCost", "monthlyFixed", "monthlyUnits"].filter(has).length;
  const documents = planHasEvidence(input?.documents);
  const registered = /udyam|fssai|gst|licen[cs]e|registration|उद्यम|लाइसेंस|पंजीकरण/i.test(input?.documents || "");
  const contribution = calculations?.unitEconomics?.contribution_before_cac_per_unit;
  // Being new to business, or equipment still to be confirmed, is not yet shown readiness.
  const experienced = has("experience") && !PLAN_NEW_FOUNDER.test(input.experience);
  const equipped = has("equipment") && !PLAN_UNCONFIRMED.test(input.equipment);
  const areas = [
    rate(has("customers") && has("price"), has("customers") || has("price")),
    rate(has("problem") && tested, has("problem") || tested),
    rate(tested && sales, tested || sales),
    rate(sales && contribution > 0, sales || has("price")),
    rate(sales && figures === 4, figures > 0),
    rate(experienced && (has("skills") || equipped) && (equipped || !has("equipment")), has("experience") || has("skills") || has("equipment")),
    rate(false, registered),
    rate(has("fundingAmount") && has("useOfFunds"), has("fundingAmount") || has("useOfFunds")),
    rate(false, documents)
  ];
  const missing = areas.filter(status => status === "missing").length;
  const ready = areas[2] === "supported" && areas[7] === "supported" && figures === 4 &&
    documents && contribution > 0 && missing <= 1;
  return {
    areas,
    readiness: ready
      ? "ready_to_discuss"
      : missing >= 5 || (areas[2] === "missing" && areas[7] === "missing")
        ? "not_ready"
        : "developing"
  };
}

const PLAN_SUPPLIED_FIELD_NAMES = {
  budget: "(?:available|starting) budget",
  price: "selling price",
  variableCost: "(?:variable cost|cost per unit|unit cost)",
  monthlyFixed: "(?:monthly )?fixed (?:monthly )?costs?",
  monthlyUnits: "(?:expected|monthly) (?:monthly )?(?:units|sales volume)",
  fundingAmount: "(?:funding amount|amount requested|funding requested)",
  useOfFunds: "use of (?:the )?funds"
};
const PLAN_HEDGE = /\b(?:if|whether|may|might|could|assum\w*|unverified|unproven|unknown|confirm\w*|check\w*|test\w*|validat\w*|verif\w*|find out|not|no|before|depends?|until)\b|अगर|यदि|शायद|जाँच|जांच|नहीं|पुष्टि/i;
const PLAN_LEGAL_CLAIM = /\b(?:register (?:your|the|with|for)|obtain|apply for|secure|get)\b[^.]{0,40}\b(?:regist\w+|licen[cs]\w*|permits?|gst|fssai|udyam)\b|\b(?:must|need(?:s|ed)?|requires?|required|have to|has to|should|mandatory|compulsory|not applicable|not required|will)\b[^.]{0,60}\b(?:regist\w+|licen[cs]\w*|permits?|gst|fssai|udyam)\b|\b(?:regist\w+|licen[cs]\w*|permits?|gst|fssai|udyam)\b[^.]{0,40}\b(?:is|are) (?:not )?(?:required|mandatory|compulsory|needed|applicable|necessary)\b/i;
const PLAN_LEGAL_CLAIM_HINDI = /(?:पंजीकर|पंजीकृत|लाइसेंस|परमिट|अनुमति|GST|जीएसटी|FSSAI|Udyam|उद्यम)[^।]*(?:होगा|होगी|होंगे|आवश्यक है|आवश्यकता है|अनिवार्य|ज़रूरी है|जरूरी है|ज़रूरत है|प्राप्त करें|आवेदन करें|करवाएँ|करवाएं|चाहिए)/i;
const PLAN_CONFIRMS = /\b(?:if|whether|confirm\w*|check\w*|ask|find out|may|might|could|verify|research|investigate|look into|learn)\b|पुष्टि|जाँच|जांच|पूछ/i;
const PLAN_EVIDENCE_CLAIM = /\b(?:(?:high|strong|growing|huge|proven|significant|increasing|rising|steady) (?:\w+ )?(?:demand|market|popularity)|(?:research|studies|surveys?|data|reports?) (?:shows?|indicates?|suggests?|confirms?)|customers (?:love|prefer|always)|(?:is|are|remains?) (?:\w+ )?popular)\b|(?:भारी|ज़्यादा|बढ़ती|मज़बूत) (?:माँग|मांग)/i;
const PLAN_APPROVAL_CLAIM = /\b(?:(?:is|are|you're|fully|highly|already) (?:\w+ )?(?:eligible|qualified)\b|qualif(?:y|ies) for|(?:highly|fully|completely) (?:funding[- ]ready|ready for funding)|guarantee[ds]?\b[^.]{0,30}(?:loan|funding|approval|profit|success)|(?:loan|funding|scheme)\b[^.]{0,30}\bwill be approved)/i;
const PLAN_AMOUNT_AFTER = /(\d[\d,]*(?:\.\d+)?)\s*(?:rupees|rs\b|inr\b|रुपये|रुपए)/giu;

// Returns why a sentence cannot be shown, or "" when it is fine.
function planSentenceProblem(sentence, workflow, input, calculations, record = input) {
  const amounts = [
    ...sentence.matchAll(PLAN_CURRENCY_AMOUNT),
    ...sentence.matchAll(PLAN_AMOUNT_AFTER)
  ].map(match => Number(normalizePlanNumber(match[1])));
  if (/['’‘]\s*['’‘]/.test(sentence)) return "blank value";
  if (/\bAGMARKNET\b|\b(?:recorded|available records? of(?: the)?|records? of) market prices?\b|\bmarket price (?:records?|data)\b/i.test(sentence) &&
    !/agmarknet|market price/i.test(JSON.stringify(record || {}))) return "price records the founder did not supply";
  if (
    record && ["idea", "businessPlan", "funding", "pitch"].includes(workflow) &&
    PLAN_SELLER_AS_BUYER.test(sentence) &&
    !PLAN_SELLS_TO_BUSINESS.test(["idea", "problem", "customers", "product"].map(key => record[key] || "").join(" "))
  ) return "other business owners presented as customers";
  if (/^\s*[,;:.]|^\W*(?:priority question|missing inputs?|next steps?|what to check)\W*$/i.test(sentence)) {
    return "stray text";
  }
  if (/\b(?:do not (?:specify|state|mention)|does not include any specific) (?:any )?amounts?\b/i.test(sentence)) {
    return "repeated instruction";
  }
  if (/\b(?:start or run|running) a similar business\b|\bthose who would use the (?:product|service)[^.]{0,20}themselves\b/i.test(sentence)) return "repeated instruction";
  if (/\bGDPR\b/i.test(sentence)) return "rule from another country";
  if (/^\s*Not provided:|\bI am not claiming\b/i.test(sentence)) return "repeated instruction";
  if (/\b(?:each|every) (?:sale|unit|jar|order)\b[^.]{0,20}\bcovers? (?:my|your|the|all) (?:\w+ )?fixed costs?\b/i.test(sentence)) {
    return "wrong meaning for a calculated figure";
  }
  if (
    input && /\b(?:neighbou?rs?|customers?|people|families|friends|they|them|samples?)\b[^.]{0,60}\b(?:liked|loved|enjoyed|praised|positive (?:feedback|response|reviews?)|good feedback)\b/i.test(sentence) &&
    !PLAN_CONFIRMS.test(sentence) &&
    !/\b(?:lik|lov|enjoy|prais|positive|good feedback)/i.test(String(input.validation || ""))
  ) return "customer reaction the founder did not report";
  if (/\bestimated sales records?\b|\bsales (?:data|records?|history)\b[^.]{0,60}\b(?:just|only|even if)\b[^.]{0,20}\bestimate/i.test(sentence)) {
    return "estimates presented as sales records";
  }
  if (PLAN_LEGAL_CLAIM_HINDI.test(sentence) && !/जाँच|जांच|पूछ|पुष्टि|पता (?:कर|लगा)|जानकारी|संपर्क|क्या|अगर|यदि/.test(sentence)) {
    return "unconfirmed legal requirement";
  }
  if (/\b(?:hundred|thousand|lakh|crore)\b[^.]*\brupees?\b|(?:सौ|हज़ार|हजार|लाख|करोड़)\s+रुप/i.test(sentence)) {
    return "amount written in words";
  }
  if (input) {
    const allowed = planMoneyValues(input, calculations);
    if (amounts.some(amount => !allowed.has(amount))) return "unverified monetary amount";
    if (workflow === "numbers" && (amounts.length || /\d\s*(?:%|units?\b|इकाइ)/i.test(sentence))) {
      return "repeated calculated figure";
    }
    const known = new Set([...JSON.stringify([input, calculations || {}])
      .matchAll(/\d+(?:\.\d+)?/g)].map(match => Number(match[0])));
    if ([...sentence.matchAll(/(\d+(?:\.\d+)?)\s*(?:%|percent\b|प्रतिशत)/giu)]
      .some(match => !known.has(Number(match[1])))) return "unverified percentage";
    if (/\baged?\b[^.]{0,20}\d/i.test(sentence) && !/\bage/i.test(JSON.stringify(input))) return "unsupported customer detail";
    if (input.stage === "run" && /\b(?:just|only) (?:starting|beginning|an idea)\b|\bnot (?:yet )?started\b|अभी (?:भी )?(?:शुरू|शुरुआती)/i.test(sentence)) {
      return "contradicts the supplied business stage";
    }
    if (!hasInput(input.monthlyFixed) && /\bcover(?:s|ing)? (?:all )?(?:your|the) (?:monthly )?fixed costs?\b/i.test(sentence) && !PLAN_CONFIRMS.test(sentence)) {
      return "fixed costs were not supplied";
    }
    const budget = Number(normalizePlanNumber(input.budget));
    const sameElsewhere = PLAN_MONEY_FIELDS.some(key =>
      key !== "budget" && hasInput(input[key]) && Number(normalizePlanNumber(input[key])) === budget
    );
    if (
      hasInput(input.budget) && amounts.includes(budget) && !sameElsewhere &&
      (!/budget|बजट/i.test(sentence) || /\bfor (?:your |the )?(?:monthly )?fixed costs?\b/i.test(sentence) ||
        /(?:startup|start-up|initial|total) (?:costs?|investment|expenses?)[^.]{0,20}(?:is|are|of|at|:)\s*(?:₹|INR|Rs)|\b(?:loan|funding|invested)\b[^.]{0,15}\bof\s*(?:₹|INR|Rs)/i.test(sentence))
    ) return "available budget is presented as a cost or funding request";
    for (const [key, name] of Object.entries(PLAN_SUPPLIED_FIELD_NAMES)) {
      if (!hasInput(input[key])) continue;
      if (new RegExp(
        `\\b${name}\\b[^.,;]{0,30}\\b(?:not (?:been |yet )?(?:provided|supplied|specified|given|known|stated)|missing|unknown|unspecified)|` +
        `\\b(?:missing|unknown|unspecified|not (?:provided|supplied|specified)(?: (?:the|a|your))?) ${name}\\b`, "i"
      ).test(sentence)) return `contradicts the supplied ${PLAN_FIELDS[key][0].toLowerCase()}`;
    }
  }
  if (
    /\d/.test(String(input?.validation || "")) &&
    /(?:n['’]t|not|no|lacks?|missing|unclear)\b[^.]{0,40}\b(?:how many|number of) (?:people|customers|neighbou?rs)/i.test(sentence)
  ) return "contradicts the supplied customer validation";
  // "tested" counts as a cautious word elsewhere, so finished work is checked on its own.
  const qualified = /\b(?:not|never|once|when|until|after|whether|if|before|should|check)\b|n['’]t\b/i.test(sentence);
  if (record && ["idea", "businessPlan", "funding"].includes(workflow) && !qualified) {
    const supplied = `${record.equipment || ""} ${record.sourcing || ""} ${record.skills || ""}`.toLowerCase();
    const owned = sentence.match(/\byou (?:already |currently )?(?:have|own) (?:(?:all|the|a|an|some|your|basic|necessary|required|reliable) )*(?:\w+ )?(equipment|tools|kitchen|utensils|workspace|suppliers?|recipes?)\b/i);
    if (owned && (!supplied.includes(owned[1].toLowerCase().replace(/s$/, "")) || PLAN_UNCONFIRMED.test(supplied))) {
      return "equipment or suppliers the founder did not confirm";
    }
    if (
      (record.stage === "idea" || !hasInput(record.stage)) && !planHasEvidence(record.validation) &&
      /\byou(?:['’]ve| have) (?:already |successfully )?(?:tested|sold|launched|secured|sourced|built|gained|developed|validated|confirmed|arranged|produced)\b/i.test(sentence)
    ) return "activity the founder has not reported";
  }
  if (PLAN_LEGAL_CLAIM.test(sentence) && !PLAN_CONFIRMS.test(sentence)) return "unconfirmed legal requirement";
  if (/\bFSSAI\b/i.test(sentence) && input && !planIsFood(input) && !/fssai/i.test(JSON.stringify(input))) {
    return "food rule for a business that is not food";
  }
  if (PLAN_APPROVAL_CLAIM.test(sentence) && !PLAN_HEDGE.test(sentence)) return "unsupported readiness or eligibility claim";
  if (PLAN_EVIDENCE_CLAIM.test(sentence) && !PLAN_HEDGE.test(sentence)) return "unverified market claim";
  return "";
}

// Words that mark a buyer as a business, so the offer may really be sold to businesses.
const PLAN_SELLS_TO_BUSINESS = /\b(?:entrepreneurs?|founders?|business(?:es)?|startups?|shops?|stores?|retailers?|resellers?|restaurants?|hotels?|caf[eé]s?|offices?|compan(?:y|ies)|traders?|wholesal\w*|sellers?)\b|उद्यमी|कारोबार|व्यवसाय|दुकान|कंपनी|होटल/i;
const PLAN_SELLERS = "(?:(?:aspiring|first[- ]time|women|new|small|other|fellow|local|a few|several)[ ,]+)*(?:entrepreneurs|founders|business owners|home[- ]based (?:food )?businesses)";
const PLAN_SELLER_AS_BUYER = new RegExp(
  `^\\W*${PLAN_SELLERS}\\b|` +
  `\\b(?:target(?:ing|s|ed)?|sell(?:ing)? to|customers? (?:are|include|such as)|buyers? (?:are|include|such as)|samples?|offer(?:ing)?)\\b[^.]{0,50}\\b${PLAN_SELLERS}\\b|` +
  `\\b${PLAN_SELLERS}\\b[^.]{0,30}\\b(?:who (?:want|may|need|buy)|looking for|wanting|needing|buying)\\b|` +
  "(?:महिला|नए|छोटे) उद्यमि?यों? (?:को|के लिए)", "i"
);

const planSentences = value => String(value).split(/(?<=[.!?।])(?<!\b(?:Rs|No|e\.g|i\.e|etc|approx)\.)\s+/u);

function planUnsupportedClaimIssues(data, workflow, input, calculations, record = input) {
  const issues = [];
  const inspect = (value, path) => {
    if (typeof value === "string") {
      for (const sentence of planSentences(value)) {
        const problem = planSentenceProblem(sentence, workflow, input, calculations, record);
        if (problem) issues.push(`${problem} in ${path}`);
      }
    } else if (value && typeof value === "object") {
      Object.entries(value).forEach(([key, item]) =>
        inspect(item, Array.isArray(value) ? `${path}[${key}]` : path ? `${path}.${key}` : key)
      );
    }
  };
  inspect(data, "");
  return issues;
}

// A suggested sample size or number of days is advice, not evidence, so it becomes "a few".
function softenPlanCounts(text, founderText = "") {
  const words = "(?:[a-z-]+\\s+){0,3}(?:customers?|buyers?|people|families|women|friends|neighbou?rs?|households?|" +
    "shops?|offices?|complexes|buildings?|cleaners?|orders?|samples?|jars?|batch(?:es)?|items?|pieces?|" +
    "interviews?|conversations?|responses?|sales?|sessions?|messages?|visits?|kg|kilos?|grams?|lit(?:re|er)s?)";
  const count = new RegExp(
    `(?<![₹\\d.,])\\b(?:(?:at least|about|around|approximately) )?(\\d[\\d,]*)(?:\\s*(?:-|–|to)\\s*(\\d[\\d,]*))?\\+?(?:\\s+(?=${words}\\b)|(?:\\s+|-)(hour|day|week|month)s?\\b)`,
    "gi"
  );
  return text
    .replace(/^\s*(?:(?:step|risk|test|experiment)\s*)?\d+\s*[.:)]\s+(?=\S)/i, "")
    .replace(/[\s,–-]+(?:(?:this |estimated )?costs?:?|cost is)\s*(?:about |around |approximately )?(?:₹|rs\.?|inr)\s*\d[\d,]*(?=\s*(?:[.;(]|$))/gi, "")
    .replace(/\.\s*\.(?=\s|$)/g, ".")
    .replace(count, (match, first, last, unit, offset, whole) => {
      const numbers = [first, last].filter(Boolean).map(normalizePlanNumber);
      // Keep a count only when the founder wrote it about the same thing.
      const next = whole.slice(offset + match.length).match(/^[a-z-]*/i)[0];
      if (founderText.includes(`${match}${next}`.trim().toLowerCase())) return match;
      if (/\bfirst\s*$/i.test(whole.slice(0, offset))) return unit ? `few ${unit}s` : "few ";
      if (!unit) return Number(numbers[0]) === 1 && !last ? "one " : "a few ";
      const name = unit.toLowerCase();
      return Number(numbers[0]) === 1 && !last ? `${name === "hour" ? "an" : "a"} ${name}` : `a few ${name}s`;
    });
}

// Gemma has no real prices, so an invented test cost becomes what needs pricing.
function planTestCost(value) {
  // Gemma sometimes runs the success signal into the cost; it has its own field.
  value = String(value).replace(/[\s;,.(–-]*\bsuccess signal\b.*$/is, "");
  const paid = String(value).match(/^\s*free\b[^a-z]*([a-z ]*\b(?:print\w*|ingredients?|supplies|materials?|travel)\b[a-z ]*)\)?\.?\s*$/i);
  if (paid) value = `₹1 (${paid[1]})`;
  const amount = String(value).match(/^\s*(?:about |around |approximately )?(?:₹|rs\.?|inr)\s*(\d[\d,]*)(?:\s*(?:-|–|to)\s*(?:₹|rs\.?|inr)?\s*\d[\d,]*)?\s*/i);
  if (!amount) return "";
  if (Number(normalizePlanNumber(amount[1])) === 0) return L(["No cost.", "कोई खर्च नहीं।"]);
  const item = String(value).slice(amount[0].length).replace(/^\(|\)?\.?\s*$/g, "").replace(/^for\s+/i, "")
    .replace(/\b(?:approx(?:imately|\.)?|estimated?)(?=\W|$)\.?/gi, "").replace(/\s+costs?$/i, "").trim();
  if (S.lang === "hi" || !item || /\d/.test(item)) {
    return L([
      "No verified cost estimate was supplied. Get a real price before you spend.",
      "इसका असली खर्च अभी पता नहीं है। पैसे खर्च करने से पहले असली कीमत पूछें।"
    ]);
  }
  return `You would pay for ${item}. No verified cost estimate was supplied, so get a real price first.`;
}

// Removes only the unsupported sentences. `emptied` lists fields left with nothing usable.
function repairPlanResult(workflow, data, input, calculations) {
  const emptied = [];
  const founderNumbers = new Set(
    [...JSON.stringify(input || {}).matchAll(PLAN_NUMERIC_LITERAL)].map(match => normalizePlanNumber(match[0]))
  );
  const founderAmounts = new Set(
    [...JSON.stringify(input || {}).matchAll(PLAN_CURRENCY_AMOUNT)].map(match => normalizePlanNumber(match[1]))
  );
  const repairText = (value, path) => {
    if (workflow === "idea" && /^experiments\[\d+\]\.test$/.test(path)) {
      // The cost and success signal have their own fields.
      value = value.replace(/(?<=\S)\s*\b(?:cost|success signal)\s*:.*$/is, "").trim() || value;
    }
    const kept = planSentences(workflow === "idea" ? softenPlanCounts(value, JSON.stringify(input || {}).toLowerCase()) : value).filter(sentence =>
      !planSentenceProblem(sentence, workflow, input, calculations) &&
      !(workflow === "idea" && /\bbudget\b[^.]*\b(?:is|will be|should be)\s+(?:sufficient|enough|adequate)\b/i.test(sentence) &&
        !/\b(?:whether|if|check|confirm)\b/i.test(sentence)) &&
      // A supplied figure must keep its own meaning: only the budget may be quoted, and only as the budget.
      !(workflow === "idea" && input && [...sentence.matchAll(PLAN_CURRENCY_AMOUNT)].some(match => {
        const amount = normalizePlanNumber(match[1]);
        return !founderAmounts.has(amount) &&
          !(amount === normalizePlanNumber(input.budget ?? "") && /\bbudget\b|बजट/iu.test(sentence));
      })) &&
      !(workflow === "idea" && /\bGST\b[^.]*\blabel/i.test(sentence)) &&
      !(workflow === "idea" && input && [...sentence.matchAll(PLAN_NUMERIC_LITERAL)]
        .some(match => !founderNumbers.has(normalizePlanNumber(match[0]))))
    ).join(" ").trim().replace(/[,;:]+$/, ".");
    if (/^Action\s*:/i.test(kept) && !/^\s*Action\s*:/i.test(value)) {
      // The risk itself was removed, so its action no longer makes sense alone.
      emptied.push(path);
      return "";
    }
    if (workflow === "idea" && /^experiments\[\d+\]\.cost$/.test(path) && !kept) {
      const cost = planTestCost(value);
      if (cost) return cost;
    }
    if (!kept && value.trim()) emptied.push(path);
    return kept;
  };
  const repair = (value, path) => {
    if (typeof value === "string") {
      return /(?:^|\.)(?:h|area|status)$|^(?:readiness_level|recommendation)$/.test(path)
        ? value
        : repairText(value, path);
    }
    if (Array.isArray(value)) {
      const before = emptied.length;
      const items = value.map((item, index) => {
        const start = emptied.length;
        const fixed = repair(item, `${path}[${index}]`);
        return { fixed, lost: typeof item === "string" ? !fixed : path === "experiments" && emptied.length > start };
      });
      const kept = items.filter(item => !item.lost);
      if (kept.length && (path === "experiments" || value.every(item => typeof item === "string"))) {
        emptied.length = before;
        return kept.map(item => item.fixed);
      }
      return items.map(item => item.fixed);
    }
    if (value && typeof value === "object") {
      return Object.fromEntries(Object.entries(value).map(([key, item]) =>
        [key, repair(item, path ? `${path}.${key}` : key)]
      ));
    }
    return value;
  };
  const repaired = repair(data, "");
  if (workflow === "idea" && Array.isArray(repaired.estimates_and_assumptions) &&
      repaired.estimates_and_assumptions.length && repaired.estimates_and_assumptions.every(item => item === "")) {
    // Every estimate was an invented price. Saying so is accurate and needs no second answer.
    for (let index = emptied.length - 1; index >= 0; index -= 1) {
      if (emptied[index].startsWith("estimates_and_assumptions[")) emptied.splice(index, 1);
    }
    repaired.estimates_and_assumptions = [L([
      "Real prices are not confirmed yet. Your budget is a limit, not proof of what this will cost.",
      "असली कीमतें अभी पुष्ट नहीं हैं। आपका बजट एक सीमा है, यह खर्च का प्रमाण नहीं है।"
    ])];
  }
  const reading = emptied.indexOf("interpretation");
  if (workflow === "numbers" && reading >= 0 && planFinancialReading(input, calculations).length) {
    // The app states the calculated result itself, so this needs no second answer.
    emptied.splice(reading, 1);
    repaired.interpretation = L([
      "Check the points below before you rely on these figures.",
      "इन आँकड़ों पर भरोसा करने से पहले नीचे दी गई बातें जाँचें।"
    ]);
  }
  const rules = emptied.indexOf("sections[12].body");
  if (workflow === "businessPlan" && rules >= 0) {
    // The app adds the official sources here, so this needs no second answer.
    emptied.splice(rules, 1);
    repaired.sections[12].body = L([
      "Keep a simple record of every sale, purchase and customer complaint from the first day.",
      "पहले दिन से हर बिक्री, खरीद और ग्राहक की शिकायत का सरल रिकॉर्ड रखें।"
    ]);
  }
  return { data: repaired, emptied };
}

function planFallbackText() {
  return L([
    "This is not confirmed yet. Check it with real customers, suppliers or the official source before you rely on it.",
    "यह अभी पुष्ट नहीं है। इस पर भरोसा करने से पहले असली ग्राहकों, आपूर्तिकर्ताओं या आधिकारिक स्रोत से जाँचें।"
  ]);
}

function stripPlanLabels(value) {
  if (typeof value === "string") {
    return value.replace(
      /\s*\[(?:your data|founder[- ]provided|calculated[^\]]*|estimates?|assumptions?|estimate\/assumption|unverified|unknown|missing)(?::[^\]]*)?\]/gi, ""
    ).replace(/^\s*\d{1,2}[.)]\s+(?=\S)/, "").trim();
  }
  if (Array.isArray(value)) return value.map(stripPlanLabels);
  if (value && typeof value === "object") {
    return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, stripPlanLabels(item)]));
  }
  return value;
}

// What the founder can truthfully say when Gemma's own wording has to be left out.
function planPitchFallback(heading, input) {
  const said = key => planFieldValue(key, input).replace(/[.।]+$/, "");
  const unknown = L(["I still need to confirm this with customers.", "मुझे अभी ग्राहकों से इसकी पुष्टि करनी है।"]);
  const skill = said("skills") || said("experience");
  return {
    "Opening and business introduction": said("location")
      ? L([`My business idea is: ${said("idea")}. I am based in ${said("location")}.`, `मेरा व्यवसाय विचार है: ${said("idea")}। मैं ${said("location")} में हूँ।`])
      : L([`My business idea is: ${said("idea")}.`, `मेरा व्यवसाय विचार है: ${said("idea")}।`]),
    "Customer problem": said("problem")
      ? L([`The need I want to meet is: ${said("problem")}. I still have to confirm it with customers.`, `मैं यह ज़रूरत पूरी करना चाहती हूँ: ${said("problem")}। ग्राहकों से इसकी पुष्टि बाकी है।`])
      : unknown,
    "Proposed solution": L([`What I plan to offer is: ${said("product") || said("idea")}.`, `मैं यह देना चाहती हूँ: ${said("product") || said("idea")}।`]),
    "Target market and customer": said("customers")
      ? L([`My intended customers are: ${said("customers")}.`, `मेरे इच्छित ग्राहक हैं: ${said("customers")}।`])
      : L([
          `The customers I hope to reach are ${planIsFood(input) ? "households and people" : "people"}${said("location") ? ` in ${said("location")}` : ""} who would use this themselves. I have not confirmed them yet.`,
          `मैं ${said("location") ? `${said("location")} के ` : ""}उन लोगों तक पहुँचना चाहती हूँ जो इसे खुद इस्तेमाल करेंगे। अभी इसकी पुष्टि बाकी है।`
        ]),
    "Business model": said("price")
      ? L([`I plan to sell directly to customers at ${said("price")} per unit.`, `मैं सीधे ग्राहकों को ${said("price")} प्रति इकाई पर बेचने की योजना बना रही हूँ।`])
      : L(["I plan to earn from direct sales. I have not decided the price yet.", "मैं सीधी बिक्री से कमाने की योजना बना रही हूँ। कीमत अभी तय नहीं है।"]),
    "Differentiation": skill
      ? L([`What I bring is: ${skill}. I still need to test what customers value most.`, `मेरी ताकत है: ${skill}। ग्राहक क्या सबसे ज़्यादा पसंद करते हैं, यह जाँचना बाकी है।`])
      : unknown,
    "Financial overview": said("budget")
      ? L([`I have ${said("budget")} available to start. I still need to confirm my costs.`, `शुरू करने के लिए मेरे पास ${said("budget")} उपलब्ध हैं। खर्च की पुष्टि अभी बाकी है।`])
      : L(["I still need to work out my costs and price.", "मुझे अभी खर्च और कीमत तय करनी है।"]),
    "Evidence of validation": L(["Not provided.", "नहीं बताया।"]),
    "Funding amount requested": said("fundingAmount")
      ? L([`I am requesting ${said("fundingAmount")}.`, `मैं ${said("fundingAmount")} की फ़ंडिंग माँग रही हूँ।`])
      : L(["Not provided.", "नहीं बताया।"]),
    "Use of funds": said("useOfFunds")
      ? L([`I plan to use the money for: ${said("useOfFunds")}.`, `मैं इस राशि का उपयोग इसके लिए करने की योजना बना रही हूँ: ${said("useOfFunds")}।`])
      : L(["Not provided.", "नहीं बताया।"]),
    "Milestones": L([
      "My next steps are to test the offer with a few customers and confirm my costs.",
      "मेरे अगले कदम हैं कुछ ग्राहकों के साथ इसे जाँचना और खर्च की पुष्टि करना।"
    ]),
    "Closing statement": L([
      "Thank you for listening. I would value your advice on my next step.",
      "सुनने के लिए धन्यवाद। मेरे अगले कदम पर आपकी सलाह मेरे लिए मूल्यवान होगी।"
    ])
  }[heading] || "";
}

// Returns why a pitch sentence should not be spoken, or "" when it is fine.
function planPitchProblem(sentence, heading, input) {
  if (/[{}[\]"\\<>|]|\b(?:null|undefined|true|false)\b\s*[,:]|^\W*\w+_\w+\s*:/.test(sentence)) return "data fragment";
  if (/\b(?:score|rating|confidence)\b\W*(?:of |is )?\d|\b\d+(?:\.\d+)?\s*(?:\/|out of)\s*(?:5|10|100)\b/i.test(sentence)) return "generation score";
  if (/\b(?:similar|same) (?:kind of )?business(?:es)?\b|\bunless (?:they|the record)\b/i.test(sentence)) return "repeated instruction";
  if (
    /\bI (?:personally|(?:have |['’]ve )?always|grew up|(?:often|regularly) (?:eat|use|buy))\b|\bsomething I (?:\w+ )?(?:use|eat|love|enjoy|like)\b|\bmy (?:own )?(?:family|friends|mother|grandmother|neighbou?rs)\b/i.test(sentence) &&
    !/personal|always|grew up|family|friends|mother|neighbou?r/i.test(JSON.stringify(input || {}))
  ) return "personal detail the founder did not supply";
  if (/\[?\b(?:founder[- ]provided|estimate\/assumption|unverified source|as per (?:the )?record|(?:in|from) the record)\b/i.test(sentence)) return "source note";
  if (/^\W*(?:not (?:provided|supplied|known|specified)|unknown|n\/a)\W*$/i.test(sentence)) return "blank answer";
  if (L(["en", "hi"]) === "hi" && !/[\u0900-\u097F]/.test(sentence)) return "wrong language";
  if (/\b(?:traditional|family|secret|grandmother['’]s|special) (?:\w+ )?recipes?\b|\brecipe (?:that )?I know\b/i.test(sentence) && !/recipe/i.test(JSON.stringify(input || {}))) return "detail the founder did not supply";
  if (/\bwill (?:be (?:very |really )?(?:popular|successful)|sell well|succeed)\b|\bthere isn['’]t always\b/i.test(sentence)) return "unsupported market claim";
  if (heading !== "Closing statement" && /\byou(?:r|['’]re|['’]ve)?\b/i.test(sentence)) return "speaks to the founder";
  const checking = /\b(?:if|whether|may|might|check|test|confirm|find out|do not know|don['’]t know)\b/i.test(sentence);
  if (!checking && /\bthere(?:['’]s| is) (?:a |an )?(?:\w+ ){0,3}(?:demand|market|need|gap)\b|\b(?:hard|difficult|not easy) to (?:find|get)\b|\b(?:isn['’]t|is not|no) (?:an )?easy way\b|\bno one else\b|\bnobody else\b|\bbetter than\b|\b(?:meets?|meeting) (?:a |this |the |that )?(?:real |clear )?demand\b/i.test(sentence)) {
    return "unsupported market claim";
  }
  if (!checking && /\b(?:this|it|that|budget|amount)\b[^.]{0,30}\b(?:covers?|will cover|is enough|is sufficient)\b/i.test(sentence) && !hasInput(input?.startupCost)) {
    return "budget presented as covering unknown costs";
  }
  if (
    !planHasEvidence(input?.revenue) && !planHasEvidence(input?.validation) &&
    /\b(?:I|we)(?:['’]ve| have)? (?:already |successfully )?(?:sold|served|launched|delivered|earned|won|gained)\b/i.test(sentence)
  ) return "achievement the founder did not report";
  return "";
}

// A pitch is spoken aloud, so only clean sentences the founder can stand behind are kept.
function cleanPlanPitch(data, input, calculations) {
  if (!Array.isArray(data.sections)) return data;
  return Object.assign({}, data, {
    sections: data.sections.map(section => {
      if (!section || typeof section.body !== "string" || !section.body.trim()) return section;
      // The amount asked for is the founder's decision and is never taken from Gemma.
      if (section.h === "Funding amount requested") {
        return Object.assign({}, section, { body: planPitchFallback(section.h, input) });
      }
      const tested = planHasEvidence(input?.validation);
      const idea = input?.stage === "idea" || !hasInput(input?.stage);
      // With no price or cost supplied, the money available is the only figure there is.
      if (section.h === "Financial overview" && hasInput(input?.budget) && !planHasEvidence(input?.revenue) &&
          !PLAN_COST_FIELDS.some(key => hasInput(input[key]))) {
        return Object.assign({}, section, { body: L([
          `I have an available starting budget of ${planFieldValue("budget", input)}. I am still collecting real prices and costs, so I will not guess at sales or profit today.`,
          `मेरे पास शुरू करने के लिए ${planFieldValue("budget", input)} का बजट उपलब्ध है। असली कीमतें और खर्च अभी पता कर रही हूँ, इसलिए आज बिक्री या लाभ का अंदाज़ा नहीं दूँगी।`
        ]) });
      }
      const body = planSentences(section.body.replace(/[“”]/g, "").replace(/\*\*|`+/g, "").replace(/\s+/g, " ").trim())
        .filter(sentence => !planPitchProblem(sentence, section.h, input) &&
          !planSentenceProblem(sentence, "pitch", input, calculations))
        // Until customers have been asked, what they want is the founder's belief.
        .map(sentence => (idea ? sentence
          .replace(/\bI(?:['’]m| am) (?:starting|launching|building|creating)\b/g, "I plan to start")
          .replace(/\bI (make|sell|offer|produce|run|provide)\b/g, "I plan to $1")
          .replace(/\b(?:delicious|amazing|authentic|premium|finest|high[- ]quality) (?=\w)/gi, "") : sentence)
          .replace(/,? as potential customers I have not (?:yet )?confirmed\b/gi, "")
          .replace(/\b(M|m)y (?:target |main |first )?customers (?:are|will be)\b/g, (_match, first) =>
            tested ? _match : `${first === "M" ? "The" : "the"} customers I hope to reach are`))
        .map(sentence => tested ? sentence : sentence.replace(
          /^(People|Customers|Buyers|Households|Families|(?:Many|Most|Busy|Working) \w+)(?= (?:want|need|like|prefer|look for|enjoy)\b)/,
          match => `I believe ${match.toLowerCase()}`
        ).replace(/^(?:मुझे (?:पता|मालूम) है कि\s+)?(?=(?:लोग|ग्राहक|परिवार)\s[^।]*(?:चाहते|पसंद करते|ज़रूरत|जरूरत))/, "मेरा मानना है कि "))
        .join(" ").trim();
      // What people need, and who will buy, stay open until the founder has asked them.
      const open = !tested && body && !/\b(?:check|confirm|test|find out|ask)|पुष्टि|जाँच|जांच|पता|पूछ/i.test(body) && {
        "Customer problem": L(["I will check this with possible buyers.", "मैं संभावित ग्राहकों से इसकी पुष्टि करूँगी।"]),
        "Target market and customer": L(["I still have to confirm that they would buy.", "वे खरीदेंगे या नहीं, इसकी पुष्टि अभी बाकी है।"])
      }[section.h];
      // A financial overview with no figure in it says nothing, so the known budget is stated.
      const empty = !body || (section.h === "Financial overview" && hasInput(input?.budget) && !/\d/.test(body));
      return Object.assign({}, section, { body: empty ? planPitchFallback(section.h, input) || section.body : [body, open].filter(Boolean).join(" ") });
    })
  });
}

// Whether a registration applies depends on the activity and its scale, which are not known here.
function planNeutralCompliance(text) {
  if (typeof text !== "string") return text;
  const firm = /\b(?:register\w*|registration|approv\w*|regulations?|standards?|appl(?:y|ying|ication)|obtain\w*|secur(?:e|ing)|compl(?:y|ying|iance)|non-compliance|necessary|required|must|mandatory|licen[cs]\w*|permits?|permissions?)\b|पंजीकर|रजिस्ट|लाइसेंस|परमिट|अनुमति/i;
  if (!firm.test(text)) return text;
  if (/\bGST\b|जीएसटी/i.test(text)) return L([
    "GST: check on the GST portal whether it applies to what you sell and how much you sell, before registering.",
    "GST: पंजीकरण से पहले GST पोर्टल पर जाँचें कि आपके सामान और बिक्री की मात्रा पर यह लागू होता है या नहीं।"
  ]);
  if (/\bFSSAI\b|food[- ]safety regist/i.test(text)) return L([
    "Food safety rules: check on the FSSAI portal which registration fits your activity and scale, before you start selling.",
    "खाद्य सुरक्षा नियम: बिक्री शुरू करने से पहले FSSAI पोर्टल पर जाँचें कि आपके काम और उसके आकार के लिए कौन-सा पंजीकरण सही है।"
  ]);
  if (/\b(?:municipal|local|home|licen[cs]\w*|permits?|permissions?)\b|नगर|लाइसेंस|परमिट|अनुमति/i.test(text)) return L([
    "Local rules: ask the municipal office whether your activity needs any permission at your location.",
    "स्थानीय नियम: नगर निगम कार्यालय से पूछें कि आपकी जगह पर इस काम के लिए किसी अनुमति की ज़रूरत है या नहीं।"
  ]);
  return text;
}

// Rewrites a wish or a place to work that Gemma states as known, keeping the useful part.
function softenPlanClaims(text, input) {
  if (typeof text !== "string") return text;
  const listed = `${input.equipment || ""} ${input.sourcing || ""} ${input.skills || ""}`;
  const unsure = !hasInput(input.equipment) || PLAN_UNCONFIRMED.test(input.equipment);
  // "Check whether you can make a budget" is a task, not a question to look up.
  let soft = planSentences(text).map(sentence => PLAN_RULES_NAMED.test(sentence) ? sentence : sentence
    .replace(/^(?:You (?:need to|should) )?check whether you (?:can|could|need to|should) (?!be\b|have\b|get\b)([a-z])/i, (_match, first) => first.toUpperCase())
  ).join(" ");
  if (!planHasEvidence(input.validation)) {
    soft = planSentences(soft).map(sentence => sentence
      .replace(/^(People|Customers|Buyers|Households|Families|Locals)(?= (?:\w+ )?(?:want|need|like|love|prefer|enjoy|look for)\b)/, match => `You believe ${match.toLowerCase()}`)
    ).join(" ")
      .replace(/\b(Y|y)ou(?:['’]ve| have) identified (?:a|the) (?:\w+ )?(need|demand|gap|market) for\b/g, "$1ou believe there is a $2 for")
      .replace(/\b(Y|y)ou (?:know|understand) (?:that )?(?:there(?:['’]s| is) )(?:a )?(?:\w+ )?(need|demand|market) for\b/g, "$1ou believe there is a $2 for")
      .replace(/\b(Y|y)ou (?:know|understand) (?:that )?(people|customers|buyers|households|families)(?= (?:want|need|like|love|prefer|look for|enjoy|are)\b)/g, "$1ou believe $2")
      .replace(/\b(that|which) (customers|people|buyers|households) (?:expect|want|love|enjoy)\b/g, "$1 $2 may want")
      .replace(/\b(Y|y)ou(?:['’]ve| have) (?:noticed|seen|found|learned|discovered) that\b/g, "$1ou believe that")
      // Nobody has looked at what is on sale locally, so a gap in the market is not known.
      .replace(/,?\s*(?:but|and|because|as) there (?:(?:is|are)(?:n['’]t| not| no| few)|['’]s no)\b[^.]{0,60}\b(?:options?|choices?|alternatives?|sellers?|products?)\b[^.]*(?=\.)/gi, "")
      .replace(/(^|[.!?]\s+)There (?:(?:is|are)(?:n['’]t| not| no| few)|['’]s no)\b[^.]{0,60}\b(?:options?|choices?|alternatives?|sellers?|products?)\b[^.]*\./g, "$1Check what buyers can already get locally.")
      .replace(/\b(?:at least |about |around )?(?:five|six|seven|eight|nine|ten|twelve|fifteen|twenty)(?: (?:to|or) \w+)? (?=(?:(?:potential|possible|local) )?(?:people|customers|buyers|households|families)\b)/gi, "a few ")
      .replace(/\b(that|which) (customers|people|buyers|households) will (enjoy|love|like|want|buy|appreciate)\b/g, "$1 $2 may $3");
  }
  // Food safety and food labels are an FSSAI matter, not a municipal one.
  if (planIsFood(input)) soft = planSentences(soft).map(sentence => /food[- ]safety|\blabel/i.test(sentence) ? sentence
    .replace(/\bwith (?:the |your )?(?:local )?municipal (?:office|corporation)\b/gi, "on the FSSAI website") : sentence).join(" ");
  if (!/recipe/i.test(listed)) soft = soft.replace(/\brecipes you (?:already )?know\b/gi, "recipes you choose and test");
  soft = soft.replace(/\b(making|creating|producing|offering|selling) high[- ]quality (?=\w)/gi, "$1 ");
  if (!/kitchen|रसोई/i.test(listed)) {
    soft = soft.replace(/\b(?:your|the) (?:(?:own|existing|current|home|fully[- ]equipped|well[- ]equipped) )*kitchen\b(?! (?:is|meets|has|needs|can)\b)/gi, "a suitable kitchen");
  }
  if (unsure) soft = soft.replace(/(^|[.!?]\s+)You (?:already |currently )?have (?:access to )?(?:(?:the|some|all|basic|necessary|required|standard) )*(?:kitchen |cooking )?(?:equipment|tools|utensils)\b[^.]*\./g, "$1Which equipment you already have still needs to be confirmed.");
  if (unsure) soft = soft.replace(/\byour (?:existing|current|own) (equipment|tools|utensils)\b/gi, "the $1 you confirm you have");
  return soft;
}

const PLAN_RULES_NAMED = /\b(?:FSSAI|GST|Udyam|municipal|licen[cs]\w*|registration|registering)\b|पंजीकर|लाइसेंस|जीएसटी/i;

// Each authority is mentioned once in a result, and only as something to check.
function planComplianceOnce(text, seen, keep = false) {
  if (typeof text !== "string" || !PLAN_RULES_NAMED.test(text)) return text;
  return planSentences(text).map(sentence => {
    if (!PLAN_RULES_NAMED.test(sentence)) return sentence;
    const names = ["FSSAI", "GST"].filter(name => new RegExp(`\\b${name}\\b`, "i").test(sentence));
    return (names.length ? names : ["local licence"])
      .filter(name => keep || !seen.has(name))
      .map(name => { seen.add(name); return planNeutralCompliance(`${name} registration`); })
      .join(" ");
  }).filter(Boolean).join(" ");
}

// Last step for Test Idea: possible buyers and differences are labelled as untested, and
// details that do not fit the product are shown to the founder as a question.
function finishIdeaAssessment(data, input) {
  const toTest = L(["To test: ", "जाँचना है: "]);
  const mismatched = planMismatchedDetails(input);
  const idea = String(input.idea).trim();
  const quoted = key => String(input[key]).trim().replace(/[.।]+$/, "");
  const result = Object.assign({}, data, {
    demand_validation: `${L([
      "The groups above are possible buyers to check, not confirmed customers.",
      "ऊपर दिए गए समूह संभावित खरीदार हैं, पक्के ग्राहक नहीं। इनसे पुष्टि करें।"
    ])} ${data.demand_validation}`,
    competitor_categories: data.competitor_categories.map(item => Object.assign({}, item, {
      differentiation: /^(?:to test|जाँचना है)\b/i.test(item.differentiation) ? item.differentiation : toTest + item.differentiation
    })),
    compliance: planIsFood(input)
      ? L([
          "Which FSSAI registration or licence applies depends on the nature and scale of your food business and the rules that cover it. Check the current requirements on the official FSSAI website (fssai.gov.in) before you sell. Keep preparation clean, use food-grade containers and do not print a shelf life until it has been tested.",
          "FSSAI का कौन-सा पंजीकरण या लाइसेंस लागू है, यह आपके खाद्य व्यवसाय के प्रकार, आकार और उस पर लागू नियमों पर निर्भर करता है। बेचने से पहले FSSAI की सरकारी वेबसाइट (fssai.gov.in) पर मौजूदा नियम देखें। साफ़-सफ़ाई रखें, फ़ूड-ग्रेड डिब्बे लें और जाँचे बिना यह न लिखें कि उत्पाद कितने दिन चलेगा।"
        ])
      : L([
          "Which registrations, permissions or taxes apply depends on what you do, where you work and how much you sell. Check the official government portals or ask your municipal office before you start.",
          "कौन-सा पंजीकरण, अनुमति या कर लागू है, यह आपके काम, जगह और बिक्री पर निर्भर करता है। शुरू करने से पहले सरकारी पोर्टल देखें या नगर निगम कार्यालय से पूछें।"
        ])
  });
  if (!mismatched.length) return result;
  const labels = mismatched.map(key => `${L(PLAN_FIELDS[key])}: `);
  const questions = {
    problem: [
      `Your form gives this customer problem: “${quoted("problem")}”. It does not describe a need that “${idea}” would meet. What do your buyers find hard about what they buy or use today?`,
      `आपके फ़ॉर्म में ग्राहक की समस्या यह है: “${quoted("problem")}”। “${idea}” इस ज़रूरत को पूरा नहीं करता। आपके खरीदारों को आज जो मिलता है, उसमें क्या कमी लगती है?`
    ],
    customers: [
      `Your form gives these customers: “${quoted("customers")}”. They run businesses. Would they buy “${idea}” for their own use, or do they belong to an earlier plan?`,
      `आपके फ़ॉर्म में ग्राहक ये हैं: “${quoted("customers")}”। ये कारोबार चलाने वाले लोग हैं। क्या वे “${idea}” अपने इस्तेमाल के लिए खरीदेंगे, या ये किसी पुरानी योजना से हैं?`
    ]
  };
  return Object.assign(result, {
    recommendation_reason: `${L([
      `First check your form: the ${mismatched.map(key => key === "problem" ? "customer problem" : "intended customers").join(" and ")} you kept may not fit “${idea}”, so this assessment does not rely on ${mismatched.length > 1 ? "them" : "it"}.`,
      `पहले अपना फ़ॉर्म जाँचें: आपकी रखी हुई जानकारी (${mismatched.map(key => L(PLAN_FIELDS[key])).join(", ")}) शायद “${idea}” से मेल नहीं खाती, इसलिए यह मूल्यांकन उस पर आधारित नहीं है।`
    ])} ${data.recommendation_reason}`,
    unknowns: [
      ...mismatched.map(key => L(questions[key])),
      ...data.unknowns.filter(item => !labels.some(label => item.startsWith(label)))
    ],
    founder_facts: planFounderFacts(input, "idea").map(line =>
      labels.some(label => line.startsWith(label))
        ? `${line} ${L(["(kept in your form; needs confirmation for this product)", "(फ़ॉर्म में रखी गई जानकारी; इस उत्पाद के लिए पुष्टि ज़रूरी)"])}`
        : line
    )
  });
}

// Parts the record already answers exactly are filled from it, not from the model.
function applyPlanRecord(workflow, action, data, input, calculations) {
  if (!data || typeof data !== "object" || Array.isArray(data) || !input) return data;
  if (workflow === "idea") {
    const missing = planMissingFields(input, "idea")
      .filter(key => ["problem", "customers", "location", "budget"].includes(key))
      .map(key => `${L(PLAN_FIELDS[key])}: ${L(["not supplied yet", "अभी नहीं बताया"])}`);
    // Runs on every answer: numbering, made-up sample sizes and unpriced test costs.
    const written = JSON.stringify(input).toLowerCase();
    const tidy = (value, key = "") => {
      if (typeof value === "string") {
        const plain = softenPlanClaims(value, input).replace(/\s*\((?:approx(?:imately)?|estimated?)\.?\)/gi, "")
          // No demand or price evidence was supplied, so neither is stated as known.
          .replace(/\b(?:given|due to|because of|based on) (?:the |a )?(?:\w+ )?demand for\b/gi, "if there is demand for")
          .replace(/[^.]*\bbased on (?:\w+ )?market (?:prices?|rates?)\b[^.]*\.?/gi, match =>
            /market (?:price|rate)/.test(written) ? match : "Costs are not known until you get real prices.")
          .replace(/(^|[.:(]\s*)Register for\b/g, "$1Check whether you need to register for");
        if (key === "estimates_and_assumptions" && /\bcosts?\b[^.]*\b(?:low|cheap|minimal|minimi[sz]ed|affordable|small|reasonable|manageable)\b/i.test(plain)) {
          return L(["Costs are not known until you get real prices.", "असली कीमत पूछने तक खर्च पता नहीं है।"]);
        }
        if (key === "estimates_and_assumptions" && /\bdemand\b[^.]*\b(?:is|will be|exists?)\b/i.test(plain)) {
          return L(["Demand is not known yet; the tests above are meant to show it.", "माँग अभी पता नहीं है; ऊपर दिए परीक्षण यही दिखाएँगे।"]);
        }
        if (key === "cost") {
          const own = plain.replace(/[\s;,.(–-]*\bsuccess signal\b.*$/is, "").trim();
          return planTestCost(plain) || softenPlanCounts(own || L([
            "No verified cost estimate was supplied. Get a real price before you spend.",
            "इसका असली खर्च अभी पता नहीं है। पैसे खर्च करने से पहले असली कीमत पूछें।"
          ]), written);
        }
        // "(free)." or "(ingredients)." after a test repeats its cost field.
        const text = key === "test" ? plain.replace(/(\S)\s*\((?:free|ingredients?|no cost|materials?)\)\.?\s*$/i, "$1") : plain;
        return softenPlanCounts(text, written);
      }
      if (Array.isArray(value)) return value.map(item => tidy(item, key));
      if (value && typeof value === "object") {
        return Object.fromEntries(Object.entries(value).map(([name, item]) => [name, tidy(item, name)]));
      }
      return value;
    };
    const tidied = tidy(data);
    if (Array.isArray(tidied.target_segments)) {
      // Someone who likes making the product at home is an alternative to it, not a buyer.
      const buyers = tidied.target_segments.filter(item =>
        !/\b(?:enjoy|like|love|prefer)s? (?:to (?:make|cook)|making|cooking)\b/i.test(String(item)));
      if (buyers.length) tidied.target_segments = buyers;
    }
    for (const key of ["operational_compliance_risks", "immediate_steps"]) {
      if (Array.isArray(tidied[key])) tidied[key] = [...new Set(tidied[key].map(planNeutralCompliance))];
    }
    if (Array.isArray(tidied.estimates_and_assumptions)) {
      tidied.estimates_and_assumptions = [...new Set(tidied.estimates_and_assumptions)];
    }
    return Object.assign({}, tidied, {
      founder_facts: planFounderFacts(input, "idea"),
      unknowns: Array.isArray(data.unknowns) ? [...missing, ...data.unknowns] : data.unknowns
    });
  }
  if (workflow === "numbers") {
    const missing = planMissingFields(input, "numbers");
    const question = {
      price: ["What price do you plan to charge for one unit?", "आप एक इकाई की क्या कीमत रखेंगी?"],
      variableCost: ["What does it cost you to make or deliver one unit?", "एक इकाई बनाने या देने में आपका कितना खर्च होता है?"],
      monthlyFixed: ["Which costs do you pay every month even with no sales, and how much are they?", "बिक्री न होने पर भी हर महीने कौन-से खर्च होते हैं, और कितने?"],
      monthlyUnits: ["How many units could you realistically make and sell in a month?", "आप महीने में वास्तव में कितनी इकाइयाँ बना और बेच सकती हैं?"]
    }[["price", "variableCost", "monthlyFixed", "monthlyUnits"].find(key => missing.includes(key))];
    return Object.assign({}, data, {
      missing_inputs: missing
        .filter(key => key === "budget" || PLAN_COST_FIELDS.includes(key))
        .map(key => L(PLAN_FIELDS[key]))
    }, question ? { priority_question: L(question) } : {});
  }
  if (workflow === "businessPlan" && Array.isArray(data.sections)) {
    return Object.assign({}, data, {
      sections: data.sections.map((section, index) => {
        if (typeof section?.body !== "string") return section;
        const body = softenPlanClaims(section.body, input);
        if (!PLAN_RULES_NAMED.test(body)) return Object.assign({}, section, { body });
        // The compliance section opens with the official sources, so they are not repeated here.
        const rest = planSentences(body).filter(sentence => !PLAN_RULES_NAMED.test(sentence)).join(" ").trim();
        return Object.assign({}, section, {
          body: rest.length >= 60 ? rest : index === 12
            ? [rest, L([
                "Keep a simple record of every sale, purchase and customer complaint from the first day.",
                "पहले दिन से हर बिक्री, खरीद और ग्राहक की शिकायत का सरल रिकॉर्ड रखें।"
              ])].filter(Boolean).join(" ")
            : planComplianceOnce(body, new Set(), true)
        });
      })
    });
  }
  if (workflow === "pitch") return cleanPlanPitch(data, input, calculations);
  if (workflow === "funding" && action === "assessment" && Array.isArray(data.areas)) {
    const status = planFundingStatus(input, calculations);
    const held = String(input.documents || "").toLowerCase()
      .split(/[,;\n]|\band\b/).map(item => item.trim()).filter(item => item.length > 2);
    const text = value => softenPlanClaims(value, input);
    const named = new Set();
    // The rules area names each authority first; the steps may then repeat it as an action.
    const order = [6, 0, 1, 2, 3, 4, 5, 7, 8];
    const reasons = {};
    for (const index of order) {
      const area = data.areas[index];
      if (typeof area?.reason !== "string") continue;
      let reason = planComplianceOnce(text(area.reason), named);
      if (index === 7) {
        // The app states both amounts itself. Gemma tends to describe the budget as the request.
        reason = planSentences(reason).filter(sentence => !/\bbudget\b|बजट|₹/i.test(sentence)).join(" ");
        if (reason.length < 40) reason = L([
          "First work out your real costs, then decide whether you need outside money, how much, and exactly what it would pay for.",
          "पहले असली खर्च पता करें, फिर तय करें कि बाहर से पैसा चाहिए या नहीं, कितना और किस काम के लिए।"
        ]);
      }
      reasons[index] = reason || planFallbackText();
    }
    const papers = item => typeof item === "string" && /\b(?:FSSAI|GST|Udyam)\b/i.test(item) && !/appl(?:y|ies)|applicable/i.test(item)
      ? L([
          `${[...new Set(item.match(/\b(?:FSSAI|GST|Udyam)\b/gi).map(name => name.toLowerCase() === "udyam" ? "Udyam" : name.toUpperCase()))].join(" and ")} registration papers, if they apply to your business`,
          "FSSAI, GST या उद्यम पंजीकरण के कागज़, अगर वे आपके कारोबार पर लागू हों"
        ])
      : item;
    return Object.assign({}, data, {
      readiness_level: status.readiness,
      summary: typeof data.summary === "string" ? planComplianceOnce(text(data.summary), named) || planFallbackText() : data.summary,
      areas: data.areas.map((area, index) =>
        area && typeof area === "object"
          ? Object.assign({}, area, { status: status.areas[index] || area.status }, reasons[index] ? { reason: reasons[index] } : {})
          : area
      ),
      next_steps: Array.isArray(data.next_steps)
        ? [...new Set(data.next_steps.map(item => planComplianceOnce(text(item), new Set(), true)))]
        : data.next_steps,
      missing_documents: Array.isArray(data.missing_documents)
        ? [...new Set(data.missing_documents.map(item => papers(typeof item === "string"
            ? text(item).replace(/\s*\((?:e\.g\.,?|for example,?|such as) *\d[^)]*\)/gi, "") : item)))].filter(item =>
            typeof item !== "string" || !held.some(document => item.toLowerCase().includes(document)))
        : data.missing_documents
    });
  }
  return data;
}

function addPlanFigures(workflow, action, data, input, calculations) {
  if (!input) return data;
  const reading = planFinancialReading(input, calculations);
  if (workflow === "numbers" && reading.length) {
    return Object.assign({}, data, {
      interpretation: `${reading.join(" ")} ${data.interpretation}`
    });
  }
  if (workflow === "businessPlan") {
    const absent = L(["Not provided", "नहीं बताया"]);
    const waiting = L(["Cannot be calculated yet", "अभी गणना नहीं हो सकती"]);
    const month = calculations?.monthlyProfitLoss;
    const line = (label, value) => `- ${L(label)}: ${value}`;
    const figures = [
      line(["Available starting budget (the most you can spend)", "शुरुआती उपलब्ध बजट (खर्च की सीमा)"], planFieldValue("budget", input) || absent),
      line(["Estimated one-time startup cost", "अनुमानित एकमुश्त शुरुआती लागत"], planFieldValue("startupCost", input) || absent),
      line(["Working capital needed", "ज़रूरी कार्यशील पूँजी"], planFieldValue("workingCapital", input) || absent),
      line(["Monthly fixed costs", "मासिक स्थायी खर्च"], planFieldValue("monthlyFixed", input) || absent),
      line(["Selling price per unit", "प्रति इकाई बिक्री मूल्य"], planFieldValue("price", input) || absent),
      line(["Cost per unit", "प्रति इकाई लागत"], planFieldValue("variableCost", input) || absent),
      line(["Possible monthly sales", "संभावित मासिक बिक्री"], month ? planRupees(month.revenue) : waiting),
      line(["Possible monthly profit or loss", "संभावित मासिक लाभ या घाटा"], month ? planRupees(month.operating_profit) : waiting),
      line(["External funding requested", "माँगी गई बाहरी फ़ंडिंग"], planFieldValue("fundingAmount", input) || absent)
    ].join("\n");
    const missing = planMissingFields(input, "businessPlan")
      .filter(key => key === "budget" || PLAN_COST_FIELDS.includes(key))
      .map(key => L(PLAN_FIELDS[key]).toLowerCase());
    const needed = missing.length
      ? L([`Still needed: ${missing.join(", ")}.`, `अभी चाहिए: ${missing.join(", ")}।`])
      : "";
    const food = planIsFood(input);
    const sources = L([
      `Before you start selling, ask ${food ? "FSSAI about food safety, " : ""}the GST portal about tax, the Udyam portal about small-business registration and your local municipal office about premises. This plan does not decide which of these apply to you: that depends on what you sell, where you work and how much you sell.`,
      `बेचना शुरू करने से पहले ${food ? "खाद्य सुरक्षा के लिए FSSAI, " : ""}कर के लिए GST पोर्टल, छोटे कारोबार के पंजीकरण के लिए उद्यम पोर्टल और जगह के लिए स्थानीय नगर निकाय से पूछें। आप पर क्या लागू है, यह योजना तय नहीं करती।`
    ]);
    const lead = {
      10: [figures, reading.join(" "), needed],
      12: [sources]
    };
    return Object.assign({}, data, {
      sections: data.sections.map((section, index) => lead[index]
        ? Object.assign({}, section, {
            body: [...lead[index], section.body].filter(Boolean).join("\n\n")
          })
        : section)
    });
  }
  if (workflow === "pitch" && Array.isArray(data.sections)) {
    // A blank answer means undecided, never "no funding needed".
    const said = ["validation", "revenue"].filter(key => planHasEvidence(input[key]))
      .map(key => String(input[key]).trim().replace(/[.।]+$/, ""));
    const undecided = {
      // The founder's own words, so the pitch cannot improve on the evidence.
      "Evidence of validation": said.length
        ? L([`So far: ${said.join(". ")}.`, `अब तक: ${said.join("। ")}।`])
        : L([
            "I have not tested demand with customers yet, so that is the first thing I need to prove.",
            "मैंने अभी ग्राहकों के साथ माँग की जाँच नहीं की है, इसलिए सबसे पहले मुझे यही पता करना है।"
          ]),
      "Use of funds": !hasInput(input.useOfFunds) && L([
        "I still need to list what the money would pay for.",
        "मुझे अभी यह सूची बनानी है कि यह पैसा किस पर खर्च होगा।"
      ])
    };
    return Object.assign({}, data, {
      // With no amount decided there is no request to speak about, and the founder's own
      // budget must not sound like one.
      sections: data.sections
        .filter(section => hasInput(input.fundingAmount) ||
          !["Funding amount requested", "Use of funds"].includes(section.h))
        .map(section => undecided[section.h]
          ? Object.assign({}, section, { body: undecided[section.h] })
          : section)
    });
  }
  if (workflow === "funding") {
    const absent = L(["not decided yet", "अभी तय नहीं"]);
    const unknown = L(["not provided", "नहीं बताया"]);
    const given = PLAN_COST_FIELDS.filter(key => hasInput(input[key]))
      .map(key => `${L(PLAN_FIELDS[key])}: ${planFieldValue(key, input)}`);
    const figures = given.length
      ? L([
          `You gave these figures: ${given.join("; ")}. ${reading.length ? "The results shown with this assessment are calculated from them. " : ""}They are plans, not actual sales.`,
          `आपने ये आँकड़े दिए: ${given.join("; ")}। ${reading.length ? "इस आकलन के साथ दिखे नतीजे इन्हीं से निकाले गए हैं। " : ""}ये योजना के आँकड़े हैं, असली बिक्री के नहीं।`
        ])
      : L(["You have not given any price, cost or sales figures, so nothing has been calculated.", "आपने कीमत, लागत या बिक्री का कोई आँकड़ा नहीं दिया है, इसलिए कोई हिसाब नहीं लगाया गया है।"]);
    const lead = L([
      `Funding requested: ${planFieldValue("fundingAmount", input) || absent}. Your own available budget: ${planFieldValue("budget", input) || unknown}. These are separate amounts.`,
      `माँगी गई फ़ंडिंग: ${planFieldValue("fundingAmount", input) || absent}। आपका अपना उपलब्ध बजट: ${planFieldValue("budget", input) || unknown}। ये अलग-अलग राशियाँ हैं।`
    ]);
    return Object.assign({}, data, {
      areas: data.areas.map((area, index) => {
        // Name what is missing when no usable sentence was written about it.
        if (index === 8 && String(area.reason).includes(planFallbackText())) {
          const names = planMissingFields(input, "funding").map(key => L(PLAN_FIELDS[key]).toLowerCase());
          if (names.length) return Object.assign({}, area, {
            reason: L([`Not given yet: ${names.join(", ")}.`, `अभी नहीं बताया: ${names.join(", ")}।`])
          });
        }
        const said = index === 2
          ? ["validation", "revenue"].filter(key => planHasEvidence(input[key]))
              .map(key => `${L(PLAN_FIELDS[key])}: ${String(input[key]).trim().replace(/[.।]+$/, "")}`)
          : [];
        const start = index === 7 ? lead : index === 4 ? figures : said.length
          ? L([`You reported: ${said.join("; ")}.`, `आपने बताया: ${said.join("; ")}।`])
          : "";
        return start ? Object.assign({}, area, { reason: `${start} ${area.reason}` }) : area;
      })
    });
  }
  return data;
}

function planResponseTextUsable(value) {
  return typeof value === "string" &&
    !!value.trim() &&
    !/```|<[^>\n]+>|\[(?:your\b|insert\b|todo\b|placeholder\b|add here\b|business name\b|city\b|amount\b)|\bTODO\b|\b(?:lorem ipsum)\b/i.test(value) &&
    !/(?:\b(\w+)\b(?:\s+\1\b){4,})/i.test(value);
}

function planMoneyValues(input, calculations) {
  const values = new Set();
  const inputFields = [
    "budget", "startupCost", "workingCapital", "price", "variableCost",
    "monthlyFixed", "revenue", "fundingAmount"
  ];
  for (const key of inputFields) {
    const raw = input?.[key];
    if (raw === undefined || raw === null || String(raw).trim() === "") continue;
    const value = Number(normalizePlanNumber(raw));
    if (Number.isFinite(value)) values.add(value);
  }
  for (const raw of Object.values(input || {})) {
    if (typeof raw !== "string") continue;
    for (const match of raw.matchAll(PLAN_CURRENCY_AMOUNT)) {
      values.add(Number(normalizePlanNumber(match[1])));
    }
  }
  const addCalculated = (value, key = "") => {
    if (value && typeof value === "object") {
      for (const [childKey, child] of Object.entries(value)) {
        addCalculated(child, childKey);
      }
    } else if (
      typeof value === "number" &&
      Number.isFinite(value) &&
      /(?:price|cost|revenue|profit|contribution|amount|investment|cash|budget|expense|inflow|outflow|balance|cac)/i.test(key) &&
      !/(?:percent|margin|units|quantity|count|orders|rate)/i.test(key)
    ) {
      values.add(value);
    }
  };
  addCalculated(calculations);
  return values;
}

function planUnsupportedMoneyIssues(data, input, calculations) {
  const allowed = planMoneyValues(input, calculations);
  const issues = [];
  const inspect = (value, path = "") => {
    if (typeof value === "string") {
      for (const match of value.matchAll(PLAN_CURRENCY_AMOUNT)) {
        const amount = Number(normalizePlanNumber(match[1]));
        if (!allowed.has(amount)) issues.push(`unverified monetary amount in ${path}`);
      }
      return;
    }
    if (Array.isArray(value)) {
      value.forEach((item, index) => inspect(item, `${path}[${index}]`));
      return;
    }
    if (value && typeof value === "object") {
      Object.entries(value).forEach(([key, item]) =>
        inspect(item, path ? `${path}.${key}` : key)
      );
    }
  };
  inspect(data);
  if (data?.sections?.length && data.sections.length === SEC15.length) {
    const budget = Number(normalizePlanNumber(input?.budget));
    const startupCostProvided = hasInput(input?.startupCost);
    const financeBody = data.sections[10]?.body || "";
    if (!startupCostProvided && Number.isFinite(budget)) {
      for (const match of financeBody.matchAll(PLAN_CURRENCY_AMOUNT)) {
        if (Number(normalizePlanNumber(match[1])) !== budget) continue;
        const before = financeBody.slice(Math.max(0, match.index - 55), match.index);
        const after = financeBody.slice(match.index + match[0].length);
        const isExplicitBudgetReference =
          /(?:available|spending|starting)\s+(?:starting\s+)?budget[^.!?]{0,30}$/i.test(before) ||
          /^\s*(?:is|means|represents)\s+(?:the\s+)?(?:available|spending)\s+budget\b/i.test(after) ||
          /(?:उपलब्ध बजट|बजट सीमा)[^.!?]{0,30}$/i.test(before);
        if (!isExplicitBudgetReference) {
          issues.push("available budget is presented as a startup cost");
        }
      }
    }
  }
  return [...new Set(issues)];
}

function planStructuredResultIssues(workflow, action, data, input, calculations) {
  if (workflow === "idea") {
    const ideaIssues = planIdeaResultIssues(data, input);
    if (data && typeof data === "object" && !Array.isArray(data)) {
      // Amounts are already covered by the idea checks above.
      ideaIssues.push(...planUnsupportedClaimIssues(data, workflow, null, null, input));
    }
    return [...new Set(ideaIssues)];
  }
  if (!data || typeof data !== "object" || Array.isArray(data)) {
    return ["response must be a JSON object"];
  }
  const issues = [];
  const checkText = (value, path, required = true) => {
    if ((required || value !== "") && !planResponseTextUsable(value)) {
      issues.push(path);
    }
  };
  const checkTextList = (value, path, required = true) => {
    if (!Array.isArray(value) || (required && value.length === 0)) {
      issues.push(path);
      return;
    }
    if (value.some(item => !planResponseTextUsable(item))) issues.push(path);
  };

  if (workflow === "numbers") {
    checkText(data.interpretation, "interpretation");
    checkTextList(data.what_to_check, "what_to_check");
    checkTextList(data.next_steps, "next_steps");
    checkTextList(data.missing_inputs, "missing_inputs", false);
    checkText(data.priority_question, "priority_question", false);
  } else if (workflow === "businessPlan") {
    const normalizeHeading = value => String(value)
      .toLowerCase()
      .replace(/^\s*\d+[\s.):\-]*/, "")
      .replace(/[^a-z0-9]+/g, " ")
      .trim();
    if (!Array.isArray(data.sections) || data.sections.length !== SEC15.length) {
      issues.push("sections must contain all 15 sections");
    } else {
      data.sections.forEach((section, index) => {
        if (
          !section ||
          typeof section.h !== "string" ||
          normalizeHeading(section.h) !== normalizeHeading(SEC15[index])
        ) issues.push(`sections[${index}].h`);
        checkText(section?.body, `sections[${index}].body`);
        if (String(section?.body || "").trim().length < 40) issues.push(`sections[${index}].body is too short`);
      });
      const seen = new Map();
      for (const section of data.sections) {
        const own = new Set(planSentences(section?.body || "")
          .map(sentence => sentence.toLowerCase().replace(/[^\p{L}\p{M}\p{N}]+/gu, " ").trim())
          .filter(sentence => sentence.length > 30));
        own.forEach(sentence => seen.set(sentence, (seen.get(sentence) || 0) + 1));
      }
      if ([...seen.values()].some(count => count >= 3)) issues.push("sections repeat the same sentence");
    }
  } else if (action === "assessment") {
    const categories = [
      /business model|model clarity|व्यवसाय मॉडल/i,
      /customer problem|problem and solution|समस्या|समाधान/i,
      /demand|validation|माँग|मांग|सत्यापन/i,
      /revenue model|income model|आय मॉडल/i,
      /financial|projection|वित्तीय|अनुमान/i,
      /founder capability|operational readiness|founder readiness|संस्थापक|संचालन/i,
      /risk|compliance|जोखिम|अनुपालन/i,
      /funding requirement|use of funds|funding and use|फ़ंडिंग|फंडिंग/i,
      /missing information|documents|information and documents|ग़ायब|गायब|दस्तावेज़|दस्तावेज/i
    ];
    if (!["not_ready", "developing", "ready_to_discuss"].includes(data.readiness_level)) {
      issues.push("readiness_level");
    }
    checkText(data.summary, "summary");
    if (!Array.isArray(data.areas) || data.areas.length < categories.length) {
      issues.push("areas must cover all nine assessment categories");
    } else {
      data.areas.forEach((area, index) => {
        if (
          !area ||
          !planResponseTextUsable(area.area) ||
          !["supported", "partial", "missing"].includes(area.status) ||
          !planResponseTextUsable(area.reason)
        ) issues.push(`areas[${index}]`);
      });
      const names = data.areas.map(area => area?.area || "").join(" ");
      categories.forEach((pattern, index) => {
        if (!pattern.test(names)) issues.push(`assessment category ${index + 1}`);
      });
    }
    checkTextList(data.missing_documents, "missing_documents", false);
    checkTextList(data.next_steps, "next_steps");
  } else {
    const normalizeHeading = value => String(value)
      .toLowerCase()
      .replace(/^\s*\d+[\s.):\-]*/, "")
      .replace(/[^a-z0-9]+/g, " ")
      .trim();
    if (!Array.isArray(data.sections) || data.sections.length !== PLAN_PITCH_SECTIONS.length) {
      issues.push("pitch must contain all 12 sections");
    } else {
      data.sections.forEach((section, index) => {
        if (
          !section ||
          typeof section.h !== "string" ||
          normalizeHeading(section.h) !== normalizeHeading(PLAN_PITCH_SECTIONS[index])
        ) issues.push(`sections[${index}].h`);
        checkText(section?.body, `sections[${index}].body`);
      });
      const fundingAmountSection = data.sections[8]?.body || "";
      if (!hasInput(input?.fundingAmount)) {
        const requestHasCurrency = PLAN_CURRENCY_AMOUNT.test(fundingAmountSection);
        PLAN_CURRENCY_AMOUNT.lastIndex = 0;
        if (requestHasCurrency) {
          issues.push("funding request must not be inferred from another amount");
        }
        if (!/(?:not provided|not specified|unknown|missing|नहीं बताया|उपलब्ध नहीं)/i.test(fundingAmountSection)) {
          issues.push("funding request must be marked as not provided");
        }
      } else {
        const requested = Number(normalizePlanNumber(input.fundingAmount));
        const stated = [...fundingAmountSection.matchAll(PLAN_CURRENCY_AMOUNT)]
          .some(match => Number(normalizePlanNumber(match[1])) === requested);
        if (!stated) issues.push("funding request must match the supplied amount");
      }
    }
  }
  issues.push(...planUnsupportedMoneyIssues(data, input, calculations));
  issues.push(...planUnsupportedClaimIssues(data, workflow, input, calculations));
  return [...new Set(issues)];
}

function normalizePlanWorkflowResult(workflow, action, data) {
  if (!data || typeof data !== "object" || Array.isArray(data)) return data;
  let normalized = data;
  const nested = workflow === "businessPlan"
    ? data.business_plan || data.plan
    : workflow === "funding" && action === "assessment"
      ? data.funding_readiness || data.assessment
      : workflow === "pitch"
        ? data.pitch || data.concise_pitch
        : data.financial_feasibility || data.feasibility;
  if (nested && typeof nested === "object" && !Array.isArray(nested)) {
    normalized = nested;
  } else if (data.result && typeof data.result === "object" && !Array.isArray(data.result)) {
    normalized = data.result;
  }
  normalized = Object.assign({}, normalized);
  const aliases = workflow === "numbers"
    ? {
        interpretation: ["explanation", "summary"],
        what_to_check: ["checks", "financial_checks"],
        missing_inputs: ["missing_information", "information_needed"],
        priority_question: ["most_important_question", "follow_up_question"],
        next_steps: ["actions", "recommendations"]
      }
    : workflow === "funding" && action === "assessment"
      ? {
          readiness_level: ["readiness", "funding_readiness"],
          summary: ["assessment_summary", "explanation"],
          areas: ["assessment_areas", "readiness_areas"],
          missing_documents: ["documents_missing", "required_documents"],
          next_steps: ["actions", "recommendations"]
        }
      : {};
  for (const [field, candidates] of Object.entries(aliases)) {
    if (normalized[field] !== undefined) continue;
    const key = candidates.find(candidate => normalized[candidate] !== undefined);
    if (key) normalized[field] = normalized[key];
  }
  const plainKey = value => String(value).toLowerCase()
    .replace(/^\s*\d+[\s.):\-]*/, "").replace(/[^a-z0-9]+/g, " ").trim();
  const keyedText = (source, headings) => {
    const byKey = new Map(Object.entries(source || {}).map(([key, value]) => [plainKey(key), value]));
    return headings
      .filter(heading => byKey.has(plainKey(heading)))
      .map(heading => [heading, byKey.get(plainKey(heading))]);
  };
  if (workflow === "businessPlan" || workflow === "pitch") {
    const headings = workflow === "businessPlan" ? SEC15 : PLAN_PITCH_SECTIONS;
    const source = normalized.sections && !Array.isArray(normalized.sections) ? normalized.sections : normalized;
    const keyed = keyedText(source, headings);
    if (!Array.isArray(source.sections) && keyed.length) {
      return { sections: keyed.map(([h, body]) => ({ h, body })) };
    }
  }
  if (
    workflow === "funding" && action === "assessment" &&
    normalized.areas && typeof normalized.areas === "object" && !Array.isArray(normalized.areas)
  ) {
    normalized.areas = keyedText(normalized.areas, PLAN_FUNDING_AREAS).map(([area, value]) =>
      value && typeof value === "object" ? Object.assign({}, value, { area }) : { area, reason: value }
    );
  }
  if (workflow === "businessPlan" || workflow === "pitch") {
    if (!Array.isArray(normalized.sections)) {
      const sections = normalized.pitch_sections || normalized.plan_sections;
      if (Array.isArray(sections)) normalized.sections = sections;
    }
    if (Array.isArray(normalized.sections)) {
      normalized.sections = normalized.sections.map(section =>
        section && typeof section === "object"
          ? Object.assign({}, section, {
              h: section.h ?? section.heading ?? section.title,
              body: section.body ?? section.content ?? section.text ?? section.script
            })
          : section
      );
    }
  }
  if (workflow === "funding" && action === "assessment") {
    if (typeof normalized.readiness_level === "string") {
      const readiness = normalized.readiness_level
        .trim().toLowerCase().replace(/[^a-z]+/g, "_");
      normalized.readiness_level = {
        not_ready: "not_ready",
        not_ready_yet: "not_ready",
        developing: "developing",
        in_development: "developing",
        ready_to_discuss: "ready_to_discuss"
      }[readiness] || readiness;
    }
    if (Array.isArray(normalized.areas)) {
      normalized.areas = normalized.areas.map(area =>
        area && typeof area === "object"
          ? Object.assign({}, area, {
              area: area.area ?? area.name ?? area.category,
                status: typeof area.status === "string"
                  ? ({
                      supported: "supported",
                      verified: "supported",
                      complete: "supported",
                      completed: "supported",
                      partial: "partial",
                      partially_supported: "partial",
                      in_progress: "partial",
                      missing: "missing",
                      not_provided: "missing",
                      not_supported: "missing",
                      absent: "missing",
                      unknown: "missing"
                    }[area.status.trim().toLowerCase().replace(/[\s-]+/g, "_")] ||
                      area.status.trim().toLowerCase().replace(/[\s-]+/g, "_"))
                  : area.status,
              reason: area.reason ?? area.evidence ?? area.explanation
            })
          : area
      );
    }
  }
  if (workflow === "numbers") {
    for (const field of ["what_to_check", "missing_inputs", "next_steps"]) {
      if (typeof normalized[field] === "string") normalized[field] = [normalized[field]];
    }
  }
  return normalized;
}

// Gemma sometimes answers a Hindi request in English.
function planAnswerIgnoresHindi(data) {
  if (S.lang !== "hi" || !data || typeof data !== "object") return false;
  let text = "";
  const collect = (value, key) => {
    if (typeof value === "string") {
      if (!/^(?:h|area|status|readiness_level|recommendation)$/.test(key)) text += value;
    } else if (value && typeof value === "object") {
      Object.entries(value).forEach(([name, item]) => collect(item, Array.isArray(value) ? key : name));
    }
  };
  collect(data, "");
  const hindi = (text.match(/[\u0900-\u097f]/g) || []).length;
  const english = (text.match(/[a-z]/gi) || []).length;
  return english > 80 && english > hindi;
}

async function requestPlanWorkflowResult(
  workflow,
  action,
  prompt,
  options = {},
  requestJson = askJson
) {
  const {
    planIdeaInput,
    workflowInput,
    authoritativeCalculations,
    ...requestOptions
  } = options;
  const supplied = workflowInput || planIdeaInput || null;
  const input = workflow !== "numbers" && supplied ? planCheckedInput(supplied) : supplied;
  const finish = data => {
    const complete = addPlanFigures(workflow, action, data, input, authoritativeCalculations);
    if (!supplied) return complete;
    if (workflow === "idea") return finishIdeaAssessment(complete, supplied);
    const note = workflow === "numbers" ? "" : planMismatchNote(supplied);
    if (note && workflow === "funding") return Object.assign({}, complete, { summary: `${note} ${complete.summary}` });
    if (note && workflow === "businessPlan") {
      return Object.assign({}, complete, {
        sections: complete.sections.map((section, index) => index === 4
          ? Object.assign({}, section, { body: `${note}\n\n${section.body}` }) : section)
      });
    }
    return complete;
  };
  let retryInstruction = "";
  for (let attempt = 0; attempt < 2; attempt += 1) {
    let data;
    try {
      ({ data } = await requestJson(prompt + retryInstruction, requestOptions));
    } catch (error) {
      if (error.code === "invalid_json" && attempt === 0) {
        retryInstruction = `\n\nRECOVERY: Your previous response was not valid JSON. Regenerate the complete requested JSON object using the exact schema, with no Markdown or commentary. Use only supplied facts and calculations.`;
        continue;
      }
      if (error.code === "invalid_json") {
        error.message = "Gemma returned malformed structured content twice. Please retry.";
      }
      throw error;
    }

    if (attempt === 0 && planAnswerIgnoresHindi(data)) {
      retryInstruction = "\n\nRECOVERY: Your previous answer was in English. The founder reads Hindi. " +
        "Write the whole answer again with every sentence in simple Hindi (Devanagari). Keep the exact field names, headings, area names and codes.";
      continue;
    }

    const result = applyPlanRecord(
      workflow,
      action,
      stripPlanLabels(workflow === "idea"
        ? normalizePlanIdeaResult(data)
        : normalizePlanWorkflowResult(workflow, action, data)),
      input,
      authoritativeCalculations
    );
    const issues = planStructuredResultIssues(
      workflow,
      action,
      result,
      input,
      authoritativeCalculations
    );
    if (!issues.length) {
      return finish(result);
    }
    // Drop only the unsupported sentences. Ask again only when a field is left empty.
    const repaired = result && typeof result === "object"
      ? repairPlanResult(workflow, result, input, authoritativeCalculations)
      : null;
    if (repaired && !repaired.emptied.length && !planStructuredResultIssues(
      workflow, action, repaired.data, input, authoritativeCalculations
    ).length) {
      return finish(repaired.data);
    }
    if (attempt === 0) {
      retryInstruction = `\n\nRECOVERY: Your previous JSON response was incomplete, malformed in a field, used a placeholder, or included an unsupported claim. Regenerate the full response using the exact requested field names and headings. Correct: ${issues.join(", ")}. Use only founder-provided facts and supplied deterministic calculations; describe unknowns as unknown and do not invent market evidence, customer numbers, prices, costs, interview counts, lead targets, or budget allocations.`;
      continue;
    }
    if (repaired?.emptied.length) {
      const emptied = new Set(repaired.emptied);
      const fill = (value, path) => {
        if (typeof value === "string") return emptied.has(path) ? planFallbackText() : value;
        if (Array.isArray(value)) return value.map((item, index) => fill(item, `${path}[${index}]`));
        if (value && typeof value === "object") {
          return Object.fromEntries(Object.entries(value).map(([key, item]) =>
            [key, fill(item, path ? `${path}.${key}` : key)]
          ));
        }
        return value;
      };
      const filled = workflow === "idea" && S.lang !== "hi"
        ? sanitizePlanIdeaUnsupportedClaims(repaired.data, repaired.emptied)
        : fill(repaired.data, "");
      if (!planStructuredResultIssues(
        workflow, action, filled, input, authoritativeCalculations
      ).length) {
        return finish(filled);
      }
    }
    const error = new Error(`Gemma could not complete the structured result fields: ${issues.join(", ")}. Please revise the inputs and try again.`);
    error.code = "incomplete_plan_response";
    error.fields = issues;
    throw error;
  }
  throw new Error("Plan response recovery ended unexpectedly.");
}

function validWorkflowResult(workflow, action, data, planInput = null, calculations = null) {
  return planStructuredResultIssues(
    workflow, action, data, planInput, calculations
  ).length === 0;
}

// A guest's Plans are not saved, so the earlier ones are only those still on screen.
function planEarlierRecords() {
  if (authState.status === "authenticated") return planHistoryItems;
  return Object.values(S.planWorkspace).flatMap(state =>
    Object.values(state.outputInputs || {}).map(inputs => ({ inputs }))
  );
}

async function ensurePlanGenerationAllowed() {
  if (authState.status === "authenticated") return;
  if (authState.status !== "guest") {
    const error = new Error("The current account session could not be confirmed.");
    error.code = "usage_check";
    throw error;
  }
  const response = await sessionFetch("http://127.0.0.1:8000/api/ai/usage", {
    credentials: "include",
    cache: "no-store"
  });
  if (!response.ok) {
    const error = new Error("Guest AI usage could not be verified.");
    error.code = "usage_check";
    throw error;
  }
  const usage = await response.json();
  if (usage.authenticated === true) {
    const error = new Error("The account session changed; please refresh it before saving a Plan.");
    error.code = "usage_check";
    throw error;
  }
  if (
    usage.authenticated !== false ||
    usage.guest_limit_applies !== true ||
    !Number.isInteger(usage.guest_answers_used)
  ) {
    const error = new Error("Guest AI usage could not be verified.");
    error.code = "usage_check";
    throw error;
  }
  guestUsageStatus = "ready";
  S.aiCount = Math.min(
    GUEST_AI_LIMIT,
    Math.max(0, usage.guest_answers_used)
  );
  persist();
  updGuest();
  if (usage.guest_answers_used >= GUEST_AI_LIMIT) {
    const error = new Error("Guest AI answer limit reached");
    error.code = "guest_limit";
    throw error;
  }
}

function setPlanGenerationStatus(state, workflow, action, status, error = "") {
  if (planKeyed(workflow)) {
    state.generation = state.generation || {};
    state.generation[action] = Object.assign(
      { status: "idle", error: "" },
      state.generation[action] || {},
      { status, error }
    );
    return;
  }
  state.generation = Object.assign(
    { status: "idle", error: "" },
    state.generation || {},
    { status, error }
  );
}

function samePlanInputs(left, right) {
  const canonical = value => JSON.stringify(
    Object.fromEntries(Object.entries(value || {}).sort(([a], [b]) => a.localeCompare(b)))
  );
  return canonical(left) === canonical(right);
}

function planOpenRecordId(state, workflow, action) {
  return (planKeyed(workflow) ? state?.recordIds?.[action] : state?.recordId) || "";
}

function setPlanOpenRecordId(state, workflow, action, recordId) {
  if (!planKeyed(workflow)) {
    if (recordId) state.recordId = recordId;
    else delete state.recordId;
    return;
  }
  state.recordIds = Object.assign({}, state.recordIds);
  if (recordId) state.recordIds[action] = recordId;
  else delete state.recordIds[action];
}

function setPlanPersistence(state, workflow, action, status) {
  if (planKeyed(workflow)) {
    state.persistence = Object.assign({}, state.persistence, { [action]: status });
  } else {
    state.persistenceStatus = status;
  }
}

// Only an unfinished or unsynced record is used again. A finished one stays in history as it is.
function currentPlanRecord(state, workflow, input, action) {
  const recordId = planOpenRecordId(state, workflow, action);
  const field = planOutputField(workflow, action);
  return planHistoryItems.find(item =>
    item.id === recordId &&
    item.workflow === workflow &&
    item.action === action &&
    samePlanInputs(item.inputs, input) &&
    (!item.state?.[field] || item.localRecovery) &&
    !["assessment", "concisePitch", "detailedPitch"].some(name => name !== field && item.state?.[name])
  ) || null;
}

function localizedPlanGenerationError(error, fields = "") {
  if (error.code === "off") {
    return L([
      "The AI service is unavailable. Check that the local Gemma server is running.",
      "AI सेवा उपलब्ध नहीं है। स्थानीय Gemma सर्वर जाँचें।"
    ]);
  }
  if (error.code === "guest_limit") {
    return L([
      "You have used all 20 free AI answers. Register or log in to continue.",
      "आपके 20 मुफ़्त AI जवाब पूरे हो गए हैं। आगे बढ़ने के लिए रजिस्टर करें या लॉग इन करें।"
    ]);
  }
  if (error.code === "usage_check") {
    return L([
      "Guest AI access could not be verified. Your Plan was not submitted; retry after checking the connection.",
      "अतिथि AI पहुँच सत्यापित नहीं हुई। योजना जमा नहीं की गई; कनेक्शन जाँचकर फिर प्रयास करें।"
    ]);
  }
  if (error.code === "incomplete_plan_response") {
    return L([
      `Gemma could not complete these structured fields: ${fields}. Please revise the details and retry.`,
      `Gemma ये संरचित हिस्से पूरे नहीं कर पाई: ${fields}। विवरण सुधारकर फिर प्रयास करें।`
    ]);
  }
  if (error.code === "invalid_json") {
    return L([
      "Gemma returned malformed structured content twice. Your previous result is preserved; retry when ready.",
      "Gemma ने दो बार गलत संरचित उत्तर दिया। पिछला नतीजा सुरक्षित है; तैयार होने पर फिर कोशिश करें।"
    ]);
  }
  return error.message || L([
    "Could not generate this result. Please try again.",
    "यह नतीजा नहीं बन सका। फिर कोशिश करें।"
  ]);
}

// Each run keeps the exact Plan it was started from until it finishes.
const PLAN_RUNS = [];
let planSaveQueue = Promise.resolve();
let planModelQueue = Promise.resolve();

function planRunsOnScreen(workflow) {
  const open = S.planWorkspace?.[workflow];
  return PLAN_RUNS.filter(run => run.workflow === workflow && (
    run.state === open ||
    (run.recordId && run.recordId === planOpenRecordId(open, workflow, run.action))
  ));
}

function planBusyState(workflow) {
  const runs = planRunsOnScreen(workflow);
  if (!runs.length) return false;
  return planKeyed(workflow) ? runs.map(run => run.action).join(" ") : true;
}

function planRunActive(recordId, action) {
  return PLAN_RUNS.some(run => run.recordId === recordId && run.action === action);
}

// There is one local Gemma model, so generations take turns.
function waitForPlanModel() {
  const previous = planModelQueue;
  let release;
  planModelQueue = new Promise(resolve => { release = resolve; });
  return previous.then(() => release);
}

const planOutputField = (workflow, action) => planKeyed(workflow) ? action : "result";

// A Plan for different inputs starts clean. Only outputs made from the same inputs stay.
function planStateForInputs(state, workflow, input) {
  const next = Object.assign({}, state, {
    input: Object.assign({}, input),
    outputInputs: {},
    calculations: null,
    error: "",
    persistenceStatus: ""
  });
  delete next.recordId;
  delete next.recordIds;
  delete next.persistence;
  const actions = planActions(workflow);
  let kept = false;
  const generation = {};
  for (const action of actions) {
    const field = planOutputField(workflow, action);
    const madeFrom = state.outputInputs?.[action];
    const valid = !!state[field] && !!madeFrom && samePlanInputs(madeFrom, input);
    if (valid) {
      kept = true;
      next.outputInputs[action] = Object.assign({}, madeFrom);
      setPlanOpenRecordId(next, workflow, action, planOpenRecordId(state, workflow, action));
      if (state.persistence?.[action]) {
        setPlanPersistence(next, workflow, action, state.persistence[action]);
      }
    } else {
      next[field] = null;
    }
    generation[action] = { status: valid ? "completed" : "idle", error: "" };
  }
  next.generation = planKeyed(workflow) ? generation : generation[actions[0]];
  if (kept) next.calculations = state.calculations || null;
  return next;
}

async function runPlanWorkflow(workflow, action = "") {
  if (!Object.hasOwn(PLAN_BUSY, workflow)) return;
  // Every section makes one kind of result and nothing else.
  action = action || planActions(workflow)[0];
  if (!planActions(workflow).includes(action)) return;
  if (planRunsOnScreen(workflow).some(run => run.action === action)) return;
  let state = S.planWorkspace[workflow];
  const input = capturePlanInput(workflow);
  if (!hasInput(input.idea)) {
    const message = L([
      "Describe what you plan to sell or provide before evaluating the idea.",
      "विचार परखने से पहले बताएँ कि आप क्या बेचेंगी या देंगी।"
    ]);
    if (planKeyed(workflow)) setPlanGenerationStatus(state, workflow, action, "failed", message);
    else state.error = message;
    render();
    return;
  }
  const carried = state.keptDetails === input.idea ? null : planCarriedOver(workflow, input, planEarlierRecords());
  state.carriedOver = carried ? Object.assign({ action }, carried) : null;
  if (carried) {
    render();
    return;
  }
  const owner = currentPlanHistoryOwner();
  const epoch = sessionEpoch;
  const saves = owner !== "guest";
  const sameSession = () => epoch === sessionEpoch && owner === currentPlanHistoryOwner();
  const outputField = planOutputField(workflow, action);
  const existing = currentPlanRecord(state, workflow, input, action);
  const sharesRun = PLAN_RUNS.some(run =>
    run.state === state && samePlanInputs(run.input, input)
  );
  if (!existing) {
    if (!sharesRun) {
      state = planStateForInputs(state, workflow, input);
      S.planWorkspace[workflow] = state;
    }
    // This run gets a record of its own. The earlier result stays in the saved history.
    state[outputField] = null;
    delete state.outputInputs[action];
    setPlanOpenRecordId(state, workflow, action, "");
    setPlanPersistence(state, workflow, action, "");
    if (workflow === "businessPlan") S.fullPlan = null;
  }
  state.input = Object.assign({}, input);
  state.error = "";
  setPlanGenerationStatus(state, workflow, action, "pending", "");
  const run = {
    workflow, action, state, input, waiting: true,
    recordId: existing ? existing.id : ""
  };
  PLAN_RUNS.push(run);
  render();

  let savedPlan = null;
  let generated = false;
  let releaseModel = null;
  // The same record may have been reopened as a separate copy while this ran.
  const openCopies = () => {
    const open = S.planWorkspace[workflow];
    return open !== state && savedPlan && planOpenRecordId(open, workflow, action) === savedPlan.id
      ? [state, open]
      : [state];
  };
  const setStatus = (status, error = "") => {
    for (const target of openCopies()) {
      setPlanGenerationStatus(target, workflow, action, status, error);
      if (!planKeyed(workflow)) target.error = error;
    }
  };
  const setPersistence = status => {
    for (const target of openCopies()) setPlanPersistence(target, workflow, action, status);
  };
  // Saves this run's own Plan to its own record, whatever is open on screen now.
  const saveOutcome = async () => {
    if (!sameSession()) return "discarded";
    if (!saves) return "not_saved";
    if (run.deleted) {
      setPersistence("unsaved");
      return "unsaved";
    }
    setPersistence("");
    const snapshot = planHistoryStateSnapshot(workflow, state, action);
    const recoveryItem = Object.assign({}, savedPlan, { inputs: input });
    let recoverable = true;
    try {
      writePlanRecovery(recoveryItem, owner, snapshot);
    } catch (recoveryError) {
      recoverable = false;
      console.error("Plan recovery copy could not be written:", recoveryError);
    }
    try {
      await updatePlanHistoryItem(savedPlan.id, workflow, input, snapshot);
      if (recoverable) clearPlanRecovery(recoveryItem, owner);
      return "saved";
    } catch (saveError) {
      console.error("Generated Plan could not be synchronized to account history:", saveError);
      if (!sameSession()) return "discarded";
      if (!recoverable) {
        setPersistence("unsaved");
        return "unsaved";
      }
      setPersistence("local_recovery");
      const localState = Object.assign({}, snapshot, { persistenceStatus: "local_recovery" });
      writePlanRecovery(recoveryItem, owner, localState);
      planHistoryItems = planHistoryItems.map(item =>
        item.id === savedPlan.id
          ? Object.assign({}, item, { inputs: input, state: localState, localRecovery: true })
          : item
      );
      return "local_recovery";
    }
  };

  try {
    const prepared = planSaveQueue.then(async () => {
      assertSession(epoch);
      await ensurePlanGenerationAllowed();
      if (!saves) return;
      savedPlan = existing || await createPlanHistoryItem(
        workflow,
        action,
        input,
        planHistoryStateSnapshot(workflow, state, action)
      );
      if (savedPlan.localRecovery) setPersistence("local_recovery");
      setPlanOpenRecordId(state, workflow, action, savedPlan.id);
      run.recordId = savedPlan.id;
    });
    planSaveQueue = prepared.catch(() => {});
    await prepared;
    releaseModel = await waitForPlanModel();
    assertSession(epoch);
    run.waiting = false;
    render();
    const calculations = workflow !== "idea"
      ? await planCalculations(input)
      : null;
    if (calculations?.validationErrors?.length) {
      throw new Error(calculations.validationErrors.join(" "));
    }
    const prompt = planWorkflowPrompt(workflow, action, input, calculations);
    const data = await requestPlanWorkflowResult(workflow, action, prompt, {
      responseTokens: workflow === "businessPlan" ? 4200 : 2400,
      statelessWorkflow: true,
      planWorkflow: workflow,
      planAction: action,
      planIdeaInput: workflow === "idea" ? input : null,
      workflowInput: input,
      authoritativeCalculations: calculations,
      planFinancialInputs: calculations ? {
        budget: input.budget,
        startup_cost: input.startupCost,
        working_capital: input.workingCapital,
        price: input.price,
        variable_cost: input.variableCost,
        monthly_fixed: input.monthlyFixed,
        monthly_units: input.monthlyUnits,
        conservative_units: input.conservativeUnits,
        optimistic_units: input.optimisticUnits
      } : null
    });

    if (sameSession()) {
      for (const target of openCopies()) {
        target[outputField] = data;
        target.outputInputs = Object.assign({}, target.outputInputs, {
          [action]: Object.assign({}, input)
        });
        if (workflow === "numbers" || planKeyed(workflow)) target.calculations = calculations;
      }
      if (workflow === "businessPlan" && openCopies().includes(S.planWorkspace[workflow])) {
        S.fullPlan = {
          sections: data.sections.map(section => ({
            h: String(section.h),
            body: String(section.body)
          }))
        };
      }
      setStatus("completed");
      generated = true;
      persist();
      if (await saveOutcome() === "unsaved") {
        setStatus("completed", L([
          "This result was created but could not be saved. Copy or download it, then try again.",
          "यह नतीजा बन गया पर सेव नहीं हो सका। इसे कॉपी या डाउनलोड करें, फिर कोशिश करें।"
        ]));
      }
    }
  } catch (error) {
    if (!generated) {
      setStatus("failed", localizedPlanGenerationError(error, error.fields?.join(", ") || ""));
      if (savedPlan) {
        try {
          await saveOutcome();
        } catch (saveError) {
          console.error("Failed Plan status could not be saved:", saveError);
        }
      }
    }
    if (!isSessionChange(error)) console.error("Plan workflow failed:", error);
  } finally {
    PLAN_RUNS.splice(PLAN_RUNS.indexOf(run), 1);
    if (releaseModel) releaseModel();
    if (epoch === sessionEpoch) {
      persist();
      render();
    }
  }
}

const fpTitle = () =>
  S.planWorkspace.businessPlan.outputInputs?.generate?.idea ||
  S.planWorkspace.businessPlan.input.idea || S.profile.biz || "Business plan";

const fpMarkdown = () =>
  `# ${fpTitle()}\n\n` +
  S.fullPlan.sections.map(s =>
    `## ${s.h}\n\n${s.body}`
  ).join("\n\n") +
  "\n\nFigures are assumptions unless supplied by the founder.\n";

const fpWordHTML = () =>
  `<html><head><meta charset="utf-8"></head><body>
  <h1>${esc(fpTitle())}</h1>
  ${S.fullPlan.sections.map(s =>
    `<h2>${esc(s.h)}</h2><p>${esc(s.body).replace(/\n/g, "<br>")}</p>`
  ).join("")}
  </body></html>`;

/* ---------- market price lookup ---------- */

async function lookupPrice(item, { state, district }) {
  const response = await sessionFetch(
    "http://127.0.0.1:8000/api/prices/mandi",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        commodity: item,
        state: state || undefined,
        district: district || undefined
      })
    }
  );

  if (!response.ok) {
    throw new Error("Mandi price lookup failed.");
  }

  const data = await response.json();
  const rows = data.results || data.prices || [];

  if (!rows.length) return null;

  const p = rows[0];
  const place = [p.market, p.district, p.state].filter(Boolean).join(", ");
  const details = [
    place,
    p.variety ? `Variety: ${p.variety}` : "",
    p.grade ? `Grade: ${p.grade}` : "",
    p.arrival_date ? `Arrival date: ${p.arrival_date}` : "",
    p.location_match || "",
    "Historical wholesale mandi reference"
  ].filter(Boolean);

  return {
    id: uid(),
    item: p.commodity || item,
    price: num(p.modal_price_per_kg),
    unit: "kg",
    source: "AGMARKNET",
    note: details.join(" · "),
    links: []
  };
}

/* ---------- schemes and GST ---------- */

async function findSchemes(state, sector, who) {
  const response = await sessionFetch("http://127.0.0.1:8000/api/schemes/search", {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      query: [sector, state, who].filter(Boolean).join(" "),
      founder: {
        location: state,
        industry: sector,
        business_type: sector,
        founder_category: who
      }
    })
  });
  const data = await response.json();
  if (!response.ok) {
    throw new Error(typeof data.detail === "string"
      ? data.detail
      : data.detail?.message || "Scheme search failed.");
  }
  return {
    items: (data.matches || []).slice(0, 6).map(match => {
      const scheme = match.scheme || {};
      const evidence = match.evidence?.[0] || {};
      const sourcePages = (match.evidence || [])
        .map(item => item.page_number)
        .filter(Number.isInteger);
      return {
        name: scheme.scheme_name || "Scheme name not extracted",
        why: evidence.passage || "",
        how: match.eligibility_conditions_evidence || "",
        applicationUrl: scheme.application_url || "",
        url: scheme.application_url || scheme.official_source_url || "",
        sourceDocument: evidence.source_document || scheme.source_document || "",
        sourcePages: [...new Set(sourcePages)],
        publicationDate: scheme.document_publication_date || "",
        status: scheme.application_status || "status_under_review",
        eligibility: match.eligibility_classification || "insufficient_information",
        assistance: match.assistance_types_evidence || [],
        ministry: scheme.ministry || "",
        implementingAgency: scheme.implementing_agency || "",
        beneficiaries: scheme.target_beneficiaries || null,
        benefits: scheme.benefit_details || null,
        documents: scheme.required_documents || null,
        process: scheme.application_process || null,
        validity: [scheme.validity_start, scheme.validity_end].filter(Boolean).join(" to "),
        lastVerified: scheme.last_verified_date || "",
        sourceRecords: match.source_records || [],
        warning: match.verification_warning || "",
        facts: match.document_facts || null,
        reasons: match.relevance_reasons || [],
        toConfirm: match.needs_confirmation || [],
        missing: match.missing_founder_information || [],
        endedOn: match.documented_end || "",
        linkChecked: match.official_link_checked === true
      };
    }),
    sourced: true,
    asOf: ""
  };
}

/* Gemma can still state a registration verdict, which this form cannot support. */
const GST_VERDICT = /\b(?:mandatory|compulsory|exempt(?:ed)?|triggers?|exceed(?:s|ed)?)\b|(?:\bnot\b|\bno\b|n['’]t\b).{0,40}\b(?:require|need|regist|affect|impact|liable)|\b(?:must|need to|have to|has to|required to|should)\b.{0,20}\bregister\b|\b(?:necessitat|requir|demand|must)\w*.{0,40}\bGST details\b|\d\s*%|\b(?:different|higher|lower)\s+(?:[\w-]+\s+)?rates?\b|अनिवार्य|(?:आवश्यक|ज़रूरी|जरूरी) नहीं|छूट/i;
const GST_CHECK = /\bwhether\b|^\s*(?:please\s+)?(?:confirm|verify|check)\b/i;

function withoutGstVerdicts(value, fallback = "") {
  if (!value) return value;
  // Keep only the text before the first verdict, so no dangling "However…" remains.
  const sentences = value.split(/(?<=[!?।]|\.(?=\s))\s+/);
  const verdict = sentences.findIndex(sentence =>
    GST_VERDICT.test(sentence) && !GST_CHECK.test(sentence));
  const kept = (verdict < 0 ? sentences : sentences.slice(0, verdict)).join(" ").trim();
  return kept || fallback || L([
    "This can matter for GST registration. Confirm the current rule on gst.gov.in or with a CA.",
    "यह GST पंजीकरण के लिए मायने रख सकता है। मौजूदा नियम gst.gov.in पर या CA से पुष्टि करें।"
  ]);
}

function normalizeGstResult(data, explanations = []) {
  // Gemma can close a field with a curly quote and leak JSON punctuation after it.
  const text = value => typeof value === "string"
    ? value.replace(/["”]\s*[}\]][\s\S]*$/, "").replace(/^([^“]*)”\s*$/, "$1").trim()
    : "";
  const list = value => (Array.isArray(value) ? value : [value]).map(text).filter(Boolean);
  const result = {
    summary: withoutGstVerdicts(text(data?.summary)),
    points: (Array.isArray(data?.points) ? data.points : [])
      .map((point, index, points) => ({
        topic: text(point?.topic),
        // Points follow the prompt's topic order, so a removed verdict can be
        // replaced by the explanation for that same topic.
        answer: withoutGstVerdicts(
          text(point?.answer),
          points.length >= explanations.length ? explanations[index] : ""
        ),
        conditions: withoutGstVerdicts(text(point?.conditions))
      }))
      .filter(point => point.answer),
    toVerify: list(data?.toVerify),
    nextSteps: list(data?.nextSteps).filter(step => withoutGstVerdicts(step) === step)
  };
  if (!result.summary) throw new Error("The GST answer was incomplete.");
  return result;
}

/* Why each answer matters, and what stays open. Gemma explains these instead of guessing. */
function gstGuidance(v) {
  const state = v.state || "my state";
  const supply = v.type === "both" ? "goods and services" : v.type;
  const why = [
    "Yearly sales: registration limits are compared with total yearly sales, so tracking the running total matters.",
    `What I supply: the limit can differ between goods and services, and between states. I supply ${supply}.`,
    v.inter === "yes"
      ? "Sales to other states: these are billed with IGST instead of CGST and SGST, and separate registration conditions can apply."
      : "Sales to other states: I sell only inside my state. Starting to sell outside it would need a fresh check.",
    v.online === "yes"
      ? "Online platforms: selling through marketplaces can bring separate GST conditions, and platforms often ask sellers for GST details."
      : "Online platforms: I do not use them. Joining one would need a fresh check.",
    `Customers: ${{
      "mostly consumers": "consumers mainly need a clear bill showing the final price.",
      "mostly businesses": "business buyers often ask for a GST invoice so they can claim credit for the tax they paid."
    }[v.b2b] || "business buyers often ask for a GST invoice, and consumers mainly need a clear bill."}`
  ];
  const open = [
    L([
      `Which registration limit applies today to a seller of ${supply} in ${state}?`,
      `${state} में ${{ goods: "सामान", services: "सेवाएँ" }[v.type] || "सामान और सेवाएँ"} बेचने पर आज पंजीकरण की कौन-सी सीमा लागू है?`
    ]),
    v.inter === "yes" && L([
      `Which registration conditions apply when you sell ${supply} from ${state} to other states?`,
      `${state} से दूसरे राज्यों में बेचने पर पंजीकरण की कौन-सी शर्तें लागू हैं?`
    ]),
    v.online === "yes" && L([
      "Which registration conditions apply to selling on each online platform you use?",
      "आप जिन ऑनलाइन प्लेटफ़ॉर्म पर बेचती हैं, उन पर पंजीकरण की कौन-सी शर्तें लागू हैं?"
    ]),
    v.turn === "not sure" && L([
      "What were your total sales over the last 12 months?",
      "पिछले 12 महीनों में आपकी कुल बिक्री कितनी थी?"
    ])
  ].filter(Boolean);
  const plain = [
    L([
      "GST registration limits are compared with your total yearly sales, so keep a running total and check it against the current limit.",
      "GST पंजीकरण की सीमा आपकी साल भर की कुल बिक्री से मिलाई जाती है, इसलिए कुल बिक्री का हिसाब रखें और मौजूदा सीमा से मिलाएँ।"
    ]),
    L([
      "The registration limit can differ between goods and services, and between states, so check the one for what you sell.",
      "पंजीकरण की सीमा सामान और सेवाओं के लिए, और राज्यों के बीच, अलग हो सकती है। अपनी बिक्री के हिसाब से सीमा जाँचें।"
    ]),
    v.inter === "yes"
      ? L([
        "Sales to other states are billed with IGST instead of CGST and SGST, and separate registration conditions can apply.",
        "दूसरे राज्यों की बिक्री पर CGST और SGST की जगह IGST लगता है, और पंजीकरण की अलग शर्तें लागू हो सकती हैं।"
      ])
      : L([
        "You sell only inside your state today. Check the rules again before you start selling to other states.",
        "अभी आप केवल अपने राज्य में बेचती हैं। दूसरे राज्यों में बेचने से पहले नियम फिर जाँचें।"
      ]),
    v.online === "yes"
      ? L([
        "Selling through online platforms can bring separate GST conditions, and platforms often ask sellers for GST details.",
        "ऑनलाइन प्लेटफ़ॉर्म पर बिक्री के लिए GST की अलग शर्तें हो सकती हैं, और प्लेटफ़ॉर्म अक्सर GST विवरण माँगते हैं।"
      ])
      : L([
        "You do not sell through online platforms today. Check the GST conditions before you join one.",
        "अभी आप ऑनलाइन प्लेटफ़ॉर्म से नहीं बेचतीं। जुड़ने से पहले GST की शर्तें जाँचें।"
      ]),
    L([
      "Business buyers often ask for a GST invoice, while consumers mainly need a clear bill.",
      "कारोबारी ग्राहक अक्सर GST इनवॉइस माँगते हैं, जबकि आम ग्राहकों को साफ़ बिल चाहिए।"
    ])
  ];
  const steps = [
    v.online === "yes"
      ? L([
        "Read the seller terms of each online platform you use and note which GST details it asks for.",
        "जिन ऑनलाइन प्लेटफ़ॉर्म पर बेचती हैं, उनकी विक्रेता शर्तें पढ़ें और देखें कि वे कौन-से GST विवरण माँगते हैं।"
      ])
      : L([
        "Keep a monthly record of your sales so you can compare the total with the current limit.",
        "हर महीने की बिक्री का हिसाब रखें, ताकि कुल बिक्री को मौजूदा सीमा से मिला सकें।"
      ]),
    L([
      "Take your sales total and the open questions above to a Chartered Accountant.",
      "अपनी कुल बिक्री और ऊपर के सवाल लेकर चार्टर्ड अकाउंटेंट से मिलें।"
    ])
  ];
  return { plain, steps, why: why.map(line => `- ${line}`).join("\n"), open };
}

// Keep this prompt plain: Gemma 3 4B stops producing valid JSON when tone or
// glossary instructions are added, so retest live after any wording change.
async function runGstCheck(v) {
  const { why, open, plain, steps } = gstGuidance(v);
  const prompt = `${sysText()}

Task: explain what GST means for my business, using my six answers below. Discuss GST only. Do not write a
business plan and do not discuss budget, marketing, packaging or funding.
This is educational guidance, not legal advice.
State: ${v.state || "not given"}
Business type: ${v.type}
Turnover: ${v.turn}
Interstate sales: ${v.inter}
Online sales: ${v.online}
Customer type: ${v.b2b}

Why each answer matters. Use these facts and add no other rules:
${why}

Do not state whether I must, need not or may skip registering for GST.
Say instead which of these facts affect registration and that I must
confirm the current rule on the official GST portal (gst.gov.in) or with a CA.
Do not state threshold amounts, GST rates, page numbers or citations.
"summary" must be two sentences on which of my answers matter most for GST in ${v.state || "my state"} and why.
"points" must cover turnover, supply type, interstate sales, online sales and customer type.
Each "answer" must be two short sentences.
"nextSteps" must be three practical actions for my business.

Return ONLY JSON:
{
 "summary":"",
 "points":[{"topic":"","answer":"","conditions":""}],
 "toVerify":[""],
 "nextSteps":[""],
 "sources":[]
}`;

  // Stateless: a GST form is not chat, so it must not use chat history or guards.
  const ask = async () => {
    const { data } = await askJson(prompt, { statelessWorkflow: true });
    return normalizeGstResult(data, plain);
  };

  // What stays open follows from the form, so it is stated exactly, not generated.
  let result;
  try {
    result = await ask();
  } catch (error) {
    // Gemma occasionally breaks off its JSON. Try once more, but not when the
    // guest limit is reached or the AI service is unavailable.
    if (!/^Gemma |invalid JSON|incomplete/.test(error.message)) throw error;
    result = await ask();
  }
  // Gemma sometimes returns one step, or several numbered steps in one string.
  const nextSteps = result.nextSteps
    .flatMap(step => step.split(/(?:^|\s)\d+\.\s+/))
    .map(step => step.trim())
    .filter(Boolean);
  if (nextSteps.length < 2) nextSteps.push(...steps);
  return {
    d: { ...result, toVerify: open, nextSteps: nextSteps.slice(0, 3) },
    src: [],
    verified: false,
    at: today()
  };
}

/* ---------- external connectors ---------- */

async function toTrello() {
  toast(L([
    "Trello integration is not available in this local prototype yet.",
    "इस स्थानीय प्रोटोटाइप में Trello integration अभी उपलब्ध नहीं है।"
  ]));
}

async function makeDoc(name, md) {
  saveFile(
    (name || "business-plan").replace(/[^a-z0-9-_]/gi, "-") + ".md",
    md,
    "text/markdown"
  );
}

"use strict";
/* Rendering. Each view returns an HTML string; actions are wired by data-a / data-ch / data-in in main.js. */

let view="discover",tab="",filter="all",q="",planDraft={},schemeRes=null,gstRes=null,gstBusy=false,schemeBusy=false,lookBusy=false;
const T=(en,hi)=>L([en,hi]);
const first=v=>(TABS[v]||[[""]])[0][0];
const fld=(id,label,val="",o={})=>`<div class="f"><label for="${id}">${esc(label)}</label>${o.area?`<textarea id="${id}" rows="${o.rows||3}" ${o.attr||""} placeholder="${esc(o.ph||"")}">${esc(val)}</textarea>`:`<input id="${id}" type="${o.type||"text"}" ${o.type==="number"?'inputmode="decimal" min="0" step="any"':""} value="${esc(val)}" ${o.attr||""} placeholder="${esc(o.ph||"")}">`}</div>`;
const sel=(id,label,opts,val,attr="")=>`<div class="f"><label for="${id}">${esc(label)}</label><select id="${id}" ${attr}>${opts.map(([v,t])=>`<option value="${esc(v)}" ${String(v)===String(val)?"selected":""}>${esc(t)}</option>`).join("")}</select></div>`;
const ph=(v,sub,tabs)=>`<div class="ph"><div><h1>${esc(L(NAME[v]))}</h1><p>${esc(L(sub||SUB[v]))}</p></div>${tabs?`<div class="seg" role="tablist">${tabs.map(([k,n])=>`<button role="tab" type="button" data-a="tab" data-v="${k}" aria-selected="${tab===k}">${esc(L(n))}</button>`).join("")}</div>`:""}</div>`;
const empty=t=>`<div class="empty">${t}</div>`;
const isGuest=()=>authState.status!=="authenticated";
const loginLink=()=>`<button class="linklike" type="button" data-a="account">${T("Log in","लॉग इन करें")}</button>`;
const guestNote=()=>isGuest()?`<p class="note">${T("Guest Mode: what you enter here is temporary and is not saved. Log in to keep your records.","अतिथि मोड: यहाँ भरी जानकारी अस्थायी है और सेव नहीं होती। अपने रिकॉर्ड रखने के लिए लॉग इन करें।")} ${loginLink()}</p>`:"";
const sharedShopNote=()=>!isGuest()&&sharedShopData()?`<div class="note"><p>${T("Older shop, cash book or price records were saved in this browser before accounts were separated. Import them only if they belong to you; confirm again to continue.","अकाउंट अलग होने से पहले इस ब्राउज़र में दुकान, कैश बुक या भाव के पुराने रिकॉर्ड सेव थे। केवल अपने रिकॉर्ड आयात करें; पुष्टि के लिए फिर दबाएँ।")}</p><button class="btn sm alt" type="button" data-a="sharedShopImport">${T("Import older records","पुराने रिकॉर्ड आयात करें")}</button></div>`:"";
const calcHistoryHost=type=>`<div data-calculation-history-host="${type}">${calculationHistoryMarkup(type)}</div>`;

/* ---------- layer (modals) ---------- */
function openLayer(inner){$("#layer").innerHTML=`<div class="ov" data-a="ovclose">${inner}</div>`;const el=$("#layer input,#layer textarea,#layer select,#layer .btn");if(el)setTimeout(()=>el.focus(),30)}
function closeLayer(){$("#layer").innerHTML=""}
const openModal=h=>openLayer(`<div class="modal one" role="dialog" aria-modal="true">${h}</div>`);

function openAuth(authMode = "login") {
  if (authState.status === "checking" || authState.status === "error") {
    openModal(`
      <h2>${T("Session check unavailable","सत्र की जाँच उपलब्ध नहीं है")}</h2>
      <p class="muted">${T(
        "We could not confirm your session. Please retry.",
        "आपके सत्र की पुष्टि नहीं हो सकी। फिर कोशिश करें।"
      )}</p>
      <div class="acts">
        <button class="btn" type="button" data-a="authretry">${T("Retry session check","सत्र फिर जाँचें")}</button>
        <button class="btn alt" type="button" data-a="ovclose">${T("Close","बंद करें")}</button>
      </div>
    `);
    return;
  }

  const registering = authMode === "register";
  openModal(`
    <h2>${registering ? T("Create your account","अपना अकाउंट बनाएँ") : T("Log in","लॉग इन करें")}</h2>
    <div class="acts auth-switch" role="group" aria-label="${T("Authentication option","अकाउंट विकल्प")}">
      <button class="chip" type="button" aria-pressed="${!registering}" data-a="authmode" data-v="login">${T("Log in","लॉग इन")}</button>
      <button class="chip" type="button" aria-pressed="${registering}" data-a="authmode" data-v="register">${T("Register","रजिस्टर करें")}</button>
    </div>
    <p class="muted">${T(
      "Your account opens with its own records and a new chat. Guest chats, forms and results are not carried over, so copy anything you need first.",
      "आपका अकाउंट अपने रिकॉर्ड और नई चैट के साथ खुलेगा। अतिथि चैट, फ़ॉर्म और नतीजे साथ नहीं आते, इसलिए ज़रूरी बात पहले कॉपी कर लें।"
    )}</p>
    <form id="authForm" data-mode="${registering ? "register" : "login"}">
      ${fld("auth_email",T("Email","ईमेल"),"",{type:"email",attr:'required maxlength="254" autocomplete="email"'})}
      <div class="f">
        <label for="auth_password">${T("Password","पासवर्ड")}</label>
        <div class="password-row">
          <input id="auth_password" type="password" required minlength="12" maxlength="128" autocomplete="${registering ? "new-password" : "current-password"}">
          <button class="x" type="button" data-a="passwordtoggle" aria-controls="auth_password" aria-pressed="false">${T("Show","दिखाएँ")}</button>
        </div>
      </div>
      ${registering ? `<p class="muted auth-hint">${T(
        "Use 12–128 characters. A password containing only spaces is not accepted.",
        "12–128 अक्षर इस्तेमाल करें। केवल खाली जगह वाला पासवर्ड स्वीकार नहीं होगा।"
      )}</p>` : ""}
      <p id="authError" class="note neg auth-error" role="alert" hidden></p>
      <div class="acts">
        <button class="btn" id="authSubmit" type="submit">${registering ? T("Register","रजिस्टर करें") : T("Log in","लॉग इन करें")}</button>
        <button class="btn alt" type="button" data-a="ovclose">${T("Cancel","रद्द करें")}</button>
      </div>
    </form>
  `);
}

function openAccountPanel() {
  if (onboardingRequired()) {
    showFounderOnboarding();
    return;
  }
  if (authState.status === "checking" || authState.status === "error") {
    openAuth();
    return;
  }
  if (authState.status !== "authenticated") {
    openAuth("login");
    return;
  }

  const founderName = founderOnboarding.status === "complete"
    ? founderOnboarding.profile?.name
    : "";
  openModal(`
    <h2>${T("Your account","आपका अकाउंट")}</h2>
    <p class="muted">${esc(authState.user?.email || "")}</p>
    ${founderName
      ? `<p class="muted">${T("Founder","संस्थापक")}: ${esc(founderName)}</p>`
      : ""}
    <div class="acts">
      <button class="btn" type="button" data-a="logout">${T("Log out","लॉग आउट करें")}</button>
      <button class="btn alt" type="button" data-a="ovclose">${T("Close","बंद करें")}</button>
    </div>
  `);
}

/* ---------- router paint ---------- */
function paintNav(){
  $("#nav").innerHTML=NAV_VIEWS.map(v=>`<a href="#${v}" data-a="go" data-v="${v}" ${v===view?'aria-current="page"':""}>${icon(v)}<span>${esc(L(NAME[v]))}</span></a>`).join("");
  $("#q").placeholder=T("Search ideas, schemes, tools","विचार, योजनाएँ, टूल खोजें");
  $("#honesty").textContent=T("Figures marked Estimate are illustrative. Check schemes, GST and licences on official portals.","'अनुमान' वाले आँकड़े उदाहरण हैं। योजनाएँ, GST और लाइसेंस सरकारी पोर्टल पर जाँचें।");
  document.documentElement.lang=S.lang==="hi"?"hi":"en";
  document.title="UdyamAI · "+L(NAME[view])}
function render(fresh){
  const v={discover:vHome,cofounder:vCofounder,plan:vPlan,money:vMoney,sell:vSell,support:vSupport}[view];
  const m=$("#view");m.toggleAttribute("data-fresh",!!fresh);m.innerHTML=v();paintNav();paintSync();
  if(view==="cofounder"){drawChat();updGuest()}
  if(view==="money"&&tab==="dashboard"){void loadFinancialDashboard()}
  if(view==="discover")heroStart();else heroStop();
  if(view==="money"&&tab==="startup")paintStartup();
  if(view==="money"&&tab==="price")paintProduction();
  if(view==="money"&&tab==="sellprice")paintSelling();
  if(view==="money"&&tab==="profit")paintProfitLoss();
  if(view==="money"&&tab==="numbers")paintUE();
  if(view==="money"&&tab==="breakeven")paintBreakEven();
  if(view==="money"&&tab==="cash")paintCashFlow();
  if(view==="money"&&tab==="scenarios")paintScenarios();
  if(typeof refreshCalculationHistoryPanel==="function"){
    refreshCalculationHistoryPanel();
    loadVisibleCalculationHistory();
  }
}

/* ---------- Home ---------- */
function pinKind(k){return {guide:["Guide","मार्गदर्शिका"],tool:["Tool","टूल"],official:["Official","सरकारी"],story:["Example","उदाहरण"]}[k]||["Guide","मार्गदर्शिका"]}
function pinHTML(p,i){
  const sv=S.saved.includes(p.id),seed=parseInt(p.id.slice(1),10);
  return `<div class="pin" style="--i:${Math.min(i,12)}" data-a="pin" data-v="${p.id}" role="button" tabindex="0" aria-label="${esc(L(p.t))}"><span class="cv">${coverSVG(seed,p.h)}<span class="ct"><em>${esc(L(pinKind(p.k)))}</em><b>${esc(L(p.t))}</b></span></span>${isGuest()?"":`<button type="button" class="save ${sv?"on":""}" data-a="save" data-v="${p.id}">${sv?T("Saved","सेव"):T("Save","सेव करें")}</button>`}<span class="meta"><span class="sn">${esc(L(p.b))}</span></span></div>`}
function pinList(){
  const rank=REL[S.profile.stage]||REL.idea,needle=q.trim().toLowerCase();
  return PINS.filter(p=>filter==="all"||(filter==="saved"?S.saved.includes(p.id):p.c===filter))
    .filter(p=>!needle||(L(p.t)+" "+L(p.b)).toLowerCase().includes(needle))
    .sort((a,b)=>rank.indexOf(a.c)-rank.indexOf(b.c))}
function vHome(){
  const ns=nextStep(),h=health(),t=cashTotals(),bal=t.in-t.out,name=
    authState.status==="authenticated"
      ? founderOnboarding.profile?.name||""
      : "";
  const list=pinList();
  return `<section class="hero" aria-label="UdyamAI">
    <div class="gl" aria-hidden="true"><i style="--k:1"></i><i style="--k:2"></i><i style="--k:3"></i></div>
    <div class="h3c">
      <span class="eyebrow">${T("YOUR BUSINESS ADVISOR","आपका बिज़नेस सलाहकार")}</span>
      <div class="giant" aria-hidden="true"><span id="rot">${WORDS[S.lang==="hi"?1:0][0]}</span></div>
      <span class="sub3">${T("AI CO-FOUNDER · HINDI + ENGLISH","AI सह-संस्थापक · हिंदी + अंग्रेज़ी")}</span>
      <p>${name?esc(T("Welcome back, "+name+". ","फिर स्वागत है, "+name+"। ")):""}${T("Explore an idea, make a practical plan, understand your numbers and grow your business—with guidance shaped around your context.","विचार परखें, व्यावहारिक योजना बनाएँ, अपने आँकड़े समझें और कारोबार बढ़ाएँ—आपके संदर्भ के अनुसार सलाह पाएँ।")}</p>
      <form class="ask" id="heroAsk"><label class="sr" for="hq">${T("Ask your co-founder","अपने सह-संस्थापक से पूछें")}</label><input id="hq" autocomplete="off" placeholder="${esc(T("What do you want to build?","आप क्या बनाना चाहती हैं?"))}"><button class="go" type="submit"><span>${T("Ask","पूछें")}</span></button></form>
      <div class="hchips">${STARTERS.slice(0,3).map((s,i)=>`<button type="button" data-a="starter" data-v="${i}">${esc(L(s))}</button>`).join("")}</div>
      <div class="hero-context"><span>${T("Your business context makes advice more useful.","आपके कारोबार का संदर्भ सलाह को बेहतर बनाता है।")}</span><button type="button" data-a="profile">${T("Set up my profile","अपनी प्रोफ़ाइल भरें")}</button></div>
    </div>
    <div class="orbw" aria-hidden="true"><canvas id="orb"></canvas><span class="ann a1">${T("Ideas to income","विचार से आय तक")}</span><span class="ann a2">${T("Hindi and English","हिंदी और अंग्रेज़ी")}</span></div>
  </section>
  <div class="sec">${T("Start or grow your business","कारोबार शुरू करें या बढ़ाएँ")}</div>
  <section class="advisor-grid" aria-label="${T("Business advisor actions","बिज़नेस सलाहकार के विकल्प")}">
    <button class="advisor-action" type="button" data-a="go" data-v="plan-idea"><span class="action-no">01</span><b>${T("Validate my idea","मेरा विचार परखें")}</b><span>${T("Check customers, risks and a small first test.","ग्राहक, जोखिम और छोटा पहला परीक्षण देखें।")}</span></button>
    <button class="advisor-action" type="button" data-a="go" data-v="plan-write"><span class="action-no">02</span><b>${T("Build my business plan","मेरी बिज़नेस योजना बनाएँ")}</b><span>${T("Turn your idea and numbers into a practical draft.","विचार और आँकड़ों से काम का मसौदा बनाएँ।")}</span></button>
    <button class="advisor-action" type="button" data-a="go" data-v="money-price"><span class="action-no">03</span><b>${T("Calculate costs and profit","लागत और मुनाफ़ा निकालें")}</b><span>${T("Work out unit costs, selling price and break-even.","प्रति इकाई लागत, बिक्री मूल्य और ब्रेक-ईवन निकालें।")}</span></button>
    <button class="advisor-action" type="button" data-a="go" data-v="money-market"><span class="action-no">04</span><b>${T("Understand my market","अपना बाज़ार समझें")}</b><span>${T("Compare your supplier quotes with dated wholesale mandi records when available.","सप्लायर के भाव की तुलना उपलब्ध तारीख़ वाले थोक मंडी रिकॉर्ड से करें।")}</span></button>
    <button class="advisor-action" type="button" data-a="go" data-v="support-schemes"><span class="action-no">05</span><b>${T("Find government support","सरकारी सहायता खोजें")}</b><span>${T("Explore schemes and check requirements on official portals.","योजनाएँ देखें और सरकारी पोर्टल पर शर्तें जाँचें।")}</span></button>
    <button class="advisor-action" type="button" data-a="starter" data-v="4"><span class="action-no">06</span><b>${T("Grow my business","मेरा कारोबार बढ़ाएँ")}</b><span>${T("Get practical ideas for sales and repeat customers.","बिक्री और दोबारा आने वाले ग्राहकों के लिए काम के सुझाव पाएँ।")}</span></button>
  </section>
  <div class="today">
    <button class="tile next" type="button" data-a="go" data-v="${ns.go}"><small>${T("Your next step","आपका अगला क़दम")}</small><b>${esc(L(ns.t))}</b><span>${esc(L(ns.d))}</span></button>
    <button class="tile" type="button" data-a="go" data-v="plan-funding"><small>${T("Business health","कारोबार की सेहत")}</small><span class="rw">${ring(h,64)}<span class="muted">${T("Profile, books, shop, registrations","प्रोफ़ाइल, खाते, दुकान, रजिस्ट्रेशन")}</span></span></button>
    <button class="tile" type="button" data-a="go" data-v="money-cash"><small>${T("Cash balance","नकद शेष")}</small>${S.ledger.length?`<span class="big ${bal<0?"neg":""}" data-count="${Math.round(bal)}">${inr(bal)}</span>`:`<span class="big">—</span>`}<span class="muted">${S.ledger.length?T("Money in minus money out","आया हुआ माइनस गया हुआ"):T("Add your first entry","पहली एंट्री जोड़ें")}</span></button>
  </div>
  <div class="sec">${T("Practical tools and guidance","काम के टूल और मार्गदर्शन")}</div>
  <div class="chips" role="group" aria-label="${T("Filter","फ़िल्टर")}">${FILTERS.filter(f=>f!=="saved"||!isGuest()).map(f=>`<button type="button" class="chip" aria-pressed="${filter===f}" data-a="filter" data-v="${f}">${esc(L(FILTER_NAME[f]))}${f==="saved"&&S.saved.length?" "+S.saved.length:""}</button>`).join("")}</div>
  ${q?`<p class="muted" style="margin:-6px 0 14px">${esc(T('Results for "'+q+'"','"'+q+'" के नतीजे'))} · <button class="x" type="button" data-a="clearq">${T("Clear","हटाएँ")}</button></p>`:""}
  <div class="board" id="board">${list.length?list.map(pinHTML).join(""):""}</div>
  ${list.length?"":empty(filter==="saved"?T("Nothing saved yet. Tap Save on any card.","अभी कुछ सेव नहीं है। किसी कार्ड पर सेव दबाएँ।"):T("Nothing matches. Try another word.","कुछ नहीं मिला। दूसरा शब्द आज़माएँ।"))}`}
function openPin(id){
  const p=PINS.find(x=>x.id===id);if(!p)return;const sv=S.saved.includes(id),seed=parseInt(id.slice(1),10);
  openLayer(`<div class="modal" role="dialog" aria-modal="true" aria-label="${esc(L(p.t))}"><div class="cv">${coverSVG(seed,150)}<div class="ct" style="position:absolute;inset:0;display:flex;align-items:flex-end;padding:22px"><b style="font:800 8cqi/1.05 var(--display);color:#1d1b1a">${esc(L(p.t))}</b></div></div>
   <div class="bd"><div><span class="tag">${esc(L(pinKind(p.k)))}</span></div><h2>${esc(L(p.t))}</h2><p>${esc(L(p.b))}</p>
   ${p.link&&govUrl(p.link)?`<p><a href="${esc(p.link)}" target="_blank" rel="noopener noreferrer">${T("Open the official site","सरकारी साइट खोलें")}</a> ${badge("verified")}<br><span class="muted" style="font-size:13px">${T("Always confirm current rules and limits there.","मौजूदा नियम और सीमाएँ वहीं पुष्टि करें।")}</span></p>`:""}
   <div class="acts">${p.go?`<button class="btn" type="button" data-a="go" data-v="${p.go}">${T("Open the tool","टूल खोलें")}</button>`:`<button class="btn" type="button" data-a="pinask" data-v="${p.id}">${T("Ask my co-founder","सह-संस्थापक से पूछें")}</button>`}
   ${isGuest()?"":`<button class="btn alt" type="button" data-a="save" data-v="${id}" data-keep="1">${sv?T("Saved","सेव"):T("Save","सेव करें")}</button>`}<button class="btn alt" type="button" data-a="ovclose">${T("Close","बंद करें")}</button></div></div></div>`)}

/* ---------- Co-founder ---------- */
function chatProfileHTML(){
  const account=authState.status==="authenticated",p=(account?founderOnboarding.profile:S.profile)||{};
  const name=String(p.name||"").trim(),business=String((account?p.business_idea||p.industry:p.biz||p.type)||"").trim();
  const place=[p.city,p.state].map(x=>String(x||"").trim()).filter(Boolean).join(", ")||String(p.location||"").trim();
  const email=account?String(authState.user?.email||""):"";
  const details=[business,place].filter(Boolean);
  return `<button type="button" class="chat-profile" data-a="profile" aria-label="${esc(T("My profile","मेरी प्रोफ़ाइल")+(name?": "+name:""))}">
    <span class="cp-face" aria-hidden="true">${name?esc([...name][0].toUpperCase()):"◉"}</span>
    <span class="cp-text"><b>${esc(name||T("Founder profile","संस्थापक प्रोफ़ाइल"))}</b>
      ${details.length?`<span class="cp-line">${details.map(x=>`<span>${esc(x)}</span>`).join("")}</span>`:`<span class="cp-line"><span>${T("Add your business details","अपने कारोबार की जानकारी जोड़ें")}</span></span>`}
      ${email?`<span class="cp-mail">${esc(email)}</span>`:""}</span>
    <span class="chip cp-edit">${T("My profile","मेरी प्रोफ़ाइल")}</span></button>`}
function drawConversations(){
  const box=$("#chatList");if(!box)return;
  if(isGuest()){box.innerHTML=`<p class="muted">${T("Guest chats are not saved and end when you leave or refresh this page. Log in to keep your chats.","अतिथि चैट सेव नहीं होतीं और पेज छोड़ने या रीफ़्रेश करने पर खत्म हो जाती हैं। चैट रखने के लिए लॉग इन करें।")} ${loginLink()}</p>`;return}
  const rows=conversations.map(c=>`<div class="chat-row${c.id===conversationId?" on":""}"><button type="button" class="chat-open" data-a="chatOpen" data-v="${esc(c.id)}" title="${esc(c.title)}"${c.id===conversationId?' aria-current="true"':""}>${esc(c.title)}</button><button type="button" class="chat-del" data-a="chatDelete" data-v="${esc(c.id)}" aria-label="${esc(T("Delete chat: ","चैट हटाएँ: ")+c.title)}">×</button></div>`).join("");
  const note=conversationsStatus==="error"?`<p class="muted">${T("Chats could not be loaded.","चैट लोड नहीं हो सकीं।")} <button class="linklike" type="button" data-a="chatRetry">${T("Retry","फिर कोशिश करें")}</button></p>`
    :rows?"":`<p class="muted">${conversationsStatus==="loading"?T("Loading chats…","चैट लोड हो रही हैं…"):T("Your chats will appear here.","आपकी चैट यहाँ दिखेंगी।")}</p>`;
  box.innerHTML=rows+note+(conversationsHasMore?`<button class="btn sm alt" type="button" data-a="chatMore">${T("Older chats","पुरानी चैट")}</button>`:"")}
function vCofounder(){
  return ph("cofounder")+`<p class="source-note">${T("Live web search is not connected. The advisor uses the local AI model and dated AGMARKNET records when available.","लाइव वेब खोज जुड़ी नहीं है। सलाहकार स्थानीय AI मॉडल और उपलब्ध तारीख़ वाले AGMARKNET रिकॉर्ड इस्तेमाल करता है।")}</p><div class="chat-layout">
   <aside class="chat-side" id="chatSide" aria-label="${T("Your chats","आपकी चैट")}"><div class="chat-side-top"><button type="button" class="btn sm" data-a="chatNew">+ ${T("New chat","नई चैट")}</button><button type="button" class="chip chat-toggle" data-a="chatPanel" aria-expanded="false" aria-controls="chatList">${T("Chats","चैट")}</button></div><div class="chat-list" id="chatList"></div></aside>
   <div class="chatbox">
   <div class="chat-head">${chatProfileHTML()}</div>
   <div class="msgs" id="msgs" aria-live="polite"></div><div class="gn" id="gn"></div><div id="guestPrompt">${guestPromptHTML()}</div>
   <form class="composer" id="composer"><label class="sr" for="ci">${T("Your message","आपका संदेश")}</label><textarea id="ci" rows="1" placeholder="${esc(T("Ask in Hindi or English","हिंदी या अंग्रेज़ी में पूछें"))}"></textarea>
   <button class="ic" type="button" id="micBtn" data-a="mic" aria-label="${T("Speak","बोलें")}">${icon("mic")}</button><button class="ic on" type="submit" aria-label="${T("Send","भेजें")}">${icon("send")}</button></form></div></div>`}
function drawChat(){
  drawConversations();
  const box=$("#msgs");if(!box)return;
  if(!chat.length){
    const p=authState.status==="authenticated"?founderOnboarding.profile||{}:S.profile;
    const nm=isGuest()?T("Entrepreneur","उद्यमी"):p.name;
    const hasBusiness=p.business_idea||p.biz||p.type;
    box.innerHTML=`<div><h2>${esc(nm?T("Hello, "+nm,"नमस्ते, "+nm):T("What shall we work on?","आज किस पर काम करें?"))}</h2><p class="muted" style="margin-top:4px">${hasBusiness?T("I use your profile to give specific answers.","मैं आपकी प्रोफ़ाइल से सटीक जवाब देता हूँ।"):T("Tell me about your business in My profile for sharper answers.","सटीक जवाब के लिए 'मेरी प्रोफ़ाइल' में अपने कारोबार के बारे में बताएँ।")}</p></div><div class="welcome">${STARTERS.map((s,i)=>`<button type="button" data-a="starter" data-v="${i}">${esc(L(s))}</button>`).join("")}</div>`;return}
  const nearBottom=box.scrollHeight-box.scrollTop-box.clientHeight<80;
  box.innerHTML=chat.map((m,i)=>m.r==="u"?`<div class="m u">${esc(m.t)}</div>`:
    `<div class="m a">${m.t?md(m.t):`<span class="dots"><i></i><i></i><i></i></span>`}${m.live||!m.t?"":`<div class="tools"><button class="x" type="button" data-a="speak" data-v="${i}" aria-label="${T("Read aloud","सुनें")}">${icon("speak")}</button><button class="x" type="button" data-a="copymsg" data-v="${i}" aria-label="${T("Copy","कॉपी")}">${icon("copy")}</button></div>`}${m.src&&m.src.length?`<div class="src muted">${T("Sources","स्रोत")}: ${m.src.filter(s=>s&&govUrl(s.url)).slice(0,3).map(s=>`<a href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">${esc(s.title||s.url)}</a>`).join(", ")||T("web results used; confirm on official sites","वेब परिणाम इस्तेमाल हुए; सरकारी साइट पर पुष्टि करें")}</div>`:""}</div>`).join("");  if(nearBottom||chat[chat.length-1].r==="u")box.scrollTop=box.scrollHeight}
function passwordChangeFormHTML(){
  return `<section class="profile-password"><h3>${T("Change password","पासवर्ड बदलें")}</h3>
    <p class="muted">${T("Enter your current password and choose a new password of 12–128 characters.","मौजूदा पासवर्ड भरें और 12–128 अक्षरों का नया पासवर्ड चुनें।")}</p>
    <form id="accountPasswordForm" novalidate>
      ${fld("account_current_password",T("Current password","मौजूदा पासवर्ड"),"",{type:"password",attr:'required maxlength="128" autocomplete="current-password"'})}
      ${fld("account_new_password",T("New password","नया पासवर्ड"),"",{type:"password",attr:'required minlength="12" maxlength="128" autocomplete="new-password"'})}
      ${fld("account_confirm_password",T("Confirm new password","नया पासवर्ड फिर भरें"),"",{type:"password",attr:'required minlength="12" maxlength="128" autocomplete="new-password"'})}
      <p id="accountPasswordError" class="note neg auth-error" role="alert" hidden></p>
      <button class="btn alt" id="accountPasswordSubmit" type="button" data-a="passwordchange">${T("Update password","पासवर्ड अपडेट करें")}</button>
    </form>
  </section>`;
}
function openProfile(){
  if(onboardingRequired()){showFounderOnboarding();return}
  if(authState.status==="checking"||authState.status==="error"){openAuth();return}
  if(authState.status==="authenticated"){
    const p=founderOnboarding.profile||{};
    const stages=[
      ["idea",T("Just exploring an idea","अभी सिर्फ़ विचार देख रही हूँ")],
      ["planning",T("Planning to start","शुरू करने की योजना है")],
      ["recently_started",T("Recently started","हाल ही में शुरू किया")],
      ["running",T("Already running a business","कारोबार पहले से चल रहा है")],
      ["start",T("Starting out","शुरुआत")],
      ["run",T("Running","चल रहा है")],
      ["grow",T("Growing","बढ़ रहा है")]
    ];
    if(p.business_stage&&!stages.some(([value])=>value===p.business_stage)){
      stages.unshift([p.business_stage,T(`Saved stage: ${p.business_stage}`,`सहेजा गया चरण: ${p.business_stage}`)]);
    }
    openModal(`<h2>${T("Your business profile","आपकी कारोबार प्रोफ़ाइल")}</h2><p class="muted" style="margin-bottom:10px">${T("Saved to your account and used to make your answers more specific.","आपके अकाउंट में सेव है और जवाबों को आपके लिए सटीक बनाने में इस्तेमाल होती है।")}</p>
     <form id="accountProfileForm" novalidate>
      <div class="row">${fld("pf_name",T("Your name","आपका नाम"),p.name,{attr:'required maxlength="1000"'})}${fld("pf_city",T("Town or city","शहर या गाँव"),p.city,{attr:'required maxlength="1000"'})}</div>
      <div class="row">${fld("pf_state",T("State","राज्य"),p.state,{attr:'required maxlength="1000"'})}${fld("pf_budget",T("Approximate starting budget (estimate)","शुरुआती बजट का अनुमान"),p.budget,{attr:'required maxlength="1000" inputmode="decimal"'})}</div>
      ${fld("pf_type",T("What you sell or do","आप क्या बेचती या करती हैं"),p.business_idea,{area:1,rows:3,attr:'required maxlength="1000"'})}
      ${sel("pf_stage",T("Stage","चरण"),stages,p.business_stage,'required')}
      ${fld("pf_goal",T("Main goal (optional; leave blank to keep the saved goal)","मुख्य लक्ष्य (वैकल्पिक; खाली छोड़ें तो सहेजा लक्ष्य रहेगा)"),p.goal,{ph:T("e.g. get my first 20 customers","जैसे पहले 20 ग्राहक")})}
      <p id="accountProfileError" class="note neg auth-error" role="alert" hidden></p>
      <div class="acts"><button class="btn" id="accountProfileSubmit" type="button" data-a="profsave">${T("Save","सेव करें")}</button><button class="btn alt" type="button" data-a="ovclose">${T("Cancel","रद्द करें")}</button></div>
     </form>
     ${passwordChangeFormHTML()}`);
    return;
  }
  const p=S.profile;
  openModal(`<h2>${T("Your business","आपका कारोबार")}</h2><p class="muted" style="margin-bottom:10px">${T("Optional. Used only to make answers more specific in this guest session. It is not saved; log in to keep a profile.","वैकल्पिक। केवल इस अतिथि सत्र में जवाब सटीक बनाने के लिए। यह सेव नहीं होती; प्रोफ़ाइल रखने के लिए लॉग इन करें।")}</p>
   <div class="row">${fld("pf_name",T("Your name","आपका नाम"),p.name)}${fld("pf_city",T("Town or city","शहर या गाँव"),p.city)}</div>
   ${fld("pf_biz",T("Business name (if any)","कारोबार का नाम (यदि हो)"),p.biz)}${fld("pf_type",T("What you sell or do","आप क्या बेचती या करती हैं"),p.type,{ph:T("e.g. homemade pickles","जैसे घर का बना अचार")})}
   ${sel("pf_stage",T("Stage","चरण"),[["",T("Choose a stage","चरण चुनें")],["idea",T("Just an idea","सिर्फ़ विचार")],["start",T("Starting out","शुरुआत")],["run",T("Running","चल रहा है")],["grow",T("Growing","बढ़ रहा है")]],p.stage)}
   ${fld("pf_goal",T("Main goal right now","अभी का मुख्य लक्ष्य"),p.goal,{ph:T("e.g. get my first 20 customers","जैसे पहले 20 ग्राहक")})}
   <div class="acts"><button class="btn" type="button" data-a="profsave">${T("Use in this session","इस सत्र में इस्तेमाल करें")}</button><button class="btn alt" type="button" data-a="ovclose">${T("Cancel","रद्द करें")}</button></div>`)}

/* ---------- Plan ---------- */
function vPlan(){
  const body={
    idea:pIdea,
    numbers:pNumbers,
    write:pWrite,
    funding:pFunding,
    pitch:pPitch
  }[tab]||pIdea;
  const workflow={numbers:"numbers",write:"businessPlan",funding:"funding",pitch:"pitch"}[tab]||"idea";
  return ph("plan",null,TABS.plan)+body()+planHistoryMarkup(workflow)}
function wfManageActions(workflow){
  const busy=PLAN_BUSY[workflow];
  const state=S.planWorkspace?.[workflow]||{};
  const unsynced=planKeyed(workflow)
    ?Object.keys(state.recordIds||{}).filter(action=>state.persistence?.[action]==="local_recovery").map(action=>state.recordIds[action])
    :state.persistenceStatus==="local_recovery"?[state.recordId||""]:[];
  return `${unsynced.map(id=>`<div class="note" role="status"><p>${T("This result is recovered on this device; account sync is pending.","यह नतीजा इस डिवाइस पर सुरक्षित है; अकाउंट में सिंक होना बाकी है।")}</p><button class="btn sm alt" type="button" data-a="planHistorySync" data-v="${esc(id)}" ${planHistorySyncBusy===id?"disabled":""}>${planHistorySyncBusy===id?T("Saving…","सेव हो रहा है…"):T("Retry account save","अकाउंट में फिर सेव करें")}</button></div>`).join("")}<div class="acts"><button class="btn sm alt" type="button" data-a="planClear" data-v="${workflow}" ${busy?"disabled":""}>${T("Clear Form / Start New Plan","फ़ॉर्म साफ़ करें / नई योजना शुरू करें")}</button></div>`
}
// The one Close control, at the top right of whatever result is on screen.
function wfCloseResult(workflow){
  const state=workflowState(workflow);
  const shown=state.result||state.assessment||state.concisePitch||Object.keys(state.calculations||{}).length;
  return shown?`<div class="rw" style="justify-content:flex-end"><button class="btn sm alt" type="button" data-a="planClose" data-v="${workflow}" aria-label="${T("Close result","नतीजा बंद करें")}" ${PLAN_BUSY[workflow]?"disabled":""}>${T("Close","बंद करें")}</button></div>`:""
}
// Every section has one history and it lists one kind of record.
const PLAN_HISTORIES={
  idea:[["assessment",["Test Idea Assessments","विचार के मूल्यांकन"]]],
  numbers:[["assessment",["Numbers Results","वित्तीय नतीजे"]]],
  businessPlan:[["generate",["Business Plans","बिज़नेस प्लान"]]],
  funding:[["assessment",["Funding Readiness Assessments","फ़ंडिंग तैयारी के आकलन"]]],
  pitch:[["concisePitch",["Concise Pitches","संक्षिप्त पिच"]]]
};
function planHistoryRow(item,action){
  const statusText={
    pending:T("In progress","काम जारी"),
    failed:T("Generation failed","बन नहीं सका"),
    completed:T("Generated","तैयार"),
    idle:T("Inputs saved","इनपुट सेव")
  };
  const date=new Date(item.created_at);
  const dateLabel=Number.isNaN(date.getTime())
    ?T("Saved Plan","सेव की गई योजना")
    :date.toLocaleString(S.lang==="hi"?"hi-IN":"en-IN",{dateStyle:"medium",timeStyle:"short"});
  const inputs=planRecordInputs(item,action);
  const title=inputs.idea||inputs.product||T("Business idea","व्यवसाय का विचार");
  const keyed=planKeyed(item.workflow);
  const generation=(keyed?item.state?.generation?.[action]:item.state?.generation)||{};
  const output=keyed?item.state?.[action]:item.state?.result;
  const status=generation.status&&generation.status!=="idle"?generation.status:output?"completed":"idle";
  const combined=keyed&&planRecordActions(item).length>1;
  const target=`data-v="${esc(item.id)}" data-action="${esc(action)}"`;
  const syncButton=item.localRecovery
    ?`<button class="btn sm alt" type="button" data-a="planHistorySync" data-v="${esc(item.id)}" ${planHistorySyncBusy===item.id?"disabled":""}>${planHistorySyncBusy===item.id?T("Saving…","सेव हो रहा है…"):T("Retry save","फिर सेव करें")}</button>`
    :"";
  return `<article class="plan-history-row"><div><b>${esc(title)}</b><div class="muted"><time datetime="${esc(item.created_at)}">${esc(dateLabel)}</time> · ${esc(statusText[status]||statusText.idle)}${combined?` · ${T("from an older combined record","पुराने संयुक्त रिकॉर्ड से")}`:""}</div>${item.localRecovery?`<div class="muted" role="status">${T("Recovered locally · account sync pending","डिवाइस से बहाल · अकाउंट सिंक बाकी")}</div>`:""}</div><div class="acts">${syncButton}<button class="btn sm alt" type="button" data-a="planHistoryOpen" ${target}>${T("Open","खोलें")}</button><button class="btn sm alt" type="button" data-a="planHistoryDelete" ${target}>${T("Delete","हटाएँ")}</button></div></article>`;
}
function planHistoryMarkup(workflow="idea"){
  const owner=currentPlanHistoryOwner();
  if(owner==="guest")return `<section class="card plan-history" aria-labelledby="planHistoryTitle"><h2 id="planHistoryTitle">${T("Saved Plans","सेव की गई योजनाएँ")}</h2><p class="note">${T("You can create results in Guest Mode, but they are not saved and disappear when you refresh. Copy or download what you need, or log in to save and reopen your work.","अतिथि मोड में आप नतीजे बना सकती हैं, पर वे सेव नहीं होते और रीफ़्रेश करने पर हट जाते हैं। ज़रूरी नतीजे कॉपी या डाउनलोड करें, या काम सेव करने और फिर खोलने के लिए लॉग इन करें।")} ${loginLink()}</p></section>`;
  const closed=Boolean(planHistoryClosed[workflow]);
  const head=`<div class="rw" style="justify-content:space-between"><h2 id="planHistoryTitle">${T("Saved Plans","सेव की गई योजनाएँ")}</h2><button class="btn sm alt" type="button" data-a="planHistoryToggle" data-v="${workflow}" aria-expanded="${!closed}">${closed?T("Open History","इतिहास खोलें"):T("Close History","इतिहास बंद करें")}</button></div>`;
  if(closed)return `<section class="card plan-history" aria-labelledby="planHistoryTitle">${head}</section>`;
  let content="";
  if(planHistoryStatus==="loading"){
    content=`<p class="muted">${T("Loading Saved Plans…","सेव की गई योजनाएँ लोड हो रही हैं…")}</p>`;
  }else if(planHistoryStatus==="error"){
    content=`<p class="note neg" role="alert">${T("Saved Plans could not be loaded. Your current editor is unchanged; retry to restore saved work.","सेव की गई योजनाएँ लोड नहीं हो सकीं। मौजूदा फ़ॉर्म सुरक्षित है; सहेजे काम के लिए फिर कोशिश करें।")}</p><button class="btn sm alt" type="button" data-a="planHistoryRetry">${T("Retry","फिर कोशिश करें")}</button>`;
  }else{
    content=PLAN_HISTORIES[workflow].map(([action,label])=>{
      const records=planHistoryRecords(workflow,action);
      const id=`planHistory_${workflow}_${action}`;
      return `<section aria-labelledby="${id}" data-history="${workflow}.${action}"><div class="rw" style="justify-content:space-between"><h3 id="${id}">${T(...label)}</h3><span class="tag">${records.length}${planHistoryHasMore?"+":""}</span></div>${records.length?`<div class="plan-history-list">${records.map(item=>planHistoryRow(item,action)).join("")}</div>`:`<p class="muted">${T("Nothing saved here yet.","यहाँ अभी कुछ सेव नहीं है।")}</p>`}</section>`;
    }).join("");
  }
  const ownerNote=owner.startsWith("account:")
      ?T("Saved to your account and isolated from other founders.","आपके अकाउंट में सेव; दूसरे संस्थापकों से अलग।")
      :"";
  const legacy=owner.startsWith("account:")&&legacyPlanAvailable()
    ?`<div class="note"><p>${T("Older Plan data was saved in this browser before account isolation. Import it only if it belongs to you; confirm again to continue.","पुराना Plan डेटा अकाउंट अलगाव से पहले इस ब्राउज़र में सेव था। केवल अपना डेटा आयात करें; पुष्टि के लिए फिर दबाएँ।")}</p><button class="btn sm alt" type="button" data-a="planLegacyImport" ${planHistoryLegacyImporting?"disabled":""}>${planHistoryLegacyImporting?T("Importing…","आयात हो रहा है…"):T("Import older Plan data","पुराना Plan डेटा आयात करें")}</button></div>`
    :"";
  const more=planHistoryHasMore
    ?`<button class="btn sm alt" type="button" data-a="planHistoryMore" ${planHistoryLoadingMore?"disabled":""}>${planHistoryLoadingMore?T("Loading…","लोड हो रहा है…"):T("Load older Plans","पुरानी योजनाएँ लोड करें")}</button>`
    :"";
  return `<section class="card plan-history" aria-labelledby="planHistoryTitle">${head}${ownerNote?`<p class="muted">${ownerNote}</p>`:""}${legacy}${content}${more}</section>`
}
function wfField(workflow,key,label,value="",options={}){
  return fld(
    `wf_${workflow}_${key}`,
    label,
    value,
    Object.assign({},options,{attr:`data-wf="${workflow}.${key}" ${options.attr||""}`})
  )
}
function wfArea(workflow,key,label,value="",placeholder=""){
  return wfField(workflow,key,label,value,{
    area:true,
    rows:3,
    ph:placeholder,
    attr:'maxlength="2400"'
  })
}
function wfStage(workflow,input){
  return sel(
    `wf_${workflow}_stage`,
    T("Business stage","कारोबार का चरण"),
    [...(isGuest()?[["",T("Choose a stage","चरण चुनें")]]:[]),["idea",T("Idea","विचार")],["start",T("Starting","शुरुआत")],["run",T("Operating","चल रहा है")],["grow",T("Growing","बढ़ रहा है")]],
    input.stage||(isGuest()?"":"idea"),
    `data-wf="${workflow}.stage"`
  )
}
function wfCommon(workflow,input){
  return `<div class="row">${wfArea(workflow,"idea",T("What will you sell or provide?","आप क्या बेचेंगी या देंगी?"),input.idea,T("Describe the product or service","उत्पाद या सेवा बताएँ"))}${wfArea(workflow,"problem",T("What customer problem will it solve?","यह ग्राहक की कौन-सी समस्या हल करेगा?"),input.problem)}</div>
   <div class="row">${wfField(workflow,"customers",T("Intended customers","आपके इच्छित ग्राहक"),input.customers)}${wfField(workflow,"location",T("Town, district or state","शहर, ज़िला या राज्य"),input.location)}</div>
   <div class="row">${wfField(workflow,"budget",T("Available starting budget (₹)","शुरुआती उपलब्ध बजट (₹)"),input.budget,{type:"number"})}${wfStage(workflow,input)}</div>
   <div class="row">${wfArea(workflow,"experience",T("Relevant experience","संबंधित अनुभव"),input.experience)}${wfArea(workflow,"skills",T("Skills available","उपलब्ध कौशल"),input.skills)}</div>
   ${wfArea(workflow,"equipment",T("Equipment or resources already available","पहले से उपलब्ध उपकरण या संसाधन"),input.equipment)}`;
}
function wfFinancialInputs(workflow,input){
  return `<div class="row">${wfField(workflow,"startupCost",T("Known one-time startup cost (₹)","ज्ञात शुरुआती एकमुश्त लागत (₹)"),input.startupCost,{type:"number"})}${wfField(workflow,"workingCapital",T("Working capital (₹, if known)","कार्यशील पूँजी (₹, यदि पता हो)"),input.workingCapital,{type:"number"})}</div>
   <div class="row">${wfField(workflow,"price",T("Selling price per unit (₹, if known)","प्रति इकाई बिक्री मूल्य (₹, यदि पता हो)"),input.price,{type:"number"})}${wfField(workflow,"variableCost",T("Variable cost per unit (₹, if known)","प्रति इकाई परिवर्तनीय लागत (₹, यदि पता हो)"),input.variableCost,{type:"number"})}</div>
   <div class="row">${wfField(workflow,"monthlyFixed",T("Monthly fixed costs (₹, if known)","मासिक स्थायी खर्च (₹, यदि पता हो)"),input.monthlyFixed,{type:"number"})}${wfField(workflow,"monthlyUnits",T("Expected monthly units (if known)","अनुमानित मासिक बिक्री इकाइयाँ (यदि पता हों)"),input.monthlyUnits,{type:"number"})}</div>`;
}
function workflowState(workflow){return S.planWorkspace[workflow]}
function wfStale(state,workflow,action){
  const generated=state.outputInputs?.[action];
  return generated&&!samePlanInputs(generated,planInput(workflow))
    ?`<p class="note">${T("These results use the earlier inputs. Regenerate to apply your changes.","यह नतीजा पहले वाले इनपुट पर आधारित है। बदलाव लागू करने के लिए फिर से बनाएँ।")}</p>`
    :""
}
function wfBusyButton(workflow,action,label){
  const busy=PLAN_BUSY[workflow];
  const actionBusy=busy===true||String(busy||"").split(" ").includes(action);
  return `<button class="btn" type="button" data-a="planWorkflow" data-v="${workflow}" data-action="${action}" ${actionBusy?"disabled":""}>${actionBusy?T("Working…","काम हो रहा है…"):label}</button>`
}
function wfCarriedOver(workflow){
  const carried=workflowState(workflow)?.carriedOver;
  if(!carried){
    const input=planInput(workflow),odd=workflow==="numbers"?[]:planMismatchedDetails(input);
    return odd.length?`<div class="note" role="status"><p><b>${esc(odd.map(key=>L(PLAN_FIELDS[key])).join(", "))}</b>: ${T("these details describe people who run businesses, not people who would buy","ये जानकारी कारोबार चलाने वालों के बारे में है, इसके खरीदारों के बारे में नहीं:")} “${esc(input.idea)}”. ${T("Please correct them above. Until then the result will not rely on them.","कृपया इन्हें ऊपर ठीक करें। तब तक नतीजा इन पर आधारित नहीं होगा।")}</p></div>`:"";
  }
  const names=carried.keys.map(key=>L(PLAN_FIELDS[key]||[key,key])).join(", ");
  return `<div class="note" role="alert"><p>${T("These details match your earlier plan","ये जानकारी आपकी पहले की योजना से मिलती है")} “${esc(carried.from)}”: <b>${esc(names)}</b>. ${T("Do they also describe this business?","क्या ये इस व्यवसाय के लिए भी सही हैं?")}</p><div class="acts"><button class="btn sm" type="button" data-a="planCarriedClear" data-v="${workflow}">${T("No, clear them and continue","नहीं, इन्हें हटाकर आगे बढ़ें")}</button><button class="btn sm alt" type="button" data-a="planCarriedKeep" data-v="${workflow}">${T("Yes, keep them","हाँ, इन्हें रखें")}</button></div></div>`
}
function wfError(state){
  const message=state.error||state.generation?.error||"";
  return message?`<p class="note neg" role="alert">${esc(message)}</p>`:""
}
function wfActionFeedback(workflow,action){
  const state=workflowState(workflow);
  const generation=state.generation?.[action];
  if(!generation)return "";
  if(generation.error)return `<p class="note neg" role="alert">${esc(generation.error)}</p>`;
  if(generation.status==="pending"&&planRunsOnScreen(workflow).some(run=>run.action===action&&run.waiting))return `<p class="muted" role="status">${T("Waiting for the earlier result to finish…","पहले वाला नतीजा पूरा होने का इंतज़ार…")}</p>`;
  if(generation.status==="pending")return `<p class="muted" role="status">${T("Generating this result…","यह नतीजा बनाया जा रहा है…")}</p>`;
  if(generation.status==="completed"&&(state.persistence?.[action]||!state.recordIds?.[action]))return "";
  if(generation.status==="completed")return `<p class="muted" role="status">${T("This result is generated and saved separately.","यह नतीजा अलग से बनाकर सेव किया गया है।")}</p>`;
  return "";
}
function wfList(items){
  return Array.isArray(items)&&items.length?`<ul class="clean">${items.map(item=>`<li>${esc(item)}</li>`).join("")}</ul>`:empty(T("No details supplied.","जानकारी नहीं दी गई।"))
}
function wfCalculatedSummary(calculations,input){
  if(!calculations)return "";
  const lines=[];
  if(calculations.unitEconomics){
    const result=calculations.unitEconomics;
    lines.push(`${T("Contribution per unit","प्रति इकाई योगदान")}: ${inr(result.contribution_before_cac_per_unit)}`);
    lines.push(`${T("Contribution margin","योगदान मार्जिन")}: ${result.contribution_margin_percent==null?"—":`${result.contribution_margin_percent.toFixed(1)}%`}`);
    lines.push(`${T("Break-even units","ब्रेक-ईवन इकाइयाँ")}: ${result.break_even_units_excluding_cac??"—"}`);
    if(result.monthly_operating_profit_after_cac!=null){
      lines.push(`${T("Monthly operating result","मासिक परिचालन नतीजा")}: ${inr(result.monthly_operating_profit_after_cac)}`);
    }
    if(planPricingNote(input))lines.push(planPricingNote(input));
  }
  if(calculations.startupBudget){
    if(calculations.startupBudget.initial_investment!=null){
      lines.push(`${T("Known one-time startup cost","ज्ञात शुरुआती एकमुश्त लागत")}: ${inr(calculations.startupBudget.initial_investment)}`);
    }
    if(calculations.startupBudget.working_capital!=null){
      lines.push(`${T("Known working capital","ज्ञात कार्यशील पूँजी")}: ${inr(calculations.startupBudget.working_capital)}`);
    }
    if(calculations.startupBudget.total_projected!=null){
      lines.push(`${T("Total startup amount including working capital","कार्यशील पूँजी सहित शुरुआती कुल राशि")}: ${inr(calculations.startupBudget.total_projected)}`);
    }
    if(hasInput(input.budget)&&calculations.startupBudget.total_projected!=null){
      lines.push(`${T("Budget remaining","बचा बजट")}: ${inr(calculations.startupBudget.remaining_budget)}`);
    }
  }
  return lines.length?`<div class="card"><h3>${T("Deterministic financial results","निश्चित वित्तीय नतीजे")}</h3><ul>${lines.map(line=>`<li>${esc(line)}</li>`).join("")}</ul><small class="muted">${T("Founder inputs; calculated, not a forecast.","संस्थापक के आँकड़े; गणना है, पूर्वानुमान नहीं।")}</small></div>`:"";
}
function pIdea(){
  const i=planInput("idea"),s=workflowState("idea"),d=s.result;
  const verdict={
    proceed_pilot:T("Proceed with a small pilot","छोटे पायलट से आगे बढ़ें"),
    revise_idea:T("Revise the idea","विचार में सुधार करें"),
    investigate_before_investing:T("Investigate before investing","निवेश से पहले जाँच करें")
  };
  return `<div class="two"><div class="card"><h2>${T("Business idea validation","बिज़नेस विचार का मूल्यांकन")}</h2>${wfManageActions("idea")}
   ${wfCommon("idea",i)}
   <div class="acts">${wfBusyButton("idea","assessment",T("Evaluate my idea","मेरे विचार को परखें"))}</div>${wfCarriedOver("idea")}
   <p class="muted">${T("This is an evidence-aware first assessment, not market research or a guarantee. You can revise these inputs without changing your saved profile.","यह उपलब्ध जानकारी पर आधारित पहली राय है, बाज़ार शोध या गारंटी नहीं। इनपुट बदलने से सेव की गई प्रोफ़ाइल नहीं बदलेगी।")}</p>${wfError(s)}</div>
   <div class="stack">${wfCloseResult("idea")}${d?`${wfStale(s,"idea","assessment")}<div class="card"><span class="tag">${T("Recommendation","सुझाव")}</span><h2>${esc(L(verdict[d.recommendation]||T("Investigate further","और जाँचें")))}</h2><p>${esc(d.recommendation_reason)}</p><h3>${T("Concept and problem","विचार और समस्या")}</h3><p>${esc(d.concept_problem)}</p><div class="acts"><button class="btn sm" type="button" data-a="ideaCopy">${T("Copy assessment","मूल्यांकन कॉपी करें")}</button><button class="btn sm alt" type="button" data-a="ideaMarkdown">${T("Download assessment","मूल्यांकन डाउनलोड करें")}</button></div></div>
   <div class="card"><h3>${T("Target customers and demand","लक्षित ग्राहक और माँग")}</h3>${wfList(d.target_segments)}<p>${esc(d.demand_validation)}</p><h3>${T("Competitor categories and differentiation","प्रतिस्पर्धा और अलग पहचान")}</h3><ul>${d.competitor_categories.map(x=>`<li><b>${esc(x.category)}</b>: ${esc(x.differentiation)}</li>`).join("")}</ul></div>
   <div class="card"><h3>${T("Revenue and startup finances","कमाई और शुरुआती वित्त")}</h3>${wfList(d.revenue_models)}<p>${esc(d.startup_financial_considerations)}</p></div>
   <div class="card">${[["materials_and_equipment",T("Materials and equipment","सामग्री और उपकरण")],["packaging",T("Packaging","पैकेजिंग")],["operations",T("Operations","रोज़ का काम")]].filter(([key])=>d[key]).map(([key,label])=>`<h3>${label}</h3><p>${esc(d[key])}</p>`).join("")}<h3>${T("Operations and compliance risks","संचालन और नियमों के जोखिम")}</h3>${wfList(d.operational_compliance_risks)}${d.compliance?`<h3>${T("Safety and compliance","सुरक्षा और नियम")}</h3><p>${esc(d.compliance)}</p>`:""}</div>
   <div class="card"><h3>${T("Low-cost validation experiments","कम लागत वाले बाज़ार परीक्षण")}</h3><ul>${d.experiments.map(x=>`<li><b>${esc(x.test)}</b><br>${esc(T("Cost","लागत"))}: ${esc(x.cost)} · ${esc(T("Success signal","सफलता का संकेत"))}: ${esc(x.success_signal)}</li>`).join("")}</ul><h3>${T("Immediate next steps","अभी के अगले कदम")}</h3>${wfList(d.immediate_steps)}</div>
   <div class="card"><h3>${T("Evidence and uncertainty","जानकारी और अनिश्चितता")}</h3><b>${T("Founder-provided","संस्थापक द्वारा दी गई")}</b>${wfList(d.founder_facts)}<b>${T("Estimates and assumptions","अनुमान और मान्यताएँ")}</b>${wfList(d.estimates_and_assumptions)}<b>${T("Unknown / unverified","अज्ञात / अपुष्ट")}</b>${wfList(d.unknowns)}</div>`:empty(T("Run an evaluation to see the concept, customers, evidence gaps, risks, budget-aware experiments and recommendation.","मूल्यांकन चलाकर विचार, ग्राहक, जानकारी की कमी, जोखिम, बजट के अनुसार परीक्षण और सुझाव देखें."))}</div></div>`}

function pNumbers(){
  const i=planInput("numbers"),s=workflowState("numbers"),c=s.calculations||{},d=s.result;
  const startup=c.startupBudget;
  const unit=c.unitEconomics||{},monthly=c.monthlyProfitLoss||{};
  const startupInitial=startup?.initial_investment??startup?.initialInvestment;
  const startupWorking=startup?.working_capital??startup?.workingCapital;
  const startupTotal=startup?.total_projected??startup?.totalProjected;
  const startupRemaining=startup?.remaining_budget??startup?.remainingBudget;
  const contribution=unit.contribution_before_cac_per_unit??unit.cm;
  const margin=unit.contribution_margin_percent??unit.margin;
  const breakEven=unit.break_even_units_excluding_cac??unit.beQ;
  const monthlyRevenue=monthly.revenue;
  const monthlyProfit=monthly.operating_profit??monthly.operatingProfit;
  const startupDetails=startup?[
    startupInitial!=null?`<p><b>${T("Known one-time startup cost","ज्ञात शुरुआती एकमुश्त लागत")}:</b> ${inr(startupInitial)}</p>`:"",
    startupWorking!=null?`<p><b>${T("Known working capital","ज्ञात कार्यशील पूँजी")}:</b> ${inr(startupWorking)}</p>`:"",
    startupTotal!=null
      ?`<p><b>${T("Total startup amount including working capital","कार्यशील पूँजी सहित शुरुआती कुल राशि")}:</b> ${inr(startupTotal)}${hasInput(i.budget)&&startupRemaining!=null?` · <b>${T("Budget remaining","बचा बजट")}:</b> ${inr(startupRemaining)}${startup.over_budget||startup.overBudget?` <span class="neg">${T("Above available budget","उपलब्ध बजट से अधिक")}</span>`:""}`:""}</p>`
      :`<p class="muted">${T("Known items only; a complete startup total is unavailable because some costs are missing.","केवल ज्ञात मदें; कुछ लागतें न होने से शुरुआती कुल राशि उपलब्ध नहीं है।")}</p>`
  ].join(""):"";
  const scenarioDetails=c.scenarios?`<h3>${T("Sales scenarios (founder-entered volumes)","बिक्री परिदृश्य (संस्थापक द्वारा दर्ज मात्रा)")}</h3><ul>${Object.entries(c.scenarios).map(([name,x])=>`<li>${esc(L({conservative:["Lower","कम"],expected:["Expected","अपेक्षित"],optimistic:["Higher","अधिक"]}[name]))}: ${esc(x.units)} units · revenue ${inr(x.revenue)} · result ${inr(x.operating_profit)}</li>`).join("")}</ul>`:"";
  const calculationDetails=Object.keys(c).length
    ?`<div class="card"><h3>${T("Deterministic calculations","निश्चित गणना")}</h3>${c.unitEconomics?`<p><b>${T("Contribution per unit","प्रति इकाई योगदान")}:</b> ${inr(contribution)}${margin!=null?` · <b>${T("Contribution margin","योगदान मार्जिन")}:</b> ${Number(margin).toFixed(1)}%`:""} · <b>${T("Break-even units","ब्रेक-ईवन इकाइयाँ")}:</b> ${breakEven??"—"}</p>`:""}${c.monthlyProfitLoss?`<p><b>${T("Monthly revenue","मासिक राजस्व")}:</b> ${inr(monthlyRevenue)} · <b>${T("Monthly operating result","मासिक परिचालन नतीजा")}:</b> ${inr(monthlyProfit)}</p>`:""}${startupDetails}${scenarioDetails}<small class="muted">${T("Calculated from your inputs; not a forecast.","आपके आँकड़ों से गणना; पूर्वानुमान नहीं।")}</small></div>`
    :empty(T("Enter any available figures to calculate. Missing values will not be assumed.","गणना के लिए उपलब्ध आँकड़े दर्ज करें। बाकी मान नहीं माने जाएँगे।"));
  const explanation=d
    ?`${wfStale(s,"numbers","assessment")}<div class="card"><h3>${T("Feasibility explanation","व्यवहार्यता की व्याख्या")}</h3><p>${esc(d.interpretation)}</p>${d.missing_inputs.length?`<h4>${T("Still needed","अभी ज़रूरी")}</h4>${wfList(d.missing_inputs)}`:""}${d.priority_question?`<p class="note">${esc(d.priority_question)}</p>`:""}<h4>${T("Checks and next steps","जाँच और अगले कदम")}</h4>${wfList([...d.what_to_check,...d.next_steps])}</div>`
    :"";
  return `  <div class="two"><div class="card"><h2>${T("Financial feasibility","वित्तीय व्यवहार्यता")}</h2>${wfManageActions("numbers")}
   ${wfField("numbers","idea",T("Business idea or product/service","व्यवसाय का विचार या उत्पाद/सेवा"),i.idea)}
   <div class="row">${wfField("numbers","location",T("Location","स्थान"),i.location)}${wfField("numbers","budget",T("Available starting budget (₹)","शुरुआती उपलब्ध बजट (₹)"),i.budget,{type:"number"})}</div>
   <div class="row">${wfField("numbers","price",T("Selling price per unit (₹)","प्रति इकाई बिक्री मूल्य (₹)"),i.price,{type:"number"})}${wfField("numbers","variableCost",T("Variable cost per unit (₹)","प्रति इकाई परिवर्तनीय लागत (₹)"),i.variableCost,{type:"number"})}</div>
   <div class="row">${wfField("numbers","monthlyFixed",T("Monthly fixed costs (₹)","मासिक स्थायी खर्च (₹)"),i.monthlyFixed,{type:"number"})}${wfField("numbers","monthlyUnits",T("Expected units sold monthly","महीने में अनुमानित बिक्री इकाइयाँ"),i.monthlyUnits,{type:"number"})}</div>
   <div class="row">${wfField("numbers","startupCost",T("Known one-time startup cost (₹)","ज्ञात शुरुआती एकमुश्त लागत (₹)"),i.startupCost,{type:"number"})}${wfField("numbers","workingCapital",T("Working capital needed (₹, if known)","कार्यशील पूँजी (₹, यदि पता हो)"),i.workingCapital,{type:"number"})}</div>
   <div class="row">${wfField("numbers","conservativeUnits",T("Lower monthly sales case (optional units)","कम मासिक बिक्री का विकल्प (इकाइयाँ)"),i.conservativeUnits,{type:"number"})}${wfField("numbers","optimisticUnits",T("Higher monthly sales case (optional units)","अधिक मासिक बिक्री का विकल्प (इकाइयाँ)"),i.optimisticUnits,{type:"number"})}</div>
   <div class="acts">${wfBusyButton("numbers","assessment",T("Assess financial feasibility","वित्तीय व्यवहार्यता जाँचें"))}</div>${wfCarriedOver("numbers")}
   <p class="muted">${T("Calculations use only your entered amounts. Missing data stays missing; this does not change calculator inputs or history.","गणना केवल आपके दर्ज आँकड़ों से होगी। कमी वाले आँकड़े खाली ही रहेंगे; कैलकुलेटर इनपुट या इतिहास नहीं बदलेगा।")}</p>${wfError(s)}</div>
   <div class="stack">${wfCloseResult("numbers")}${calculationDetails}${explanation}</div></div>`;
}
function pWrite(){
  const i=planInput("businessPlan"),s=workflowState("businessPlan");
  return `<div class="two"><div class="card"><h2>${T("Generate a business plan","बिज़नेस प्लान बनाएँ")}</h2>${wfManageActions("businessPlan")}${wfCommon("businessPlan",i)}
   <div class="row">${wfArea("businessPlan","product",T("Products or services","उत्पाद या सेवाएँ"),i.product)}${wfArea("businessPlan","marketing",T("Marketing and customer acquisition ideas","मार्केटिंग और ग्राहक पाने के विचार"),i.marketing)}</div>
   ${wfArea("businessPlan","sourcing",T("Operations or sourcing details, if known","संचालन या स्रोत, यदि पता हों"),i.sourcing)}
   <h3>${T("Financial inputs (optional)","वित्तीय जानकारी (वैकल्पिक)")}</h3>${wfFinancialInputs("businessPlan",i)}
   <div class="acts">${wfBusyButton("businessPlan","generate",s.result?T("Regenerate business plan","बिज़नेस प्लान फिर बनाएँ"):T("Generate business plan","बिज़नेस प्लान बनाएँ"))}</div>${wfCarriedOver("businessPlan")}
   <p class="muted">${T("Review and revise this draft. Assumptions, estimates and research gaps will be labelled; generating it does not change your founder profile.","इस मसौदे को जाँचें और बदलें। अनुमान और शोध की कमी बताई जाएगी; इससे संस्थापक प्रोफ़ाइल नहीं बदलेगी।")}</p>${wfError(s)}</div>
   <div class="stack">${wfCloseResult("businessPlan")}${s.result?`${wfStale(s,"businessPlan","generate")}<div class="acts"><button class="btn sm alt" type="button" data-a="fpword">${T("Download for Word","Word के लिए डाउनलोड")}</button><button class="btn sm alt" type="button" data-a="fpmd">${T("Download text","टेक्स्ट डाउनलोड करें")}</button><button class="btn sm alt" type="button" data-a="fpcopy">${T("Copy","कॉपी")}</button></div>${s.result.sections.map(section=>`<div class="card"><h3>${esc(section.h)}</h3>${md(section.body)}</div>`).join("")}`:empty(T("Your 15-section practical draft will appear here. Generate or regenerate it after revising inputs.","आपका 15 खंडों वाला मसौदा यहाँ आएगा। इनपुट बदलकर इसे बनाएँ या फिर बनाएँ।"))}</div></div>`}
function pFunding(){
  const i=planInput("funding"),s=workflowState("funding"),d=s.assessment;
  const calculations=s.calculations;
  return `<div class="two"><div class="card"><h2>${T("Funding readiness","फ़ंडिंग तैयारी")}</h2>${wfManageActions("funding")}${wfCommon("funding",i)}
   <div class="row">${wfArea("funding","validation",T("Customer validation evidence or status","ग्राहक जाँच का प्रमाण या स्थिति"),i.validation)}${wfArea("funding","revenue",T("Current revenue or financial performance (if any)","मौजूदा आय या वित्तीय प्रदर्शन (यदि हो)"),i.revenue)}</div>
   <div class="row">${wfField("funding","fundingAmount",T("Funding amount requested (₹, optional)","माँगी गई फ़ंडिंग राशि (₹, वैकल्पिक)"),i.fundingAmount,{type:"number"})}${wfArea("funding","useOfFunds",T("Intended use of funds","राशि का उपयोग"),i.useOfFunds)}</div>
   <h3>${T("Financial inputs (optional)","वित्तीय जानकारी (वैकल्पिक)")}</h3>${wfFinancialInputs("funding",i)}
   ${wfArea("funding","documents",T("Documents already available","पहले से उपलब्ध दस्तावेज़"),i.documents)}
   <div class="acts">${wfBusyButton("funding","assessment",T("Generate funding readiness","फ़ंडिंग तैयारी का आकलन बनाएँ"))}</div>${wfCarriedOver("funding")}
   ${wfActionFeedback("funding","assessment")}
   <p class="muted">${T("Readiness is an evidence-based planning view, not a funding guarantee. It uses only information you provide.","तैयारी का आकलन योजना के लिए है, फ़ंडिंग की गारंटी नहीं। यह केवल आपकी दी जानकारी इस्तेमाल करता है।")}</p></div>
   <div class="stack">${wfCloseResult("funding")}${d?`${wfStale(s,"funding","assessment")}<section class="card" aria-labelledby="fundingAssessmentTitle"><span class="tag">${esc(L({not_ready:["Not ready yet","अभी तैयार नहीं"],developing:["Developing","तैयारी जारी"],ready_to_discuss:["Ready to discuss","चर्चा के लिए तैयार"]}[d.readiness_level]))}</span><h2 id="fundingAssessmentTitle">${T("Readiness assessment","तैयारी का आकलन")}</h2><p>${esc(d.summary)}</p></section>
   <div class="card"><h3>${T("Assessment areas","आकलन के क्षेत्र")}</h3><ul class="clean">${d.areas.map(x=>`<li><b>${esc(x.area)}</b> <span class="tag">${esc(x.status)}</span><br>${esc(x.reason)}</li>`).join("")}</ul><h3>${T("Missing documents","ग़ायब दस्तावेज़")}</h3>${wfList(d.missing_documents)}<h3>${T("Next steps","अगले कदम")}</h3>${wfList(d.next_steps)}</div>`:empty(T("Add the information you have and assess readiness. Unknowns will remain explicit.","उपलब्ध जानकारी दें और तैयारी जाँचें। अज्ञात बातें स्पष्ट रहेंगी।"))}
   ${wfCalculatedSummary(calculations,i)}</div></div>`}
function pPitch(){
  const i=planInput("pitch"),s=workflowState("pitch"),d=s.concisePitch;
  return `<div class="two"><div class="card"><h2>${T("Concise pitch","संक्षिप्त पिच")}</h2>${wfManageActions("pitch")}${wfCommon("pitch",i)}
   <div class="row">${wfArea("pitch","validation",T("Customer validation evidence or status","ग्राहक जाँच का प्रमाण या स्थिति"),i.validation)}${wfArea("pitch","revenue",T("Current revenue or financial performance (if any)","मौजूदा आय या वित्तीय प्रदर्शन (यदि हो)"),i.revenue)}</div>
   <div class="row">${wfField("pitch","fundingAmount",T("Funding amount requested (₹, optional)","माँगी गई फ़ंडिंग राशि (₹, वैकल्पिक)"),i.fundingAmount,{type:"number"})}${wfArea("pitch","useOfFunds",T("Intended use of funds","राशि का उपयोग"),i.useOfFunds)}</div>
   <h3>${T("Financial inputs (optional)","वित्तीय जानकारी (वैकल्पिक)")}</h3>${wfFinancialInputs("pitch",i)}
   <div class="acts">${wfBusyButton("pitch","concisePitch",T("Generate concise pitch","संक्षिप्त पिच बनाएँ"))}</div>${wfCarriedOver("pitch")}
   ${wfActionFeedback("pitch","concisePitch")}
   <p class="muted">${T("A short pitch you can speak in 60–90 seconds. It uses only information you provide.","60–90 सेकंड में बोली जा सकने वाली छोटी पिच। यह केवल आपकी दी जानकारी इस्तेमाल करती है।")}</p></div>
   <div class="stack">${wfCloseResult("pitch")}${d?`${wfStale(s,"pitch","concisePitch")}<section class="card" aria-labelledby="concisePitchTitle"><h3 id="concisePitchTitle">${T("Concise pitch · 60–90 seconds","संक्षिप्त पिच · 60–90 सेकंड")}</h3>${d.sections.map(x=>`<p><b>${esc(x.h)}</b><br>${md(x.body)}</p>`).join("")}</section>`:empty(T("Add what you know and generate a pitch. Anything you have not confirmed will be said plainly.","जो पता है वह भरें और पिच बनाएँ। जो अभी पुष्ट नहीं है, वह साफ़ बताया जाएगा।"))}
   ${wfCalculatedSummary(s.calculations,i)}</div></div>`}

/* ---------- Money ---------- */
function vMoney(){
  const body=({startup:mStartup,price:mProduction,sellprice:mSelling,profit:mProfitLoss,numbers:mUnitEconomics,breakeven:mBreakEven,cash:mCashFlow,scenarios:mScenarios,market:mMarket}[tab]||mStartup)();
  return ph("money",null,TABS.money)+(tab==="dashboard"?vFinancialDashboard():body)
}
function vFinancialDashboard(){
  if(authState.status==="checking"){
    return `<div class="card"><h2>${T("Financial Dashboard","वित्तीय डैशबोर्ड")}</h2><p class="muted">${T("Checking your account…","आपका अकाउंट जाँचा जा रहा है…")}</p></div>`;
  }
  if(authState.status==="guest"){
    return `<div class="card"><h2>${T("Financial Dashboard","वित्तीय डैशबोर्ड")}</h2><p class="note">${T("This dashboard is available only to signed-in founders. Guest data is not shared with a registered account.","यह डैशबोर्ड केवल लॉग इन संस्थापकों के लिए है। अतिथि डेटा अकाउंट में नहीं आता।")} <button class="linklike" type="button" data-a="account">${T("Log in","लॉग इन करें")}</button></p></div>`;
  }
  if(authState.status==="error"){
    return `<div class="card"><h2>${T("Financial Dashboard","वित्तीय डैशबोर्ड")}</h2><p class="note neg">${T("Your session could not be confirmed. The dashboard is unavailable until the account is verified.","अकाउंट की पुष्टि नहीं हो सकी। सत्यापन तक डैशबोर्ड उपलब्ध नहीं है।")}</p><button class="btn" type="button" data-a="authretry">${T("Retry session check","सत्र फिर जाँचें")}</button></div>`;
  }
  if(authState.status!=="authenticated"){
    return `<div class="card"><h2>${T("Financial Dashboard","वित्तीय डैशबोर्ड")}</h2><p class="muted">${T("Sign in to review your saved financial calculations.","सेव की गई गणनाएँ देखने के लिए लॉग इन करें।")}</p></div>`;
  }
  if(dashboardLoading){
    return `<div class="card"><h2>${T("Financial Dashboard","वित्तीय डैशबोर्ड")}</h2><p class="muted">${T("Loading your saved financial calculations…","आपकी सेव की गई वित्तीय गणनाएँ लोड हो रही हैं…")}</p></div>`;
  }
  const records=dashboardRecords();
  const allRecords=DASHBOARD_CALCULATOR_TYPES.flatMap(type=>{
    const state=calculationHistoryState(type);
    return state.status==="ready"?state.items.map(item=>({type,item})):[];
  });
  allRecords.sort((a,b)=>String(b.item.created_at).localeCompare(String(a.item.created_at)));
  const counts={};
  for(const type of DASHBOARD_CALCULATOR_TYPES){
    counts[type]=allRecords.filter(record=>record.type===type).length;
  }
  const cards=DASHBOARD_CALCULATOR_TYPES.map(type=>{
    const title=T(...CALCULATOR_HISTORY_TITLES[type]);
    return `<div class="dashboard-stat"><small>${esc(title)}</small><b>${counts[type]}</b></div>`;
  }).join("");
  const bars=DASHBOARD_CALCULATOR_TYPES.map(type=>{
    const max=Math.max(1,...Object.values(counts));
    const width=Math.round((counts[type]/max)*100);
    const title=T(...CALCULATOR_HISTORY_TITLES[type]);
    return `<div class="dashboard-bar-row"><span>${esc(title)}</span><div class="dashboard-bar-track"><div class="dashboard-bar" style="width:${width}%"></div></div><b>${counts[type]}</b></div>`;
  }).join("");
  const filterButtons=`
    <button class="chip" type="button" data-a="dashboardFilter" data-v="all" aria-pressed="${dashboardFilter==="all"}">${T("All","सभी")}</button>
    ${DASHBOARD_CALCULATOR_TYPES.map(type=>`<button class="chip" type="button" data-a="dashboardFilter" data-v="${esc(type)}" aria-pressed="${dashboardFilter===type}">${esc(T(...CALCULATOR_HISTORY_TITLES[type]))}</button>`).join("")}`;
  const dateButtons=["all","30","90"].map(value=>`<button class="chip" type="button" data-a="dashboardDateFilter" data-v="${value}" aria-pressed="${dashboardDateFilter===value}">${value==="all"?T("All dates","सभी तारीखें"):T(`Last ${value} days`,`पिछले ${value} दिन`)}</button>`).join("");
  const list=records.length?`<div class="dashboard-history">${records.map(({type,item})=>{
    const title=T(...CALCULATOR_HISTORY_TITLES[type]);
    const date=formatCalculationHistoryDate(item.created_at);
    return `<article class="dashboard-history-row"><div><b>${esc(title)}</b><div class="muted">${esc(date)}</div></div><button class="btn sm alt" type="button" data-a="calcHistoryOpen" data-v="${esc(item.id)}" data-history-type="${esc(type)}">${T("Open","खोलें")}</button></article>`;
  }).join("")}</div>`:`<div class="empty">${T("No saved calculations match this view.","इस दृश्य से मेल खाती कोई सेव की गई गणना नहीं है।")}</div>`;
  const insightSummary=allRecords.length
    ?allRecords.slice(0,10).map(({type,item})=>{
      const details={
        inputs:item.inputs&&typeof item.inputs==="object"?item.inputs:{},
        results:item.results&&typeof item.results==="object"?item.results:{}
      };
      const serialized=JSON.stringify(details).slice(0,5000);
      return `${type} (${formatCalculationHistoryDate(item.created_at)}): ${serialized}`;
    }).join("\n")
    :T("No saved calculations yet.","अभी कोई गणना सेव नहीं है।");
  return `<div class="dashboard">
    <div class="dashboard-head card">
      <div><h2>${T("Financial Dashboard","वित्तीय डैशबोर्ड")}</h2><p class="muted">${T("Saved projections and calculations only. These are not actual revenue, expenses or cash transactions.","केवल सेव की गई गणनाएँ और अनुमान। ये वास्तविक आय, खर्च या नकद लेन-देन नहीं हैं।")}</p></div>
      <button class="btn sm" type="button" data-a="dashboardInsights" data-v="${esc(insightSummary)}">${T("Explain with AI Co-Founder","AI सह-संस्थापक से समझाएँ")}</button>
    </div>
    <div class="dashboard-stats">${cards}</div>
    <div class="two dashboard-main">
      <section class="card"><h3>${T("Saved calculation activity","सेव की गई गणनाओं की गतिविधि")}</h3>${allRecords.length?bars:`<p class="muted">${T("No saved calculation records yet.","अभी कोई गणना रिकॉर्ड सेव नहीं है।")}</p>`}</section>
      <section class="card"><h3>${T("Latest saved records","नवीनतम सेव रिकॉर्ड")}</h3>${allRecords.length?allRecords.slice(0,5).map(({type,item})=>`<p><b>${esc(T(...CALCULATOR_HISTORY_TITLES[type]))}</b><br><span class="muted">${esc(formatCalculationHistoryDate(item.created_at))}</span></p>`).join(""):`<p class="muted">${T("Use a Money calculator to save your first completed snapshot.","अपनी पहली पूर्ण गणना सेव करने के लिए Money कैलकुलेटर का उपयोग करें।")}</p>`}</section>
    </div>
    <section class="card dashboard-history-card">
      <h3>${T("Financial history","वित्तीय इतिहास")}</h3>
      <div class="dashboard-filters" aria-label="${T("Calculator filter","कैलकुलेटर फ़िल्टर")}">${filterButtons}</div>
      <div class="dashboard-filters" aria-label="${T("Date filter","तारीख फ़िल्टर")}">${dateButtons}</div>
      ${list}
    </section>
  </div>`;
}
function mStartup(){
  const s=S.startup;
  const items=[["equipment","Equipment and machinery"],["tools","Tools and furniture"],["rawMaterials","Initial raw materials"],["packaging","Packaging"],["registrations","Registration and licensing"],["rentDeposit","Rent and deposit"],["marketing","Marketing and promotion"],["transport","Transportation"],["technology","Technology and software"],["other","Other expenses"]];
  return `<div class="two"><div class="card"><h2>${T("Startup budget","शुरुआती बजट")}</h2>${fld("st_budget",T("Available budget (₹)","उपलब्ध बजट (₹)"),s.availableBudget,{type:"number",attr:'data-fin="startup.availableBudget"'})}${items.map(([k,label])=>fld("st_"+k,T(label+" (₹)",label+" (₹)"),s[k],{type:"number",attr:'data-fin="startup.'+k+'"'})).join("")}${fld("st_wc",T("Initial working capital (₹)","शुरुआती कार्यशील पूँजी (₹)"),s.workingCapital,{type:"number",attr:'data-fin="startup.workingCapital"'})}</div><div class="card sticky" id="startupOut"></div></div>${calcHistoryHost("startupBudget")}`;
}

function paintStartup(){
  const el=$("#startupOut"); if(!el)return;
  const o=startupBudgetCalculator(S.startup);
  recordCalculatedResult("startupBudget", o);
  if(!o.valid){
    el.innerHTML=`<p class="note neg">${esc(T(o.error,o.error))}</p>`;
    return;
  }
  el.innerHTML=`<div class="lab">${T("Initial investment","शुरुआती निवेश")}</div><div class="big">${inr(o.initialInvestment)}</div><div class="stats" style="margin:16px 0"><div class="stat"><small>${T("One-time costs","एकमुश्त लागत")}</small><b>${inr(o.oneTimeCosts)}</b></div><div class="stat"><small>${T("Working capital","कार्यशील पूँजी")}</small><b>${inr(o.workingCapital)}</b></div><div class="stat"><small>${T("Total projected","कुल अनुमान")}</small><b>${inr(o.totalProjected)}</b></div><div class="stat"><small>${T("Remaining budget","बचा बजट")}</small><b class="${o.remainingBudget<0?'neg':'pos'}">${inr(o.remainingBudget)}</b></div></div>${o.overBudget?`<p class="note neg">${T(`Expenses exceed budget by ${inr(-o.remainingBudget)}.`,`खर्च बजट से ${inr(-o.remainingBudget)} अधिक हैं।`)}</p>`:`<p class="note">${o.availableBudget>0?T(`Budget utilisation: ${o.utilisationPercent.toFixed(1)}%.`,`बजट उपयोग: ${o.utilisationPercent.toFixed(1)}%.`):T("Enter an available budget.","उपलब्ध बजट भरें।")}</p>`}<p class="muted" style="font-size:13px;margin-top:10px">${T("Calculated from your entries, not a supplier quotation or audited estimate.","आपके डेटा से गणना; सप्लायर कोटेशन या ऑडिटेड अनुमान नहीं।")}</p>`;
}

function mProduction(){
  const s=S.production;
  const items=[["rawMaterial","Raw material cost"],["labour","Labour cost"],["packaging","Packaging cost"],["transport","Transportation cost"],["utilities","Electricity and utilities"],["rentAllocation","Rent allocation"],["otherOverhead","Other overhead costs"],["units","Units or services in this batch"]];
  const fields=items.map(function(entry){
    const k=entry[0], label=entry[1], suffix=k==="units"?"":" (₹)";
    return fld("pd_"+k,T(label+suffix,label+suffix),s[k],{type:"number",attr:'data-fin="production.'+k+'"'});
  }).join("");
  return `<div class="two"><div class="card"><h2>${T("Product and service costing","उत्पाद और सेवा लागत")}</h2>${fld("pd_productName",T("Product or service name","उत्पाद या सेवा का नाम"),s.productName,{attr:'data-fin="production.productName"'})}${fields}<p class="muted" style="font-size:13px">${T("Include your own labour if you provide it. For services, enter the cost for one batch or delivery period.","यदि आप अपना श्रम देते हैं तो जोड़ें। सेवा में एक सेविंग या डिलीवरी का बैच भरें।")}</p></div><div class="card sticky" id="productionOut"></div></div>${calcHistoryHost("productCosting")}`;
}

function paintProduction(){
  const el=$("#productionOut");if(!el)return;
  const o=productionCostCalculator(S.production);
  recordCalculatedResult("productCosting", o);
  if(!o.valid){el.innerHTML=`<p class="note neg">${esc(T(o.error,"इकाइयाँ 0 से अधिक भरें।"))}</p>`;return}
  el.innerHTML=`<div class="lab">${T("Total batch cost","कुल बैच लागत")}</div><div class="big">${inr(o.totalBatchCost)}</div><div class="stats" style="margin:16px 0"><div class="stat"><small>${T("Cost per unit","प्रति इकाई लागत")}</small><b>${inr(o.costPerUnit)}</b></div><div class="stat"><small>${T("Fixed costs","स्थायी लागत")}</small><b>${inr(o.fixedCosts)}</b></div><div class="stat"><small>${T("Variable costs","परिवर्तनीय लागत")}</small><b>${inr(o.variableCosts)}</b></div></div>`;
}

function mSelling(){
  const s=S.selling;
  const methodField=sel("sell_method",T("Pricing method","मूल्य पद्धति"),[["markup",T("Markup","मार्कअप")],["margin",T("Target margin","लक्ष्य मार्जिन")]],s.method,'data-fin="selling.method"');
  const percentField=s.method==="margin"
    ?fld("sell_margin",T("Target Margin (%)","लक्ष्य मार्जिन (%)"),s.targetMargin,{type:"number",attr:'data-fin="selling.targetMargin"'})
    :fld("sell_markup",T("Markup (%)","मार्कअप (%)"),s.markup,{type:"number",attr:'data-fin="selling.markup"'});
  return `<div class="two"><div class="card"><h2>${T("Selling price","बिक्री मूल्य")}</h2><p class="muted" style="margin-bottom:14px">${T("Markup is profit divided by cost. Margin is profit divided by selling price.","मार्कअप लाभ ÷ लागत है। मार्जिन लाभ ÷ बिक्री मूल्य है।")}</p>${fld("sell_cost",T("Cost per unit (₹)","प्रति इकाई लागत (₹)"),s.costPerUnit,{type:"number",attr:'data-fin="selling.costPerUnit"'})}${fld("sell_current",T("Current selling price (₹, optional)","मौजूदा बिक्री मूल्य (₹, वैकल्पिक)"),s.currentPrice,{type:"number",attr:'data-fin="selling.currentPrice"'})}${methodField}${percentField}</div><div class="card sticky" id="sellingOut"></div></div>${calcHistoryHost("sellingPrice")}`;
}

function paintSelling(){
  const el=$("#sellingOut");if(!el)return;
  const o=sellingPriceCalculator(S.selling);
  recordCalculatedResult("sellingPrice", o);
  if(!o.valid){el.innerHTML=`<p class="note neg">${esc(T(o.error,o.error))}</p>`;return}
  const marginMode=S.selling.method==="margin";
  const selectedRate=marginMode?o.marginPercent:o.markupPercent;
  const selectedRateLabel=marginMode?T("Target Margin","लक्ष्य मार्जिन"):T("Markup","मार्कअप");
  const otherRateLabel=marginMode?T("Actual markup","वास्तविक मार्कअप"):T("Gross margin","सकल मार्जिन");
  const otherRate=marginMode?o.markupPercent:o.marginPercent;
  const currentPrice=S.selling.currentPrice
    ? `<div class="stat"><small>${T("Current selling price reference","मौजूदा बिक्री मूल्य संदर्भ")}</small><b>${inr(S.selling.currentPrice)}</b></div>`
    : "";
  el.innerHTML=`<div class="lab">${T("Recommended selling price","सुझाया बिक्री मूल्य")}</div><div class="big">${inr(o.sellingPrice)}</div><div class="stats" style="margin:16px 0">${currentPrice}<div class="stat"><small>${T("Profit per unit","प्रति इकाई लाभ")}</small><b>${inr(o.profitPerUnit)}</b></div><div class="stat"><small>${selectedRateLabel}</small><b>${selectedRate.toFixed(1)}%</b></div><div class="stat"><small>${otherRateLabel}</small><b>${otherRate.toFixed(1)}%</b></div></div><p class="note">${T("Calculated from your inputs, not a verified market price.","आपके इनपुट से गणना; सत्यापित बाज़ार मूल्य नहीं।")}</p>`;
}

function mProfitLoss(){
  const s=S.profitLoss;
  return `<div class="two"><div class="card"><h2>${T("Profit and loss","लाभ-हानि")}</h2>${fld("pl_units",T("Units sold","बिक्री इकाइयाँ"),s.unitsSold,{type:"number",attr:'data-fin="profitLoss.unitsSold"'})}${fld("pl_price",T("Selling price per unit (₹)","प्रति इकाई बिक्री मूल्य (₹)"),s.sellingPrice,{type:"number",attr:'data-fin="profitLoss.sellingPrice"'})}${fld("pl_cost",T("Cost per unit (₹)","प्रति इकाई लागत (₹)"),s.costPerUnit,{type:"number",attr:'data-fin="profitLoss.costPerUnit"'})}${[["rent","Monthly rent"],["salaries","Salaries"],["utilities","Utilities"],["marketing","Marketing"],["transport","Transport"],["other","Other operating expenses"]].map(([k,label])=>fld("pl_"+k,T(label+" (₹)",label+" (₹)"),s[k],{type:"number",attr:'data-fin="profitLoss.'+k+'"'})).join("")}</div><div class="card sticky" id="profitOut"></div></div>${calcHistoryHost("profitLoss")}`;
}

function paintProfitLoss(){
  const el=$("#profitOut");if(!el)return;
  const o=profitLossCalculator(S.profitLoss);
  recordCalculatedResult("profitLoss", o);
  el.innerHTML=!o.valid?`<p class="note neg">${esc(T(o.error,o.error))}</p>`:`<div class="stats"><div class="stat"><small>${T("Revenue","राजस्व")}</small><b>${inr(o.revenue)}</b></div><div class="stat"><small>${T("Cost of goods sold","बेची गई वस्तु लागत")}</small><b>${inr(o.variableCosts)}</b></div><div class="stat"><small>${T("Gross profit","सकल लाभ")}</small><b>${inr(o.grossProfit)}</b></div><div class="stat"><small>${T("Operating expenses","परिचालन खर्च")}</small><b>${inr(o.operatingExpenses)}</b></div><div class="stat"><small>${T("Operating profit","परिचालन लाभ")}</small><b class="${o.loss?'neg':'pos'}">${inr(o.operatingProfit)}</b></div><div class="stat"><small>${T("Profit margin","लाभ मार्जिन")}</small><b>${o.profitMargin==null?"—":o.profitMargin.toFixed(1)+"%"}</b></div></div><p class="note">${T("Revenue is sales value. Gross profit is revenue minus direct cost. Operating profit is after operating expenses. Not audited accounts or tax advice.","राजस्व बिक्री का मूल्य है। सकल लाभ राजस्व माइनस प्रत्यक्ष लागत है। परिचालन लाभ परिचालन खर्च के बाद है। यह ऑडिटेड हिसाब या कर सलाह नहीं है।")}</p>`;
}

function mUnitEconomics(){
  const s=S.ue;
  return `<div class="two"><div class="card"><h2>${T("Unit Economics","प्रति इकाई अर्थशास्त्र")}</h2><p class="muted" style="margin-bottom:14px">${T("Estimate contribution, break-even and operating result from your own figures. Sales are not guaranteed.","अपने आँकड़ों से योगदान, ब्रेक-ईवन और परिचालन नतीजे का अनुमान लगाएँ। बिक्री की गारंटी नहीं है।")}</p>${fld("ue_price",T("Selling price per unit (₹)","प्रति इकाई बिक्री मूल्य (₹)"),s.price,{type:"number",attr:'data-ue="price"'})}${fld("ue_vc",T("Variable cost per unit (₹)","प्रति इकाई परिवर्तनीय लागत (₹)"),s.vc,{type:"number",attr:'data-ue="vc"'})}${fld("ue_fixed",T("Fixed costs per month (₹)","मासिक स्थायी खर्च (₹)"),s.fixed,{type:"number",attr:'data-ue="fixed"'})}${fld("ue_units",T("Expected units sold per month","महीने में अपेक्षित बिक्री इकाइयाँ"),s.units,{type:"number",attr:'data-ue="units"'})}${fld("ue_cac",T("Customer acquisition cost (₹, optional)","ग्राहक पाने की लागत (₹, वैकल्पिक)"),s.cac,{type:"number",attr:'data-ue="cac"'})}${fld("ue_units_per_customer",T("Units purchased per customer (for CAC)","प्रति ग्राहक खरीदी गई इकाइयाँ (CAC के लिए)"),s.unitsPerCustomer,{type:"number",attr:'data-ue="unitsPerCustomer"'})}</div><div class="card sticky" id="ueOut"></div></div>${calcHistoryHost("unitEconomics")}`;
}

function paintUE(){
  const el=$("#ueOut");if(!el)return;
  const o=unitEconomics(S.ue);
  recordCalculatedResult("unitEconomics",o);
  if(!o.ok){
    el.innerHTML=`<p class="note neg">${esc(T(o.error,o.error))}</p>`;
    return;
  }
  const cacDetails=o.cacProvided
    ?`<div class="stat"><small>${T("Customer acquisition cost","ग्राहक पाने की लागत")}</small><b>${inr(o.cac)}</b></div><div class="stat"><small>${T("Acquisition cost per unit","प्रति इकाई ग्राहक पाने की लागत")}</small><b>${inr(o.cacPerUnit)}</b></div><div class="stat"><small>${T("Contribution per unit after CAC","CAC के बाद प्रति इकाई योगदान")}</small><b>${inr(o.profitAfterCac)}</b></div>${o.beQAfterCac==null?"":`<div class="stat"><small>${T("Break-even units including CAC","CAC सहित ब्रेक-ईवन इकाइयाँ")}</small><b>${o.beQAfterCac}</b></div>`}`
    :"";
  el.innerHTML=`<div class="stats"><div class="stat"><small>${T("Contribution per unit","प्रति इकाई योगदान")}</small><b>${inr(o.cm)}</b></div><div class="stat"><small>${T("Contribution margin","योगदान मार्जिन")}</small><b>${o.margin.toFixed(1)}%</b></div><div class="stat"><small>${T("Break-even units","ब्रेक-ईवन इकाइयाँ")}</small><b>${o.beQ==null?"—":o.beQ}</b></div><div class="stat"><small>${T("Break-even revenue","ब्रेक-ईवन राजस्व")}</small><b>${o.beR==null?"—":inr(o.beR)}</b></div><div class="stat"><small>${T("Revenue at expected sales","अपेक्षित बिक्री पर राजस्व")}</small><b>${inr(o.rev)}</b></div><div class="stat"><small>${T("Estimated operating profit","अनुमानित परिचालन लाभ")}</small><b class="${o.profit<0?'neg':'pos'}">${inr(o.profit)}</b></div>${cacDetails}</div><p class="note">${T("Calculated from your inputs. Actual results depend on sales and costs; this is not a forecast or guarantee.","आपके इनपुट से गणना। वास्तविक नतीजे बिक्री और लागत पर निर्भर हैं; यह पूर्वानुमान या गारंटी नहीं है।")}</p>`;
}

function mPrice(){
  const c=S.calc;
  return `<div class="two"><div class="card"><h2>${T("Cost one batch","एक बैच की लागत")}</h2>${c.example?`<p class="note" style="margin-bottom:14px">${T("These are example numbers. Replace them with your own.","ये उदाहरण के आँकड़े हैं। इन्हें अपने आँकड़ों से बदलें।")}</p>`:""}
   <div class="row">${fld("c_name",T("Product","प्रोडक्ट"),c.name,{attr:'data-calc="name"'})}${fld("c_units",T("Units this batch makes","इस बैच में कितनी इकाइयाँ"),c.units,{type:"number",attr:'data-calc="units"'})}</div>
   <div class="lab" style="margin-bottom:6px">${T("Materials (name and cost ₹)","कच्चा माल (नाम और लागत ₹)")}</div>
   ${c.rows.map((r,i)=>`<div class="rowx"><input class="inp" aria-label="${T("Material","कच्चा माल")}" value="${esc(r.n)}" data-row="${i}" data-k="n"><input class="inp" aria-label="${T("Cost","लागत")}" type="number" inputmode="decimal" min="0" value="${esc(r.c)}" data-row="${i}" data-k="c"><button class="x" type="button" data-a="rowdel" data-v="${i}" aria-label="${T("Remove","हटाएँ")}">✕</button></div>`).join("")}
   <button class="btn sm alt" type="button" data-a="rowadd">+ ${T("Add material","माल जोड़ें")}</button>
   <div class="row" style="margin-top:16px">${fld("c_labour",T("Labour (₹)","मज़दूरी (₹)"),c.labour,{type:"number",attr:'data-calc="labour"'})}${fld("c_over",T("Fuel, packing, other (₹)","ईंधन, पैकिंग, अन्य (₹)"),c.over,{type:"number",attr:'data-calc="over"'})}</div>
   <div class="f"><label for="c_margin">${T("Profit you want on the price","कीमत पर मनचाहा मुनाफ़ा")}: <b id="mgv">${esc(c.margin)}%</b></label><input class="slider" id="c_margin" type="range" min="0" max="80" step="1" value="${esc(c.margin)}" data-calc="margin"></div>
   ${fld("c_fixed",T("Fixed costs per month (₹, optional)","मासिक स्थायी ख़र्च (₹, वैकल्पिक)"),c.fixed,{type:"number",attr:'data-calc="fixed"'})}</div>
   <div class="card sticky" id="calcOut"></div></div>`}
function paintCalc(){
  const el=$("#calcOut");if(!el)return;const o=calcOut();
  if(!o.has){el.innerHTML=empty(T("Add your material costs to see a safe selling price.","सुरक्षित बिक्री मूल्य देखने के लिए कच्चे माल की लागत भरें।"));return}
  const price=Math.ceil(o.price);
  el.innerHTML=`<div class="lab">${T("Suggested price per unit","प्रति इकाई सुझाया मूल्य")}</div><div class="big">${inr(price)}</div><p class="muted" style="font-size:13px">${T(`Exact ${inr(o.price)}, rounded up`,`सही ${inr(o.price)}, ऊपर गोल किया`)}</p>
   <div class="stats" style="margin:16px 0"><div class="stat"><small>${T("Cost per unit","प्रति इकाई लागत")}</small><b>${inr(o.uc)}</b></div><div class="stat"><small>${T("Profit per unit","प्रति इकाई मुनाफ़ा")}</small><b class="pos">${inr(price-o.uc)}</b></div><div class="stat"><small>${T("Batch cost","बैच लागत")}</small><b>${inr(o.batch)}</b></div>${o.be?`<div class="stat"><small>${T("Break-even units / month","ब्रेक-ईवन इकाइयाँ / माह")}</small><b>${o.be}</b></div>`:""}</div>
   <p class="note">${T("Price = cost per unit ÷ (1 − margin). Calculated from your numbers.","कीमत = प्रति इकाई लागत ÷ (1 − मार्जिन)। आपके आँकड़ों से गणना।")} ${badge("yours")}</p>
   <div class="acts"><button class="btn" type="button" data-a="toshop">${T("Add to my shop","दुकान में जोड़ें")}</button></div>`}
function mBreakEven(){
  const s=S.breakeven;
  return `<div class="two"><div class="card"><h2>${T("Break-even","ब्रेक-ईवन")}</h2>${fld("be_fixed",T("Fixed startup or monthly costs (₹)","स्थायी शुरुआती या मासिक लागत (₹)"),s.fixedCosts,{type:"number",attr:'data-fin="breakeven.fixedCosts"'})}${fld("be_price",T("Selling price per unit (₹)","प्रति इकाई बिक्री मूल्य (₹)"),s.sellingPrice,{type:"number",attr:'data-fin="breakeven.sellingPrice"'})}${fld("be_vc",T("Variable cost per unit (₹)","प्रति इकाई परिवर्तनीय लागत (₹)"),s.variableCost,{type:"number",attr:'data-fin="breakeven.variableCost"'})}</div><div class="card sticky" id="breakEvenOut"></div></div>${calcHistoryHost("breakEven")}`;
}

function paintBreakEven(){
  const el=$("#breakEvenOut");if(!el)return;
  const o=breakEvenCalculator(S.breakeven);
  recordCalculatedResult("breakEven", o);
  el.innerHTML=!o.valid?`<p class="note neg">${esc(T(o.error,o.error))}</p>`:`<div class="stats"><div class="stat"><small>${T("Contribution per unit","प्रति इकाई योगदान")}</small><b>${inr(o.contributionPerUnit)}</b></div><div class="stat"><small>${T("Contribution margin","योगदान मार्जिन")}</small><b>${o.contributionMargin.toFixed(1)}%</b></div><div class="stat"><small>${T("Break-even units","ब्रेक-ईवन इकाइयाँ")}</small><b>${o.breakEvenUnits}</b></div><div class="stat"><small>${T("Break-even revenue","ब्रेक-ईवन राजस्व")}</small><b>${inr(o.breakEvenRevenue)}</b></div></div><p class="note">${T("The result depends on your entered assumptions and does not guarantee sales. Distinguish startup-investment recovery from monthly operating break-even.","नतीजा आपके भरे हुए अनुमान पर निर्भर है और बिक्री की गारंटी नहीं देता। शुरुआती निवेश वसूली को मासिक परिचालन ब्रेक-ईवन से अलग रखें।")}</p>`;
}

function mCashFlow(){
  const s=S.cashFlow;
  const ins=[["openingCash","Opening cash"],["salesReceipts","Sales receipts"],["otherIncome","Other income"],["ownerInvestment","Owner investment"],["loansReceived","Loans or funding"]];
  const outs=[["rawMaterials","Raw materials"],["labour","Labour"],["rent","Rent"],["utilities","Utilities"],["marketing","Marketing"],["transport","Transportation"],["loanRepayments","Loan repayments"],["otherExpenses","Other expenses"]];
  const monthIns=[["salesReceipts","Sales receipts"],["otherIncome","Other income"],["ownerInvestment","Owner investment"],["loansReceived","Loans or funding"]];
  const monthOuts=[["rawMaterials","Raw materials"],["labour","Labour"],["rent","Rent"],["utilities","Utilities"],["marketing","Marketing"],["transport","Transportation"],["loanRepayments","Loan repayments"],["otherExpenses","Other expenses"]];
  const months=Array.isArray(s.months)?s.months:[];
  const monthCards=months.map((month,index)=>`<div class="card flat"><div class="rw" style="justify-content:space-between"><h3>${T("Projection month","अनुमानित महीना")} ${index+2}</h3><button class="x" type="button" data-a="cashmonthdel" data-v="${index}">${T("Remove","हटाएँ")}</button></div>${fld("cf_month_"+index,T("Month label","महीने का नाम"),month.month||`Month ${index+2}`,{attr:'data-fin="cashFlow.months.'+index+'.month"'})}<h4>${T("Cash inflows","नकद आया")}</h4>${monthIns.map(([key,label])=>fld("cf_m"+index+"_"+key,T(label+" (₹)",label+" (₹)"),month.inflows?.[key],{type:"number",attr:'data-fin="cashFlow.months.'+index+'.inflows.'+key+'"'})).join("")}<h4>${T("Cash outflows","नकद गया")}</h4>${monthOuts.map(([key,label])=>fld("cf_m"+index+"_"+key,T(label+" (₹)",label+" (₹)"),month.outflows?.[key],{type:"number",attr:'data-fin="cashFlow.months.'+index+'.outflows.'+key+'"'})).join("")}</div>`).join("");
  return `<div class="two"><div class="card"><h2>${T("Monthly cash flow","मासिक नकद प्रवाह")}</h2><h3>${T("Cash inflows","नकद आया")}</h3>${ins.map(([k,label])=>fld("cf_"+k,T(label+" (₹)",label+" (₹)"),s[k],{type:"number",attr:'data-fin="cashFlow.'+k+'"'})).join("")}<h3 style="margin-top:12px">${T("Cash outflows","नकद गया")}</h3>${outs.map(([k,label])=>fld("cf_"+k,T(label+" (₹)",label+" (₹)"),s[k],{type:"number",attr:'data-fin="cashFlow.'+k+'"'})).join("")}<div class="sec">${T("Multi-month projection","बहु-महीने का अनुमान")}</div><p class="muted">${T("The monthly figures above are Month 1. Add later months to carry closing cash forward.","ऊपर के मासिक आँकड़े पहला महीना हैं। अंतिम नकद आगे ले जाने के लिए अगले महीने जोड़ें।")}</p>${monthCards}<button class="btn alt" type="button" data-a="cashmonthadd">${T("Add projection month","अनुमानित महीना जोड़ें")}</button></div><div class="card sticky" id="cashFlowOut"></div></div>${calcHistoryHost("cashFlow")}`;
}

function paintCashFlow(){
  const el=$("#cashFlowOut");if(!el)return;
  const o=cashFlowCalculator(S.cashFlow);
  recordCalculatedResult("cashFlow", o);
  if(!o.valid){
    el.innerHTML=`<p class="note neg">${esc(T(o.error,o.error))}</p>`;
    return;
  }
  const projection=o.projection||[];
  const projectionHTML=projection.length>1?`<h3 style="margin-top:16px">${T("Month-by-month projection","महीने-दर-महीने अनुमान")}</h3><div style="overflow:auto"><table><thead><tr><th>${T("Month","महीना")}</th><th>${T("Opening cash","शुरुआती नकद")}</th><th>${T("Net flow","शुद्ध प्रवाह")}</th><th>${T("Closing cash","अंतिम नकद")}</th></tr></thead><tbody>${projection.map(month=>`<tr><td>${esc(month.month)}</td><td class="n">${inr(month.openingCash)}</td><td class="n ${month.netCashFlow<0?"neg":"pos"}">${inr(month.netCashFlow)}</td><td class="n ${month.closingCash<0?"neg":"pos"}">${inr(month.closingCash)}</td></tr>`).join("")}</tbody></table></div><p class="note">${T("Projection closing cash","अनुमानित अंतिम नकद")}: ${inr(projection[projection.length-1].closingCash)}. ${T("Negative rows indicate a cash deficit in that month.","ऋणात्मक पंक्ति उस महीने का नकद घाटा दिखाती है।")}</p>`:"";
  el.innerHTML=`<div class="stats"><div class="stat"><small>${T("Opening cash","उद्घाटन नकद")}</small><b>${inr(o.openingCash)}</b></div><div class="stat"><small>${T("Cash inflows","नकद आया")}</small><b>${inr(o.totalInflows)}</b></div><div class="stat"><small>${T("Cash outflows","नकद गया")}</small><b>${inr(o.totalOutflows)}</b></div><div class="stat"><small>${T("Net cash flow","शुद्ध नकद प्रवाह")}</small><b class="${o.netCashFlow<0?'neg':'pos'}">${inr(o.netCashFlow)}</b></div><div class="stat"><small>${T("Closing cash","अंतिम नकद")}</small><b class="${o.deficit?'neg':'pos'}">${inr(o.closingCash)}</b></div></div>${o.deficit?`<p class="note neg">${T("Cash deficit: actual closing cash is negative.","नकद घाटा: अंतिम नकद ऋणात्मक है।")}</p>`:`<p class="note">${T("This is actual cash movement, not accounting profit.","यह लेखांकन लाभ नहीं, वास्तविक नकद आंदोलन है।")}</p>`}${projectionHTML}`;
}

function mCash(){
  const t=cashTotals(),bal=t.in-t.out,today_=today(),cats=CATS_L.map(c=>[c[0],L([c[1],c[2]])]);
  const rows=[...S.ledger].sort((a,b)=>b.date.localeCompare(a.date)).slice(0,60);
  return `<div class="stats" style="margin-bottom:20px"><div class="card stat"><small>${T("Money in","आया")}</small><b class="pos">${inr(t.in)}</b></div><div class="card stat"><small>${T("Money out","गया")}</small><b>${inr(t.out)}</b></div><div class="card stat"><small>${T("Balance","शेष")}</small><b class="${bal<0?"neg":""}">${inr(bal)}</b></div>${t.rec?`<div class="card stat"><small>${T("To receive","मिलना बाकी")}</small><b>${inr(t.rec)}</b></div>`:""}${t.pay?`<div class="card stat"><small>${T("To pay","देना बाकी")}</small><b>${inr(t.pay)}</b></div>`:""}</div>
   <div class="two"><div class="card"><h2>${T("Add an entry","एंट्री जोड़ें")}</h2>
   <div class="row">${sel("c_type",T("Type","प्रकार"),[["in",T("Money in","आया")],["out",T("Money out","गया")]],"in")}${fld("c_amt",T("Amount (₹)","राशि (₹)"),"",{type:"number"})}</div>
   ${fld("c_desc",T("What for","किसलिए"),"",{ph:T("e.g. 12 jars to Sunita","जैसे सुनीता को 12 जार")})}
   <div class="row">${sel("c_cat",T("Category","श्रेणी"),cats,"Sales")}${fld("c_date",T("Date","तारीख़"),today_,{type:"date"})}</div>
   <div class="chk" style="margin:4px 0 14px"><input type="checkbox" id="c_paid" checked><label for="c_paid">${T("Already paid or received","भुगतान हो चुका")}</label></div>
   <button class="btn" type="button" data-a="cashadd">${T("Add entry","एंट्री जोड़ें")}</button></div>
   <div class="card"><h2>${T("Last 6 months","पिछले 6 महीने")}</h2>${S.ledger.length?chartSVG()+`<p class="muted" style="font-size:12px"><span style="color:var(--teal)">■</span> ${T("in","आया")} &nbsp; <span style="color:var(--accent)">■</span> ${T("out","गया")}</p>`:empty(T("Your chart appears after the first entry.","पहली एंट्री के बाद चार्ट दिखेगा।"))}</div></div>
   <div class="sec">${T("Entries","एंट्रियाँ")}</div>
   ${rows.length?`<div class="card">${rows.map(e=>`<div class="lrow"><span class="muted">${esc(e.date)}</span><span>${esc(e.desc||"—")} <span class="tag">${esc(e.cat)}</span>${paid(e)?"":` <span class="tag">${e.type==="in"?T("to receive","मिलना बाकी"):T("to pay","देना बाकी")}</span>`}</span><b class="${e.type==="in"?"pos":""}">${e.type==="in"?"+":"−"}${inr(e.amt)}</b><span>${paid(e)?"":`<button class="x" type="button" data-a="cashpaid" data-v="${e.id}">${T("Mark paid","भुगतान हुआ")}</button>`}<button class="x" type="button" data-a="cashdel" data-v="${e.id}" aria-label="${T("Delete","हटाएँ")}">✕</button></span></div>`).join("")}<div class="acts"><button class="btn sm alt" type="button" data-a="cashcsv">${T("Download CSV","CSV डाउनलोड")}</button></div></div>`:empty(T("No entries yet.","अभी कोई एंट्री नहीं।"))}`}
function mScenarios(){
  const s=S.scenarios;
  const names=["conservative","expected","optimistic"];
  const cards=names.map(name=>`<div class="card"><h3>${T(name[0].toUpper?name[0].toUpper()+name.slice(1):name,name[0].toUpper?name[0].toUpper()+name.slice(1):name)}</h3>${[["units","Sales volume"],["price","Selling price (₹)"],["costPerUnit","Variable cost (₹)"],["fixedCosts","Operating expenses (₹)"]].map(([k,label])=>fld("sc_"+name+"_"+k,T(label,label),s[name][k],{type:"number",attr:'data-fin="scenarios.'+name+'.'+k+'"'})).join("")}</div>`).join("");
  return `<div class="card" style="margin-bottom:20px"><h2>${T("Scenario comparison","परिदृश्य तुलना")}</h2><p class="muted">${T("These are editable assumptions, not guaranteed forecasts.","ये संपादन योग्य अनुमान हैं, गारंटीकृत पूर्वानुमान नहीं।")}</p></div><div class="two" style="grid-template-columns:repeat(3,minmax(0,1fr))">${cards}</div><div class="card" id="scenarioOut" style="margin-top:20px"></div>${calcHistoryHost("scenarios")}`;
}

function paintScenarios(){
  const el=$("#scenarioOut");if(!el)return;
  const o=scenarioCalculator(S.scenarios);
  recordCalculatedResult("scenarios",o);
  if(!o.valid){
    el.innerHTML=`<p class="note neg">${esc(T(o.error,"हर परिदृश्य के लिए वैध, शून्य या उससे बड़े मान भरें।"))}</p>`;
    return;
  }
  const rows=o.scenarios.map(result=>{
    return `<tr><th>${esc(T(result.scenario[0].toUpperCase()+result.scenario.slice(1),result.scenario))}</th><td class="n">${inr(result.revenue)}</td><td class="n">${inr(result.contribution)}</td><td class="n ${result.profit<0?'neg':''}">${inr(result.profit)}</td><td class="n">${result.breakEvenUnits==null?"—":result.breakEvenUnits}</td></tr>`;
  }).join("");
  el.innerHTML=`<table><thead><tr><th>${T("Scenario","परिदृश्य")}</th><th>${T("Revenue","राजस्व")}</th><th>${T("Contribution","योगदान")}</th><th>${T("Operating profit","परिचालन लाभ")}</th><th>${T("Break-even units","ब्रेक-ईवन इकाइयाँ")}</th></tr></thead><tbody>${rows}</tbody></table><p class="muted" style="margin-top:10px;font-size:13px">${T("Optimistic projections are possibilities, not guarantees.","आशावादी अनुमान संभावना हैं, गारंटी नहीं।")}</p>`;
}

function mMarket(){
  const context=S.marketContext||{};
  const marketUnit=context.unit||"kg";
  const items=[...new Set(S.prices.map(p=>p.item.toLowerCase()))];
  return guestNote()+sharedShopNote()+`<div class="two"><div class="card"><h2>${T("Compare supplier quotes and mandi records","सप्लायर के भाव और मंडी रिकॉर्ड की तुलना करें")}</h2><p class="muted" style="margin-bottom:14px">${T("Enter quotes you received, or search the local AGMARKNET dataset for historical wholesale mandi records. Results are dated references, not live prices or supplier quotations.","मिले हुए सप्लायर भाव लिखें या स्थानीय AGMARKNET डेटासेट में पुराने थोक मंडी रिकॉर्ड खोजें। नतीजे तारीख़ वाले संदर्भ हैं, लाइव भाव या सप्लायर कोटेशन नहीं।")}</p>
   ${fld("m_item",T("Item","सामान"),context.item||"",{ph:T("e.g. mustard oil","जैसे सरसों का तेल"),attr:'data-market="item"'})}<div class="row">${fld("m_price",T("Price (₹)","भाव (₹)"),"",{type:"number"})}${fld("m_unit",T("Per","प्रति"),marketUnit,{attr:'data-market="unit"'})}</div>
   <div class="row">${fld("m_state",T("State (optional AGMARKNET filter)","राज्य (वैकल्पिक AGMARKNET फ़िल्टर)"),context.state||"",{attr:'data-market="state"'})}${fld("m_district",T("District (optional AGMARKNET filter)","ज़िला (वैकल्पिक AGMARKNET फ़िल्टर)"),context.district||"",{attr:'data-market="district"'})}</div>
   ${fld("m_src",T("Who quoted it","किसने बताया"),"",{ph:T("e.g. Ramesh Traders","जैसे रमेश ट्रेडर्स")})}
   <div class="acts"><button class="btn" type="button" data-a="priceadd">${T("Add supplier quote","सप्लायर का भाव जोड़ें")}</button><button class="btn alt" id="lookBtn" type="button" data-a="lookup">${T("Search AGMARKNET","AGMARKNET में खोजें")}</button></div></div>
   <div class="stack">${items.length?items.map(it=>{const rows=S.prices.filter(p=>p.item.toLowerCase()===it),min=Math.min(...rows.map(r=>r.price));
     return `<div class="card"><h3>${esc(rows[0].item)}</h3><table><tbody>${rows.map(r=>`<tr><td>${r.price===min&&rows.length>1?`<b class="pos">${inr(r.price)}</b>`:inr(r.price)}/${esc(r.unit)}</td><td>${r.source==="quote"?badge("quote"):badge("sourced")} ${r.source==="AGMARKNET"?`AGMARKNET · ${esc(r.note||"")}`:esc(r.who||"")}${(r.links||[]).filter(l=>govUrl(l.url)||/^https:/.test(l.url)).slice(0,2).map(l=>` <a href="${esc(l.url)}" target="_blank" rel="noopener noreferrer">${T("source","स्रोत")}</a>`).join("")}</td><td class="n"><button class="x" type="button" data-a="pricedel" data-v="${r.id}" aria-label="${T("Delete","हटाएँ")}">✕</button></td></tr>`).join("")}</tbody></table>${rows.length>1?`<p class="muted" style="font-size:13px;margin-top:8px">${T("Lowest highlighted. Ask about delivery cost too.","सबसे कम हाइलाइट है। डिलीवरी का ख़र्च भी पूछें।")}</p>`:""}</div>`}).join(""):empty(T("Your price book is empty. Add three quotes for the material you buy most.","प्राइस बुक ख़ाली है। जो माल सबसे ज़्यादा ख़रीदती हैं उसके तीन भाव जोड़ें।"))}</div></div>`}

/* ---------- Sell ---------- */
function vSell(){return ph("sell",null,TABS.sell)+guestNote()+sharedShopNote()+({products:sProducts,orders:sOrders,store:sStore}[tab]||sProducts)()}
function sProducts(){
  return `<div class="acts" style="margin:0 0 16px"><button class="btn" type="button" data-a="prodedit" data-v="">+ ${T("Add product","प्रोडक्ट जोड़ें")}</button></div>`+(S.products.length?`<div class="prods">${S.products.map((p,i)=>{const m=p.price>0?(p.price-p.cost)/p.price*100:0;
    return `<div class="prod"><span class="cv">${coverSVG(i*3+2,70)}</span><div class="pb"><h3>${esc(p.name)}</h3><span class="muted">${esc(p.cat)}</span><div class="rw" style="justify-content:space-between"><b>${inr(p.price)}</b><span class="muted">${T("cost","लागत")} ${inr(p.cost)} · ${m.toFixed(0)}%</span></div>
    <div class="rw"><button class="ic" type="button" data-a="stock" data-v="${p.id}" data-d="-1" aria-label="−">−</button><span class="${p.stock<=3?"low":""}" style="min-width:90px;text-align:center">${p.stock} ${esc(p.unit||"")} ${p.stock<=3?T("· low","· कम"):""}</span><button class="ic" type="button" data-a="stock" data-v="${p.id}" data-d="1" aria-label="+">+</button></div>
    <div class="acts" style="margin-top:6px"><button class="btn sm alt" type="button" data-a="prodedit" data-v="${p.id}">${T("Edit","बदलें")}</button><button class="btn sm alt" type="button" data-a="proddel" data-v="${p.id}">${T("Delete","हटाएँ")}</button></div></div></div>`}).join("")}</div>`:empty(T("No products yet. Add one here, or price a product in Money and add it to your shop.","अभी कोई प्रोडक्ट नहीं। यहाँ जोड़ें, या Money में कीमत निकालकर दुकान में जोड़ें।")))+
   (S.moves.length?`<div class="sec">${T("Recent stock changes","हाल के स्टॉक बदलाव")}</div><div class="card">${S.moves.slice(0,8).map(m=>`<div class="lrow"><span class="muted">${esc(m.date)}</span><span>${esc(m.name)} <span class="muted">${esc(m.reason||"")}</span></span><b class="${m.d>0?"pos":""}">${m.d>0?"+":""}${m.d}</b><span></span></div>`).join("")}</div>`:"")}
function openProduct(id){
  const p=S.products.find(x=>x.id===id)||{name:"",cat:"Food",cost:"",price:"",stock:"",unit:"pcs"};
  openModal(`<h2>${id?T("Edit product","प्रोडक्ट बदलें"):T("New product","नया प्रोडक्ट")}</h2>${fld("pn_name",T("Name","नाम"),p.name)}${sel("pn_cat",T("Category","श्रेणी"),PCATS.map(c=>[c,c]),p.cat)}
   <div class="row">${fld("pn_cost",T("Cost per unit (₹)","प्रति इकाई लागत (₹)"),p.cost,{type:"number"})}${fld("pn_price",T("Selling price (₹)","बिक्री मूल्य (₹)"),p.price,{type:"number"})}</div><div class="row">${fld("pn_stock",T("In stock","स्टॉक में"),p.stock,{type:"number"})}${fld("pn_unit",T("Unit","इकाई"),p.unit||"pcs")}</div>
   <div class="acts"><button class="btn" type="button" data-a="prodsave" data-v="${id||""}">${isGuest()?T("Use in this session","इस सत्र में इस्तेमाल करें"):T("Save","सेव करें")}</button><button class="btn alt" type="button" data-a="ovclose">${T("Cancel","रद्द करें")}</button></div>`)}
function sOrders(){
  const open=S.orders.filter(o=>!["delivered","cancelled"].includes(o.status)),rec=S.orders.filter(o=>o.status!=="cancelled"&&o.pay!=="paid").reduce((a,o)=>a+o.qty*o.price,0);
  if(!S.products.length)return empty(T("Add a product first, then you can record orders.","पहले प्रोडक्ट जोड़ें, फिर ऑर्डर दर्ज कर सकती हैं।"))+`<div class="acts" style="justify-content:center"><button class="btn" type="button" data-a="go" data-v="sell-products">${T("Add a product","प्रोडक्ट जोड़ें")}</button></div>`;
  return `<div class="stats" style="margin-bottom:20px"><div class="card stat"><small>${T("Open orders","खुले ऑर्डर")}</small><b>${open.length}</b></div><div class="card stat"><small>${T("To receive","मिलना बाकी")}</small><b>${inr(rec)}</b></div></div>
  <div class="two"><div class="card"><h2>${T("New order","नया ऑर्डर")}</h2>${sel("o_pid",T("Product","प्रोडक्ट"),S.products.map(p=>[p.id,`${p.name} (${p.stock} ${T("left","बचे")}) ${inr(p.price)}`]),S.products[0].id)}
   <div class="row">${fld("o_qty",T("Quantity","मात्रा"),"1",{type:"number"})}${fld("o_cust",T("Customer","ग्राहक"),"")}</div>${sel("o_pay",T("Payment","भुगतान"),[["unpaid",T("Not paid yet","अभी बाकी")],["paid",T("Paid","हो गया")]],"unpaid")}<button class="btn" type="button" data-a="orderadd">${T("Add order","ऑर्डर जोड़ें")}</button></div>
   <div class="stack">${S.orders.length?[...S.orders].reverse().map(o=>`<div class="card oc"><div class="rw" style="justify-content:space-between"><b>${esc(o.cust)}</b><b>${inr(o.qty*o.price)}</b></div><span class="muted">${o.qty} × ${esc(o.pname)} · ${esc(o.date)}</span>
     <div class="row">${sel("os"+o.id,T("Status","स्थिति"),OST.map(s=>[s,L(OSTL[s])]),o.status,`data-ch="ostatus" data-v="${o.id}"`)}${sel("op"+o.id,T("Payment","भुगतान"),[["unpaid",T("Not paid","बाकी")],["paid",T("Paid","हो गया")]],o.pay,`data-ch="opay" data-v="${o.id}"`)}</div>
     <div><button class="x" type="button" data-a="orderdel" data-v="${o.id}">${T("Delete","हटाएँ")}</button></div></div>`).join(""):empty(T("No orders yet.","अभी कोई ऑर्डर नहीं।"))}</div></div>`}
function catalogue(){
  const s=S.store,nm=S.profile.biz||S.profile.name||"My shop";
  return `*${nm}*\n${s.desc?s.desc+"\n":""}\n`+S.products.map(p=>`• ${p.name} – ${inr(p.price)}/${p.unit||"pc"}${p.stock<=0?" (out of stock)":""}`).join("\n")+`\n\n${s.addr?"📍 "+s.addr+"\n":""}${S.profile.phone?"📞 "+S.profile.phone+"\n":""}${s.email?"✉ "+s.email+"\n":""}`.trimEnd()}
function sStore(){
  const s=S.store;
  return `<div class="two"><div class="card"><h2>${T("Shop details","दुकान की जानकारी")}</h2>${fld("st_desc",T("One line about your shop","दुकान के बारे में एक पंक्ति"),s.desc,{attr:'data-store="desc"'})}${fld("st_phone",T("Phone or WhatsApp","फ़ोन या WhatsApp"),S.profile.phone,{attr:'data-store="phone"'})}${fld("st_email",T("Email","ईमेल"),s.email,{attr:'data-store="email"'})}${fld("st_addr",T("Town or pickup address","शहर या पिकअप पता"),s.addr,{attr:'data-store="addr"'})}</div>
   <div class="shopv"><h2>${esc(S.profile.biz||S.profile.name||T("My shop","मेरी दुकान"))}</h2><p class="muted">${esc(s.desc||"")}</p>${S.products.length?`<div class="g">${S.products.map((p,i)=>`<div class="prod"><span class="cv">${coverSVG(i*3+2,60)}</span><div class="pb"><b>${esc(p.name)}</b><span>${inr(p.price)} / ${esc(p.unit||"pc")}</span>${p.stock<=0?`<span class="low">${T("Out of stock","स्टॉक ख़त्म")}</span>`:""}</div></div>`).join("")}</div>`:empty(T("Add products to fill your shop.","दुकान भरने के लिए प्रोडक्ट जोड़ें।"))}
   <div class="acts"><button class="btn" type="button" data-a="catcopy" ${S.products.length?"":"disabled"}>${T("Copy WhatsApp catalogue","WhatsApp कैटलॉग कॉपी करें")}</button><button class="btn alt" type="button" data-a="catsave" ${S.products.length?"":"disabled"}>${T("Download","डाउनलोड")}</button></div></div></div>`}

/* ---------- Support ---------- */
function vSupport(){return ph("support",null,TABS.support)+({checklist:uCheck,schemes:uSchemes,gst:uGst,udyam:uUdyam,glossary:uFinancialGlossary}[tab]||uCheck)()}
function uCheck(){
  const c=S.cfg,items=complianceItems(c),pr=complianceProgress(),choose=["",T("Choose an option","एक विकल्प चुनें")];
  return guestNote()+`<div class="two"><div class="card"><h2>${T("About your business","आपके कारोबार के बारे में")}</h2><p class="muted" style="margin-bottom:14px">${T("The list changes with your answers. It is a guide, not legal advice.","सूची आपके जवाबों से बदलती है। यह मार्गदर्शन है, क़ानूनी सलाह नहीं।")}</p>
   ${sel("cf_cat",T("What you do","आप क्या करती हैं"),[choose,["food",T("Food","खाद्य")],["agri",T("Agriculture","कृषि")],["handicraft",T("Handicraft","हस्तशिल्प")],["textile",T("Textile or clothing","वस्त्र")],["beauty",T("Beauty","ब्यूटी")],["service",T("Service","सेवा")],["other",T("Other products","अन्य सामान")]],c.cat,'data-cf="cat"')}
   ${sel("cf_prem",T("Work from a shop, office or workshop?","दुकान, दफ़्तर या कार्यशाला से?"),[choose,["no",T("No, from home","नहीं, घर से")],["yes",T("Yes","हाँ")]],c.prem,'data-cf="prem"')}
   ${sel("cf_pack",T("Sell packaged goods?","पैकेज्ड सामान बेचती हैं?"),[choose,["yes",T("Yes","हाँ")],["no",T("No","नहीं")]],c.pack,'data-cf="pack"')}
   ${sel("cf_online",T("Sell online or on a marketplace?","ऑनलाइन या मार्केटप्लेस पर बेचती हैं?"),[choose,["no",T("No","नहीं")],["yes",T("Yes","हाँ")]],c.online,'data-cf="online"')}</div>
   <div class="stack"><div class="card"><div class="rw" style="justify-content:space-between"><b>${T(`${pr.done} of ${pr.total} done`,`${pr.total} में से ${pr.done} पूरे`)}</b></div><div class="gauge" style="margin-top:8px"><i style="width:${Math.round(pr.done/pr.total*100)}%"></i></div></div>
   ${items.map(i=>`<div class="card"><div class="chk"><input type="checkbox" id="k_${i.id}" data-ck="${i.id}" ${S.checks[i.id]?"checked":""}><label for="k_${i.id}">${esc(L(i.n))}</label></div><p class="muted" style="margin:8px 0 0 32px;font-size:14px">${esc(L(i.why))}</p><p style="margin:6px 0 0 32px;font-size:14px"><b>${T("Who","किसके लिए")}:</b> ${esc(L(i.who))}<br><b>${T("Next","अगला")}:</b> ${esc(L(i.next))}${i.link&&govUrl(i.link)?` <a href="${esc(i.link)}" target="_blank" rel="noopener noreferrer">${T("Official site","सरकारी साइट")}</a>`:""}</p></div>`).join("")}</div></div>`}
function uSchemes(){
  return `<div class="two"><div class="card"><h2>${T("Find schemes that may suit you","आपके लिए संभावित योजनाएँ")}</h2>
   ${fld("sc_state",T("State or union territory","राज्य या केंद्र शासित प्रदेश"),"",{ph:T("Enter a state or union territory","राज्य या केंद्र शासित प्रदेश लिखें")})}${fld("sc_sector",T("Sector","क्षेत्र"),"",{ph:T("Enter your business sector","अपने कारोबार का क्षेत्र लिखें")})}${fld("sc_who",T("About you (optional)","आपके बारे में (वैकल्पिक)"),"",{ph:T("e.g. woman founder, SHG member, first business","जैसे महिला उद्यमी, SHG सदस्य, पहला कारोबार")})}
   <button class="btn" id="schGo" type="button" data-a="schemes">${T("Find schemes","योजनाएँ खोजें")}</button><p class="muted" style="font-size:13px;margin-top:10px">${T("Searches the indexed central-government PDFs; confirm current status and eligibility on an official portal.","इंडेक्स किए गए केंद्रीय सरकारी PDF खोजें; मौजूदा स्थिति और पात्रता सरकारी पोर्टल पर जाँचें।")}</p>
   <div id="schOut" style="margin-top:14px">${schemeHTML()}</div></div>
   <div class="card"><h2>${T("Official portals","सरकारी पोर्टल")}</h2><ul class="clean">${PORTALS.filter(p=>govUrl(p[1])).map(p=>`<li><a href="${esc(p[1])}" target="_blank" rel="noopener noreferrer">${esc(p[0])}</a></li>`).join("")}</ul></div></div>`}
/* Government schemes: a short card first, where each fact appears once, and the quoted
   PDF evidence under "View source details". */
const SCHEME_SUPPORT={credit_guarantee:["Credit guarantee","क्रेडिट गारंटी"],subsidy:["Subsidy","सब्सिडी"],grant:["Grant","अनुदान"],loan:["Loan","ऋण"],training:["Training","प्रशिक्षण"],market_access:["Market access","बाज़ार तक पहुँच"],infrastructure_support:["Infrastructure support","बुनियादी ढाँचा सहायता"]};
/* The search reads selected parts of each PDF, so a gap is never called "not in the PDF". */
const schemeNone=()=>T("Not found in the retrieved source text","स्रोत से मिले अंश में नहीं मिला");
const schemeCite=i=>`<span class="sc-cite">(${esc(i.source_document||"")}${i.page_number?`, ${T("PDF page","PDF पृष्ठ")} ${esc(String(i.page_number))}`:""})</span>`;
/* Older results carry plain fields and no page per fact, so none is claimed for them. */
function schemeFacts(s){
  if(s.facts)return s.facts;
  const one=v=>v&&(!Array.isArray(v)||v.length)?[{text:typeof v==="string"?v:Array.isArray(v)?v.join("; "):JSON.stringify(v),source_document:s.sourceDocument}]:[];
  return {supports:[],benefits:one(s.benefits),eligibility:one(s.how),conditions:[],application_process:one(s.process),documented_period:one(s.validity)}}
/* Short points for the card, each still carrying the PDF and page it came from. */
function schemeBrief(f,link){
  const out={o:[],p:[],e:[],a:[]},shown=[];
  const key=x=>String(x).toLowerCase().replace(/[^\p{L}\p{N}]+/gu," ").trim();
  const add=(section,text,item)=>{const k=key(text);if(!k||shown.some(x=>` ${x} `.includes(` ${k} `)))return;shown.push(k);out[section].push({...item,text})};
  const apply=new RegExp("^apply\\s+(?:on|here|at)\\s*:?\\s*https?://\\S+$","i");
  /* Benefits come first because some booklets describe the scheme itself there. */
  for(const [field,section] of [["benefits","p"],["supports","o"],["eligibility","e"],["conditions","p"],["application_process","a"]])for(const item of f[field]||[]){
    const text=String(item.text),ready=Object.hasOwn(SCHEME_BRIEFS,text)?SCHEME_BRIEFS[text]:null;
    if(ready)ready.forEach(([to,en,hi])=>add(to,T(en,hi),item));
    else if(apply.test(text.trim()))add("a",link?T("Apply through the scheme's own portal, linked here.","योजना के अपने पोर्टल से आवेदन करें, लिंक यहाँ है।"):T("Apply through the scheme's own portal. Its address is in the source details.","योजना के अपने पोर्टल से आवेदन करें। पता स्रोत विवरण में है।"),item);
    else{
      /* Whole sentences only, and the reader is told when more remains. */
      const parts=text.split(/(?<=[a-z)%]\.)\s+(?=[A-Z])/);let brief=parts.shift();
      while(parts.length&&brief.length+parts[0].length<220)brief+=` ${parts.shift()}`;
      add(section,brief+(parts.length?` ${T("(more in the source details)","(बाक़ी स्रोत विवरण में)")}`:""),item)}}
  return out}
function schemeStatus(s,f){
  const tags=[s.reasons?.length?["",T("Potentially relevant","संभावित रूप से प्रासंगिक")]:["warn",T("Connection not established","संबंध स्थापित नहीं")]];
  tags.push(s.eligibility==="not_eligible_based_on_documented_conditions"?["end",T("A documented condition may exclude you","दस्तावेज़ की कोई शर्त आपको बाहर कर सकती है")]:["warn",T("Eligibility unverified","पात्रता सत्यापित नहीं")]);
  tags.push(s.endedOn||s.status==="documented_period_ended"?["end",T("Documented period ended","दस्तावेज़ की अवधि समाप्त")]
    :f.documented_period?.length||s.status!=="status_under_review"?["warn",T("Current status not established by the source","मौजूदा स्थिति स्रोत से स्पष्ट नहीं")]
    :["warn",T("Application status under review","आवेदन स्थिति समीक्षाधीन")]);
  return `<div class="sc-tags">${tags.map(([kind,label])=>`<span class="sc-tag ${kind}">${esc(label)}</span>`).join("")}</div>`}
function schemeLink(s,f){
  const safe=u=>/^https:/.test(u||"")&&(govUrl(u)||s.linkChecked);
  const open=(u,label,note)=>`<a class="btn sm alt" href="${esc(u)}" target="_blank" rel="noopener noreferrer">${label} ↗</a>${note?`<span class="sc-cite">${note}</span>`:""}`;
  const printed=T("Printed in the source; not checked by UdyamAI","स्रोत में छपा; UdyamAI ने जाँचा नहीं");
  if(safe(s.applicationUrl))return open(s.applicationUrl,T("Official application link","सरकारी आवेदन लिंक"),"");
  if(!safe(s.url))return "";
  if(s.linkChecked)return open(s.url,T("Official page","सरकारी पेज"),"");
  const applies=(f.application_process||[]).some(i=>/\bapply\b/i.test(i.text)&&i.text.includes(s.url));
  return open(s.url,applies?T("Application portal","आवेदन पोर्टल"):T("Official website","सरकारी वेबसाइट"),printed)}
function schemeCard(s){
  const f=schemeFacts(s),none=`<p class="muted">${schemeNone()}</p>`;
  const sources=(s.sourceRecords||[]).filter(r=>r.source_document);
  const link=schemeLink(s,f),linked=!!link,brief=schemeBrief(f,linked);
  const missing=[!brief.a.length&&T("application steps","आवेदन के चरण"),!s.documents&&T("required documents","ज़रूरी दस्तावेज़"),!linked&&T("official link","सरकारी लिंक")].filter(Boolean);
  const row=(title,body)=>`<div class="sc-row"><h4>${title}</h4><div>${body}</div></div>`;
  /* One citation per run of points from the same page; the PDF is named here unless the card has only one. */
  const single=new Set([...sources,...Object.values(f).flat()].map(x=>x.source_document)).size===1;
  const cite=i=>single&&i.page_number?`<span class="sc-cite">(${T("PDF page","PDF पृष्ठ")} ${esc(String(i.page_number))})</span>`:schemeCite(i);
  const from=i=>`${i?.source_document}|${i?.page_number}`;
  const points=(items,tag="li")=>items.map((i,n)=>`<${tag}>${esc(i.text)}${from(i)===from(items[n+1])?"":` ${cite(i)}`}</${tag}>`).join("");
  const list=items=>items.length?`<ul>${points(items)}</ul>`:none;
  const kinds=[...(s.assistance||[])];
  if(!kinds.includes("credit_guarantee")&&f.benefits?.some(i=>/guarantee cover/i.test(i.text)))kinds.unshift("credit_guarantee");
  /* Questions the card has already answered in its own words are not asked again. */
  const confirm=(s.toConfirm||[]).filter(q=>!/^(Do you meet every condition|Are applications open now|Was this scheme continued)\?/.test(q[0]))
    .map(q=>/still running/.test(q[0])?L(q):L(q).replace(/\?.*$/s,"?"));
  const quotes=(title,items)=>items?.length?`<section><h4>${title}</h4><ul>${items.map(i=>`<li>${esc(i.text)} ${schemeCite(i)}</li>`).join("")}</ul></section>`:"";
  const evidence=quotes(T("Purpose","उद्देश्य"),f.supports)+quotes(T("Support","सहायता"),f.benefits)+quotes(T("Eligibility","पात्रता"),f.eligibility)+quotes(T("Conditions","शर्तें"),f.conditions)+quotes(T("Required documents","ज़रूरी दस्तावेज़"),s.documents?schemeFacts({...s,facts:null,benefits:s.documents}).benefits:[])+quotes(T("Application and validity","आवेदन और वैधता"),[...(f.application_process||[]),...(f.documented_period||[])])
    +(!s.facts&&s.why?`<section><h4>${T("Passage found in the source","स्रोत में मिला अंश")}</h4><p>${esc(s.why)}</p></section>`:"");
  return `<li class="card flat scheme">
   <h3>${esc(s.name)}</h3><p class="muted sc-min">${esc(s.ministry||`${T("Ministry","मंत्रालय")}: ${schemeNone()}`)}</p>
   ${s.endedOn?`<p class="sc-alert"><b>${T(`Documented period ended: ${esc(s.endedOn)}.`,`दस्तावेज़ की अवधि समाप्त: ${esc(s.endedOn)}।`)}</b> ${T("Do not treat this scheme as active unless an official source confirms it.","आधिकारिक पुष्टि के बिना इसे चालू न मानें।")}</p>`:""}
   ${row(T("Overview","परिचय"),brief.o.length?points(brief.o,"p"):none)}
   ${row(T("Potential support","संभावित सहायता"),`${kinds.length?`<div class="sc-tags">${kinds.map(k=>`<span class="sc-tag">${esc(L(SCHEME_SUPPORT[k]||[k,k]))}</span>`).join("")}</div>`:""}${brief.p.length||!kinds.length?list(brief.p):""}`)}
   ${row(T("Eligibility evidence","पात्रता के प्रमाण"),list(brief.e))}
   ${row(T("Application","आवेदन"),`${brief.a.length?`<ul>${points(brief.a)}</ul>`:""}${missing.length?`<p class="muted">${schemeNone()}: ${missing.join(", ")}.</p>`:""}${linked?`<div class="sc-link">${link}</div>`:""}`)}
   ${row(T("Source","स्रोत"),sources.length?sources.map(r=>`<p>${esc(r.source_document)}${r.source_page_numbers?.length?`, ${r.source_page_numbers.length>1?T("PDF pages","PDF पृष्ठ"):T("PDF page","PDF पृष्ठ")} ${esc(r.source_page_numbers.join(", "))}`:""}</p>`).join(""):`<p class="muted">${esc(s.sourceDocument||schemeNone())}</p>`)}
   ${row(T("Verification","सत्यापन"),`${schemeStatus(s,f)}<p>${s.reasons?.length?s.reasons.map(r=>esc(L(r))).join(" "):T("The source does not establish a clear connection to your search.","स्रोत आपकी खोज से स्पष्ट संबंध नहीं दिखाता।")}</p>${confirm.length?`<p><b>${T("Check officially:","आधिकारिक रूप से जाँचें:")}</b> ${confirm.map(esc).join(" ")}</p>`:""}`)}
   ${evidence?`<details><summary>${T("View source details","स्रोत विवरण देखें")}</summary><div class="sc-more"><p class="muted">${T("Exact wording from the PDFs.","PDF के मूल शब्द (अंग्रेज़ी में)।")}</p>${evidence}</div></details>`:""}</li>`}
function schemeHTML(){
  if(!schemeRes)return "";
  if(!schemeRes.items.length)return `<p class="note"><b>${T("Reliable supporting information was not found.","विश्वसनीय सहायक जानकारी नहीं मिली।")}</b><br>${T("I cannot confirm a scheme, eligibility, benefits or application status from the available evidence.","उपलब्ध प्रमाण से मैं योजना, पात्रता, लाभ या आवेदन स्थिति की पुष्टि नहीं कर सकता।")}<br>${T("Check the official portals: ","सरकारी पोर्टल जाँचें: ")}<a href="https://www.myscheme.gov.in/" target="_blank" rel="noopener noreferrer">myScheme</a> · <a href="https://msmesetu.bihar.gov.in/" target="_blank" rel="noopener noreferrer">Bihar MSME SETU</a><br>${T("If you share an official scheme document or details, I can explain it without assuming missing facts.","यदि आप आधिकारिक योजना दस्तावेज़ या विवरण साझा करें, तो मैं बिना अनुमान लगाए जानकारी समझा सकता हूँ।")}</p>`;
  const items=schemeRes.items,ask=[...new Set(items.flatMap(s=>s.missing||[]))].map(x=>({"business stage":T("whether your business is new or already running","कारोबार नया है या पहले से चल रहा है"),"state or city":T("your state","आपका राज्य")})[x]||x);
  return `<h3>${T(`${items.length} ${items.length===1?"scheme":"schemes"} found in the documents`,`दस्तावेज़ों में ${items.length} ${items.length===1?"योजना मिली":"योजनाएँ मिलीं"}`)}</h3><p class="note" style="margin-top:8px">${badge("sourced")} ${T("Summarised from central-government PDFs; state schemes are not included. The implementing office or bank decides eligibility, not UdyamAI. UdyamAI has not confirmed that any scheme is accepting applications.","केंद्रीय सरकारी PDF का सार; राज्य की योजनाएँ शामिल नहीं हैं। पात्रता संबंधित कार्यालय या बैंक तय करता है, UdyamAI नहीं। UdyamAI ने यह पुष्टि नहीं की है कि कोई योजना आवेदन ले रही है।")}</p>${ask.length?`<p class="muted" style="margin-top:8px;font-size:14px">${T("For a closer match, add: ","बेहतर मिलान के लिए जोड़ें: ")}${esc(ask.join(", "))}.</p>`:""}<ul class="clean" style="margin-top:12px">${items.map(schemeCard).join("")}</ul>`}
function uGst(){
  return `<div class="two"><div class="card"><h2>${T("Do I need GST?","क्या मुझे GST चाहिए?")}</h2><p class="muted" style="margin-bottom:14px">${T("Rules depend on what you supply, your state, turnover and how you sell. This gives an educational answer, not a ruling.","नियम आपकी आपूर्ति, राज्य, टर्नओवर और बिक्री के तरीक़े पर निर्भर हैं। यह शैक्षिक जवाब है, फ़ैसला नहीं।")}</p>
   ${fld("g_state",T("State","राज्य"),"",{ph:T("Enter your state","अपना राज्य लिखें")})}${sel("g_type",T("You supply","आप देती हैं"),[["",T("Choose an option","एक विकल्प चुनें")],["goods",T("Goods","सामान")],["services",T("Services","सेवाएँ")],["both",T("Both","दोनों")]],"")}
   ${sel("g_turn",T("Yearly sales","सालाना बिक्री"),[["",T("Choose an option","एक विकल्प चुनें")],["under 20 lakh",T("Under ₹20 lakh","₹20 लाख से कम")],["20 to 40 lakh",T("₹20 to 40 lakh","₹20 से 40 लाख")],["40 lakh to 1.5 crore",T("₹40 lakh to 1.5 crore","₹40 लाख से 1.5 करोड़")],["above 1.5 crore",T("Above ₹1.5 crore","₹1.5 करोड़ से ऊपर")],["not sure",T("Not sure","पता नहीं")]],"")}
   ${sel("g_inter",T("Sell to other states?","दूसरे राज्यों में बेचती हैं?"),[["",T("Choose an option","एक विकल्प चुनें")],["no",T("No","नहीं")],["yes",T("Yes","हाँ")]],"")}${sel("g_online",T("Sell through online platforms?","ऑनलाइन प्लेटफ़ॉर्म से बेचती हैं?"),[["",T("Choose an option","एक विकल्प चुनें")],["no",T("No","नहीं")],["yes",T("Yes","हाँ")]],"")}
   ${sel("g_b2b",T("Your customers are","आपके ग्राहक हैं"),[["",T("Choose an option","एक विकल्प चुनें")],["mostly consumers",T("Mostly consumers","ज़्यादातर आम ग्राहक")],["mostly businesses",T("Mostly businesses","ज़्यादातर कारोबार")],["both",T("Both","दोनों")]],"")}
   <button class="btn" id="gstGo" type="button" data-a="gst">${T("Check","जाँचें")}</button><div id="gstOut" style="margin-top:14px">${gstHTML()}</div></div>
   <div class="card"><h2>${T("GST words explained","GST शब्द सरल भाषा में")}</h2><dl style="margin:0">${GLOSS.map(g=>`<dt style="font-weight:700;margin-top:10px">${esc(g[0])}</dt><dd style="margin:2px 0 0;color:var(--muted)">${esc(S.lang==="hi"?g[2]:g[1])}</dd>`).join("")}</dl></div></div>`}
function uFinancialGlossary(){
  return `<div class="card narrow"><h2>${T("Financial terms in plain language","वित्तीय शब्द सरल भाषा में")}</h2><p class="muted">${T("Definitions follow the calculations used in UdyamAI's calculators. Your results depend on the figures and period you enter.","परिभाषाएँ UdyamAI के कैलकुलेटर में इस्तेमाल गणना के अनुसार हैं। नतीजे आपके भरे हुए आँकड़ों और अवधि पर निर्भर करते हैं।")}</p><dl class="financial-glossary">${FINANCIAL_GLOSSARY.map(term=>`<dt>${esc(S.lang==="hi"?term[1]:term[0])}</dt><dd>${esc(S.lang==="hi"?term[3]:term[2])}</dd>`).join("")}</dl></div>`;
}
function gstHTML(){
  if(!gstRes)return "";const d=gstRes.d;
  return `<div class="card flat"><p>${gstRes.verified?badge("sourced"):badge("estimate")} <span class="muted" style="font-size:13px">${esc(gstRes.at)}</span></p><p style="margin:8px 0">${esc(d.summary)}</p>
   <ul class="clean">${(d.points||[]).map(x=>`<li><b>${esc(x.topic)}</b><br>${esc(x.answer)}${x.conditions?`<br><span class="muted">${esc(x.conditions)}</span>`:""}</li>`).join("")}</ul>
   ${(d.toVerify||[]).length?`<p class="note" style="margin-top:12px"><b>${T("Could not confirm. Check on the GST portal:","पक्का नहीं हो सका। GST पोर्टल पर जाँचें:")}</b><br>${d.toVerify.map(esc).join("<br>")}</p>`:""}
   ${(d.nextSteps||[]).length?`<h3 style="margin-top:12px">${T("Next steps","अगले क़दम")}</h3><ul>${d.nextSteps.map(x=>`<li>${esc(x)}</li>`).join("")}</ul>`:""}
   <p style="margin-top:8px">${gstRes.src.map(s=>`<a href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">${esc(s.title||s.url)}</a>`).join(" · ")||`<a href="https://www.gst.gov.in" target="_blank" rel="noopener noreferrer">gst.gov.in</a>`}</p></div>`}
function uUdyam(){
  const steps=[[T("Keep ready","तैयार रखें"),T("Aadhaar of the owner (linked to a mobile number), PAN and bank account details. The portal shows exactly what it needs.","मालिक का आधार (मोबाइल से जुड़ा), PAN और बैंक खाते का विवरण। पोर्टल बताता है कि क्या चाहिए।")],
   [T("Open the official portal","सरकारी पोर्टल खोलें"),T("Go to udyamregistration.gov.in yourself. Registration is free. Do not pay agents.","udyamregistration.gov.in पर ख़ुद जाएँ। रजिस्ट्रेशन मुफ़्त है। एजेंट को पैसे न दें।")],
   [T("Fill in your details","विवरण भरें"),T("Name, business type, activity, address, bank and investment details, as asked.","नाम, कारोबार का प्रकार, गतिविधि, पता, बैंक और निवेश विवरण, जैसा माँगा जाए।")],
   [T("Verify and submit","जाँचें और जमा करें"),T("Verify with the OTP sent to your own phone. Never share an OTP with anyone. Save the certificate you receive.","अपने फ़ोन पर आए OTP से सत्यापन करें। OTP किसी को न बताएँ। मिला प्रमाणपत्र सुरक्षित रखें।")]];
  return `<div class="two"><div class="card"><h2>${T("Udyam Registration, step by step","उद्यम रजिस्ट्रेशन, क़दम दर क़दम")}</h2><ol style="padding-left:20px;display:flex;flex-direction:column;gap:12px">${steps.map(s=>`<li><b>${s[0]}</b><br>${s[1]}</li>`).join("")}</ol><div class="acts"><a class="btn" href="https://udyamregistration.gov.in" target="_blank" rel="noopener noreferrer" style="text-decoration:none">${T("Open the official portal","सरकारी पोर्टल खोलें")}</a></div></div>
   <div class="card"><h2>${T("Why register?","क्यों रजिस्टर करें?")}</h2><ul><li>${T("An official MSME identity many lenders and schemes ask for.","कई ऋणदाता और योजनाएँ जो MSME पहचान माँगती हैं।")}</li><li>${T("Needed for some government buying programmes.","कुछ सरकारी ख़रीद कार्यक्रमों के लिए ज़रूरी।")}</li><li>${T("It is voluntary. Check whether it helps your plans.","यह स्वैच्छिक है। देखें कि आपकी योजनाओं में काम आएगा या नहीं।")}</li></ul><label class="chk" style="margin-top:14px"><input type="checkbox" data-ck="r2" ${S.checks.r2?"checked":""}><span>${T("I have registered","मैंने रजिस्टर कर लिया")}</span></label></div></div>`}

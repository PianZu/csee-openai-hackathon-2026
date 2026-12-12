// Agnes planner UI: a calm home with one question, then a thread of records. Every answer of Agnes is a record with
// "What happened", the steps that led to it; each step opens on the right with what it read and what it found.
// It talks to the same calls as the final test (POST /message, POST /approve, POST /reset) and reads GET /ui/state,
// a read-only view of the session. It decides nothing.

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const eur = (v, sign = false) => {
  if (v == null || Number.isNaN(v)) return "–";
  const s = Math.round(Math.abs(v)).toLocaleString("en-US");
  return (v < 0 ? "−" : sign && v > 0 ? "+" : "") + "€" + s;
};
const int = (v, sign = false) => (v < 0 ? "−" : sign && v > 0 ? "+" : "") + Math.abs(Math.round(v)).toLocaleString("en-US");
const secs = (s) => (s == null ? "" : s < 10 ? s.toFixed(1) + " s" : Math.round(s) + " s");
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
// Agnes's mark: a matte sphere, deep blue at the top, a soft white band and cyan below. It drifts slowly (.sl in
// app.css). Gradients and the fluid filter are defined once in index.html.
const SPHERE = `<svg viewBox="0 0 100 100" focusable="false">
  <circle cx="50" cy="50" r="48" fill="#b4dcf7"/>
  <g clip-path="url(#sph-clip)">
    <g class="sl">
      <rect x="-15" y="-15" width="130" height="130" fill="url(#sph-a)"/>
      <g filter="url(#sph-fluid)">
        <ellipse cx="50" cy="10" rx="58" ry="22" fill="#0f58e0" opacity=".8"/>
        <ellipse cx="96" cy="40" rx="12" ry="30" fill="#1b5fe8" opacity=".75"/>
        <ellipse cx="50" cy="56" rx="54" ry="6" fill="#f4fbff"/>
        <ellipse cx="56" cy="67" rx="48" ry="7" fill="#18ccf4" opacity=".9"/>
        <ellipse cx="28" cy="86" rx="28" ry="10" fill="#e6f3ff" opacity=".85"/>
        <ellipse cx="80" cy="88" rx="22" ry="10" fill="#7f9ff0" opacity=".7"/>
      </g>
    </g>
  </g>
  <circle cx="50" cy="50" r="48" fill="url(#sph-shade)"/>
</svg>`;
const MARK = (size = "") => `<span class="sphere ${size}" aria-hidden="true">${SPHERE}</span>`;

// Demo prompts: the planner's own words from the example cases.
const TRIES = [
  { kind: "Stock rule", say: "Keep 30 days of safety stock for all drinks." },
  { kind: "Rule from a PDF", say: "Attached is our new purchasing policy. Apply the stock rules from it.", files: ["purchasing_policy_2027.pdf"] },
  { kind: "Rule from an email thread", say: "Please apply what Brenkhof wrote about their production break.", files: ["brenkhof_thread.eml"] },
  { kind: "Capacity for some weeks", say: "We renovate the Hamburg warehouse in weeks 7 to 10. In these weeks, only 40% of its capacity is available." },
  { kind: "Missing data", say: "Keep 45 days of safety stock for products from Thailand, and 20 days for all others." },
  { kind: "Impossible rule", say: "Keep 90 days of safety stock for every product." },
];

// The rule kinds of app/rules/schema.py.
const TYPE_NAMES = {
  min_stock: "Minimum stock", max_stock_on_arrival: "Maximum stock", order_limit: "Order limit", sum_limit: "Total limit",
  order_size_min: "Order minimum", line_multiple: "Order multiple", lost_sales_max: "Lost sales limit",
  stock_value_max: "Stock value limit", warehouse_stock_min: "Warehouse stock minimum", total_cost_max: "Cost limit", extra_cost: "Extra cost", lane_add: "New supplier lane",
  price_change: "Price change", lead_time_change: "Lead time change", moq_change: "Minimum order change",
  demand_change: "Demand change", capacity_change: "Capacity change", data_fact: "Data correction",
};
// The cost parts of the final test's checker (tests/checker.py).
const PART_NAMES = {
  purchase: "Purchases", order: "Order costs", storage: "Storage", shortage: "Lost sales",
  remaining_stock_value: "Value of stock left at the end", penalties: "Rule penalties",
};
const LOG_SOURCE = "planner log: ";
const REPLY_SOURCE = "supplier reply: ";  // app/agent.py REPLY_SOURCE
const KIND = {
  proposal: { label: "Proposal", pill: "pill--accent" },
  question: { label: "Question", pill: "pill--warn" },
  data_gap: { label: "Missing data", pill: "pill--warn" },
  decline: { label: "Declined", pill: "pill--err" },
  approved: { label: "Approved", pill: "pill--ok" },
  discarded: { label: "Not applied", pill: "" },
  rejected: { label: "Rejected", pill: "" },
};

const I = (p) => `<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">${p}</svg>`;
const ICON = {
  db: I('<ellipse cx="8" cy="3.8" rx="5" ry="1.8"/><path d="M3 3.8v8.4c0 1 2.2 1.8 5 1.8s5-.8 5-1.8V3.8M3 8c0 1 2.2 1.8 5 1.8S13 9 13 8"/>'),
  think: I('<path d="M3 3.5h10v7H7l-3 2.5v-2.5H3z"/><path d="M6 7h.01M8 7h.01M10 7h.01" stroke-width="2"/>'),
  write: I('<path d="M4 2h5.5L12 4.5V14H4z"/><path d="M6 7h4M6 9.5h4M6 12h2"/>'),
  doc: I('<path d="M4 2h5.5L12 4.5V14H4z"/><path d="M9.5 2v2.5H12"/>'),
  cal: I('<rect x="2.5" y="3.5" width="11" height="10" rx="1.5"/><path d="M2.5 6.5h11M5.5 2v3M10.5 2v3"/>'),
  link: I('<path d="M6.5 9.5 9.5 6.5M7 4.5l1-1a2.5 2.5 0 0 1 3.5 3.5l-1 1M9 11.5l-1 1A2.5 2.5 0 0 1 4.5 9l1-1"/>'),
  shield: I('<path d="M8 2 13 4v4c0 3-2.2 5-5 6-2.8-1-5-3-5-6V4z"/><path d="m6 8 1.5 1.5L10.2 7"/>'),
  grid: I('<rect x="2.5" y="2.5" width="4.5" height="4.5" rx="1"/><rect x="9" y="2.5" width="4.5" height="4.5" rx="1"/><rect x="2.5" y="9" width="4.5" height="4.5" rx="1"/><rect x="9" y="9" width="4.5" height="4.5" rx="1"/>'),
  user: I('<circle cx="7" cy="5.5" r="2.5"/><path d="M2.5 13.5c.6-2.4 2.3-3.5 4.5-3.5 1 0 1.9.2 2.6.7M10.5 12l1.3 1.3 2.4-2.6"/>'),
  q: I('<path d="M6 6a2 2 0 1 1 2.8 1.8c-.5.3-.8.7-.8 1.2V10"/><circle cx="8" cy="12.5" r=".6" fill="currentColor"/>'),
  stop: I('<circle cx="8" cy="8" r="6"/><path d="m4 12 8-8"/>'),
  cpu: I('<rect x="4" y="4" width="8" height="8" rx="1.5"/><path d="M6 1.5v2.5M10 1.5v2.5M6 12v2.5M10 12v2.5M1.5 6H4M1.5 10H4M12 6h2.5M12 10h2.5"/>'),
  info: I('<circle cx="8" cy="8" r="6"/><path d="M8 7.2v3.6M8 5.2h.01"/>'),
  steps: I('<circle cx="4" cy="4" r="1.5"/><circle cx="4" cy="12" r="1.5"/><path d="M4 5.5v5M7.5 4h6M7.5 12h6M7.5 8h4"/>'),
  check: I('<path d="M3 3.5h10v9H3z"/><path d="m5.5 8 1.8 1.8L10.5 6.5"/>'),
  log: I('<path d="M2.5 13.5h11"/><path d="M4 11V8M7 11V5M10 11V7M13 11V3.5"/>'),
  news: I('<path d="M3 3.5h8v9H4a1 1 0 0 1-1-1z"/><path d="M11 6h2v5.5a1 1 0 0 1-2 0zM5 6h4M5 8.5h4M5 11h2"/>'),
  mail: I('<rect x="2" y="3.5" width="12" height="9" rx="1.5"/><path d="m2.5 4.5 5.5 4 5.5-4"/>'),
  back: I('<path d="M12.5 8h-9M7 4.5 3.5 8 7 11.5"/>'),
};
// Where a call came from, when it was not typed in the chat: a habit from the planner log or a supplier reply.
const ORIGIN = {
  finding: { icon: ICON.log, label: "From the planner log", first: "Taking the habit from the planner log" },
  supplier_reply: { icon: ICON.mail, label: "From a supplier reply", first: "Taking the constraint from the supplier's reply" },
};

let S = null;          // the state on screen: the last /ui/state, or an earlier chat kept in the browser
let LIVE = null;       // the last /ui/state
let VIEW = null;       // id of the earlier chat on screen, null for the current one
let sending = null;    // text of a POST /message in flight
let files = [];        // attachments for the next message: {name, content_base64, size}
let modal = null;      // {type: "run", run, sel, follow, seen} | {type: "file", run, name} | {type: "rules"} | {type: "rule", id}
let stepsNow = [];     // the steps on screen in the modal

// ---------------------------------------------------------------- data
async function api(path, body) {
  const options = body === undefined ? { cache: "no-store" } :
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), cache: "no-store" };
  const response = await fetch(path, options);
  if (!response.ok) throw new Error(`${path}: ${response.status}`);
  return response.json();
}
async function refresh() {
  try {
    LIVE = await api("/ui/state");
    if (!VIEW) S = LIVE;  // an earlier chat stays on screen until you go back
    render();
  } catch (error) {
    console.error(error);
  }
}
let poller = null;
function poll(fast) {
  clearInterval(poller);
  poller = setInterval(refresh, fast ? 700 : 5000);
}

const nameOf = (table, id) => S.workspace.names[table]?.[id] ?? `#${id}`;
const fileUrl = (run, name) => `/ui/file/${run}/${encodeURIComponent(name)}`;
const replyOf = (id) => S.log.find((m) => m.role === "agnes" && m.run == id);
function outcomeOf(id) {
  const m = replyOf(id);
  if (!m) return null;
  if (m.type !== "proposal") return m.type;
  if (S.pending?.run_id == id) return "proposal";
  return S.approved_runs.includes(+id) ? "approved" : "discarded";
}
// The run whose proposal brought a rule in, so its files and its record can be opened from the rule.
function runOfRule(id) {
  const hit = Object.entries(S.proposals).find(([, p]) => p.new.some((r) => r.id === id));
  return hit ? S.runs[hit[0]] : null;
}
function sourceText(r) {
  if (r.source?.startsWith(LOG_SOURCE)) return "From the planner log";
  if (r.source?.startsWith(REPLY_SOURCE)) return "From a supplier reply";
  if (r.source === "file") return "From an attached file";
  return "From a message";
}
const habitOf = (id) => (S.discoveries?.discoveries || []).find((d) => d.id === id);
function allRules() {
  return [...S.live.rules, ...Object.values(S.proposals).flatMap((p) => [...p.new, ...p.removed])];
}

// ---------------------------------------------------------------- render
function render() {
  const n = S.live.rules.length;
  $("#rules-label").textContent = `What Agnes keeps in mind: ${n ? plural(n, "rule") : "no rules yet"}`;
  $("#rules-count").textContent = String(n);
  $("#rules-count").hidden = !n;
  // the memory menu next to the paper clip: the active rules, each opens its entry
  $("#memory-menu").innerHTML = `<p class="menu-head">What Agnes keeps in mind</p>` + (n
    ? S.live.rules.map((r) => `<button type="button" role="menuitem" data-rule="${esc(r.id)}"><span class="pill">${esc(r.id)}</span><span class="mem-text">${esc(r.description)}</span></button>`).join("")
    : `<p class="menu-empty">No rules</p>`);
  const d = LIVE.discoveries;
  $("#habits-btn").hidden = !d?.available;
  if (d?.available) {
    const open = d.discoveries.filter((x) => x.status === "new" && x.affects_plan).length;
    $("#habits-label").textContent = `Habits from the planner log${open ? `, ${open} new` : ""}`;
    badge("habits", open);
  }
  renderSignalsButton();
  if (S.ready && !SIG.loaded && !SIG.loading && !S.busy && !sending) loadSignals();
  document.body.classList.toggle("home", !S.log.length && !sending && !S.busy);
  document.body.classList.toggle("viewing", !!VIEW);
  renderSide();
  renderThread();
  if (modal) renderModal();
  $("#send").disabled = !!sending || S.busy;
}

function setHtml(el, html) {
  if (el.dataset.html === html) return false;
  el.dataset.html = html;
  el.innerHTML = html;
  return true;
}

// ---------------------------------------------------------------- morph
// The page is rendered as HTML strings, but a record must not be rebuilt on every poll: that restarts every
// animation and makes finished records pop up at once. morph() patches the live DOM towards the new HTML instead.
// Elements with data-k keep their identity (a step stays the same element from "queued" to "now" to "done", so
// its colours transition); elements that are really new fade and slide in, one after the other.
const EASE = "cubic-bezier(.2, .7, .2, 1)";
const ENTERS = ".tl, .step-list, .rec, .rec-head, .rules";
const keyOf = (n) => (n.nodeType === 1 ? n.getAttribute("data-k") : null);
const sameKind = (a, b) => a.nodeType === b.nodeType && a.nodeName === b.nodeName && keyOf(a) === keyOf(b);

function morph(el, html) {
  if (el.dataset.html === html) return false;
  el.dataset.html = html;
  const t = document.createElement("template");
  t.innerHTML = html;
  const entering = [];
  patchKids(el, t.content, entering);
  entering.slice(0, 12).forEach((n, i) => {
    if (n.parentElement?.matches(".rec") && !n.matches(".rec-head")) {
      // A new block of a record (the answer, its numbers, its buttons) grows open instead of pushing in at once.
      const h = n.getBoundingClientRect().height;
      const gap = parseFloat(getComputedStyle(n.parentElement).rowGap) || 0;
      n.style.overflow = "clip";
      n.animate([{ height: "0px", marginTop: -gap + "px", opacity: 0 }, { height: h + "px", marginTop: "0px", opacity: 1 }],
        { duration: 560, easing: EASE, delay: 120 + i * 90, fill: "backwards" })
        .finished.then(() => { n.style.overflow = ""; }, () => {});
    } else {
      n.animate([{ opacity: 0, transform: "translateY(8px)" }, { opacity: 1, transform: "none" }],
        { duration: 420, easing: EASE, delay: i * 70, fill: "backwards" });
    }
  });
  return true;
}
function patchNode(a, b, entering) {
  if (a.nodeType !== 1) { if (a.nodeValue !== b.nodeValue) a.nodeValue = b.nodeValue; return; }
  for (const { name } of [...a.attributes]) if (!b.hasAttribute(name)) a.removeAttribute(name);
  for (const { name, value } of b.attributes) if (a.getAttribute(name) !== value) a.setAttribute(name, value);
  patchKids(a, b, entering);
}
function patchKids(a, b, entering) {
  const keyed = new Map();
  for (const n of a.childNodes) { const k = keyOf(n); if (k) keyed.set(k, n); }
  const want = [...b.childNodes];
  want.forEach((nb, i) => {
    const k = keyOf(nb);
    let na = k ? keyed.get(k) : a.childNodes[i];
    if (na && !sameKind(na, nb)) na = null;
    if (na) patchNode(na, nb, entering);
    else {
      na = document.importNode(nb, true);
      if (na.nodeType === 1 && a.nodeType === 1 && a.matches(ENTERS)) entering.push(na);
    }
    if (a.childNodes[i] !== na) a.insertBefore(na, a.childNodes[i] || null);
  });
  while (a.childNodes.length > want.length) a.lastChild.remove();
}

// Keep the newest message in view while it grows, if the reader is at the bottom.
function stickToBottom(ms) {
  const chat = $("#chat");
  const until = performance.now() + ms;
  chat.style.scrollBehavior = "auto";
  const step = () => {
    chat.scrollTop = chat.scrollHeight;
    if (performance.now() < until) requestAnimationFrame(step);
    else chat.style.scrollBehavior = "";
  };
  requestAnimationFrame(step);
}

// The thread is keyed: a message keeps its element for its whole life. "Agnes is working" turns into the answer in
// place: the steps run through while it works; when it is done they fold away and the answer grows in.
function renderThread() {
  const thread = $("#thread");
  const chat = $("#chat");
  const atBottom = chat.scrollHeight - chat.scrollTop - chat.clientHeight < 120;
  const items = threadItems();
  const existing = new Map($$(":scope > .item", thread).map((el) => [el.dataset.key, el]));
  const used = new Set();
  let prev = null, changed = false;
  for (const item of items) {
    let el = existing.get(item.key);
    if (!el && item.alias && existing.has(item.alias) && !used.has(existing.get(item.alias))) {
      el = existing.get(item.alias);
      el.dataset.key = item.key;
    }
    if (!el) {
      el = document.createElement("div");
      el.className = "item fresh";
      el.dataset.key = item.key;
      el.innerHTML = item.html;
      el.dataset.html = item.html;
      changed = true;
    } else {
      if (morph(el, item.html)) changed = true;
    }
    used.add(el);
    const want = prev ? prev.nextSibling : thread.firstChild;
    if (want !== el) thread.insertBefore(el, want);
    prev = el;
  }
  existing.forEach((el) => { if (!used.has(el)) el.remove(); });
  if (changed && atBottom) stickToBottom(900);
}

function threadItems() {
  const items = [];
  for (const [i, m] of S.log.entries()) {
    if (m.role === "planner" && m.type) {
      items.push({ key: "e" + i, html: `<div class="event"><span class="dot" style="--c:${m.type === "approved" ? "var(--ok)" : "var(--ink-3)"}"></span>${esc(m.text)}${m.type === "approved" ? " · now live" : " · the live plan did not change"}</div>` });
    } else if (m.role === "planner") {
      items.push({ key: "p" + m.run, alias: "sending", html: youMsg(m.text, m.files, m.run, m.kind) });
    } else {
      // Same key as the working record of this run: the record turns into the answer instead of being replaced.
      items.push({ key: "a" + m.run, alias: "a-sending", html: agnesMsg(m) });
    }
  }
  const run = S.busy ? S.run : null;
  if (sending && !run) {
    items.push({ key: "sending", html: youMsg(sending.text, sending.files.map((f) => f.name), null, sending.origin) });
    items.push({ key: "a-sending", html: workingMsg(null) });
  } else if (run && !replyOf(run.id)) {
    items.push({ key: "a" + run.id, alias: "a-sending", html: workingMsg(run) });
  }
  if (!items.length) items.push({ key: "hello", html: hello() });
  return items;
}

function hello() {
  return `<div class="hello">
    ${MARK("lg")}
    <h1>What should Agnes keep in mind?</h1>
  </div>`;
}

function triesHtml() {
  return TRIES.map((t, i) => `<button class="try" type="button" data-try="${i}">${t.files ? ICON.doc : ""}${esc(t.kind)}</button>`).join("")
    + `<button class="try" type="button" data-open-habits>${ICON.log}Habits from the planner log</button>`
    + `<button class="try" type="button" data-open-signals>${ICON.news}News and supplier replies</button>`;
}

function fileChip(name, run, removable) {
  const attrs = run ? `data-file="${esc(name)}" data-run="${run}"` : "";
  return `<span class="file-chip" ${attrs} ${run ? 'role="button" tabindex="0"' : ""}>${ICON.doc}${esc(name)}${removable != null ? `<button type="button" class="x" data-rm="${removable}" aria-label="Remove ${esc(name)}">×</button>` : ""}</span>`;
}

function youMsg(text, names, run, kind) {
  const f = (names || []).map((n) => fileChip(n, run)).join("");
  const o = ORIGIN[kind];
  const from = o ? `<div class="from-log">${o.icon}${o.label}</div>` : "";
  return `<div class="msg msg--you">${from}${f ? `<div class="files">${f}</div>` : ""}${text ? `<div class="bubble">${esc(text)}</div>` : ""}</div>`;
}

const clock = (t) => new Date(t * 1000).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });

// The steps fold: open while Agnes works, folded under "What happened" once the answer is there.
const openRuns = new Set();
const openTexts = new Set();  // answers shown in full after "Show more"
function timeline(run, steps, open = true) {
  return `<div class="tl-wrap${open ? " open" : ""}" data-k="tlwrap"${open ? "" : " inert"}><div class="tl-in"><ol class="tl" data-k="tl">${steps.map((s) => `<li class="step ${s.state}${s.final ? " final" : ""}" data-k="${s.key}">
    <button class="tl-row" type="button" ${run && s.detail ? `data-open-run="${run.id}" data-at="${s.key}"` : "disabled"}>
      <span class="ic">${s.icon}</span>
      <span class="tl-main"><span class="tl-name">${esc(s.name)}${s.detail ? '<svg class="chev" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="m6 4 4 4-4 4"/></svg>' : ""}</span>
        <span class="tl-res">${esc(s.res || "")}</span></span>
      <span class="tl-time">${s.state === "now" && !s.final ? '<span class="loadbar"></span>' : s.time ? secs(s.time) : ""}</span>
    </button></li>`).join("")}</ol></div></div>`;
}

// The cost of a proposal at a glance: the change in big, its share as a small chip, the new plan cost below.
// Order lines and the cost parts are in the full record.
function costSum(c, pct) {
  const flat = Math.abs(pct) < 0.05;
  const tone = flat ? "" : pct > 0 ? " up" : " down";
  return `<div class="sum" data-k="sum">
    <div class="sum-top"><b>${eur(c.cost_delta, true)}</b><span class="sum-pct${tone}">${flat ? "No change" : `${pct > 0 ? "+" : "−"}${Math.abs(pct).toFixed(1)} %`}</span></div>
    <span class="sum-sub">Plan cost ${eur(c.cost_after)}</span></div>`;
}

function agnesMsg(m) {
  const outcome = outcomeOf(m.run);
  const run = S.runs[m.run];
  const p = S.proposals[m.run];
  const k = KIND[outcome] || KIND[m.type] || KIND.proposal;
  const steps = run ? runSteps(run, outcome) : [];
  const count = steps.filter((s) => !s.final).length;
  // Lean card: the answer (short, "Show more" for the rest), one line of numbers while it waits for approval, the
  // rules as data, and the buttons. The pill already says the outcome, so no box repeats it.
  let body = "";
  if (m.type === "proposal" && p) {
    const c = p.compare;
    const pct = c.cost_before ? (c.cost_delta / c.cost_before) * 100 : 0;
    const rules = [...p.new, ...p.removed];
    // The rules and the cost have their own lines on the card; the text keeps the rest (evidence, notes, questions).
    const shown = m.text.split("\n").filter((l) => l.trim() && !/^(I understood the following|New rule R|Remove rule R|Total cost:|Cost parts:|Lost sales:)/.test(l));
    if (p.unchanged_orders_reason) shown.unshift(p.unchanged_orders_reason);
    const text = shown.join("\n") || "I understood the following. Approve to activate it.";
    const long = text.length > 170;
    const more = openTexts.has(String(m.run));
    body = `<div class="answer" data-k="text"><p class="agnes-text${long && !more ? " clamp" : ""}">${esc(text)}</p>${long ? `<button class="more" type="button" data-more="${m.run}">${more ? "Show less" : "Show more"}</button>` : ""}</div>
      ${outcome === "proposal" ? costSum(c, pct) : ""}
      <ul class="rules" data-k="rules">${rules.map((r) => `<li><button type="button" data-rule="${esc(r.id)}"><span class="rid">${esc(r.id)}</span><span>${esc(r.description)}</span>${p.removed.includes(r) ? '<span class="pill pill--err">Removed</span>' : `<span class="rtype">${TYPE_NAMES[r.type] || esc(r.type)}</span>`}</button></li>`).join("")}</ul>`;
  } else {
    body = `<p class="agnes-text" data-k="text">${esc(m.text)}</p>`;
  }
  const info = {
    question: "Agnes asks instead of guessing. The live plan did not change.",
    data_gap: "Agnes reports what the data lacks. The live plan did not change.",
    decline: "Agnes did not add this rule. The live plan did not change.",
  }[outcome] || "";
  const actions = outcome === "proposal" ? `<div class="rec-actions" data-k="actions"><button class="btn btn--primary" type="button" data-action="approve">Approve and go live</button><button class="btn" type="button" data-action="discard">Discard</button><span class="hold">Live plan stays at ${eur(S.live.summary.cost)} until you approve</span></div>` : "";
  return `<article class="rec rec--${outcome}">
    <header class="rec-head" data-k="head">${MARK("sm")}<b>Agnes</b><span class="pill ${k.pill}">${k.label}</span>
      <span class="rec-meta">${clock(m.at)}</span></header>
    ${body}
    ${info ? `<p class="info" data-k="info">${ICON.info}${info}</p>` : ""}
    ${run ? `<div class="wh" data-k="wh"><button class="wh-toggle" type="button" data-toggle-run="${m.run}" aria-expanded="${openRuns.has(String(m.run))}">
        <svg class="chev" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="m6 4 4 4-4 4"/></svg>
        <span>What happened</span><span class="wh-meta">${plural(count, "step")} · ${secs(m.seconds)}</span></button>
      <button class="link" type="button" data-open-run="${m.run}">Open the full record<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M3.5 8h9M9 4.5 12.5 8 9 11.5"/></svg></button></div>
    ${timeline(run, steps, openRuns.has(String(m.run)))}` : ""}
    ${actions}
  </article>`;
}

// While Agnes works, its steps come in live: morph() keeps the rows on screen and slides only new ones in.
function workingMsg(run) {
  const steps = run ? runSteps(run, null) : [];
  const done = steps.filter((s) => !s.final).length;
  const o = ORIGIN[sending?.origin];
  const first = o ? { icon: o.icon, name: o.first } : { icon: ICON.think, name: "Reading your message" };
  const rows = steps.length ? steps : [{ key: "x", ...first, state: "now", res: S.ready ? "Sending it to Agnes" : "Agnes is still solving the basic plan" }];
  return `<article class="rec rec--working">
    <header class="rec-head" data-k="head"><span class="spin" aria-hidden="true"></span><b class="shimmer">Agnes is working</b>
      <span class="rec-meta">${run ? `${plural(done, "step")} · ${secs(S.now - run.started)}` : ""}</span></header>
    <div class="wh" data-k="wh"><span>What happens</span>${run ? `<button class="link" type="button" data-open-run="${run.id}">Open the full record<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M3.5 8h9M9 4.5 12.5 8 9 11.5"/></svg></button>` : ""}</div>
    ${timeline(run, rows)}
  </article>`;
}

function proposalCard(p, outcome) {
  const c = p.compare;
  const rules = [...p.new, ...p.removed];
  const pct = c.cost_before ? (c.cost_delta / c.cost_before) * 100 : 0;
  const state = {
    proposal: `<button class="btn btn--primary" type="button" data-action="approve">Approve and go live</button>
      <button class="btn" type="button" data-action="discard">Discard</button><span class="grow"></span>
      <span class="prop-state">Live plan stays at ${eur(c.cost_before)} until you approve</span>`,
    approved: `<span class="prop-state"><span class="dot dot--ok"></span>Approved · this plan went live</span>`,
    discarded: `<span class="prop-state"><span class="dot"></span>Not applied · the live plan did not change</span>`,
  }[outcome] || "";
  return `<div class="card prop">
    <ul class="prop-rules">${rules.map((r) => `<li><span class="pill">${esc(r.id)} · ${TYPE_NAMES[r.type] || esc(r.type)}</span><button type="button" class="linkish" data-rule="${esc(r.id)}" style="text-decoration:none;text-align:left">${esc(r.description)}</button>${p.removed.includes(r) ? '<span class="pill pill--err">Removed</span>' : ""}</li>`).join("")}</ul>
    <div class="prop-nums"><span class="big">${eur(c.cost_delta, true)}</span>
      <span>${Math.abs(pct) < 0.05 ? "no change in cost" : `${pct > 0 ? "+" : "−"}${Math.abs(pct).toFixed(1)} %`} · ${eur(c.cost_before)} → ${eur(c.cost_after)}</span>
      <span>${int(c.lines.after)} order lines, was ${int(c.lines.before)}</span></div>
    <div class="prop-actions">${state}</div>
  </div>`;
}

// ---------------------------------------------------------------- the steps of one message
// Each step the service went through is one row: reading the files, the model's reading and its check, matching to
// the data, the conflict check and the solve. app/agent.py reports them while it works (app/ui.py records them).
function runSteps(run, outcome) {
  const steps = [];
  if (!run) return steps;
  const dur = (e) => (e.ended ?? S.now) - e.started;
  const p = S.proposals[run.id];
  const at = (n) => (run.steps || []).findIndex((s) => s.key === n);
  for (const [n, s] of (run.steps || []).entries()) {
    const r = s.result || {};
    const live = !s.ended;
    const key = "s" + n;
    const base = { key, time: dur(s) };
    if (s.key === "read") {
      if (!(r.documents || []).length && !(r.failed || []).length) continue;  // a plain message: nothing to show
      const docs = r.documents || [];
      steps.push({ ...base, icon: ICON.doc, state: live ? "now" : r.failed?.length ? "stop" : "done", name: "Read the attached files",
        res: live ? "Reading…" : r.failed?.length ? "Could not read " + r.failed.join(", ") : `${plural(docs.length, "file")} · ${int(docs.reduce((a, d) => a + d.characters, 0))} characters`,
        detail: () => dReadFiles(s, run) });
    } else if (s.key === "finding") {
      steps.push({ ...base, icon: ICON.log, state: "done", name: "Took the habit from the planner log",
        res: r.evidence ? `${r.evidence.support} for, ${r.evidence.against} against` : "", time: 0, detail: () => dFinding(s) });
    } else if (s.key === "reply") {
      const c = candidateOf(run.finding);
      steps.push({ ...base, icon: ICON.mail, state: "done", name: "Took the constraint from the supplier's reply",
        res: c?.supplier || "No model: the rule entries come from the read reply", time: 0, detail: () => dReplyStep(s, run) });
    } else if (s.key === "understand") {
      const k = (r.rules || []).length + (r.remove || []).length;
      const name = live ? "Reading your message" : r.error ? "Model call failed" : "Read the rule";
      const res = live ? "Working…" : r.error ? r.error : r.outcome === "rules" ? (k === 1 ? "1 rule entry" : `${k} rule entries`) : (KIND[r.outcome]?.label || (r.outcome === "nothing" ? "No rule found" : r.outcome));
      steps.push({ ...base, icon: ICON.write, state: live ? "now" : r.error ? "stop" : r.outcome === "rules" ? "done" : "note", name, res, detail: () => dUnderstand(s) });
    } else if (s.key === "verify") {
      const bad = (r.second_findings ?? r.findings ?? []).length;
      const fixed = r.second && !bad;
      steps.push({ ...base, icon: ICON.check, state: live ? "now" : bad ? "note" : "done", name: "Checked the reading against your words",
        res: live ? "Checking…" : fixed ? "Read again, now it matches" : bad ? plural(bad, "doubt") : "Matches your words", detail: () => dVerify(s) });
    } else if (s.key === "match") {
      const issues = (r.issues || []).length, notes = (r.notes || []).length;
      const scopes = Object.values(r.scopes || {});
      steps.push({ ...base, icon: ICON.link, state: live ? "now" : r.error || issues ? "note" : notes ? "note" : "done", name: "Matched the rule to the data",
        res: live ? "Working…" : r.error ? "Needs a value" : issues ? plural(issues, "open point") : scopes.map(scopeSummary).join(" · ") + (notes ? " · " + plural(notes, "data note") : ""),
        detail: () => dMatch(s, p) });
    } else if (s.key === "conflicts") {
      steps.push({ ...base, icon: ICON.shield, state: live ? "now" : r.conflict ? (r.kind === "decline" ? "stop" : "note") : "done",
        name: "Checked conflicts and capacity", res: live ? "Checking…" : r.conflict ? (r.kind === "decline" ? "Impossible" : "Conflict found") : `No conflict with ${plural(Math.max(0, (r.checked || []).length - (p?.new.length || 1)), "active rule")}`,
        detail: () => dConflicts(s) });
    } else if (s.key === "solve") {
      steps.push({ ...base, icon: ICON.grid, state: live ? "now" : r.ok ? "done" : "stop", name: "Solved the whole plan",
        res: live ? "Solving…" : r.ok ? `Cheapest plan ${eur(r.cost)}` : "No plan that passes the check", time: r.seconds ?? dur(s), detail: () => dSolve(s, p) });
    } else if (s.key === "diagnose") {
      steps.push({ ...base, icon: ICON.cpu, state: live ? "now" : r.kind === "decline" ? "stop" : "note", name: "Looked for the rules that block",
        res: live ? "Solving without one rule at a time…" : r.kind === "decline" ? "Impossible on its own" : "Conflict with active rules", detail: () => dDiagnose(s) });
    }
  }
  if (run.ended) {
    const final = {
      proposal: [ICON.user, "now", "Waiting for your approval", "The live plan does not change before you approve"],
      approved: [ICON.user, "done", "Approved by you", "This plan is live"],
      discarded: [ICON.user, "done", "Not applied", "Discarded or replaced by a newer message"],
      question: [ICON.q, "note", "Asked you before changing anything", "The live plan did not change"],
      data_gap: [ICON.q, "note", "Reported missing data", "The live plan did not change"],
      decline: [ICON.stop, "stop", "Declined the rule", "The live plan did not change"],
    }[outcome];
    if (final) steps.push({ key: "final", icon: final[0], state: final[1], name: final[2], res: final[3], final: true, detail: () => dFinal(run, outcome, p) });
  } else {
    const have = new Set((run.steps || []).map((s) => s.key));
    if (!have.has("match")) steps.push({ key: "qmatch", icon: ICON.link, state: "queued", name: "Match the rule to the data", res: "Next, no model", final: true });
    if (!have.has("conflicts")) steps.push({ key: "qconflicts", icon: ICON.shield, state: "queued", name: "Check conflicts and capacity", res: "Next, with numbers", final: true });
    if (!have.has("solve")) steps.push({ key: "qsolve", icon: ICON.grid, state: "queued", name: "Solve the whole plan", res: "Next, with CP-SAT", final: true });
  }
  return steps;
}

// ---------------------------------------------------------------- modal
let lastFocus = null;
function openModal(next) {
  if (!modal) lastFocus = document.activeElement;
  modal = next;
  $("#modal").hidden = false;
  $("#m-body").dataset.html = "";
  $("#m-body").innerHTML = "";
  $("#m-body").dataset.kind = "";
  renderModal();
  $(".modal-box").focus();  // focus the sheet itself: Tab reaches the close button, and no ring shows on open
}
function closeModal() {
  modal = null;
  $("#modal").hidden = true;
  lastFocus?.focus?.();
}

function renderModal() {
  const body = $("#m-body");
  const box = $(".modal-box");
  if (modal.type === "run") {
    const run = S.runs[modal.run];
    if (!run) return closeModal();
    const outcome = outcomeOf(modal.run);
    stepsNow = runSteps(run, outcome);
    if (modal.follow) {
      const live = [...stepsNow].reverse().find((s) => s.state === "now" && !s.final);
      modal.sel = (run.ended ? stepsNow.find((s) => s.key === "final") : live || [...stepsNow].reverse().find((s) => s.detail))?.key || stepsNow[0]?.key;
    }
    const count = stepsNow.filter((s) => !s.final).length;
    $("#m-title").textContent = run.text || (run.files || []).join(", ") || "Your message";
    $("#m-sub").innerHTML = `${run.ended ? "" : '<span class="shimmer">Working · </span>'}${plural(count, "step")} · ${secs((run.ended ?? S.now) - run.started)} · ${esc(S.model)}`;
    box.classList.remove("small");
    if (body.dataset.kind !== "run") {
      body.dataset.kind = "run";
      body.className = "modal-body";
      body.innerHTML = `<div class="steps"><ol class="step-list" id="m-steps" role="tablist" aria-orientation="vertical"></ol><div class="sources" id="m-sources"></div></div><div class="detail" id="m-detail" role="tabpanel"></div>`;
      modal.detailKey = "";
    }
    morph($("#m-steps"), stepsNow.map((s) => `<li class="step ${s.state}${s.final ? " final" : ""}" data-k="${s.key}">
      <button class="step-btn" type="button" role="tab" data-step="${s.key}" aria-selected="${modal.sel === s.key}" ${s.detail ? "" : "disabled"}>
        <span class="ic">${s.icon}</span>
        <span class="step-main"><span class="step-name">${esc(s.name)}</span><span class="step-res">${esc(s.res || "")}</span></span>
        <span class="step-time">${s.state === "now" && !s.final ? '<span class="loadbar"></span>' : s.time ? secs(s.time) : ""}</span>
      </button></li>`).join(""));
    const src = [
      ...(run.files || []).map((n) => [`file:${n}`, ICON.doc, n]),
      ["src:db", ICON.db, `db.sqlite · ${S.workspace.products} products`],
    ];
    setHtml($("#m-sources"), `<h5>What Agnes used</h5>${src.map(([k, ic, label]) => `<button class="src" type="button" data-step="${esc(k)}" aria-selected="${modal.sel === k}">${ic}<span>${esc(label)}</span></button>`).join("")}`);
    const step = stepsNow.find((s) => s.key === modal.sel);
    const key = `${modal.sel}|${step ? step.state + step.res : ""}`;
    if (key !== modal.detailKey) {
      modal.detailKey = key;
      let d;
      if (modal.sel?.startsWith("file:")) d = dFile(run.id, modal.sel.slice(5));
      else if (modal.sel === "src:db") d = dData();
      else d = step?.detail?.();
      showDetail($("#m-detail"), d);
    }
  } else if (modal.type === "habits") {
    box.classList.add("small");
    body.dataset.kind = "habits";
    body.className = "modal-body single";
    const d = dHabits();
    $("#m-title").textContent = d.title;
    $("#m-sub").textContent = d.sub;
    keepOpen(body, d.body);
  } else if (modal.type === "signals") {
    box.classList.add("small");
    body.dataset.kind = "signals";
    body.className = "modal-body single";
    const d = dSignals();
    $("#m-title").textContent = d.title;
    $("#m-sub").textContent = d.sub;
    keepOpen(body, d.body);
  } else {
    box.classList.add("small");
    if (body.dataset.kind === modal.type + (modal.id || modal.name || "")) return;
    body.dataset.kind = modal.type + (modal.id || modal.name || "");
    body.className = "modal-body single";
    let d;
    if (modal.type === "file") d = dFile(modal.run, modal.name);
    if (modal.type === "rule") d = dRule(allRules().find((r) => r.id === modal.id));
    if (modal.type === "rules") d = dRules();
    $("#m-title").textContent = d.title;
    $("#m-sub").textContent = d.sub || "";
    body.innerHTML = d.body;
    d.mount?.(body);
  }
}

// Re-render a panel without closing what the planner opened: every <details data-k> keeps its state.
function keepOpen(body, html) {
  const open = $$("details[data-k]", body).filter((x) => x.open).map((x) => x.dataset.k);
  if (setHtml(body, html)) open.forEach((k) => { const x = $(`details[data-k="${CSS.escape(k)}"]`, body); if (x) x.open = true; });
}
// A short card shows only what the planner acts on; the rest folds under a summary line.
const fold = (key, summary, body, cls = "") => `<details class="fold${cls ? " " + cls : ""}" data-k="${esc(key)}"><summary>${summary}</summary><div class="fold-body">${body}</div></details>`;

function showDetail(el, d) {
  if (!d) { el.innerHTML = `<p class="why">Agnes is still working on this step.</p>`; return; }
  el.innerHTML = `<div class="detail-head step ${d.tone || "done"}"><span class="ic">${d.icon || ""}</span><div><h3>${esc(d.title)}</h3><p>${esc(d.sub || "")}</p></div></div>${d.body}`;
  el.scrollTop = 0;
  d.mount?.(el);
}

// ---------------------------------------------------------------- step details
const kv = (pairs) => `<dl class="kv">${pairs.filter(([, v]) => v !== undefined && v !== null && v !== "").map(([k, v]) => `<dt>${esc(k)}</dt><dd>${v}</dd>`).join("")}</dl>`;
const textBlock = (t) => `<pre class="text-view">${esc(t)}</pre>`;
const sec = (title, note, html) => `<div class="sec"><h4>${esc(title)}${note ? ` <span class="muted">${esc(note)}</span>` : ""}</h4>${html}</div>`;

function weeksText(weeks) {
  if (!weeks?.length) return "every week";
  const contiguous = weeks.every((w, i) => i === 0 || w === weeks[i - 1] + 1);
  return contiguous && weeks.length > 2 ? `weeks ${weeks[0]}–${weeks[weeks.length - 1]}` : `week${weeks.length > 1 ? "s" : ""} ${weeks.join(", ")}`;
}

// How many products a compiled scope covers (ids from app/rules/kinds.py), or null when it is not about products.
function scopeCount(scope) {
  if (!scope) return null;
  if (scope.products) return scope.products.length;
  if (scope.lanes) return new Set(scope.lanes.map((l) => l[1])).size;
  return null;
}
// One line for the step list: "8 products", "Wiszelka Partners · weeks 7, 8", "Hamburg · weeks 7–10".
function scopeSummary(scope) {
  const parts = [];
  const n = scopeCount(scope);
  const suppliers = scope.suppliers ?? (scope.lanes ? [...new Set(scope.lanes.map((l) => l[0]))] : null);
  if (n != null) parts.push(n === S.workspace.products ? "all products" : plural(n, "product"));
  else if (suppliers?.length) parts.push(suppliers.length <= 2 ? suppliers.map((i) => nameOf("suppliers", i)).join(", ") : plural(suppliers.length, "supplier"));
  if (scope.warehouses?.length && scope.warehouses.length < S.workspace.warehouses.length) parts.push(scope.warehouses.map((i) => nameOf("warehouses", i)).join(", "));
  if (scope.weeks?.length && scope.weeks.length < S.workspace.weeks) parts.push(weeksText(scope.weeks));
  return parts.join(" · ") || "the whole plan";
}
function namesText(table, ids, all = "all") {
  if (ids == null) return `<span class="muted">${all}</span>`;
  const names = ids.map((i) => nameOf(table, i));
  const total = Object.keys(S.workspace.names[table] || {}).length;
  if (names.length && names.length === total) return `all ${plural(total, table.slice(0, -1))}`;
  const head = names.slice(0, 8).join(", ");
  return esc(head) + (names.length > 8 ? ` <span class="muted">and ${names.length - 8} more</span>` : "");
}

function dReadFiles(s, run) {
  const r = s.result || {};
  const docs = r.documents || [];
  return { icon: ICON.doc, tone: r.failed?.length ? "stop" : "done", title: "Read the attached files", sub: "app/ingest.py · plain code, no model",
    body: `<p class="why">Code turns each file into plain text, the same way every time: emails keep their headers and the whole thread, tables keep one row per line, PDFs keep their pages. The text is cut into numbered passages, so every rule can quote the exact words it comes from.</p>
      ${docs.length ? `<div class="rows-plain">${docs.map((d) => `<button class="src" type="button" data-file="${esc(d.name)}" data-run="${run.id}">${ICON.doc}<span>${esc(d.name)}</span><small>${plural(d.segments, "passage")} · ${int(d.characters)} characters</small></button>`).join("")}</div>` : ""}
      ${r.failed?.length ? `<div class="callout callout--err">Could not read: ${esc(r.failed.join(", "))}</div>` : ""}
      ${r.earlier_documents ? `<p class="why">${plural(r.earlier_documents, "file")} from earlier in this conversation stayed in view, with ${plural(r.history_turns, "earlier turn")}.</p>` : ""}` };
}

function dFinding(s) {
  const r = s.result || {};
  const e = r.evidence || {};
  const comments = Object.entries(e.comments || {});
  return { icon: ICON.log, title: "Took the habit from the planner log", sub: "app/mining · plain code, no model",
    body: `<p class="why">Agnes read two years of planner changes in the suggestion log and found this habit. The rule entry comes from the log itself, not from a model. From here on it goes through exactly the same checks as a rule from a message, and nothing is live before you approve.</p>
      <div class="box"><div class="box-head">${esc(r.title)}</div>${kv([["Evidence", `<b>${e.support} for, ${e.against} against</b> <span class="muted">· ${Math.round((e.share ?? 0) * 100)} % · ${esc((e.years || []).join(", "))}</span>`], ["Plan weeks", r.plan_weeks?.length ? esc(weeksText(r.plan_weeks)) : '<span class="muted">none</span>'], ["Weeks you chose", r.weeks?.length ? esc(weeksText(r.weeks)) : ""]])}</div>
      ${seenLine(e)}
      ${sec("What the log shows", "", `<p class="why">${esc(e.summary)}</p>`)}
      ${comments.length ? sec("Planner comments", "on the rows that follow the habit", `<div class="tags">${comments.map(([c, n]) => `<span class="pill">${esc(c)} · ${n}</span>`).join("")}</div>`) : ""}
      ${r.question ? sec("Open question", "", `<div class="callout callout--warn">${esc(r.question)}</div>`) : ""}
      ${sec("Rule entry", "data, not code", `<pre class="json">${jsonHtml(r.rule)}</pre>`)}` };
}

function dUnderstand(s) {
  const r = s.result || {};
  const body = [`<p class="why">The language model reads your message, the attached files and the conversation so far. It answers with one structured reading: rule entries built only from the general rule kinds, each with the exact words it comes from. It cannot write or run code, and every value it gives is checked by code afterwards.</p>`,
    kv([["Model", esc(r.model || S.model)], ["Reading", r.outcome ? `<span class="pill ${r.outcome === "rules" ? "pill--accent" : "pill--warn"}">${esc(r.outcome === "rules" ? "Rule entries" : KIND[r.outcome]?.label || r.outcome)}</span>` : ""], ["Time", secs((s.ended ?? S.now) - s.started)], ["Error", r.error ? esc(r.error) : ""]])];
  if (r.reason) body.push(sec(r.outcome === "rules" ? "Note of the model" : "Why", "", `<p class="why" style="white-space:pre-wrap">${esc(r.reason)}</p>`));
  for (const x of r.rules || []) {
    body.push(`<div class="box"><div class="box-head"><span class="pill">${TYPE_NAMES[x.kind] || esc(x.kind)}</span>${esc(x.description)}</div>
      ${x.quote ? `<p class="quote">“${esc(x.quote)}”</p>` : ""}
      <details><summary>Rule entry as JSON</summary><pre class="json">${jsonHtml(x.rule)}</pre></details></div>`);
  }
  if ((r.remove || []).length) body.push(sec("Rules to remove", "", esc(r.remove.join(", "))));
  return { icon: ICON.write, tone: r.error ? "stop" : r.outcome === "rules" ? "done" : "note", title: "Read the rule", sub: `${r.model || S.model} · app/understand.py`, body: body.join("") };
}

function dVerify(s) {
  const r = s.result || {};
  const list = (xs) => `<div class="callout callout--warn"><ul class="found">${xs.map((f) => `<li>${esc(f)}</li>`).join("")}</ul></div>`;
  const first = [...(r.findings || []), ...(r.missing_quotes || []).map((q) => `Quote not found in your words: “${q}”`)];
  const second = [...(r.second_findings || []), ...(r.second_missing_quotes || []).map((q) => `Quote not found in your words: “${q}”`)];
  const body = [`<p class="why">A second model call compares each rule entry with your words: the values, the products, the weeks. Code also checks that every quote really appears in your message or files. On a doubt, Agnes reads once more with the doubts as feedback; if a doubt stays, it asks you instead of guessing.</p>`];
  body.push(sec("First check", "", first.length ? list(first) : `<div class="callout callout--ok">The reading matches your words.</div>`));
  if (r.second) {
    body.push(sec("Read again", "with the doubts as feedback", (r.second.rules || []).map((x) => `<div class="box"><div class="box-head"><span class="pill">${TYPE_NAMES[x.kind] || esc(x.kind)}</span>${esc(x.description)}</div></div>`).join("")));
    body.push(sec("Second check", "", second.length ? list(second) : `<div class="callout callout--ok">The new reading matches your words.</div>`));
  }
  return { icon: ICON.check, tone: (r.second ? second : first).length ? "note" : "done", title: "Checked the reading against your words", sub: "app/verify.py", body: body.join("") };
}

function dMatch(s, p) {
  const r = s.result || {};
  const body = [`<p class="why">Plain code, no model. Each name in a rule entry (a category, a supplier, a country, a week or a date) becomes ids from the database, and the values the rule needs are checked. When the data cannot answer, Agnes does not guess: a supplier without a country, a country written as a code or a missing lead time becomes a question or a missing-data report.</p>`];
  if (r.error) body.push(`<div class="callout callout--warn">${esc(r.error)}</div>`);
  for (const issue of r.issues || []) body.push(`<div class="callout callout--warn">${esc(issue.text || issue)}</div>`);
  for (const id of r.new || []) {
    const sc = (r.scopes || {})[id] || {};
    const rule = p?.new.find((x) => x.id === id);
    const products = sc.products ?? (sc.lanes ? [...new Set(sc.lanes.map((l) => l[1]))] : null);
    const suppliers = sc.suppliers ?? (sc.lanes ? [...new Set(sc.lanes.map((l) => l[0]))] : null);
    body.push(`<div class="box"><div class="box-head"><span class="pill">${esc(id)}${rule ? " · " + (TYPE_NAMES[rule.type] || esc(rule.type)) : ""}</span>${esc(rule?.description || "")}</div>
      ${kv([["Products", namesText("products", products)], ["Suppliers", suppliers ? namesText("suppliers", suppliers) : ""],
        ["Warehouses", namesText("warehouses", sc.warehouses)], ["Weeks", sc.weeks ? esc(weeksText(sc.weeks)) : '<span class="muted">all</span>'], ["Country", sc.country ? esc(sc.country) : ""]])}</div>`);
  }
  const notes = r.notes || [];
  if (!live(s)) {
    body.push(sec("Data checks", `${plural(S.issues.length, "known issue")} in the database`,
      (notes.length ? notes.map((n) => `<div class="callout callout--warn">${esc(n)}</div>`).join("") : (r.error || (r.issues || []).length ? "" : `<div class="callout callout--ok">None of the known data issues affects this rule.</div>`))
      + `<ul class="list">${S.issues.map((i) => `<li><span class="dot" style="--c:var(--warn)"></span><span>${esc(i.text[0].toUpperCase() + i.text.slice(1))}</span></li>`).join("")}</ul>`));
  }
  if (p?.new.length) body.push(`<details><summary>Stored entries as JSON · what GET /rules returns after approval</summary><pre class="json">${jsonHtml(p.new.map((x) => x.data))}</pre></details>`);
  return { icon: ICON.link, tone: r.error || (r.issues || []).length || notes.length ? "note" : "done", title: "Matched the rule to the data", sub: "app/rules/resolve.py and app/rules/kinds.py · no model", body: body.join("") };
}
const live = (e) => !e.ended;

function dConflicts(s) {
  const r = s.result || {};
  return { icon: ICON.shield, tone: r.conflict ? (r.kind === "decline" ? "stop" : "note") : "done", title: "Checked conflicts and capacity", sub: "app/agent.py · numbers, no model",
    body: `<p class="why">Fast checks with numbers before the solver runs. Minimum stocks that add up to more than a warehouse holds make a rule impossible, so Agnes declines it. A minimum stock above the maximum stock allowed when an order arrives means two rules contradict each other, so Agnes asks which one wins.</p>
      ${kv([["Rules checked", esc((r.checked || []).join(", ") || "–")], ["Result", r.conflict ? `<span class="pill ${r.kind === "decline" ? "pill--err" : "pill--warn"}">${r.kind === "decline" ? "Impossible" : "Conflict"}</span>` : '<span class="pill pill--ok">No conflict</span>'], ["Time", secs((s.ended ?? S.now) - s.started)]])}
      ${r.conflict ? sec("What it found", "", `<div class="callout callout--warn">${esc(r.conflict)}</div>`) : ""}` };
}

function dSolve(s, p) {
  const r = s.result || {};
  const gap = r.objective && r.bound != null ? ((r.objective - r.bound) / r.objective) * 100 : null;
  const body = [`<p class="why">Every rule adds its constraints to the same planning model. The solver looks for the cheapest plan that obeys all of them, starting from the basic plan and the live plan. Then the final test's own checker checks the plan: only a plan that passes becomes a proposal. The time budget is deterministic, so the same rules and data always give the same plan.</p>`,
    kv([["Result", r.ok ? '<span class="pill pill--ok">Plan found and checked</span>' : (s.ended ? `<span class="pill pill--err">${esc(r.status || "no plan")}</span>` : '<span class="pill">Solving…</span>')], ["Solver status", esc(r.status || "")],
      ["Cost", r.cost != null ? eur(r.cost) : ""], ["Lower bound", r.bound != null && gap != null ? `${eur(r.bound)} <span class="muted">· at most ${Math.max(0, gap).toFixed(2)} % above the optimum</span>` : ""],
      ["Order lines", r.order_lines != null ? int(r.order_lines) : ""], ["Rules", esc((r.rules || []).join(", "))], ["Budget", r.budget ? `${r.budget} deterministic seconds` : ""], ["Wall time", secs(r.seconds ?? ((s.ended ?? S.now) - s.started))]])];
  if (p) body.push(impact(p));
  return { icon: ICON.grid, tone: r.ok || !s.ended ? "done" : "stop", title: "Solved the whole plan",
    sub: "CP-SAT (OR-Tools) · app/planning/model.py, checked with tests/checker.py", body: body.join(""), mount: () => p && drawChart(p.compare.stock_by_week) };
}

function dDiagnose(s) {
  const r = s.result || {};
  return { icon: ICON.cpu, tone: r.kind === "decline" ? "stop" : "note", title: "Looked for the rules that block", sub: "Short solves · app/agent.py",
    body: `<p class="why">The solver found no plan. Agnes first solves the new rule alone (with the data changes of the active rules): if that has no plan either, the rule is impossible and Agnes declines it. Otherwise it leaves out one active rule at a time to find the ones that cannot hold together with the new rule, and asks you which should win.</p>
      ${r.text ? `<div class="callout ${r.kind === "decline" ? "callout--err" : "callout--warn"}">${esc(r.text)}</div>` : ""}` };
}

function impact(p) {
  const c = p.compare;
  return `${sec("What changes against the live plan", "", `<div class="nums">
      <div><span class="l">Cost</span><span class="v">${eur(c.cost_delta, true)} <small>${eur(c.cost_after)}</small></span></div>
      <div><span class="l">Order lines</span><span class="v">${int(c.lines.after)} <small>was ${int(c.lines.before)}</small></span></div>
      <div><span class="l">Lost sales</span><span class="v">${int(c.lost_after)} <small>was ${int(c.lost_before)} units</small></span></div></div>`)}
    ${sec(`Stock of the ${plural(c.focus_products, "product")} in scope`, "units at the end of each week",
      `<div class="legend" style="margin-bottom:6px"><span><i class="b"></i>Live plan</span><span><i></i>New plan</span></div><div class="chart-wrap" id="chart"></div>`)}
    <div class="two">${sec("Units ordered", "largest changes", productRows(c))}${sec("Where the cost changes", "", partRows(c))}</div>`;
}

function productRows(c) {
  if (!c.products.length) return `<p class="muted">No product changes its orders.</p>`;
  const max = Math.max(1, ...c.products.map((p) => Math.max(p.before, p.after)));
  return `<div class="rows">${c.products.slice(0, 6).map((p) => `<div class="row"><div class="name" title="${esc(p.name)}">${esc(p.name)}<small>${esc(p.category)}</small></div>
      <div class="bars"><span class="b" style="width:${(p.before / max) * 100}%"></span><span style="width:${(p.after / max) * 100}%"></span></div>
      <div class="delta">${int(p.after - p.before, true)}<small>${int(p.before)} → ${int(p.after)}</small></div></div>`).join("")}</div>${c.products_total > 6 ? `<p class="muted" style="font-size:12.5px;margin:6px 0 0">and ${c.products_total - 6} more products</p>` : ""}`;
}

function partRows(c) {
  const parts = c.parts.filter((p) => Math.abs(p.after - p.before) >= 0.5);
  if (!parts.length) return `<p class="muted">No cost part changes.</p>`;
  const max = Math.max(1, ...parts.map((p) => Math.abs(p.after - p.before)));
  return `<div class="rows">${parts.map((p) => {
    const d = p.after - p.before;
    return `<div class="row"><div class="name">${PART_NAMES[p.name] || esc(p.name)}<small>${eur(p.before)} → ${eur(p.after)}</small></div>
      <div class="bars"><span style="width:${(Math.abs(d) / max) * 100}%;background:${d > 0 ? "var(--a3)" : "var(--ok)"}"></span></div>
      <div class="delta ${d > 0 ? "bad" : "good"}">${eur(d, true)}</div></div>`;
  }).join("")}</div>`;
}

function dFinal(run, outcome, p) {
  const m = replyOf(run.id);
  const live = eur(S.live.summary.cost);
  const t = {
    proposal: { icon: ICON.user, tone: "now", title: "Waiting for your approval", sub: "Nothing is live yet",
      body: `<p class="why">GET /plan still returns the live plan (${live}). When you approve, exactly the plan shown here goes live: Agnes does not solve again. When you discard it or send a new message, nothing changes.</p>
        ${p ? proposalCard(p, "proposal") : ""}` },
    approved: { icon: ICON.user, tone: "done", title: "Approved by you", sub: "This plan went live",
      body: `<p class="why">GET /plan returned exactly this plan after your approval, and GET /rules returned these rules. Agnes did not solve again.</p>${p ? proposalCard(p, "approved") : ""}` },
    discarded: { icon: ICON.user, tone: "done", title: "Not applied", sub: "The live plan did not change",
      body: `<p class="why">You discarded this proposal, or a newer message replaced it. Nothing of it went live.</p>${p ? proposalCard(p, "discarded") : ""}` },
    question: { icon: ICON.q, tone: "note", title: "Asked you before changing anything", sub: "The live plan did not change",
      body: `<p class="why">The rule was not clear enough to apply safely, so Agnes asks instead of guessing. Answer in the chat: Agnes then reads the whole conversation again.</p><div class="callout callout--warn">${esc(m?.text)}</div>` },
    data_gap: { icon: ICON.q, tone: "note", title: "Reported missing data", sub: "The live plan did not change",
      body: `<p class="why">A value the rule needs is missing or unclear in the database. Agnes reports it instead of guessing. Give the value in the chat and Agnes uses it.</p><div class="callout callout--warn">${esc(m?.text)}</div>` },
    decline: { icon: ICON.stop, tone: "stop", title: "Declined the rule", sub: "The live plan did not change",
      body: `<p class="why">No plan can obey this rule, so Agnes says so instead of returning a plan that breaks it.</p><div class="callout callout--err">${esc(m?.text)}</div>` },
  }[outcome];
  if (t && m && outcome !== "question" && outcome !== "data_gap" && outcome !== "decline") {
    t.body += `<details><summary>Agnes' full answer</summary><p class="why" style="white-space:pre-wrap">${esc(m.text)}</p></details>`;
  }
  return t;
}

function dData() {
  const w = S.workspace;
  return { icon: ICON.db, title: "db.sqlite", sub: "The planning data · read-only for the model",
    body: `<p class="why">Agnes plans with the data in the database: products with demand per week, suppliers with prices, lead times and countries, two warehouses with their capacity. It checks the data when the session starts and reports what looks missing or wrong when a rule needs it.</p>
      ${kv([["Products", w.products], ["Suppliers", w.suppliers], ["Warehouses", esc(w.warehouses.join(", "))], ["Weeks", `${w.weeks}, from ${esc(w.planning_start)}`]])}
      ${sec("Data checks", plural(S.issues.length, "issue"), `<ul class="list">${S.issues.map((i) => `<li><span class="dot" style="--c:var(--warn)"></span><span>${esc(i.text[0].toUpperCase() + i.text.slice(1))}</span></li>`).join("") || "<li>No missing or suspicious values.</li>"}</ul>`)}` };
}

function dFile(run, name) {
  return { icon: ICON.doc, title: name, sub: "Attached by you · the original file",
    body: `<p class="muted">Loading…</p>`,
    mount: async (el) => {
      const html = await fileView(run, name);
      const host = el.classList.contains("detail") ? el : el;
      $("p.muted", host).outerHTML = html;
    } };
}

function dRule(r) {
  if (!r) return { title: "Rule", body: `<p class="muted">This rule is not available any more.</p>` };
  const run = runOfRule(r.id);
  const habit = r.source?.startsWith(LOG_SOURCE) ? habitOf(r.source.slice(LOG_SOURCE.length)) : null;
  const sc = r.scope;
  return { title: `${r.id} · ${TYPE_NAMES[r.type] || r.type}`, sub: sourceText(r),
    body: `<p style="margin:0;font-size:16px">${esc(r.description)}</p>
      ${r.source_text ? `<p class="quote">“${esc(r.source_text)}”</p>` : ""}
      ${habit ? `<p class="why">Found in the planner log: ${esc(habit.title)} (${habit.evidence.support} for, ${habit.evidence.against} against).</p>` : ""}
      ${r.source?.startsWith(REPLY_SOURCE) ? `<div class="tags"><button class="btn" type="button" data-open-reply="${esc(r.source.slice(REPLY_SOURCE.length).split("--")[0])}">${ICON.mail.replace("<svg", '<svg width="14" height="14"')} Open the supplier's reply</button></div>` : ""}
      ${run && (run.files || []).length ? `<div class="tags">${run.files.map((f) => `<button class="btn" type="button" data-file="${esc(f)}" data-run="${run.id}">${ICON.doc.replace("<svg", '<svg width="14" height="14"')} Open ${esc(f)}</button>`).join("")}</div>` : ""}
      ${sec("What the solver enforces", "the rule kind and its values", `<p class="why" style="white-space:pre-wrap">${esc(r.text)}</p>`)}
      ${sc ? sec("What it covers in the data", r.checks != null ? plural(r.checks, "check") + " in the final test's terms" : "", kv([["Products", sc.products ? (sc.products.length === sc.all_products ? "all products" : esc(sc.products.slice(0, 10).join(", ")) + (sc.products.length > 10 ? ` <span class="muted">and ${sc.products.length - 10} more</span>` : "")) : '<span class="muted">all</span>'],
        ["Suppliers", sc.suppliers ? esc(sc.suppliers.join(", ")) : ""], ["Warehouses", sc.warehouses ? esc(sc.warehouses.join(", ")) : '<span class="muted">all</span>'], ["Weeks", sc.weeks ? esc(weeksText(sc.weeks)) : '<span class="muted">all</span>']])) : ""}
      ${sec("Stored entry", "data, not code · GET /rules returns this", `<pre class="json">${jsonHtml(r.data)}</pre>`)}` };
}

function dRules() {
  const rules = S.live.rules;
  // Agnes's memory, but not a fuzzy one: each rule is a data entry the planner approved, open to read and remove.
  return { title: "What Agnes keeps in mind", sub: `${rules.length ? plural(rules.length, "rule") : "No rules yet"} · stored as data, nothing learned · GET /rules returns them`,
    body: rules.length ? rules.map((r) => `<button class="box" type="button" data-rule="${esc(r.id)}" style="border:0;text-align:left;cursor:pointer"><div class="box-head"><span class="pill">${esc(r.id)} · ${TYPE_NAMES[r.type] || esc(r.type)}</span><span class="muted" style="font-weight:400">${esc(sourceText(r).toLowerCase())}</span></div>${esc(r.description)}</button>`).join("")
      : `<p class="why">The live plan is the basic plan: the cheapest plan without rules. Tell Agnes a rule in the chat.</p>` };
}

async function fileView(run, name) {
  const url = fileUrl(run, name);
  const ext = name.split(".").pop().toLowerCase();
  const open = `<div><a class="btn" href="${url}" target="_blank" rel="noopener">Open in a new tab</a></div>`;
  if (ext === "pdf") return `<iframe class="pdf-view" src="${url}" title="${esc(name)}"></iframe>${open}`;
  const response = await fetch(url);
  if (!response.ok) return `<p class="muted">The file is not available any more.</p>`;
  const text = await response.text();
  if (ext === "csv") {
    const rows = text.trim().split(/\r?\n/).map(splitCsv);
    return `<div class="table-wrap"><table class="csv"><thead><tr>${rows[0].map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead><tbody>${rows.slice(1).map((r) => `<tr>${r.map((c) => `<td>${esc(c)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>${open}`;
  }
  return textBlock(text) + open;
}

function splitCsv(line) {
  const out = [];
  let cur = "", q = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (q) { if (ch === '"' && line[i + 1] === '"') { cur += '"'; i++; } else if (ch === '"') q = false; else cur += ch; }
    else if (ch === '"') q = true;
    else if (ch === "," || ch === ";") { out.push(cur); cur = ""; }
    else cur += ch;
  }
  out.push(cur);
  return out;
}

function jsonHtml(value) {
  return esc(JSON.stringify(value, null, 2))
    .replace(/(&quot;[^&]*?&quot;)(\s*:)/g, '<span class="k">$1</span>$2')
    .replace(/(:\s*)(&quot;.*?&quot;)/g, '$1<span class="s">$2</span>')
    .replace(/(:\s*|\[\s*|,\s*)(-?\d+(\.\d+)?)/g, '$1<span class="n">$2</span>')
    .replace(/\b(null|true|false)\b/g, '<span class="l">$1</span>');
}

// Stock in scope by week: live plan against the new plan.
function drawChart(points) {
  const host = $("#chart");
  if (!host) return;
  const W = 680, H = 180, L = 46, R = 8, T = 8, B = 22;
  const max = Math.max(1, ...points.flatMap((p) => [p.before, p.after])) * 1.08;
  const x = (i) => L + (i * (W - L - R)) / Math.max(1, points.length - 1);
  const y = (v) => T + (H - T - B) * (1 - v / max);
  const path = (k) => points.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p[k]).toFixed(1)}`).join("");
  const ticks = [0, 0.5, 1].map((f) => Math.round((max / 1.08) * f));
  const grid = ticks.map((t) => `<line class="grid-line" x1="${L}" x2="${W - R}" y1="${y(t)}" y2="${y(t)}"/><text x="${L - 8}" y="${y(t) + 4}" text-anchor="end">${t >= 1000 ? (t / 1000).toFixed(t >= 10000 ? 0 : 1) + "k" : t}</text>`).join("");
  const labels = points.map((p, i) => `<text x="${x(i)}" y="${H - 5}" text-anchor="middle">W${p.week}</text>`).join("");
  const area = `${path("after")}L${x(points.length - 1)},${y(0)}L${x(0)},${y(0)}Z`;
  host.innerHTML = `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Stock by week, live plan against the new plan">
    ${grid}${labels}<path class="area" d="${area}"/><path class="before" d="${path("before")}"/><path class="after" d="${path("after")}"/>
    <line class="hover-line" id="hl" x1="0" x2="0" y1="${T}" y2="${H - B}" visibility="hidden"/>
    <circle class="pt" id="pa" r="4" visibility="hidden"/>
    <rect x="${L}" y="0" width="${W - L - R}" height="${H}" fill="transparent" id="hit"/></svg><div class="tip" id="tip" hidden></div>`;
  const svg = $("svg", host), tip = $("#tip", host);
  $("#hit", svg).addEventListener("mousemove", (ev) => {
    const box = svg.getBoundingClientRect();
    const px = ((ev.clientX - box.left) / box.width) * W;
    const i = Math.max(0, Math.min(points.length - 1, Math.round(((px - L) / (W - L - R)) * (points.length - 1))));
    const p = points[i];
    $("#pa", svg).setAttribute("cx", x(i)); $("#pa", svg).setAttribute("cy", y(p.after)); $("#pa", svg).setAttribute("visibility", "visible");
    $("#hl", svg).setAttribute("x1", x(i)); $("#hl", svg).setAttribute("x2", x(i)); $("#hl", svg).setAttribute("visibility", "visible");
    tip.hidden = false;
    tip.style.left = (x(i) / W) * box.width + "px";
    tip.style.top = (y(Math.max(p.after, p.before)) / H) * box.height + "px";
    tip.textContent = `Week ${p.week}: ${int(p.before)} → ${int(p.after)} units`;
  });
  $("#hit", svg).addEventListener("mouseleave", () => {
    tip.hidden = true;
    ["pa", "hl"].forEach((id) => $("#" + id, svg).setAttribute("visibility", "hidden"));
  });
}

// ---------------------------------------------------------------- habits from the planner log (bonus track A)
// Agnes read the planner log (bonus/a_planner_changes/suggestion_log.csv) and found rules the planners follow but never
// wrote down. A habit is never active by itself: "Propose" makes it an ordinary proposal, which goes live only with
// the usual Approve (POST /approve). Calls: GET /discoveries (here part of /ui/state), POST /discoveries/{id}/propose
// with {"weeks": [...]} for a break, POST /discoveries/{id}/reject.
const habitWeeks = new Map();  // habit id -> the weeks ticked for a break, kept across re-renders
const HABIT_STATUS = {
  new: ["New", "pill--accent"], proposed: ["Waiting for your approval", "pill--warn"], active: ["Active", "pill--ok"], rejected: ["Rejected", ""],
};

// The weeks a break question offers: "Should I block week 7 only, or more of weeks 5 to 9?" -> 5..9, within the plan.
function offeredWeeks(h) {
  const weeks = new Set(h.plan_weeks || []);
  const m = (h.question || "").match(/weeks? (\d+) to (\d+)/i);
  if (m) for (let w = +m[1]; w <= +m[2]; w++) weeks.add(w);
  return [...weeks].filter((w) => w >= 1 && w <= S.workspace.weeks).sort((a, b) => a - b);
}
const asksWeeks = (h) => h.pattern === "pause" && h.question && h.affects_plan;
function chosenWeeks(h) {
  if (!habitWeeks.has(h.id)) habitWeeks.set(h.id, new Set(h.plan_weeks || []));
  return habitWeeks.get(h.id);
}

/**
 * One line with the dates of the first and last row that follow a habit.
 * @param {{first_seen?: string, last_seen?: string, stopped?: boolean}} e Evidence of a finding.
 * @return {string} HTML, empty when the evidence has no dates.
 */
function seenLine(e) {
  if (!e.first_seen) return "";
  const stopped = e.stopped ? ` <span class="pill pill--err">stopped</span> <span class="muted">not applied since</span>` : "";
  return `<p class="muted">Seen ${esc(e.first_seen)} – ${esc(e.last_seen)}${stopped}</p>`;
}

function habitCard(h) {
  const [label, pill] = HABIT_STATUS[h.status] || [h.status, ""];
  const e = h.evidence;
  const busy = !!sending || S.busy;
  const active = S.live.rules.find((r) => r.source === LOG_SOURCE + h.id);
  const run = Object.values(S.runs).filter((r) => r.finding === h.id).pop();
  const comments = Object.entries(e.comments || {});
  const picked = asksWeeks(h) ? chosenWeeks(h) : null;
  let actions = "";
  if (h.status === "new" || h.status === "rejected") {
    actions = `<button class="btn btn--primary" type="button" data-habit-propose="${esc(h.id)}" ${busy || (picked && !picked.size) ? "disabled" : ""}>Propose</button>
      ${h.status === "new" ? `<button class="btn" type="button" data-habit-reject="${esc(h.id)}" ${busy ? "disabled" : ""}>Reject</button>` : ""}`;
  } else if (h.status === "proposed") {
    actions = `${run ? `<button class="btn btn--primary" type="button" data-habit-show="${run.id}">Show the proposal</button>` : ""}
      <button class="btn" type="button" data-habit-reject="${esc(h.id)}" ${busy ? "disabled" : ""}>Reject</button>`;
  } else if (h.status === "active") {
    actions = `<span class="prop-state"><span class="dot dot--ok"></span>Live as ${active ? `<button type="button" class="linkish" data-rule="${esc(active.id)}">${esc(active.id)}</button>` : "a rule"}</span>`;
  }
  const more = `${seenLine(e)}
    <p class="why">${esc(e.summary)}</p>
    ${comments.length ? `<div class="tags">${comments.map(([c, n]) => `<span class="tag">“${esc(c)}” · ${n}</span>`).join("")}</div>` : ""}
    ${h.note ? `<p class="info">${ICON.info}${esc(h.note)}</p>` : ""}
    ${h.question ? `<div class="callout callout--warn">${esc(h.question)}</div>` : ""}
    ${h.status === "active" ? `<p class="info">${ICON.info}Remove it in the chat (“remove rule ${esc(active?.id || "R1")}”).</p>` : ""}`;
  return `<article class="habit${h.affects_plan ? "" : " habit--off"}">
    <header class="habit-head"><h3>${esc(h.title)}</h3><span class="pill ${pill}">${esc(label)}</span></header>
    <div class="habit-count"><b>${e.support} for, ${e.against} against</b><span>${h.plan_weeks?.length ? `plan ${esc(weeksText(h.plan_weeks))}` : "not in this plan"}</span>${e.stopped ? `<span class="pill pill--err">stopped</span>` : ""}</div>
    ${picked ? `<div class="weeks" role="group" aria-label="Weeks to block"><span class="wk-label">Block</span>${offeredWeeks(h).map((w) => `<label class="wk"><input type="checkbox" data-habit-week="${esc(h.id)}" value="${w}" ${picked.has(w) ? "checked" : ""} ${h.status === "proposed" || h.status === "active" ? "disabled" : ""}><span>W${w}</span></label>`).join("")}</div>` : ""}
    ${fold("habit-" + h.id, "Evidence", more)}
    ${actions ? `<div class="habit-actions">${actions}</div>` : ""}
  </article>`;
}

function dHabits() {
  const d = S.discoveries || {};
  if (!d.available) {
    return { title: "Habits from the planner log", sub: "No planner log",
      body: `<p class="why">This service has no planner log, so there are no habits to show.</p>` };
  }
  const list = d.discoveries || [];
  return { title: "Habits from the planner log", sub: "",
    body: `<div class="habits">${list.map(habitCard).join("")}</div>
      ${(d.one_offs || []).length ? `<details class="oneoffs" data-k="oneoffs"><summary>Not rules · ${plural(d.one_offs.length, "one-off")} Agnes did not turn into a rule</summary>
        <ul class="list">${d.one_offs.map((o) => `<li><span class="dot" style="--c:var(--ink-3)"></span><span><b>“${esc(o.label)}”</b> · ${plural(o.rows.length, "row")}<br><span class="muted">${esc(o.reason)}</span></span></li>`).join("")}</ul></details>` : ""}` };
}

async function proposeHabit(id) {
  const h = habitOf(id);
  if (!h || sending || S.busy) return;
  const weeks = asksWeeks(h) ? [...chosenWeeks(h)].sort((a, b) => a - b) : null;
  closeModal();
  sending = { text: `Propose the habit from the planner log: ${h.title}${weeks ? ` (weeks ${weeks.join(", ")})` : ""}`, files: [], origin: "finding" };
  render();
  poll(true);
  setTimeout(refresh, 200);
  try {
    await api(`/discoveries/${encodeURIComponent(id)}/propose`, weeks ? { weeks } : {});
  } catch (error) {
    toast("The habit could not be proposed: " + error.message, "var(--err)");
  } finally {
    sending = null;
    await refresh();
    poll(false);
  }
}

async function rejectHabit(id) {
  try {
    const reply = await api(`/discoveries/${encodeURIComponent(id)}/reject`, {});
    await refresh();
    toast(reply.text, reply.type === "rejected" ? "var(--ink-3)" : "var(--warn)");
  } catch (error) {
    toast("The habit could not be rejected: " + error.message, "var(--err)");
  }
}

// ---------------------------------------------------------------- news and supplier replies (bonus track B)
// Agnes reads news items (bonus/b_external_signal/), says which hit the purchase plan, drafts inquiries to suppliers
// and reads their prepared replies. Reading changes nothing, and drafts are never sent: there is no send call. A
// constraint from a reply is never active by itself: "Propose" makes it an ordinary proposal, which goes live only with
// the usual Approve (POST /approve). Calls: GET /signals/news, POST /signals/news/{id}/assess, GET /signals/replies,
// POST /signals/replies/{id}/read, POST /signals/candidates/{id}/propose and /reject (docs/TRACK_B_API.md).
// These calls take the agent's lock, so they wait while a message is solved. The panel loads them on demand, never
// on the poll.
const SIG = { loaded: false, loading: false, again: false, news: [], replies: [], view: "news", working: new Set() };
const RELEVANCE = {
  affects_plan: ["Risk for the plan", "pill--err"], watch: ["Watch", "pill--warn"], not_relevant: ["Not relevant", ""],
};
const ROLE = {
  hit: "Hit by the news", current: "Sells us these products", new_source: "Could offer them", hit_check: "Asked whether it is affected",
};
const CAND_STATUS = {
  new: ["New", "pill--accent"], proposed: ["Waiting for your approval", "pill--warn"], active: ["Active", "pill--ok"],
  rejected: ["Rejected", ""], question: ["Agnes asks", "pill--warn"], nothing_to_do: ["No rule", ""],
};
const STATEMENT = { no_change: "No change", not_relevant: "Not relevant for the plan" };

async function loadSignals() {
  if (SIG.loading) { SIG.again = true; return; }
  SIG.loading = true;
  try {
    const [n, r] = await Promise.all([api("/signals/news"), api("/signals/replies")]);
    SIG.news = n.news || [];
    SIG.replies = r.replies || [];
    SIG.loaded = true;
  } catch (error) {
    console.error(error);
  } finally {
    SIG.loading = false;
    renderSignalsButton();
    if (modal?.type === "signals") renderModal();
    if (SIG.again) { SIG.again = false; loadSignals(); }
  }
}

function renderSignalsButton() {
  const risks = SIG.news.filter((n) => n.assessment?.relevance === "affects_plan").length;
  const open = SIG.replies.flatMap((r) => r.candidates || []).filter((c) => c.status === "new").length;
  $("#signals-label").textContent = `News and supplier replies${risks + open ? `, ${risks + open} to look at` : ""}`;
  badge("signals", risks + open);
}

// The header shows icons only. A red count on the icon says how much waits for the planner: new habits that touch
// the plan, or news risks and new constraints from supplier replies.
function badge(name, count) {
  const el = $(`#${name}-badge`);
  el.hidden = !count;
  el.textContent = count > 9 ? "9+" : String(count || "");
  $(`#${name}-btn`).classList.toggle("has-new", count > 0);
}

const replyIdOf = (supplier) => "reply_" + String(supplier || "").toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "");
const replyById = (id) => SIG.replies.find((r) => r.id === id);
// The supplier of a reply: known once read; before that, the supplier whose name gives the reply id.
const replySupplier = (r) => r.supplier || Object.values(S.workspace.names.suppliers || {}).find((n) => replyIdOf(n) === r.id) || r.from;
function candidateOf(id) {
  for (const r of SIG.replies) for (const c of r.candidates || []) if (c.id === id) return { ...c, supplier: c.supplier || r.supplier, reply: r.id };
  return null;
}

// Mark each quote in the text, so the planner sees where a judgement or a rule comes from. Spaces and line breaks may
// differ; a quote shortened with "..." is matched piece by piece. A quote that is not found is simply not marked.
function highlight(text, quotes) {
  const raw = String(text ?? "");
  const ranges = [];
  for (const q of quotes) {
    for (const piece of String(q || "").split(/\.\.\.|…/)) {
      const words = piece.trim().split(/\s+/).filter(Boolean);
      if (words.join(" ").length < 12) continue;
      const m = new RegExp(words.map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("\\s+")).exec(raw);
      if (m) ranges.push([m.index, m.index + m[0].length]);
    }
  }
  ranges.sort((a, b) => a[0] - b[0]);
  let out = "", at = 0;
  for (const [s, e] of ranges) {
    if (s < at) continue;
    out += esc(raw.slice(at, s)) + `<mark>${esc(raw.slice(s, e))}</mark>`;
    at = e;
  }
  return out + esc(raw.slice(at));
}

const chips = (items) => (items || []).map((x) => `<span class="tag">${esc(typeof x === "string" ? x : x.name)}</span>`).join("");
const working = (label) => `<span class="sig-working"><span class="spin" aria-hidden="true"></span>${esc(label)}</span>`;

function dSignals() {
  const title = "News and supplier replies";
  const sub = "";
  if (!SIG.loaded) return { title, sub, body: `<p class="why">${SIG.loading ? "Loading the news and the replies… (this waits while Agnes solves a plan)" : "The news could not be loaded."}</p>` };
  const view = SIG.view;
  const tabs = `<div class="seg" role="tablist">
    <button type="button" role="tab" data-sig-view="news" aria-selected="${view === "news"}">${ICON.news}News · ${SIG.news.length}</button>
    <button type="button" role="tab" data-sig-view="replies" aria-selected="${view !== "news"}">${ICON.mail}Supplier replies · ${SIG.replies.length}</button></div>`;
  let body;
  if (view === "news") body = newsView();
  else if (view.startsWith("reply:")) body = replyView(replyById(view.slice(6)));
  else body = repliesView();
  return { title, sub, body: tabs + body };
}

function newsView() {
  const open = SIG.news.filter((n) => !n.assessed).length;
  const all = SIG.working.has("all");
  return `${open ?`<div class="habit-actions">${all ? working("Assessing the news one by one…") : `<button class="btn btn--primary" type="button" data-sig-assess-all ${SIG.working.size ? "disabled" : ""}>Assess all ${plural(open, "item")}</button>`}</div>` : ""}
    <div class="habits">${SIG.news.map(newsCard).join("")}</div>`;
}

function newsCard(n) {
  const a = n.assessment;
  const [label, pill] = a ? RELEVANCE[a.relevance] || [a.relevance, ""] : ["Not assessed", ""];
  const busy = SIG.working.has("news:" + n.id);
  let body = "";
  if (!n.assessed) {
    body = `<div class="habit-actions">${busy ? working("Agnes reads the item…") : `<button class="btn" type="button" data-sig-assess="${esc(n.id)}" ${SIG.working.has("all") ? "disabled" : ""}>Assess</button>`}</div>`;
  } else {
    const corrected = a.model_relevance && a.model_relevance !== a.relevance;
    const drafts = n.drafts || [];
    const more = `<p class="why">${esc(a.reason)}</p>
      ${corrected ? `<p class="info">${ICON.shield}The model said “${esc((RELEVANCE[a.model_relevance] || [a.model_relevance])[0])}”, code changed it to “${esc(label)}”.</p>` : ""}
      ${(a.notes || []).map((x) => `<div class="callout callout--warn">${esc(x)}</div>`).join("")}
      ${(a.suppliers || []).length || (a.alternatives || []).length || (a.products || []).length ? `<dl class="kv">
        ${(a.suppliers || []).length ? `<dt>Hit</dt><dd class="tags">${chips(a.suppliers)}</dd>` : ""}
        ${(a.alternatives || []).length ? `<dt>May help</dt><dd class="tags">${chips(a.alternatives)}</dd>` : ""}
        ${(a.products || []).length ? `<dt>Products</dt><dd class="tags">${chips(a.products)}</dd>` : ""}</dl>` : ""}
      ${fold("text-" + n.id, "The news item", `<pre class="text-view">${highlight(n.text, [a.quote])}</pre>`)}`;
    body = `${drafts.length ? fold("drafts-" + n.id, `${ICON.mail}<span>${plural(drafts.length, "inquiry draft")} to suppliers</span><span class="draft-badge">Not sent</span>`, `<div class="drafts">${drafts.map(draftCard).join("")}</div>`, "fold--cta") : ""}
      ${fold("news-" + n.id, "Evidence", more)}`;
  }
  return `<article class="habit${a && a.relevance === "not_relevant" ? " habit--off" : ""}">
    <header class="habit-head"><h3>${esc(n.title)}</h3><span class="pill ${pill}">${esc(label)}</span></header>
    ${body}
  </article>`;
}

function draftCard(d) {
  const rid = replyIdOf(d.supplier);
  const reply = replyById(rid);
  return `<div class="draft">
    <div class="draft-head"><span class="draft-who"><b>${esc(d.supplier)}</b> <span class="muted">${esc(ROLE[d.role] || d.role)}</span></span>
      ${reply ? `<button class="btn btn--quiet" type="button" data-open-reply="${esc(rid)}">${ICON.mail.replace("<svg", '<svg width="14" height="14"')} Reply</button>` : `<span class="muted">No reply yet</span>`}</div>
    ${fold("draft-" + d.id, "Draft", `<div class="draft-subject"><span class="muted">Subject</span> ${esc(d.subject)}</div><pre class="text-view">${esc(d.text)}</pre>`)}
  </div>`;
}

function repliesView() {
  return `<div class="habits">${SIG.replies.map((r) => {
      const cands = r.candidates || [];
      const constraints = cands.filter((c) => c.statement === "constraint");
      const busy = SIG.working.has("reply:" + r.id);
      const count = r.read ? (r.useful ? `${plural(constraints.length, "constraint")}${cands.some((c) => c.statement === "unclear") ? " · 1 question" : ""}` : "Nothing useful") : "Not read yet";
      return `<article class="habit row-card${r.read && !r.useful ? " habit--off" : ""}">
        <header class="habit-head"><h3>${esc(replySupplier(r))}</h3><span class="pill ${r.read ? (r.useful ? "pill--accent" : "") : ""}">${esc(count)}</span>
          ${busy ? working("Reading…") : `<button class="btn ${r.read ? "" : "btn--primary"}" type="button" data-open-reply="${esc(r.id)}">${r.read ? "Open" : "Read"}</button>`}</header>
      </article>`;
    }).join("")}</div>`;
}

function replyView(r) {
  if (!r) return `<p class="why">This reply is not available.</p>`;
  const back = `<button class="btn btn--quiet sig-back" type="button" data-sig-view="replies">${ICON.back.replace("<svg", '<svg width="14" height="14"')} All replies</button>`;
  const title = `<h3 class="sig-title">${esc(replySupplier(r))}</h3>`;
  const mail = (marks) => fold("mail-" + r.id, `The reply · ${esc(r.subject)}`, `<p class="muted" style="margin:0;font-size:var(--text-sm)">${esc(r.from)}</p><pre class="text-view">${marks}</pre>`);
  if (!r.read) {
    const busy = SIG.working.has("reply:" + r.id);
    return `${back}${title}<div class="habit-actions">${busy ? working("Agnes reads the reply…") : `<button class="btn btn--primary" type="button" data-open-reply="${esc(r.id)}">Read the reply</button>`}</div>
      ${mail(esc(r.text))}`;
  }
  const cands = r.candidates || [];
  const constraints = cands.filter((c) => c.statement === "constraint");
  const unclear = cands.filter((c) => c.statement === "unclear");
  const other = cands.filter((c) => c.statement !== "constraint" && c.statement !== "unclear");
  return `${back}${title}
    ${r.useful ? "" : `<div class="callout">Nothing useful in this reply.</div>`}
    ${constraints.length ? `<div class="habits">${constraints.map(candCard).join("")}</div>` : ""}
    ${unclear.map((c) => `<div class="callout callout--warn">${esc(c.question || c.description)}<br><small class="muted">Answer in the chat, and Agnes proposes the rule.</small></div>`).join("")}
    ${mail(highlight(r.text, cands.map((c) => c.quote)))}
    ${other.length ? fold("norule-" + r.id, `No rule · ${plural(other.length, "statement")}`, `<ul class="list">${other.map((c) => `<li><span class="dot" style="--c:var(--ink-3)"></span><span><b>${esc(STATEMENT[c.statement] || c.statement)}</b> · ${esc(c.description)}</span></li>`).join("")}</ul>`) : ""}`;
}

function candCard(c) {
  const [label, pill] = CAND_STATUS[c.status] || [c.status, ""];
  const busy = !!sending || S.busy;
  const active = S.live.rules.find((r) => r.source === REPLY_SOURCE + c.id);
  const run = Object.values(S.runs).filter((r) => r.kind === "supplier_reply" && r.finding === c.id).pop();
  let actions = "";
  if (c.status === "new" || c.status === "rejected") {
    actions = `<button class="btn btn--primary" type="button" data-cand-propose="${esc(c.id)}" ${busy ? "disabled" : ""}>Propose</button>
      ${c.status === "new" ? `<button class="btn" type="button" data-cand-reject="${esc(c.id)}" ${busy ? "disabled" : ""}>Reject</button>` : ""}`;
  } else if (c.status === "proposed") {
    actions = `${run ? `<button class="btn btn--primary" type="button" data-habit-show="${run.id}">Show the proposal</button>` : ""}
      <button class="btn" type="button" data-cand-reject="${esc(c.id)}" ${busy ? "disabled" : ""}>Reject</button>`;
  } else if (c.status === "active") {
    actions = `<span class="prop-state"><span class="dot dot--ok"></span>Live as ${active ? `<button type="button" class="linkish" data-rule="${esc(active.id)}">${esc(active.id)}</button>` : "a rule"}</span>`;
  }
  const kinds = [...new Set((c.rules || []).map((r) => TYPE_NAMES[r.kind] || r.kind))];
  const more = `${c.quote ? `<p class="quote">“${esc(c.quote)}”</p>` : ""}
    ${(c.notes || []).map((x) => `<p class="info">${ICON.info}${esc(x)}</p>`).join("")}
    ${c.status === "active" ? `<p class="info">${ICON.info}Remove it in the chat (“remove rule ${esc(active?.id || "R1")}”).</p>` : ""}`;
  return `<article class="habit cand">
    <header class="habit-head"><h3>${esc(c.description)}</h3><span class="pill ${pill}">${esc(label)}</span></header>
    ${fold("cand-" + c.id, "Source", more)}
    ${actions ? `<div class="habit-actions">${actions}${kinds.length ? `<span class="grow"></span>${kinds.map((k) => `<span class="tag">${esc(k)}</span>`).join("")}` : ""}</div>` : ""}
  </article>`;
}

function dReplyStep(s, run) {
  const c = candidateOf(run.finding);
  const rid = (run.finding || "").split("--")[0];
  return { icon: ICON.mail, title: "Took the constraint from the supplier's reply", sub: "app/signals/replies.py · read before, no new model call",
    body: `<p class="why">Agnes read this supplier's reply earlier and split it into statements. Code checked that the quote is in the reply and that a supplier sets rules only for itself. The rule entries go through exactly the same checks as a rule from a message, and nothing is live before you approve.</p>
      ${s.detail ? `<p class="quote">“${esc(s.detail)}”</p>` : ""}
      ${c ? kv([["Supplier", esc(c.supplier)], ["Statement", esc(c.description)]]) : ""}
      ${(c?.rules || []).length ? sec("Rule entries", "data, not code", `<pre class="json">${jsonHtml(c.rules)}</pre>`) : ""}
      ${rid ? `<div class="tags"><button class="btn" type="button" data-open-reply="${esc(rid)}">${ICON.mail.replace("<svg", '<svg width="14" height="14"')} Open the reply</button></div>` : ""}` };
}

async function assessNews(id) {
  const key = "news:" + id;
  if (SIG.working.has(key)) return;
  SIG.working.add(key);
  renderModal();
  try {
    const reply = await api(`/signals/news/${encodeURIComponent(id)}/assess`, {});
    if (reply.type) toast(reply.text, "var(--warn)");
    else SIG.news = SIG.news.map((n) => (n.id === id ? reply : n));
  } catch (error) {
    toast("The news item could not be assessed: " + error.message, "var(--err)");
  } finally {
    SIG.working.delete(key);
    renderSignalsButton();
    if (modal?.type === "signals") renderModal();
  }
}

async function assessAll() {
  if (SIG.working.size) return;
  SIG.working.add("all");
  try {
    for (const n of SIG.news.filter((x) => !x.assessed)) await assessNews(n.id);
  } finally {
    SIG.working.delete("all");
    await loadSignals();  // the server lists risks first
  }
}

async function openReply(id) {
  SIG.view = "reply:" + id;
  if (modal?.type !== "signals") openModal({ type: "signals" });
  else renderModal();
  const r = replyById(id);
  if (!r || r.read || SIG.working.has("reply:" + id)) return;
  const key = "reply:" + id;
  SIG.working.add(key);
  renderModal();
  try {
    const reply = await api(`/signals/replies/${encodeURIComponent(id)}/read`, {});
    if (reply.type) toast(reply.text, "var(--warn)");
    else SIG.replies = SIG.replies.map((x) => (x.id === id ? reply : x));
  } catch (error) {
    toast("The reply could not be read: " + error.message, "var(--err)");
  } finally {
    SIG.working.delete(key);
    renderSignalsButton();
    if (modal?.type === "signals") renderModal();
  }
}

async function proposeCandidate(id) {
  const c = candidateOf(id);
  if (!c || sending || S.busy) return;
  closeModal();
  sending = { text: `Propose from the reply of ${c.supplier}: ${c.description}`, files: [], origin: "supplier_reply" };
  render();
  poll(true);
  setTimeout(refresh, 200);
  try {
    await api(`/signals/candidates/${encodeURIComponent(id)}/propose`, {});
  } catch (error) {
    toast("The constraint could not be proposed: " + error.message, "var(--err)");
  } finally {
    sending = null;
    await refresh();
    poll(false);
    loadSignals();
  }
}

async function rejectCandidate(id) {
  try {
    const reply = await api(`/signals/candidates/${encodeURIComponent(id)}/reject`, {});
    await refresh();
    await loadSignals();
    toast(reply.text, reply.type === "rejected" ? "var(--ink-3)" : "var(--warn)");
  } catch (error) {
    toast("The constraint could not be rejected: " + error.message, "var(--err)");
  }
}

// ---------------------------------------------------------------- actions
async function send(text, attached) {
  if ((!text.trim() && !attached.length) || sending || S?.busy) return;
  sending = { text, files: attached };
  $("#text").value = "";
  files = [];
  renderFiles();
  autosize();
  render();
  poll(true);
  setTimeout(refresh, 200);
  try {
    await api("/message", { text, files: attached.map(({ name, content_base64 }) => ({ name, content_base64 })) });
  } catch (error) {
    toast("The message could not be sent: " + error.message, "var(--err)");
  } finally {
    sending = null;
    await refresh();
    poll(false);
  }
}

// Approve or discard the proposal on screen. The server answers 409 when another proposal replaced it.
async function onProposal(path) {
  const response = await fetch(path, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ run_id: S.pending?.run_id ?? null }), cache: "no-store",
  });
  if (response.status === 409) {
    await refresh();
    toast("This proposal was replaced. Reload shows the current one.", "var(--warn)");
    return false;
  }
  if (!response.ok) throw new Error(`${path}: ${response.status}`);
  return true;
}

async function approve() {
  $$('[data-action="approve"]').forEach((b) => { b.disabled = true; });
  const ids = (S.pending?.new || []).map((r) => r.id);
  try {
    if (!(await onProposal("/ui/approve"))) return;
  } catch (error) {
    await refresh();
    toast("The proposal could not be approved: " + error.message, "var(--err)");
    return;
  }
  await refresh();
  if (modal?.type === "run") { modal.detailKey = ""; renderModal(); }
  toast(`${ids.join(", ") || "The change"} is live. GET /plan returns the approved plan.`);
  loadSignals();  // candidate statuses and the planned quantities in the drafts follow the live plan
}

async function discard() {
  try {
    if (!(await onProposal("/ui/discard"))) return;
  } catch (error) {
    await refresh();
    toast("The proposal could not be discarded: " + error.message, "var(--err)");
    return;
  }
  await refresh();
  if (modal?.type === "run") { modal.detailKey = ""; renderModal(); }
  toast("Proposal discarded. The live plan did not change.", "var(--ink-3)");
  loadSignals();
}

async function reset() {
  if (!confirm("Start a new session? All rules are removed and the plan goes back to the basic plan. This chat stays in the list.")) return;
  archiveChat();
  showChat(null);
  await api("/reset", {});
  files = []; renderFiles();
  habitWeeks.clear();
  if (modal) closeModal();
  await refresh();
  loadSignals();
  toast("New session: no rules, basic plan.");
}

async function useTry(t) {
  files = [];
  for (const name of t.files || []) await addSample(name);
  send(t.say, files);
}

// ---------------------------------------------------------------- attachments
function toBase64(buffer) {
  let binary = "";
  const bytes = new Uint8Array(buffer);
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(binary);
}
async function addFile(file) {
  files.push({ name: file.name, size: file.size, content_base64: toBase64(await file.arrayBuffer()) });
}
async function addSample(name) {
  const response = await fetch("/ui/sample/" + encodeURIComponent(name));
  const buffer = await response.arrayBuffer();
  files.push({ name, size: buffer.byteLength, content_base64: toBase64(buffer) });
}
function renderFiles() {
  $("#pending-files").innerHTML = files.map((f, i) => fileChip(f.name, null, i)).join("");
}
function autosize() {
  const t = $("#text");
  t.style.height = "auto";
  t.style.height = Math.min(200, t.scrollHeight) + "px";
}

// ---------------------------------------------------------------- misc
let toastTimer = null;
function toast(text, color = "var(--ok)") {
  const t = $("#toast");
  $("#toast-text").textContent = text;
  $(".dot", t).style.setProperty("--c", color);
  t.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("show"), 3800);
}

// ---------------------------------------------------------------- sidebar and earlier chats
// The service keeps one session and POST /reset wipes it. So the browser keeps each chat before a new session starts
// and can show it again, read only: its rules are not active any more.
const CHATS_KEY = "agnes-chats";
let CHATS = (() => { try { return JSON.parse(localStorage.getItem(CHATS_KEY)) || []; } catch { return []; } })();
function saveChats() {
  for (;;) {
    try { localStorage.setItem(CHATS_KEY, JSON.stringify(CHATS)); return; }
    catch { if (!CHATS.length) return; CHATS.pop(); }  // full: drop the oldest
  }
}
const chatTitle = (st) => (st.log.find((m) => m.role === "planner" && !m.type)?.text || "New chat").replace(/\s+/g, " ").trim().slice(0, 90);
function archiveChat() {
  if (!LIVE?.log.some((m) => m.role === "planner")) return;
  CHATS.unshift({ id: Date.now(), title: chatTitle(LIVE), at: Date.now(), state: { ...LIVE, busy: false } });
  CHATS = CHATS.slice(0, 30);
  saveChats();
}
function showChat(id) {
  const chat = id ? CHATS.find((c) => c.id === id) : null;
  const next = chat ? chat.id : null;
  if (next === VIEW) return;
  VIEW = next;
  closeMenus();
  if (modal) closeModal();
  $("#thread").innerHTML = "";  // another conversation: build it fresh instead of morphing the old one
  S = chat ? chat.state : LIVE;
  render();
  requestAnimationFrame(() => { $("#chat").scrollTop = VIEW ? 0 : $("#chat").scrollHeight; });
}
function renderSide() {
  const current = LIVE?.log.length ? chatTitle(LIVE) : "New chat";
  const item = (id, title, on, tip) => `<button class="chat-item${on ? " on" : ""}" type="button" data-chat="${id}" title="${esc(tip)}">${esc(title)}</button>`;
  const html = item("", current, !VIEW, "The current chat")
    + CHATS.map((c) => item(c.id, c.title, VIEW === c.id, `${c.title}\n${new Date(c.at).toLocaleString()}`)).join("");
  const list = $("#chat-list");
  if (list.dataset.html !== html) { list.innerHTML = html; list.dataset.html = html; }
}
function setSide(open) {
  document.body.classList.toggle("side-closed", !open);
  const t = $("#side-toggle");
  t.setAttribute("aria-expanded", String(open));
  t.title = t.ariaLabel = open ? "Collapse the sidebar" : "Open the sidebar";
  localStorage.setItem("agnes-side", open ? "open" : "closed");
}

function closeMenus() {
  $$(".menu-list").forEach((l) => { l.hidden = true; });
  $$("[data-menu]").forEach((b) => b.setAttribute("aria-expanded", "false"));
}

function wire() {
  $("#composer").addEventListener("submit", (e) => { e.preventDefault(); send($("#text").value, files); });
  $("#text").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send($("#text").value, files); }
  });
  $("#text").addEventListener("input", autosize);
  $("#upload").addEventListener("click", () => { closeMenus(); $("#file-input").click(); });
  $("#file-input").addEventListener("change", async (e) => {
    for (const f of e.target.files) await addFile(f);
    e.target.value = "";
    renderFiles();
  });
  // the two composer menus: attach (upload or a sample document) and Agnes's memory (the active rules)
  const menu = $("#samples");
  $$("[data-menu]").forEach((b) => b.addEventListener("click", () => {
    const list = $("#" + b.dataset.menu), open = list.hidden;
    closeMenus();
    list.hidden = !open;
    b.setAttribute("aria-expanded", String(open));
  }));
  document.addEventListener("click", (e) => { if (!e.target.closest(".menu") || e.target.closest("[role=menuitem]")) closeMenus(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeMenus(); });
  $$("[data-sphere]").forEach((el) => { el.innerHTML = SPHERE; });
  $("#reset").addEventListener("click", reset);
  // The composer floats over the end of the thread (the thread blurs away under it), so the thread reserves its height.
  new ResizeObserver(() => document.body.style.setProperty("--dock-h", $(".dock").offsetHeight + "px")).observe($(".dock"));
  setSide(localStorage.getItem("agnes-side") !== "closed");
  $("#side-toggle").addEventListener("click", () => setSide(document.body.classList.contains("side-closed")));
  $("#theme").addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    localStorage.setItem("agnes-theme", next);
  });

  // One listener for everything clickable that is rendered from the state.
  document.addEventListener("click", (e) => {
    const t = e.target;
    if (t.closest("[data-close]")) return closeModal();
    const rm = t.closest("[data-rm]");
    if (rm) { files.splice(+rm.dataset.rm, 1); return renderFiles(); }
    const hp = t.closest("[data-habit-propose]");
    if (hp) return proposeHabit(hp.dataset.habitPropose);
    const hr = t.closest("[data-habit-reject]");
    if (hr) return rejectHabit(hr.dataset.habitReject);
    const hs = t.closest("[data-habit-show]");
    if (hs) {
      closeModal();
      const el = $(`#thread > .item[data-key="a${hs.dataset.habitShow}"]`);
      el?.scrollIntoView({ behavior: "smooth", block: "center" });
      return;
    }
    const ch = t.closest("[data-chat]");
    if (ch) return showChat(ch.dataset.chat ? +ch.dataset.chat : null);
    if (t.closest("[data-open-habits]")) { showChat(null); return openModal({ type: "habits" }); }
    if (t.closest("[data-open-signals]")) { showChat(null); SIG.view = "news"; loadSignals(); return openModal({ type: "signals" }); }
    const sv = t.closest("[data-sig-view]");
    if (sv) { SIG.view = sv.dataset.sigView; return renderModal(); }
    const sn = t.closest("[data-sig-assess]");
    if (sn) return assessNews(sn.dataset.sigAssess);
    if (t.closest("[data-sig-assess-all]")) return assessAll();
    const so = t.closest("[data-open-reply]");
    if (so) return openReply(so.dataset.openReply);
    const sp = t.closest("[data-cand-propose]");
    if (sp) return proposeCandidate(sp.dataset.candPropose);
    const sr = t.closest("[data-cand-reject]");
    if (sr) return rejectCandidate(sr.dataset.candReject);
    const action = t.closest("[data-action]");
    if (action) return action.dataset.action === "approve" ? approve() : discard();
    const tryBtn = t.closest("[data-try]");
    if (tryBtn) return useTry(TRIES[+tryBtn.dataset.try]);
    const step = t.closest("[data-step]");
    if (step && modal?.type === "run") { modal.sel = step.dataset.step; modal.follow = false; return renderModal(); }
    const more = t.closest("[data-more]");
    if (more) {
      const id = more.dataset.more;
      openTexts.has(id) ? openTexts.delete(id) : openTexts.add(id);
      return render();
    }
    const fold = t.closest("[data-toggle-run]");
    if (fold) {
      const id = fold.dataset.toggleRun;
      openRuns.has(id) ? openRuns.delete(id) : openRuns.add(id);
      return render();
    }
    const run = t.closest("[data-open-run]");
    if (run) return openModal({ type: "run", run: +run.dataset.openRun, follow: !run.dataset.at, sel: run.dataset.at });
    const file = t.closest("[data-file][data-run]");
    if (file) {
      // Inside the steps of the same message, the file opens on the right; elsewhere in its own modal.
      if (modal?.type === "run" && modal.run == file.dataset.run) { modal.sel = "file:" + file.dataset.file; modal.follow = false; return renderModal(); }
      return openModal({ type: "file", run: +file.dataset.run, name: file.dataset.file });
    }
    const rule = t.closest("[data-rule]");
    if (rule) return openModal({ type: "rule", id: rule.dataset.rule });
  });
  document.addEventListener("change", (e) => {
    const box = e.target.closest?.("[data-habit-week]");
    if (!box) return;
    const h = habitOf(box.dataset.habitWeek);
    if (!h) return;
    const weeks = chosenWeeks(h);
    box.checked ? weeks.add(+box.value) : weeks.delete(+box.value);
    renderModal();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && modal) { e.preventDefault(); closeModal(); return; }
    if ((e.key === "Enter" || e.key === " ") && e.target.matches(".file-chip[data-file]")) { e.preventDefault(); e.target.click(); return; }
    if (modal?.type === "run" && (e.key === "ArrowDown" || e.key === "ArrowUp") && !e.target.matches("textarea, input")) {
      const keys = [...stepsNow.filter((s) => s.detail).map((s) => s.key)];
      const i = keys.indexOf(modal.sel);
      const next = keys[Math.max(0, Math.min(keys.length - 1, i + (e.key === "ArrowDown" ? 1 : -1)))];
      if (next) { e.preventDefault(); modal.sel = next; modal.follow = false; renderModal(); $(`[data-step="${next}"]`)?.focus(); }
    }
  });
  $("#tries").innerHTML = triesHtml();
  api("/ui/samples").then((r) => {
    menu.innerHTML = r.samples.map((n) => `<button type="button" role="menuitem" data-sample="${esc(n)}">${ICON.doc}${esc(n)}<small>${n.split(".").pop().toUpperCase()}</small></button>`).join("");
    $$("[data-sample]", menu).forEach((b) => b.addEventListener("click", async () => {
      await addSample(b.dataset.sample);
      renderFiles();
      closeMenus();
      $("#text").focus();
    }));
  });
}

wire();
refresh();
poll(false);

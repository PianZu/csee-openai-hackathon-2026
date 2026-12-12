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

const TYPE_NAMES = {
  stock_bound: "Stock limit", line_limit: "Order line limit", total_limit: "Total limit", order_minimum: "Order minimum",
  stock_value_limit: "Stock value limit", lost_sales_limit: "Lost sales limit", data_change: "Data change",
};
const PART_NAMES = {
  purchase: "Purchases", ordering: "Order costs", storage: "Storage", lost_sales: "Lost sales",
  remaining_stock: "Value of stock left at the end", rule_penalties: "Rule penalties",
};
const KIND = {
  proposal: { label: "Proposal", pill: "pill--accent" },
  question: { label: "Question", pill: "pill--warn" },
  data_gap: { label: "Missing data", pill: "pill--warn" },
  decline: { label: "Declined", pill: "pill--err" },
  approved: { label: "Approved", pill: "pill--ok" },
  discarded: { label: "Not applied", pill: "" },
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
};

let S = null;          // last /ui/state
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
    S = await api("/ui/state");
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
function fileIn(source) {
  // A rule's source names the file, sometimes with a section: "policy.pdf, section 4.2".
  const m = [...S.log].reverse().find((e) => e.role === "planner" && (e.files || []).some((f) => source.includes(f)));
  return m ? { run: m.run, name: m.files.find((f) => source.includes(f)) } : null;
}
function allRules() {
  return [...S.live.rules, ...Object.values(S.proposals).flatMap((p) => [...p.new, ...p.removed])];
}

// ---------------------------------------------------------------- render
function render() {
  $("#live-cost").textContent = eur(S.live.summary.cost);
  const n = S.live.rules.length;
  $("#rules-label").textContent = n ? plural(n, "rule") : "No rules yet";
  document.body.classList.toggle("home", !S.log.length && !sending && !S.busy);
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
      items.push({ key: "p" + m.run, alias: "sending", html: youMsg(m.text, m.files, m.run) });
    } else {
      // Same key as the working record of this run: the record turns into the answer instead of being replaced.
      items.push({ key: "a" + m.run, alias: "a-sending", html: agnesMsg(m) });
    }
  }
  const run = S.busy ? S.run : null;
  if (sending && !run) {
    items.push({ key: "sending", html: youMsg(sending.text, sending.files.map((f) => f.name)) });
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
  return TRIES.map((t, i) => `<button class="try" type="button" data-try="${i}">${t.files ? ICON.doc : ""}${esc(t.kind)}</button>`).join("");
}

function fileChip(name, run, removable) {
  const attrs = run ? `data-file="${esc(name)}" data-run="${run}"` : "";
  return `<span class="file-chip" ${attrs} ${run ? 'role="button" tabindex="0"' : ""}>${ICON.doc}${esc(name)}${removable != null ? `<button type="button" class="x" data-rm="${removable}" aria-label="Remove ${esc(name)}">×</button>` : ""}</span>`;
}

function youMsg(text, names, run) {
  const f = (names || []).map((n) => fileChip(n, run)).join("");
  return `<div class="msg msg--you">${f ? `<div class="files">${f}</div>` : ""}${text ? `<div class="bubble">${esc(text)}</div>` : ""}</div>`;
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
    const text = m.text.split("\n\n")[0].replace(/^I understood: /, "");
    const long = text.length > 170;
    const more = openTexts.has(String(m.run));
    body = `<div class="answer" data-k="text"><p class="agnes-text${long && !more ? " clamp" : ""}">${esc(text)}</p>${long ? `<button class="more" type="button" data-more="${m.run}">${more ? "Show less" : "Show more"}</button>` : ""}</div>
      ${outcome === "proposal" ? `<div class="sum" data-k="sum"><b>${eur(c.cost_delta, true)}</b>
        <span>${Math.abs(pct) < 0.05 ? "no change" : `${pct > 0 ? "+" : "−"}${Math.abs(pct).toFixed(1)} %`} · ${eur(c.cost_before)} → ${eur(c.cost_after)}</span>
        <span>${int(c.lines.after)} order lines, was ${int(c.lines.before)}</span></div>` : ""}
      <ul class="rules" data-k="rules">${rules.map((r) => `<li><button type="button" data-rule="${esc(r.id)}"><span class="rid">${esc(r.id)}</span><span>${esc(r.description)}</span>${p.removed.includes(r) ? '<span class="pill pill--err">Removed</span>' : `<span class="rtype">${TYPE_NAMES[r.type] || esc(r.type)}</span>`}</button></li>`).join("")}</ul>`;
  } else {
    body = `<p class="agnes-text" data-k="text">${esc(m.text)}</p>`;
  }
  const info = {
    question: "Agnes asks instead of guessing. The live plan did not change.",
    data_gap: "Agnes reports what the data lacks. The live plan did not change.",
    decline: "No plan can keep this rule. The live plan did not change.",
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
  const rows = steps.length ? steps : [{ key: "x", icon: ICON.think, state: "now", name: "Reading your message", res: "Sending it to Agnes" }];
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
// Each event the recorder saw (model calls, tools, matching to the data) and each check of the service is one step.
function runSteps(run, outcome) {
  const steps = [];
  if (!run) return steps;
  const dur = (e) => (e.ended ?? S.now) - e.started;
  const p = S.proposals[run.id];
  (run.events || []).forEach((e, n) => {
    const live = !e.ended;
    const key = "e" + n;
    if (e.kind === "context") {
      steps.push({ key, icon: ICON.db, state: "done", name: "Loaded the planning data", res: `${S.workspace.products} products, ${S.workspace.suppliers} suppliers, ${plural(S.live.rules.length, "rule")}`,
        time: 0, detail: () => dContext(e) });
    } else if (e.kind === "llm") {
      const submit = (e.tool_calls || []).find((c) => c.name === "SubmitAnswer");
      const tools = (e.tool_calls || []).filter((c) => c.name !== "SubmitAnswer");
      let name = "Thinking", res = "Working…";
      if (!live && e.error) { name = "Model call failed"; res = e.error; }
      else if (!live && submit) {
        const a = submit.args || {};
        const k = (a.changes || []).reduce((sum, c) => sum + (c.rules || []).length, 0);
        name = "Wrote its answer"; res = `${KIND[a.type]?.label || a.type}${k ? ` · ${k} rule ${k === 1 ? "entry" : "entries"}` : ""}`;
      } else if (!live) { name = "Decided what to look up"; res = tools.map((c) => c.name).join(", "); }
      steps.push({ key, icon: submit ? ICON.write : ICON.think, state: live ? "now" : e.error ? "stop" : "done", name, res, time: dur(e), detail: () => dLlm(e) });
    } else if (e.kind === "tool") {
      const out = e.output || "";
      if (e.name === "read_attachment") {
        steps.push({ key, icon: ICON.doc, state: live ? "now" : e.error ? "stop" : "done", name: `Read ${e.args?.name || "the attachment"}`,
          res: live ? "Reading…" : `${int(out.length)} characters as plain text`, time: dur(e), detail: () => dRead(e, run) });
      } else if (e.name === "weeks_for_dates") {
        const m = out.match(/Weeks? ([\d, ]+) overlap/);
        steps.push({ key, icon: ICON.cal, state: live ? "now" : "done", name: "Turned dates into planning weeks",
          res: live ? "Working…" : m ? "Weeks " + m[1] : "Done", time: dur(e), detail: () => dTool(e) });
      } else {
        steps.push({ key, icon: ICON.cpu, state: live ? "now" : "done", name: `Used ${e.name}`, res: live ? "Working…" : "Done", time: dur(e), detail: () => dTool(e) });
      }
    } else if (e.kind === "resolve") {
      const added = e.changes?.add || [];
      let state = "done", res = "Working…";
      if (!live && e.reply) { state = "note"; res = KIND[e.reply.type]?.label || e.reply.type; }
      else if (!live) {
        const products = new Set(added.flatMap((r) => (r.scope?.products ?? Object.keys(S.workspace.names.products)).map(String)));
        res = `${plural(products.size, "product")} in scope`;
        if (p?.notes?.length) { state = "note"; res += ` · ${plural(p.notes.length, "data note")}`; }
      }
      steps.push({ key, icon: ICON.link, state: live ? "now" : state, name: "Matched the rule to the data", res, time: dur(e), detail: () => dResolve(e, p) });
    }
  });
  for (const s of run.steps || []) {
    if (s.key === "read") continue;
    const r = s.result || {};
    const live = !s.ended;
    if (s.key === "conflicts") {
      const bad = (r.findings || []).length > 0;
      steps.push({ key: "s" + s.key, icon: ICON.shield, state: live ? "now" : bad ? (outcome === "decline" ? "stop" : "note") : "done",
        name: "Checked conflicts and capacity", res: live ? "Checking…" : bad ? (r.conflict_with?.length ? "Conflict with " + r.conflict_with.join(", ") : "Impossible") : `No conflict with ${plural(Math.max(0, (r.checked || []).length - (p?.new.length || 1)), "active rule")}`,
        time: dur(s), detail: () => dConflicts(s) });
    } else if (s.key === "solve" || s.key === "alone") {
      const ok = r.status === "feasible";
      steps.push({ key: "s" + s.key, icon: ICON.grid, state: live ? "now" : ok ? "done" : "stop",
        name: s.key === "solve" ? "Solved the whole plan" : "Tried the new rule on its own",
        res: live ? "Solving…" : ok ? (r.cost != null ? `Cheapest plan ${eur(r.cost)}` : "Plan found") : "No plan", time: r.seconds ?? dur(s), detail: () => dSolve(s, p) });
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
    if (!have.has("conflicts")) steps.push({ key: "sconflicts", icon: ICON.shield, state: "queued", name: "Check conflicts and capacity", res: "Next, with numbers", final: true });
    if (!have.has("solve")) steps.push({ key: "ssolve", icon: ICON.grid, state: "queued", name: "Solve the whole plan", res: "Next, with CP-SAT", final: true });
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

function dContext(e) {
  const user = e.messages.find((m) => m.role === "human")?.content || "";
  const system = e.messages.find((m) => m.role === "system")?.content || "";
  return { icon: ICON.db, title: "Loaded the planning data", sub: "Read-only query of db.sqlite · no model",
    body: `<p class="why">Before the model reads your message, Agnes loads the catalog straight from the database: every product, every supplier with its country as stored, which supplier delivers which product, the warehouses with their capacity and the 13 planning weeks. The active rules and the conversation come with it. The model can only use ids from this list.</p>
      ${sec("What the model was given", `${int(user.length)} characters`, textBlock(user))}
      <details><summary>Instructions for the model (system prompt, ${int(system.length)} characters)</summary>${textBlock(system)}</details>` };
}

function dLlm(e) {
  const calls = e.tool_calls || [];
  const submit = calls.find((c) => c.name === "SubmitAnswer");
  const body = [`<p class="why">${submit ? "The model ends its work with one structured answer: a reply type and rule entries built only from the general rule types. It cannot write or run code." : "The model decided it needs more information and called read-only tools. It can read the attached files and turn dates into planning weeks, nothing else."}</p>`,
    kv([["Model", esc(e.model || S.model)], ["Call", `#${e.number}`], ["Time", secs((e.ended ?? S.now) - e.started)],
      ["Tokens", e.tokens?.input != null ? `${int(e.tokens.input)} in · ${int(e.tokens.output)} out` : ""], ["Error", e.error ? esc(e.error) : ""]])];
  if (submit) {
    const a = submit.args || {};
    body.push(sec("Reply type", "", `<span class="pill ${KIND[a.type]?.pill || ""}">${KIND[a.type]?.label || esc(a.type)}</span>`));
    body.push(sec("What it answers", "", `<p class="why" style="white-space:pre-wrap">${esc(a.text)}</p>`));
    if ((a.changes || []).length) body.push(sec("Rule entries it wrote", "before matching to the data", `<pre class="json">${jsonHtml(a.changes)}</pre>`));
  } else {
    body.push(sec("Tool calls", "", calls.map((c) => `<pre class="json">${esc(c.name)}(${jsonHtml(c.args)})</pre>`).join("")));
  }
  // Only plain text from the model; its reasoning arrives encrypted and is not shown.
  if (e.text && e.text.trim() && !/^[\[{]/.test(e.text.trim())) body.push(sec("Text of the model", "", textBlock(e.text)));
  return { icon: submit ? ICON.write : ICON.think, tone: e.error ? "stop" : "done", title: submit ? "Wrote its answer" : "Decided what to look up",
    sub: `${e.model || S.model} · model call ${e.number}`, body: body.join("") };
}

function dRead(e, run) {
  const file = e.args?.name || "";
  return { icon: ICON.doc, title: `Read ${file}`, sub: "Tool read_attachment · plain code, no model",
    body: `<p class="why">Code turns the file into plain text, the same way every time: emails keep their headers and the whole thread, tables keep one row per line, PDFs keep their pages. The text below is exactly what the model read. Compare it with the original.</p>
      <div><div class="seg" role="tablist"><button type="button" data-ftab="read" aria-selected="true">What Agnes read</button><button type="button" data-ftab="orig" aria-selected="false">Original file</button></div></div>
      <div data-fpane="read">${textBlock(e.output || e.error || "")}</div><div data-fpane="orig" hidden></div>`,
    mount: (el) => {
      const orig = $('[data-fpane="orig"]', el);
      $$("[data-ftab]", el).forEach((b) => b.addEventListener("click", async () => {
        $$("[data-ftab]", el).forEach((x) => x.setAttribute("aria-selected", String(x === b)));
        $('[data-fpane="read"]', el).hidden = b.dataset.ftab !== "read";
        orig.hidden = b.dataset.ftab !== "orig";
        if (b.dataset.ftab === "orig" && !orig.dataset.done) { orig.dataset.done = "1"; orig.innerHTML = await fileView(run.id, file); }
      }));
    } };
}

function dTool(e) {
  const weeks = e.name === "weeks_for_dates";
  return { icon: weeks ? ICON.cal : ICON.cpu, title: weeks ? "Turned dates into planning weeks" : `Used ${e.name}`, sub: `Tool ${e.name} · plain code, no model`,
    body: `${weeks ? `<p class="why">Planners write dates, the plan counts weeks (Monday to Sunday, week 1 starts on 4 Jan 2027). Code does this conversion, so the same dates always give the same weeks.</p>` : ""}
      ${sec("Input", "", `<pre class="json">${jsonHtml(e.args)}</pre>`)}${sec("Output", "", textBlock(e.output || e.error || ""))}` };
}

function intentText(intent) {
  // The scope as the model said it, without the empty fields: "products categories: Pantry".
  const parts = [];
  const walk = (v, path) => {
    if (v == null || (Array.isArray(v) && !v.length) || v === false) return;
    if (typeof v === "object" && !Array.isArray(v)) { Object.entries(v).forEach(([k, x]) => walk(x, [...path, k])); return; }
    parts.push(`${path.join(" ").replace(/_/g, " ")}: ${Array.isArray(v) ? v.join(", ") : v}`);
  };
  walk(intent, []);
  return parts.join(" · ");
}

function weeksText(weeks) {
  if (!weeks?.length) return "every week";
  const contiguous = weeks.every((w, i) => i === 0 || w === weeks[i - 1] + 1);
  return contiguous && weeks.length > 2 ? `weeks ${weeks[0]}–${weeks[weeks.length - 1]}` : `week${weeks.length > 1 ? "s" : ""} ${weeks.join(", ")}`;
}

function paramsText(params) {
  return Object.entries(params || {}).filter(([, v]) => v !== null && v !== undefined)
    .map(([k, v]) => `${k.replace(/_/g, " ")}: ${typeof v === "object" ? Object.entries(v).map(([a, b]) => `${b} ${a === "value" ? "" : a}`).join(" ").trim() : v}`).join(" · ");
}

const live = (e) => !e.ended;
function dResolve(e, p) {
  const added = e.changes?.add || [];
  const removed = e.changes?.remove || [];
  const names = (table, ids, all) => (ids == null ? `<span class="muted">${all}</span>` : esc(ids.map((i) => nameOf(table, i)).join(", ")));
  const body = [`<p class="why">Plain code, no model. Each name the model used (a category, a supplier, a country) becomes ids from the database, and the values the rule needs are checked. When the data cannot answer, Agnes does not guess: a supplier without a country, a country written as a code, or a missing lead time becomes a question or a missing-data report.</p>`];
  if (e.reply) body.push(`<div class="callout callout--warn"><b>${KIND[e.reply.type]?.label || esc(e.reply.type)}:</b> ${esc(e.reply.text)}</div>`);
  for (const r of added) {
    const sc = r.scope || {};
    body.push(`<div class="box"><div class="box-head"><span class="pill">${TYPE_NAMES[r.type] || esc(r.type)}</span>${esc(r.description)}</div>
      ${kv([["Said as", esc(intentText(r.intent)) || '<span class="muted">–</span>'], ["Products", names("products", sc.products, "all")], ["Suppliers", sc.suppliers ? names("suppliers", sc.suppliers) : ""],
        ["Warehouses", names("warehouses", sc.warehouses, "all")], ["Weeks", sc.weeks ? esc(weeksText(sc.weeks)) : '<span class="muted">all</span>'], ["Values", esc(paramsText(r.params))]])}</div>`);
  }
  if (removed.length) body.push(sec("Rules to remove", "", esc(removed.join(", "))));
  // Data checks: what the database lacks or holds oddly, and whether it touches this rule.
  const notes = p?.notes || [];
  const issues = S.issues || [];
  if (!live(e)) {
    body.push(sec("Data checks", `${plural(issues.length, "known issue")} in the database`,
      (e.reply ? "" : notes.length ? notes.map((n) => `<div class="callout callout--warn">${esc(n)}</div>`).join("") : `<div class="callout callout--ok">None of the known data issues affects this rule.</div>`)
      + `<ul class="list">${issues.map((i) => `<li><span class="dot" style="--c:var(--warn)"></span><span>${esc(i.text[0].toUpperCase() + i.text.slice(1))}</span></li>`).join("")}</ul>`));
  }
  if (added.length) body.push(`<details><summary>Stored entries as JSON · what GET /rules returns after approval</summary><pre class="json">${jsonHtml(added)}</pre></details>`);
  return { icon: ICON.link, tone: e.reply || notes.length ? "note" : "done", title: "Matched the rule to the data", sub: "rules/compile.py and rules/scope.py · no model", body: body.join("") };
}

function dConflicts(s) {
  const r = s.result || {};
  const bad = (r.findings || []).length;
  return { icon: ICON.shield, tone: bad ? "note" : "done", title: "Checked conflicts and capacity", sub: "rules/feasibility.py · numbers, no model",
    body: `<p class="why">Fast checks with numbers before the solver runs. A minimum stock above a maximum stock for the same product and week means two rules contradict each other, so Agnes asks which one wins. Minimum stocks that add up to more than a warehouse holds make the rule impossible, so Agnes declines it.</p>
      ${kv([["Rules checked", esc((r.checked || []).join(", ") || "–")], ["Result", bad ? `<span class="pill pill--warn">${r.conflict_with?.length ? "Conflict with " + esc(r.conflict_with.join(", ")) : "Impossible"}</span>` : '<span class="pill pill--ok">No conflict</span>'], ["Time", secs((s.ended ?? S.now) - s.started)]])}
      ${bad ? sec("What it found", "", `<div class="callout callout--warn">${r.findings.length > 1 ? `<ul class="found">${r.findings.map((f) => `<li>${esc(f)}</li>`).join("")}</ul>` : esc(r.findings[0])}</div>`) : ""}` };
}

function dSolve(s, p) {
  const r = s.result || {};
  const gap = r.cost && r.lower_bound != null ? ((r.cost - r.lower_bound) / r.cost) * 100 : null;
  const body = [`<p class="why">${s.key === "solve" ? "Every rule adds its constraints to the same planning model. The solver looks for the cheapest plan that obeys all of them, starting from the live plan. Only a rule set with a plan becomes a proposal. The time budget is deterministic, so the same rules and data always give the same plan." : "The whole rule set had no plan. Solving the new rule alone tells a conflict with the active rules (a question) from a rule that is impossible on its own (a decline)."}</p>`,
    kv([["Result", r.status === "feasible" ? '<span class="pill pill--ok">Plan found</span>' : (s.ended ? `<span class="pill pill--err">${esc(r.status || "no plan")}</span>` : '<span class="pill">Solving…</span>')], ["Solver status", esc(r.solver_status || "")],
      ["Cost", r.cost != null ? eur(r.cost) : ""], ["Lower bound", r.lower_bound != null && gap != null ? `${eur(r.lower_bound)} <span class="muted">· at most ${gap.toFixed(2)} % above the optimum</span>` : ""],
      ["Order lines", r.order_lines != null ? int(r.order_lines) : ""], ["Rules", esc((r.rules || []).join(", "))], ["Budget", r.budget ? `${r.budget} deterministic seconds` : ""], ["Wall time", secs(r.seconds ?? ((s.ended ?? S.now) - s.started))]])];
  if (s.key === "solve" && p) body.push(impact(p));
  return { icon: ICON.grid, tone: r.status === "feasible" || !s.ended ? "done" : "stop", title: s.key === "solve" ? "Solved the whole plan" : "Tried the new rule on its own",
    sub: "CP-SAT (OR-Tools) · rules/engine.py", body: body.join(""), mount: () => p && drawChart(p.compare.stock_by_week) };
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
  const f = r.source && r.source !== "message" ? fileIn(r.source) : null;
  return { title: `${r.id} · ${TYPE_NAMES[r.type] || r.type}`, sub: r.source && r.source !== "message" ? `From ${r.source}` : "From a message",
    body: `<p style="margin:0;font-size:16px">${esc(r.description)}</p>
      ${r.source_text ? `<p class="quote">“${esc(r.source_text)}”</p>` : ""}
      ${f ? `<div><button class="btn" type="button" data-file="${esc(f.name)}" data-run="${f.run}">${ICON.doc.replace("<svg", '<svg width="14" height="14"')} Open ${esc(f.name)}</button></div>` : ""}
      ${sec("What the solver enforces", "the rule with ids and values resolved", `<p class="why" style="white-space:pre-wrap">${esc(r.text)}</p>`)}
      ${sec("Stored entry", "data, not code · GET /rules returns this", `<pre class="json">${jsonHtml(r.data)}</pre>`)}` };
}

function dRules() {
  const rules = S.live.rules;
  return { title: rules.length ? plural(rules.length, "active rule") : "No rules yet", sub: "Stored as data · GET /rules returns them",
    body: rules.length ? rules.map((r) => `<button class="box" type="button" data-rule="${esc(r.id)}" style="border:0;text-align:left;cursor:pointer"><div class="box-head"><span class="pill">${esc(r.id)} · ${TYPE_NAMES[r.type] || esc(r.type)}</span><span class="muted" style="font-weight:400">${r.source && r.source !== "message" ? "from " + esc(r.source) : "from a message"}</span></div>${esc(r.description)}</button>`).join("")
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

async function approve() {
  $$('[data-action="approve"]').forEach((b) => { b.disabled = true; });
  const ids = (S.pending?.new || []).map((r) => r.id);
  await api("/approve", {});
  await refresh();
  if (modal?.type === "run") { modal.detailKey = ""; renderModal(); }
  toast(`${ids.join(", ") || "The change"} is live. GET /plan returns the approved plan.`);
}

async function discard() {
  await api("/ui/discard", {});
  await refresh();
  if (modal?.type === "run") { modal.detailKey = ""; renderModal(); }
  toast("Proposal discarded. The live plan did not change.", "var(--ink-3)");
}

async function reset() {
  if (!confirm("Start a new session? All rules are removed and the plan goes back to the basic plan.")) return;
  await api("/reset", {});
  files = []; renderFiles();
  if (modal) closeModal();
  await refresh();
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

function wire() {
  $("#composer").addEventListener("submit", (e) => { e.preventDefault(); send($("#text").value, files); });
  $("#text").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send($("#text").value, files); }
  });
  $("#text").addEventListener("input", autosize);
  $("#attach").addEventListener("click", () => $("#file-input").click());
  $("#file-input").addEventListener("change", async (e) => {
    for (const f of e.target.files) await addFile(f);
    e.target.value = "";
    renderFiles();
  });
  const menu = $("#samples"), mb = $("#samples-btn");
  mb.addEventListener("click", () => { menu.hidden = !menu.hidden; mb.setAttribute("aria-expanded", String(!menu.hidden)); });
  document.addEventListener("click", (e) => { if (!e.target.closest(".menu")) { menu.hidden = true; mb.setAttribute("aria-expanded", "false"); } });
  $$("[data-sphere]").forEach((el) => { el.innerHTML = SPHERE; });
  $("#reset").addEventListener("click", reset);
  // The composer floats over the end of the thread (the thread blurs away under it), so the thread reserves its height.
  new ResizeObserver(() => document.body.style.setProperty("--dock-h", $(".dock").offsetHeight + "px")).observe($(".dock"));
  $("#rules-btn").addEventListener("click", () => openModal({ type: "rules" }));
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
      menu.hidden = true;
      $("#text").focus();
    }));
  });
}

wire();
refresh();
poll(false);

"use strict";
// Test harness. Runs static/ledger.js against a tiny fake DOM and a fake fetch, then prints
// what the page did as JSON. The answers the fake fetch gives were captured from the real
// API by test_ledger_script.py. Usage: node ledger_harness.js index.html ledger.js fixtures.json

const fs = require("fs");
const vm = require("vm");

const [htmlPath, scriptPath, fixturePath] = process.argv.slice(2);
const html = fs.readFileSync(htmlPath, "utf8");
const script = fs.readFileSync(scriptPath, "utf8");
const fixtures = JSON.parse(fs.readFileSync(fixturePath, "utf8"));
const clone = (value) => JSON.parse(JSON.stringify(value));
const LEDGER_KEY = "GET /api/erp/ledger ";

class Element {
  constructor(tag, page) {
    this.page = page;
    this.tagName = tag;
    this.id = "";
    this.className = "";
    this.children = [];
    this.attributes = {};
    this.listeners = {};
    this._text = "";
    this.hidden = false;
    this.disabled = false;
    this.scrolled = 0;
  }
  appendChild(child) {
    if (child.tagName === "#fragment") { this.children.push(...child.children); child.children = []; return child; }
    this.children.push(child);
    return child;
  }
  removeChild(child) { this.children = this.children.filter((item) => item !== child); return child; }
  get firstChild() { return this.children.length > 0 ? this.children[0] : null; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) { return name in this.attributes ? this.attributes[name] : null; }
  addEventListener(type, handler) { (this.listeners[type] = this.listeners[type] || []).push(handler); }
  insertAdjacentElement(position, element) {
    if (element.id) this.page.byId.set(element.id, element);
    return element;
  }
  scrollIntoView(options) { this.scrolled += 1; this.page.scrolls.push({ element: this, options }); }
  get textContent() { return this._text + this.children.map((child) => child.textContent).join(""); }
  set textContent(value) { this._text = String(value); this.children = []; }
  set innerHTML(value) { throw new Error("innerHTML was used"); }
  set outerHTML(value) { throw new Error("outerHTML was used"); }
  set style(value) { throw new Error("style was used"); }
  get style() { throw new Error("style was used"); }
}

function parseAttributes(text) {
  const attributes = {};
  text.replace(/([\w-]+)(?:="([^"]*)")?/g, (whole, name, value) => { attributes[name] = value === undefined ? "" : value; return whole; });
  return attributes;
}

function buildPage() {
  const page = { byId: new Map(), created: [], requests: [], scrolls: [], listeners: {} };
  const pattern = /<([a-z0-9]+)\b([^>]*)>/g;
  let match;
  while ((match = pattern.exec(html)) !== null) {
    const attributes = parseAttributes(match[2]);
    if (!attributes.id) continue;
    const element = new Element(match[1], page);
    element.id = attributes.id;
    element.className = attributes.class || "";
    element.hidden = "hidden" in attributes;
    if ("href" in attributes) element.attributes.href = attributes.href;
    if ("role" in attributes) element.attributes.role = attributes.role;
    page.byId.set(element.id, element);
  }
  page.document = {
    readyState: "complete",
    getElementById: (id) => page.byId.get(id) || null,
    createElement: (tag) => { page.created.push(tag); return new Element(tag, page); },
    createDocumentFragment: () => new Element("#fragment", page),
    addEventListener: (type, handler) => { (page.listeners[type] = page.listeners[type] || []).push(handler); },
  };
  page.el = (id) => page.byId.get(id);
  return page;
}

const tick = () => new Promise((resolve) => setImmediate(resolve));
async function settle() { for (let index = 0; index < 40; index += 1) await tick(); }
async function click(element) {
  for (const handler of element.listeners.click || []) handler({ preventDefault() {}, target: element });
  await settle();
}
async function dispatch(page, type, detail) {
  for (const handler of page.listeners[type] || []) handler({ type, detail });
  await settle();
}

// `answers` maps "METHOD /path source" to one answer, or to a list used one per request
// (the last one repeats). An answer is { status, body } or the string "network".
async function startPage(answers) {
  const page = buildPage();
  const counters = {};
  const fetchStub = async (path, init) => {
    const method = (init && init.method) || "GET";
    const url = new URL(path, "http://test.local");
    const key = method + " " + url.pathname + " " + (url.searchParams.get("source") || "");
    page.requests.push(method + " " + url.pathname + url.search);
    let answer = answers[key];
    if (Array.isArray(answer)) {
      const index = Math.min(counters[key] || 0, answer.length - 1);
      counters[key] = (counters[key] || 0) + 1;
      answer = answer[index];
    }
    if (answer === "network") throw new TypeError("network down");
    const found = answer || { status: 404, body: { stage: "http", message: "Not Found" } };
    return { ok: found.status < 400, status: found.status, json: async () => found.body };
  };
  vm.runInNewContext(script, { document: page.document, fetch: fetchStub, encodeURIComponent, URL, Promise, console });
  await settle();
  return page;
}

// ---- reading the page ------------------------------------------------------------------------
function walk(node, found) { found.push(node); node.children.forEach((child) => walk(child, found)); return found; }
const descendants = (node) => walk(node, []).slice(1);
const rows = (page) => page.el("ledger-body").children.map((tr) => tr.children.map((td) => td.textContent));
const hidden = (page, id) => page.el(id).hidden;
const ok = (body) => ({ status: 200, body });
const summaryTables = (page, id) => page.el(id).children.map((wrap) => {
  const table = wrap.children[0];
  const [caption, head, body] = table.children;
  return { caption: caption.textContent, headers: head.children[0].children.map((th) => th.textContent), rows: body.children.map((tr) => tr.children.map((td) => td.textContent)) };
});

function view(page) {
  const error = page.el("ledger-error");
  return {
    sectionHidden: hidden(page, "ledger-section"), emptyHidden: hidden(page, "ledger-empty"), scrollHidden: hidden(page, "ledger-scroll"),
    bannerHidden: hidden(page, "ledger-demo-banner"), demoButtonHidden: hidden(page, "ledger-demo-button"),
    sourceButtonHidden: hidden(page, "ledger-source-button"), demoButtonDisabled: page.el("ledger-demo-button").disabled,
    exportHref: page.el("ledger-export").getAttribute("href"), live: page.el("ledger-live").textContent,
    error: error ? { text: error.textContent, hidden: error.hidden, role: error.getAttribute("role") } : null,
    notes: page.el("ledger-notes") ? page.el("ledger-notes").children.map((n) => n.textContent) : [],
    requests: page.requests.slice(),
  };
}

function marked(page) {
  return page.el("ledger-body").children.map((tr, index) => ({ index, className: tr.className, cell: tr.children[0].textContent }))
    .filter((r) => r.className.split(" ").includes("ledger-new"));
}

function links(page) {
  return page.el("ledger-body").children.map((tr) => {
    const anchors = descendants(tr.children[8]).filter((n) => n.tagName === "a");
    return anchors.length ? { text: anchors[0].textContent, href: anchors[0].getAttribute("href") } : null;
  });
}

function created(page) { return Array.from(new Set(page.created)).sort(); }

// ---- scenarios -------------------------------------------------------------------------------------
const scenarios = {};
const LEDGER_REAL = LEDGER_KEY + "real";
const LEDGER_DEMO = LEDGER_KEY + "demo";

scenarios.first_load_draws_rows_totals_and_products = async () => {
  const page = await startPage({ [LEDGER_REAL]: ok(fixtures.real_two) });
  return { ...view(page), rows: rows(page), totals: summaryTables(page, "ledger-totals"), products: summaryTables(page, "ledger-products"), links: links(page), tags: created(page) };
};

scenarios.an_empty_real_source_shows_the_empty_text_and_the_demo_button = async () => {
  const page = await startPage({ [LEDGER_REAL]: ok(fixtures.real_empty) });
  return { ...view(page), rows: rows(page), totals: summaryTables(page, "ledger-totals"), products: summaryTables(page, "ledger-products") };
};

scenarios.load_demo_data_posts_once_and_switches_to_demo = async () => {
  const page = await startPage({ [LEDGER_REAL]: ok(fixtures.real_empty), "POST /api/erp/demo ": ok(fixtures.seed), [LEDGER_DEMO]: ok(fixtures.demo) });
  await click(page.el("ledger-demo-button"));
  const demo = { ...view(page), rows: rows(page).length, posts: page.requests.filter((r) => r.startsWith("POST")) };
  await click(page.el("ledger-source-button"));
  return { demo, back: view(page), backRows: rows(page).length };
};

scenarios.an_approval_fetches_once_highlights_scrolls_and_announces = async () => {
  const page = await startPage({ [LEDGER_REAL]: [ok(fixtures.real_two), ok(fixtures.real_three)] });
  const before = page.requests.length;
  await dispatch(page, "receipt-approved", { recordId: fixtures.new_id, pack: "receipt_checker", store: fixtures.new_store });
  const first = {
    ...view(page), fetches: page.requests.length - before, rows: rows(page).length, marked: marked(page),
    scrolls: page.scrolls.map((s) => ({ row: page.el("ledger-body").children.indexOf(s.element), options: s.options })),
  };
  await dispatch(page, "pack-selected", { pack: "receipt_checker" });
  return { first, afterNextRedraw: marked(page) };
};

scenarios.an_approval_of_one_item_says_row_in_the_singular = async () => {
  const page = await startPage({ [LEDGER_REAL]: [ok(fixtures.real_two), ok(fixtures.real_one_new)] });
  await dispatch(page, "receipt-approved", { recordId: fixtures.new_id, pack: "receipt_checker", store: fixtures.new_store });
  return { live: page.el("ledger-live").textContent, marked: marked(page).length };
};

scenarios.events_for_other_packs_cause_no_request = async () => {
  const page = await startPage({ [LEDGER_REAL]: ok(fixtures.real_two) });
  const before = page.requests.length;
  await dispatch(page, "receipt-approved", { recordId: "x", pack: "repo_necromancer", store: "S" });
  await dispatch(page, "receipt-approved", {});
  return { extra: page.requests.length - before, live: page.el("ledger-live").textContent, listening: Object.keys(page.listeners).sort() };
};

scenarios.selecting_another_pack_hides_the_section_and_receipt_checker_shows_it = async () => {
  const page = await startPage({ [LEDGER_REAL]: ok(fixtures.real_two) });
  await dispatch(page, "pack-selected", { pack: "repo_necromancer" });
  const away = { hidden: hidden(page, "ledger-section"), requests: page.requests.length };
  await dispatch(page, "pack-selected", { pack: "receipt_checker" });
  return { away, back: { hidden: hidden(page, "ledger-section"), requests: page.requests.length } };
};

scenarios.a_404_on_load_keeps_the_section_hidden = async () => {
  const page = await startPage({});
  return { ...view(page), rows: rows(page) };
};

scenarios.a_failed_fetch_keeps_the_rows_and_shows_an_alert = async () => {
  const network = await startPage({ [LEDGER_REAL]: [ok(fixtures.real_two), "network"] });
  const rowsBefore = rows(network).length;
  await dispatch(network, "receipt-approved", { recordId: fixtures.new_id, pack: "receipt_checker", store: fixtures.new_store });
  const server = await startPage({ [LEDGER_REAL]: [ok(fixtures.real_two), { status: 500, body: { message: "down" } }] });
  await dispatch(server, "receipt-approved", { recordId: fixtures.new_id, pack: "receipt_checker", store: fixtures.new_store });
  const recovered = await startPage({ [LEDGER_REAL]: [ok(fixtures.real_two), "network", ok(fixtures.real_three)] });
  await dispatch(recovered, "receipt-approved", { recordId: fixtures.new_id, pack: "receipt_checker", store: fixtures.new_store });
  await dispatch(recovered, "pack-selected", { pack: "receipt_checker" });
  return { rowsBefore, network: { ...view(network), rows: rows(network).length, live: network.el("ledger-live").textContent },
           server: { ...view(server), rows: rows(server).length }, recovered: { ...view(recovered), rows: rows(recovered).length } };
};

scenarios.skipped_and_truncated_are_reported_in_words = async () => {
  const body = clone(fixtures.real_two);
  body.skipped = 2; body.truncated = true;
  const one = clone(fixtures.real_two);
  one.skipped = 1;
  const page = await startPage({ [LEDGER_REAL]: ok(body) });
  const single = await startPage({ [LEDGER_REAL]: ok(one) });
  return { notes: view(page).notes, single: view(single).notes };
};

scenarios.hostile_text_stays_text_and_the_audit_link_uses_an_encoded_id = async () => {
  const body = clone(fixtures.real_two);
  const hostile = "<img src=x onerror=alert(1)>";
  const id = "a b&c/#<x>";
  body.lines.forEach((line) => { line.store = hostile; line.name = "<script>alert(2)</script>"; });
  body.lines[0].record_id = id;
  body.products[0].name = hostile;
  body.totals[0].currency = "<b>";
  const page = await startPage({ [LEDGER_REAL]: ok(body) });
  await dispatch(page, "receipt-approved", { recordId: id, pack: "receipt_checker", store: hostile });
  return { hostile, id, rows: rows(page)[0], live: page.el("ledger-live").textContent, links: links(page), tags: created(page),
           product: summaryTables(page, "ledger-products")[0].rows[0][0], currency: summaryTables(page, "ledger-totals")[0].rows[0][0] };
};

(async () => {
  const report = {};
  for (const [name, run] of Object.entries(scenarios)) {
    try { report[name] = await run(); } catch (error) { report[name] = { crashed: String(error && error.stack || error) }; }
  }
  process.stdout.write(JSON.stringify(report));
})();

"use strict";
// Test harness. Runs static/erp.js against a tiny fake DOM and a fake fetch, then prints
// what the page did as JSON. The answers the fake fetch gives were captured from the real
// API by test_erp_page.py. Usage: node erp_harness.js erp.html erp.js fixtures.json

const fs = require("fs");
const vm = require("vm");

const [htmlPath, scriptPath, fixturePath] = process.argv.slice(2);
const html = fs.readFileSync(htmlPath, "utf8");
const script = fs.readFileSync(scriptPath, "utf8");
const fixtures = JSON.parse(fs.readFileSync(fixturePath, "utf8"));
const clone = (value) => JSON.parse(JSON.stringify(value));
const EXPORT_IDS = ["export-records-json", "export-records-csv", "export-products-json", "export-products-csv"];

class Element {
  constructor(tag, page, ns) {
    this.page = page;
    this.namespace = ns || null;
    this.tagName = tag;
    this.id = "";
    this.className = "";
    this.children = [];
    this.attributes = {};
    this.listeners = {};
    this._text = "";
    this._value = undefined;
    this.hidden = false;
    this.disabled = false;
    this.checked = false;
    this.type = "";
    this.name = "";
  }
  appendChild(child) { this.children.push(child); return child; }
  removeChild(child) { this.children = this.children.filter((item) => item !== child); return child; }
  get firstChild() { return this.children.length > 0 ? this.children[0] : null; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) { return name in this.attributes ? this.attributes[name] : null; }
  addEventListener(type, handler) { (this.listeners[type] = this.listeners[type] || []).push(handler); }
  focus() { this.page.focused = this.id; }
  get textContent() { return this._text + this.children.map((child) => child.textContent).join(""); }
  set textContent(value) { this._text = String(value); this.children = []; }
  get value() { return this._value === undefined ? "" : this._value; }
  set value(next) { this._value = String(next); }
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
  const page = { byId: new Map(), byName: new Map(), created: [], createdNS: [], focused: null, requests: [], listeners: {} };
  const pattern = /<([a-z0-9]+)\b([^>]*)>/g;
  let match;
  while ((match = pattern.exec(html)) !== null) {
    const attributes = parseAttributes(match[2]);
    if (!attributes.id && attributes.type !== "radio") continue;
    const element = new Element(match[1], page);
    element.id = attributes.id || "";
    element.hidden = "hidden" in attributes;
    element.type = attributes.type || "";
    element.name = attributes.name || "";
    element.checked = "checked" in attributes;
    if ("value" in attributes) element._value = attributes.value;
    if ("href" in attributes) element.attributes.href = attributes.href;
    if ("aria-pressed" in attributes) element.attributes["aria-pressed"] = attributes["aria-pressed"];
    if ("role" in attributes) element.attributes.role = attributes.role;
    if (element.id === "theme-button") element._text = "Halloween theme: on";
    if (element.id) page.byId.set(element.id, element);
    if (element.name) page.byName.set(element.name, (page.byName.get(element.name) || []).concat(element));
  }
  const root = new Element("html", page);
  const htmlTag = /<html\b([^>]*)>/.exec(html);
  if (htmlTag) for (const [name, value] of Object.entries(parseAttributes(htmlTag[1]))) root.setAttribute(name, value);
  page.document = {
    documentElement: root,
    readyState: "complete",
    addEventListener: () => {},
    getElementById: (id) => page.byId.get(id) || null,
    querySelectorAll: (selector) => {
      const found = /^input\[name="(\w+)"\]$/.exec(selector);
      return found ? page.byName.get(found[1]) || [] : [];
    },
    createElement: (tag) => { page.created.push(tag); return new Element(tag, page); },
    createElementNS: (ns, tag) => { page.createdNS.push(ns + " " + tag); return new Element(tag, page, ns); },
  };
  page.el = (id) => page.byId.get(id);
  return page;
}

const tick = () => new Promise((resolve) => setImmediate(resolve));
async function settle() { for (let index = 0; index < 40; index += 1) await tick(); }
async function fire(element, type) {
  for (const handler of element.listeners[type] || []) handler({ preventDefault() {}, target: element });
  await settle();
}

async function startPage(overrides, hash) {
  const page = buildPage();
  const answers = Object.assign({}, fixtures.responses, overrides || {});
  const fetchStub = async (path, init) => {
    const method = (init && init.method) || "GET";
    const url = new URL(path, "http://test.local");
    const key = method + " " + url.pathname + " " + (url.searchParams.get("source") || "");
    page.requests.push({ method, path, key, params: Object.fromEntries(url.searchParams) });
    const answer = answers[key];
    if (answer === "network") throw new TypeError("network down");
    const found = answer || { status: 404, body: { stage: "http", message: "Not Found" } };
    return { ok: found.status < 400, status: found.status, json: async () => found.body };
  };
  vm.runInNewContext(script, { document: page.document, location: { hash: hash === undefined ? "" : hash }, fetch: fetchStub, encodeURIComponent, URL, Promise, console });
  await settle();
  return page;
}

// ---- reading the page ------------------------------------------------------------------------
function walk(node, found) {
  found.push(node);
  node.children.forEach((child) => walk(child, found));
  return found;
}
const descendants = (node) => walk(node, []).slice(1);
const rows = (page, id) => page.el(id).children.map((tr) => tr.children.map((td) => td.textContent));
const rowButton = (page, id, index) => descendants(page.el(id).children[index]).find((n) => n.tagName === "button");
const hidden = (page, id) => page.el(id).hidden;

function view(page) {
  return {
    notice: page.el("notice").textContent, noticeHidden: hidden(page, "notice"), noticeRole: page.el("notice").getAttribute("role"),
    noticeClass: page.el("notice").className, focused: page.focused,
    bannerHidden: hidden(page, "demo-banner"), emptyHidden: hidden(page, "empty-state"),
    movementHidden: hidden(page, "movement-section"), auditHidden: hidden(page, "audit-section"),
    checked: page.byName.get("source").filter((radio) => radio.checked).map((radio) => radio.value),
    requests: page.requests.map((request) => request.method + " " + request.path),
  };
}

function exportLinks(page) {
  return Object.fromEntries(EXPORT_IDS.map((id) => [id, page.el(id).getAttribute("href")]));
}

function totals(page) {
  return page.el("totals").children.map((section) => ({ heading: section.children[0].textContent, text: section.children[1].textContent }));
}

function chart(page) {
  const box = page.el("chart-box");
  const all = descendants(box);
  const svg = all.find((n) => n.tagName === "svg");
  if (!svg) return null;
  const count = (tag) => all.filter((n) => n.tagName === tag).length;
  return {
    namespace: svg.namespace, role: svg.getAttribute("role"), label: svg.getAttribute("aria-label"), viewBox: svg.getAttribute("viewBox"),
    class: svg.getAttribute("class"), polylines: count("polyline"), circles: count("circle"), svgs: count("svg"),
    polyline: all.find((n) => n.tagName === "polyline").getAttribute("points"),
    texts: all.filter((n) => n.tagName === "text").map((n) => n.textContent),
    everyNamespaced: all.every((n) => n.namespace === "http://www.w3.org/2000/svg"), styleAttr: all.some((n) => "style" in n.attributes),
  };
}

function oneAudit(page) {
  return {
    facts: page.el("audit-facts").children.map((n) => n.textContent), read: page.el("audit-read").textContent,
    final: page.el("audit-final").textContent, entries: rows(page, "audit-body"),
    valueBoxes: page.el("audit-body").children.map((tr) => tr.children.map((td) => td.children.map((n) => n.tagName + "." + n.className))), findings: page.el("audit-findings").children.map((n) => n.textContent),
  };
}

function tagReport(page) {
  return { created: Array.from(new Set(page.created)).sort(), createdNS: Array.from(new Set(page.createdNS)).sort() };
}

// ---- scenarios -----------------------------------------------------------------------------------
const scenarios = {};

scenarios.real_source_is_empty = async () => {
  const page = await startPage();
  return { ...view(page), recordRows: rows(page, "records-body"), productRows: rows(page, "products-body"), totals: totals(page), links: exportLinks(page),
           dataMessageHidden: hidden(page, "data-message") };
};

scenarios.the_demo_button_loads_and_shows_demo_data = async () => {
  const page = await startPage();
  await fire(page.el("demo-button"), "click");
  const posts = page.requests.filter((request) => request.method === "POST").map((request) => request.path);
  return { ...view(page), posts, recordRows: rows(page, "records-body"), productRows: rows(page, "products-body"),
           totals: totals(page), links: exportLinks(page), dataMessageHidden: hidden(page, "data-message"), tags: tagReport(page) };
};

scenarios.the_empty_state_button_switches_to_demo = async () => {
  const page = await startPage();
  await fire(page.el("empty-demo-button"), "click");
  return { ...view(page), posts: page.requests.filter((request) => request.method === "POST").length };
};

scenarios.the_source_switch_toggles_the_banner = async () => {
  const page = await startPage();
  const radios = page.byName.get("source");
  const demo = radios.find((radio) => radio.value === "demo");
  const real = radios.find((radio) => radio.value === "real");
  demo.checked = true; real.checked = false;
  await fire(demo, "change");
  const onDemo = view(page);
  real.checked = true; demo.checked = false;
  await fire(real, "change");
  return { onDemo, onReal: view(page) };
};

scenarios.the_movement_view_draws_one_chart_and_moves_focus = async () => {
  const page = await startPage();
  await fire(page.el("empty-demo-button"), "click");
  const index = page.el("products-body").children.findIndex((tr) => tr.children[0].textContent === fixtures.product.name && tr.children[1].textContent === fixtures.product.currency);
  await fire(rowButton(page, "products-body", index), "click");
  const request = page.requests[page.requests.length - 1];
  return { ...view(page), request, index, summary: page.el("movement-summary").textContent, chart: chart(page), movementRows: rows(page, "movement-body"),
           tags: tagReport(page), buttonLabel: rowButton(page, "products-body", index).getAttribute("aria-label") };
};

scenarios.the_audit_view_shows_every_entry_and_moves_focus = async () => {
  const page = await startPage();
  await fire(page.el("empty-demo-button"), "click");
  const index = page.el("records-body").children.findIndex((tr) => tr.children[6].textContent !== "0");
  await fire(rowButton(page, "records-body", index), "click");
  const request = page.requests[page.requests.length - 1];
  return { ...view(page), request, index, audit: oneAudit(page) };
};

scenarios.the_audit_opens_from_a_movement_row_and_closing_details_on_reload = async () => {
  const page = await startPage();
  await fire(page.el("empty-demo-button"), "click");
  const index = page.el("products-body").children.findIndex((tr) => tr.children[0].textContent === fixtures.product.name && tr.children[1].textContent === fixtures.product.currency);
  await fire(rowButton(page, "products-body", index), "click");
  await fire(rowButton(page, "movement-body", 0), "click");
  const opened = view(page);
  const radios = page.byName.get("source");
  radios.find((radio) => radio.value === "real").checked = true;
  await fire(radios.find((radio) => radio.value === "real"), "change");
  return { opened, request: page.requests.filter((request) => request.path.includes("/audit")).length, afterReload: view(page) };
};

scenarios.hostile_text_is_shown_as_text = async () => {
  const hostile = ["<img src=x onerror=alert(1)>", "<script>alert(2)</script>", "=1+1"];
  const records = clone(fixtures.responses["GET /api/erp/records demo"].body);
  const recordIndex = records.records.findIndex((record) => record.record_id === fixtures.audit_record_id);
  records.records[recordIndex].store = hostile[0];
  const products = clone(fixtures.responses["GET /api/erp/products demo"].body);
  products.products[0].name = hostile[1];
  const movement = clone(fixtures.responses["GET /api/erp/movement demo"].body);
  movement.name = hostile[1];
  movement.points[0].store = hostile[0];
  const auditKey = "GET /api/erp/records/" + fixtures.audit_record_id + "/audit demo";
  const audit = clone(fixtures.responses[auditKey].body);
  audit.entries[0].new_text = hostile[0];
  audit.entries[0].field_path = hostile[2];
  audit.model = hostile[1];
  audit.findings = [{ severity: "constructor", message: hostile[0], rule_id: hostile[1] }, { severity: "warning", message: hostile[2], rule_id: "r2" }];
  const page = await startPage({
    "GET /api/erp/records demo": { status: 200, body: records }, "GET /api/erp/products demo": { status: 200, body: products },
    "GET /api/erp/movement demo": { status: 200, body: movement }, [auditKey]: { status: 200, body: audit },
  });
  await fire(page.el("empty-demo-button"), "click");
  await fire(rowButton(page, "products-body", 0), "click");
  await fire(rowButton(page, "records-body", recordIndex), "click");
  return { recordCell: rows(page, "records-body")[recordIndex][0], productCell: rows(page, "products-body")[0][0], summary: page.el("movement-summary").textContent,
           movementStore: rows(page, "movement-body")[0][3], chartLabel: chart(page).label, audit: oneAudit(page), tags: tagReport(page), hostile };
};

scenarios.skipped_and_truncated_records_are_reported = async () => {
  const records = clone(fixtures.responses["GET /api/erp/records demo"].body);
  records.skipped = 2; records.truncated = true;
  const page = await startPage({ "GET /api/erp/records real": { status: 200, body: records } });
  return { text: page.el("data-message").textContent, hidden: hidden(page, "data-message") };
};

scenarios.a_server_error_is_announced_as_an_alert = async () => {
  const page = await startPage({ "GET /api/erp/records real": { status: 500, body: { stage: "erp", message: "Storage is down." } } });
  const first = view(page);
  const network = await startPage({ "GET /api/erp/products real": "network" });
  const empty = await startPage({ "GET /api/erp/records real": { status: 502, body: null } });
  return { first, network: view(network), unreadable: view(empty) };
};

scenarios.a_movement_error_is_announced = async () => {
  const page = await startPage({ "GET /api/erp/movement demo": { status: 404, body: { stage: "erp", message: "Product not found." } } });
  await fire(page.el("empty-demo-button"), "click");
  await fire(rowButton(page, "products-body", 0), "click");
  return view(page);
};

scenarios.the_theme_button_toggles_without_a_request = async () => {
  const page = await startPage();
  const root = page.document.documentElement;
  const button = page.el("theme-button");
  const before = page.requests.length;
  await fire(button, "click");
  const on = { theme: root.getAttribute("data-theme"), label: button.textContent, pressed: button.getAttribute("aria-pressed") };
  await fire(button, "click");
  const off = { theme: root.getAttribute("data-theme"), label: button.textContent, pressed: button.getAttribute("aria-pressed") };
  return { on, off, extraRequests: page.requests.length - before };
};

// ---- opening from a link (#source=...&record=...) ----------------------------------------------------
const auditPaths = (page) => page.requests.filter((request) => request.path.includes("/audit")).map((request) => request.path);

scenarios.a_hash_with_demo_and_a_record_opens_that_audit = async () => {
  const id = fixtures.audit_record_id;
  const page = await startPage({}, "#source=demo&record=" + encodeURIComponent(id));
  return { ...view(page), auditPaths: auditPaths(page), id, factsHaveId: page.el("audit-facts").children.map((n) => n.textContent).includes(id) };
};
scenarios.a_hash_with_only_a_source_selects_it = async () => {
  const page = await startPage({}, "#source=demo");
  return { ...view(page), auditPaths: auditPaths(page) };
};
scenarios.an_unknown_source_or_an_empty_hash_is_ignored = async () => {
  const unknown = await startPage({}, "#source=evil&record=");
  const empty = await startPage({}, "");
  const bad = await startPage({}, "#source=%E0%A4%A&record=%E0%A4%A&junk&=x");
  return { unknown: view(unknown), empty: view(empty), bad: view(bad), unknownAudits: auditPaths(unknown) };
};

(async () => {
  const report = {};
  for (const [name, run] of Object.entries(scenarios)) {
    try { report[name] = await run(); } catch (error) { report[name] = { crashed: String(error && error.stack || error) }; }
  }
  process.stdout.write(JSON.stringify(report));
})();

"use strict";
// Test harness. Runs static/app.js against a tiny fake DOM and a fake fetch, then prints
// what the page did as JSON. The answers the fake fetch gives were captured from the real
// API by test_page_script.py. Usage: node page_harness.js index.html app.js fixtures.json

const fs = require("fs");
const vm = require("vm");

const [htmlPath, scriptPath, fixturePath] = process.argv.slice(2);
const html = fs.readFileSync(htmlPath, "utf8");
const script = fs.readFileSync(scriptPath, "utf8");
const fixtures = JSON.parse(fs.readFileSync(fixturePath, "utf8"));
const BUTTON_IDS = ["read-button", "sample-button", "save-button", "approve-button", "reject-button", "restart-button"];

class Element {
  constructor(tag, page) {
    this.page = page;
    this.tagName = tag.toUpperCase();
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
    this.src = "";
    this.files = [];
  }
  appendChild(child) { this.children.push(child); return child; }
  replaceChildren(...children) { this.children = children; this._text = ""; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) { return name in this.attributes ? this.attributes[name] : null; }
  addEventListener(type, handler) { (this.listeners[type] = this.listeners[type] || []).push(handler); }
  focus() { this.page.focused = this.id; }
  get textContent() { return this._text + this.children.map((child) => child.textContent).join(""); }
  set textContent(value) { this._text = String(value); this.children = []; }
  get value() {
    if (this._value !== undefined) return this._value;
    return this.tagName === "SELECT" && this.children.length > 0 ? this.children[0].value : "";
  }
  set value(next) {
    this._value = String(next);
    if (this.type === "file" && next === "") this.files = [];
  }
  set innerHTML(value) { throw new Error("innerHTML was used"); }
  set outerHTML(value) { throw new Error("outerHTML was used"); }
}

function parseAttributes(text) {
  const attributes = {};
  text.replace(/([\w-]+)(?:="([^"]*)")?/g, (whole, name, value) => { attributes[name] = value === undefined ? "" : value; return whole; });
  return attributes;
}

function buildPage() {
  const page = { byId: new Map(), byName: new Map(), created: [], focused: null, requests: [], events: [] };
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
    element.src = attributes.src || "";
    if ("alt" in attributes) element.attributes.alt = attributes.alt;
    if ("aria-pressed" in attributes) element.attributes["aria-pressed"] = attributes["aria-pressed"];
    element.checked = "checked" in attributes;
    if ("value" in attributes) element._value = attributes.value;
    if (element.id) page.byId.set(element.id, element);
    if (element.name) page.byName.set(element.name, (page.byName.get(element.name) || []).concat(element));
  }
  const root = new Element("html", page);
  const htmlTag = /<html\b([^>]*)>/.exec(html);
  if (htmlTag) for (const [name, value] of Object.entries(parseAttributes(htmlTag[1]))) root.setAttribute(name, value);
  page.document = {
    documentElement: root,
    getElementById: (id) => page.byId.get(id) || null,
    getElementsByName: (name) => page.byName.get(name) || [],
    dispatchEvent: (event) => { page.events.push({ type: event.type, detail: event.detail }); return true; },
    createElement: (tag) => {
      page.created.push(tag);
      const element = new Element(tag, page);
      if (tag === "canvas") {
        element.getContext = () => ({ drawImage: (image, x, y, width, height) => page.shrunk.push({ width, height }) });
        element.toBlob = (done, type) => setImmediate(() => done({ size: 400 * 1024, type, dataUrl: "data:image/jpeg;base64,U01BTEw=" }));
      }
      return element;
    },
  };
  page.el = (id) => page.byId.get(id);
  return page;
}

const tick = () => new Promise((resolve) => setImmediate(resolve));
async function settle() { for (let index = 0; index < 40; index += 1) await tick(); }
async function fire(element, type, extra) {
  for (const handler of element.listeners[type] || []) handler({ preventDefault() {}, target: element, ...(extra || {}) });
  await settle();
}

async function startPage(options) {
  const page = buildPage();
  page.noticesAtFetch = [];
  const overrides = options.override || {};
  const fetchStub = async (path, init) => {
    const method = (init && init.method) || "GET";
    page.requests.push({ method, path, body: init && init.body ? JSON.parse(init.body) : null });
    page.noticesAtFetch.push(page.byId.get("notice") ? page.byId.get("notice").textContent : "");
    const key = method + " " + path;
    if (overrides[key] === "network") throw new TypeError("network down");
    const answer = overrides[key] || fixtures.responses[key] || { status: 404, body: { stage: "http", message: "Not Found" } };
    return { ok: answer.status < 400, status: answer.status, json: async () => answer.body };
  };
  class FakeReader {
    readAsDataURL(file) { setImmediate(() => { this.result = file.dataUrl; this.onload(); }); }
  }
  const windowStub = { confirm: () => options.confirm !== false };
  if (options.touch !== undefined) windowStub.matchMedia = (query) => ({ matches: options.touch && query === "(pointer: coarse)" });
  // A photo "decodes" unless its blob URL says broken. The canvas makes a small JPEG.
  page.shrunk = [];
  class FakeImage {
    set src(url) {
      setImmediate(() => {
        if (url.indexOf("broken") >= 0) { this.onerror(); return; }
        this.naturalWidth = 4000; this.naturalHeight = 3000; this.onload();
      });
    }
  }
  class FakeFile {
    constructor(parts, name, init) { this.name = name; this.type = init.type; this.size = parts[0].size; this.dataUrl = parts[0].dataUrl; }
  }
  page.window = windowStub;
  const context = {
    document: page.document,
    window: windowStub,
    fetch: fetchStub,
    FileReader: FakeReader,
    CustomEvent: class CustomEvent { constructor(type, init) { this.type = type; this.detail = init ? init.detail : null; } },
    URL: { createObjectURL: (file) => (file && file.broken ? "blob:broken" : "blob:test"), revokeObjectURL: () => {} },
    Image: FakeImage,
    File: FakeFile,
    Math,
    console,
  };
  page.fetchOverride = (key, answer) => { overrides[key] = answer; };
  vm.runInNewContext(script, context);
  await settle();
  page.fields = () => collectFields(page.el("edit-form"), []);
  page.field = (label) => page.fields().find((field) => field.group.length === 0 && field.label === label);
  page.eventList = () => page.events.map((event) => ({ type: event.type, detail: event.detail }));
  page.requestList = () => page.requests.map((request) => request.method + " " + request.path);
  return page;
}

function collectFields(node, group) {
  const found = [];
  node.children.forEach((child) => {
    if (child.tagName === "FIELDSET") {
      const legend = child.children.find((item) => item.tagName === "LEGEND");
      found.push(...collectFields(child, group.concat(legend ? legend.textContent : "?")));
    } else if (child.className === "field") {
      const label = child.children.find((item) => item.tagName === "LABEL");
      const input = child.children.find((item) => item.tagName === "INPUT");
      found.push({ group, label: label.textContent, labelFor: label.getAttribute("for"), id: input.id, value: input.value,
                   placeholder: input.getAttribute("placeholder"), element: input });
    }
  });
  return found;
}

function view(page) {
  const hidden = (id) => page.el(id).hidden;
  return {
    inputHidden: hidden("input-section"), reviewHidden: hidden("review-section"), doneHidden: hidden("done-section"),
    notice: page.el("notice").textContent, noticeHidden: hidden("notice"), noticeRole: page.el("notice").getAttribute("role"),
    noticeClass: page.el("notice").className, focused: page.focused,
    disabled: Object.fromEntries(BUTTON_IDS.map((id) => [id, page.el(id).disabled])),
  };
}

function summary(page) {
  return page.fields().map((field) => ({ group: field.group.join(" > "), label: field.label, value: field.value, placeholder: field.placeholder }));
}

const names = fixtures.names;
const scenarios = {};

scenarios.public_demo = async () => {
  const page = await startPage({});
  const select = page.el("sample-select");
  return {
    ...view(page), requests: page.requestList(), optionCount: select.children.length,
    optionValues: select.children.map((option) => option.value), optionLabels: select.children.map((option) => option.textContent),
    selected: select.value, preview: page.el("sample-preview").textContent,
  };
};

scenarios.switching_the_currency_switches_the_samples = async () => {
  const page = await startPage({});
  const select = page.el("sample-select");
  document_radio(page, "USD").checked = false;
  document_radio(page, "IDR").checked = true;
  await fire(document_radio(page, "IDR"), "change");
  const idr = { values: select.children.map((option) => option.value), selected: select.value, preview: page.el("sample-preview").textContent };
  document_radio(page, "IDR").checked = false;
  document_radio(page, "USD").checked = true;
  await fire(document_radio(page, "USD"), "change");
  return { idr, usd: select.children.map((option) => option.value), requests: page.requestList() };
};
scenarios.trying_a_sample_before_choosing_one = async () => {
  const page = await startPage({});
  const before = { previewHidden: page.el("sample-preview").hidden, selected: page.el("sample-select").value };
  await fire(page.el("sample-button"), "click");
  return { before, notice: page.el("notice").textContent, role: page.el("notice").getAttribute("role"),
    sampleRequests: page.requests.filter((request) => request.path.includes("/sample/")).length };
};
scenarios.choosing_a_sample_shows_its_text = async () => {
  const page = await startPage({});
  page.el("sample-select").value = names.line;
  await fire(page.el("sample-select"), "change");
  return { preview: page.el("sample-preview").textContent };
};

scenarios.sample_review = async () => {
  const page = await startPage({});
  page.el("sample-select").value = names.line;
  await fire(page.el("sample-select"), "change");
  await fire(page.el("sample-button"), "click");
  const findings = page.el("findings");
  const list = findings.children.find((child) => child.tagName === "UL");
  return {
    ...view(page), requests: page.requestList(), findingsText: findings.textContent,
    heading: findings.children[0].textContent, itemCount: list ? list.children.length : 0,
    itemClass: list ? list.children[0].className : null, badge: list ? list.children[0].children[0].textContent : null,
    fields: summary(page), labelsMatch: page.fields().every((field) => field.labelFor === field.id && field.id !== ""),
    uniqueIds: new Set(page.fields().map((field) => field.id)).size === page.fields().length,
  };
};

async function openLineReview(options) {
  const page = await startPage(options || {});
  page.el("sample-select").value = names.line;
  await fire(page.el("sample-select"), "change");
  await fire(page.el("sample-button"), "click");
  return page;
}

scenarios.edit_and_save = async () => {
  const page = await openLineReview();
  page.field("Total").element.value = "  99.99 ";
  await fire(page.el("save-button"), "click");
  const edit = page.requests.filter((request) => request.method === "POST" && request.path.endsWith("/edit"));
  return { edits: edit.map((request) => request.body), ...view(page), total: page.field("Total").value, findingsText: page.el("findings").textContent };
};

scenarios.clearing_a_field_sends_null_and_untouched_fields_are_not_sent = async () => {
  const page = await openLineReview();
  page.field("Tax").element.value = "";
  page.field("Store").element.value = "Pandrel Market"; // the same value again
  await fire(page.el("save-button"), "click");
  const edit = page.requests.filter((request) => request.path.endsWith("/edit"));
  return { edits: edit.map((request) => request.body), otherChargesShown: page.field("Other charges").value, placeholder: page.field("Other charges").placeholder };
};

scenarios.nothing_to_save = async () => {
  const page = await openLineReview();
  await fire(page.el("save-button"), "click");
  return { requests: page.requestList(), notice: page.el("notice").textContent, reviewHidden: page.el("review-section").hidden };
};

scenarios.approve_with_unsaved_changes_saves_them_first = async () => {
  const page = await openLineReview();
  page.field("Total").element.value = "99.99";
  await fire(page.el("approve-button"), "click");
  const afterFirst = { requests: page.requestList(), notice: page.el("notice").textContent, reviewHidden: page.el("review-section").hidden };
  await fire(page.el("approve-button"), "click");
  return { afterFirst, afterSecond: { requests: page.requestList(), ...view(page), message: page.el("done-message").textContent } };
};

scenarios.approve = async () => {
  const page = await openLineReview();
  await fire(page.el("approve-button"), "click");
  return { requests: page.requestList(), ...view(page), message: page.el("done-message").textContent };
};

scenarios.reject_after_confirming = async () => {
  const page = await openLineReview({ confirm: true });
  await fire(page.el("reject-button"), "click");
  return { requests: page.requestList(), ...view(page), message: page.el("done-message").textContent };
};

scenarios.reject_is_cancelled_when_the_visitor_says_no = async () => {
  const page = await openLineReview({ confirm: false });
  await fire(page.el("reject-button"), "click");
  return { requests: page.requestList(), reviewHidden: page.el("review-section").hidden, doneHidden: page.el("done-section").hidden };
};

scenarios.restart = async () => {
  const page = await openLineReview();
  page.el("text").value = "left over";
  await fire(page.el("reject-button"), "click");
  await fire(page.el("restart-button"), "click");
  return { ...view(page), text: page.el("text").value };
};

scenarios.server_error = async () => {
  const page = await startPage({});
  page.fetchOverride("POST /receipt_checker/sample/" + names.clean, { status: 422, body: { stage: "extract", message: "The model output did not match the schema." } });
  page.el("sample-select").value = names.clean;
  await fire(page.el("sample-button"), "click");
  return { ...view(page), requests: page.requestList() };
};

scenarios.server_unreachable_after_start = async () => {
  const page = await startPage({});
  page.fetchOverride("POST /receipt_checker/sample/" + names.clean, "network");
  page.el("sample-select").value = names.clean;
  await fire(page.el("sample-button"), "click");
  return view(page);
};

scenarios.server_unreachable_at_start = async () => {
  const page = await startPage({ override: { "GET /health": "network" } });
  return { ...view(page), requests: page.requestList() };
};

scenarios.no_packs = async () => {
  const page = await startPage({ override: { "GET /health": { status: 200, body: { status: "ok", live_extraction: false, packs: [] } } } });
  return view(page);
};

scenarios.no_samples = async () => {
  const page = await startPage({ override: { "GET /receipt_checker/samples": { status: 200, body: { samples: [] } } } });
  return { ...view(page), optionCount: page.el("sample-select").children.length };
};

scenarios.a_double_click_sends_one_request = async () => {
  const page = await startPage({});
  page.el("sample-select").value = "clean_usd";
  const handlers = page.el("sample-button").listeners.click;
  handlers.forEach((handler) => { handler({}); handler({}); });
  await settle();
  return { sampleRequests: page.requests.filter((request) => request.path.includes("/sample/")).length };
};

const liveOverride = { "GET /health": { status: 200, body: { status: "ok", live_extraction: true, packs: ["receipt_checker"] } } };

scenarios.live_reading_with_text_and_a_currency = async () => {
  const page = await startPage({ override: { ...liveOverride } });
  const before = view(page);
  page.el("text").value = "  Warung Selira  total 38.000  ";
  document_radio(page, "IDR").checked = true;
  document_radio(page, "USD").checked = false;
  await fire(page.el("receipt-form"), "submit");
  const start = page.requests.filter((request) => request.path === "/receipt_checker/start");
  return { before, bodies: start.map((request) => request.body), after: view(page) };
};

function document_radio(page, value) {
  return page.document.getElementsByName("currency").find((radio) => radio.value === value);
}

function noticeButtons(page) { return page.el("notice").children.filter((child) => child.tagName === "BUTTON"); }
scenarios.a_failed_live_read_offers_try_again = async () => {
  const page = await startPage({ override: { ...liveOverride, "POST /receipt_checker/start": { status: 422, body: { stage: "extract", message: "The model output did not match the toy schema. Last error: store: Field required" } } } });
  page.el("text").value = "some receipt";
  await fire(page.el("receipt-form"), "submit");
  const failed = { ...view(page), buttons: noticeButtons(page).map((b) => ({ label: b.textContent, type: b.type })) };
  page.fetchOverride("POST /receipt_checker/start", { status: 200, body: fixtures.responses["POST /receipt_checker/sample/" + names.clean].body });
  await fire(noticeButtons(page)[0], "click");
  const starts = page.requests.filter((request) => request.path === "/receipt_checker/start");
  return { failed, bodies: starts.map((request) => request.body), after: view(page) };
};
scenarios.a_rejected_input_does_not_offer_try_again = async () => {
  const page = await startPage({ override: { ...liveOverride, "POST /receipt_checker/start": { status: 422, body: { stage: "start", message: "Pick a currency." } } } });
  page.el("text").value = "some receipt";
  await fire(page.el("receipt-form"), "submit");
  return { notice: page.el("notice").textContent, buttons: noticeButtons(page).length };
};
scenarios.live_reading_with_the_default_currency = async () => {
  const page = await startPage({ override: { ...liveOverride } });
  page.el("text").value = "some receipt";
  await fire(page.el("receipt-form"), "submit");
  return { bodies: page.requests.filter((request) => request.path.endsWith("/start")).map((request) => request.body) };
};

scenarios.live_reading_needs_input = async () => {
  const page = await startPage({ override: { ...liveOverride } });
  await fire(page.el("receipt-form"), "submit");
  const neither = { notice: page.el("notice").textContent, role: page.el("notice").getAttribute("role") };
  page.el("text").value = "text";
  page.el("photo").files = [{ name: "a.png", type: "image/png", size: 10, dataUrl: "data:image/png;base64,QUJD" }];
  await fire(page.el("receipt-form"), "submit");
  const both = { notice: page.el("notice").textContent };
  return { neither, both, startRequests: page.requests.filter((request) => request.path.endsWith("/start")).length };
};

scenarios.the_camera_button_shows_only_on_a_touch_screen = async () => {
  const laptop = await startPage({ override: { ...liveOverride }, touch: false });
  const phone = await startPage({ override: { ...liveOverride }, touch: true });
  const unknown = await startPage({ override: { ...liveOverride } });
  return { laptop: laptop.el("camera-button").hidden, phone: phone.el("camera-button").hidden, unknown: unknown.el("camera-button").hidden };
};
scenarios.taking_a_photo_is_shrunk_and_sent = async () => {
  const page = await startPage({ override: { ...liveOverride }, touch: true });
  let opened = 0;
  page.el("camera").click = () => { opened += 1; };
  await fire(page.el("camera-button"), "click");
  page.el("camera").files = [{ name: "IMG_0001.jpg", type: "image/jpeg", size: 9 * 1024 * 1024, dataUrl: "data:image/jpeg;base64,QklH" }];
  await fire(page.el("camera"), "change");
  const shot = { opened, noticeHidden: page.el("notice").hidden, previewHidden: page.el("photo-preview").hidden, shrunk: page.shrunk.slice() };
  await fire(page.el("receipt-form"), "submit");
  const bodies = page.requests.filter((request) => request.path === "/receipt_checker/start").map((request) => request.body);
  return { shot, bodies };
};
scenarios.a_heic_camera_photo_becomes_jpeg = async () => {
  const page = await startPage({ override: { ...liveOverride }, touch: true });
  page.el("camera").files = [{ name: "IMG_0002.HEIC", type: "image/heic", size: 2 * 1024 * 1024 }];
  await fire(page.el("camera"), "change");
  await fire(page.el("receipt-form"), "submit");
  return { shrunk: page.shrunk.length, bodies: page.requests.filter((request) => request.path === "/receipt_checker/start").map((request) => request.body) };
};
scenarios.a_photo_that_cannot_be_decoded_is_refused = async () => {
  const page = await startPage({ override: { ...liveOverride }, touch: true });
  page.el("camera").files = [{ name: "bad.jpg", type: "image/jpeg", size: 9 * 1024 * 1024, broken: true }];
  await fire(page.el("camera"), "change");
  return { notice: page.el("notice").textContent, previewHidden: page.el("photo-preview").hidden, cameraValue: page.el("camera").value };
};
scenarios.a_photo_just_over_3_mb_is_shrunk = async () => {
  const page = await startPage({ override: { ...liveOverride } });
  page.el("photo").files = [{ name: "b.jpg", type: "image/jpeg", size: 3 * 1024 * 1024 + 1, dataUrl: "data:image/jpeg;base64,QklH" }];
  await fire(page.el("photo"), "change");
  await fire(page.el("receipt-form"), "submit");
  return { shrunk: page.shrunk.length, bodies: page.requests.filter((request) => request.path === "/receipt_checker/start").map((request) => request.body) };
};
scenarios.the_review_says_who_read_it = async () => {
  const review = { review_id: fixtures.review_id, pack: "receipt_checker", status: "pending", model: "gemini-test",
    edits: [], findings: [], claims: { store: "S", total: "1" } };
  const live = await startPage({ override: { ...liveOverride, "POST /receipt_checker/start": { status: 200, body: review } } });
  live.el("text").value = "some receipt";
  await fire(live.el("receipt-form"), "submit");
  const seenWhileReading = live.noticesAtFetch[live.noticesAtFetch.length - 1];
  const after = { readBy: live.el("read-by").textContent, hidden: live.el("read-by").hidden, noticeHidden: live.el("notice").hidden };
  const sample = await startPage({});
  sample.el("sample-select").value = "clean_usd";
  await fire(sample.el("sample-button"), "click");
  return { seenWhileReading, after, sampleLine: sample.el("read-by").textContent };
};
scenarios.editing_values_and_the_item_list = async () => {
  const review = { review_id: fixtures.review_id, pack: "receipt_checker", status: "pending", model: "m", edits: [], findings: [],
    claims: { store: "Shop", date: "2026-05-01T10:00:00Z", tax: "1.00", total: "3.00",
      items: [{ name: "A", quantity: "1", unit_price: "1.00", line_total: "1.00" }, { name: "B", quantity: "2", unit_price: "1.00", line_total: "2.00" }] } };
  const page = await startPage({ override: { ["POST /receipt_checker/sample/" + names.clean]: { status: 200, body: review },
    ["POST /review/" + fixtures.review_id + "/edit"]: { status: 200, body: review } } });
  page.el("sample-select").value = names.clean;
  await fire(page.el("sample-button"), "click");
  const edits = () => page.requests.filter((r) => r.path.endsWith("/edit")).map((r) => r.body.changes);
  page.field("Store").element.value = "";
  page.field("Tax").element.value = "";
  page.field("Date").element.value = "2026-06-02";
  await fire(page.el("save-button"), "click");
  const findButton = (text) => {
    const all = []; const walk = (node) => { (node.children || []).forEach((c) => { if (c.tagName === "BUTTON") all.push(c); walk(c); }); };
    walk(page.el("edit-form")); return all.find((b) => b.textContent === text);
  };
  page.fields().find((f) => f.label === "Name" && f.group[1] === "Item 2").element.value = "B2";
  await fire(findButton("Remove item 1"), "click");
  await fire(findButton("Add item"), "click");
  const inputmode = page.field("Total").element.getAttribute("inputmode");
  return { edits: edits(), inputmode };
};
scenarios.the_review_shows_its_work = async () => {
  const page = await startPage({});
  page.el("sample-select").value = names.line;
  await fire(page.el("sample-select"), "change");
  await fire(page.el("sample-button"), "click");
  const buttons = [];
  const walk = (node) => (node.children || []).forEach((c) => { if (c.tagName === "BUTTON") buttons.push(c); walk(c); });
  walk(page.el("findings"));
  const flagged = page.fields().filter((f) => f.element.className === "flagged").map((f) => f.label);
  const shown = { sourceHidden: page.el("review-source").hidden, text: page.el("review-text").textContent, photoHidden: page.el("review-photo").hidden };
  const fix = buttons.find((b) => b.className === "fix-action");
  const label = fix ? fix.textContent : null;
  if (fix) await fire(fix, "click");
  const edits = page.requests.filter((r) => r.path.endsWith("/edit")).map((r) => r.body.changes);
  return { flagged, shown, label, edits, notice: page.el("notice").textContent, findingsText: page.el("findings").textContent };
};
scenarios.host_errors_get_plain_messages = async () => {
  const notices = [];
  for (const status of [504, 413, 503, 500]) {
    const page = await startPage({ override: { ...liveOverride, "POST /receipt_checker/start": { status, body: undefined } } });
    page.el("text").value = "some receipt";
    await fire(page.el("receipt-form"), "submit");
    notices.push(page.el("notice").textContent);
  }
  return { notices };
};
scenarios.a_small_photo_is_sent_unchanged = async () => {
  const page = await startPage({ override: { ...liveOverride } });
  page.el("photo").files = [{ name: "a.jpg", type: "image/jpeg", size: 1024, dataUrl: "data:image/jpeg;base64,QUJD" }];
  await fire(page.el("photo"), "change");
  await fire(page.el("receipt-form"), "submit");
  return { shrunk: page.shrunk.length, bodies: page.requests.filter((request) => request.path === "/receipt_checker/start").map((request) => request.body) };
};
scenarios.live_reading_a_photo = async () => {
  const page = await startPage({ override: { ...liveOverride } });
  page.el("photo").files = [{ name: "a.png", type: "image/png", size: 10, dataUrl: "data:image/png;base64,QUJD" }];
  await fire(page.el("photo"), "change");
  const preview = { hidden: page.el("photo-preview").hidden, src: page.el("photo-preview").src };
  await fire(page.el("receipt-form"), "submit");
  return { preview, bodies: page.requests.filter((request) => request.path.endsWith("/start")).map((request) => request.body) };
};

scenarios.a_wrong_photo_is_refused_at_once = async () => {
  const page = await startPage({ override: { ...liveOverride } });
  const results = [];
  for (const file of [{ name: "a.gif", type: "image/gif", size: 10 }, { name: "x", type: "", size: 5 }]) {
    page.el("photo").files = [file];
    await fire(page.el("photo"), "change");
    results.push({ notice: page.el("notice").textContent, filesLeft: page.el("photo").files.length, previewHidden: page.el("photo-preview").hidden });
  }
  return { results, requests: page.requestList() };
};

scenarios.a_photo_at_the_limit_is_accepted = async () => {
  const page = await startPage({ override: { ...liveOverride } });
  page.el("photo").files = [{ name: "ok.webp", type: "image/webp", size: 5 * 1024 * 1024, dataUrl: "data:image/webp;base64,UklGRg==" }];
  await fire(page.el("photo"), "change");
  return { noticeHidden: page.el("notice").hidden, previewHidden: page.el("photo-preview").hidden };
};

scenarios.hostile_model_output_is_shown_as_text = async () => {
  const hostile = "<img src=x onerror=alert(1)>";
  const review = JSON.parse(JSON.stringify(fixtures.responses["POST /receipt_checker/sample/" + names.line].body));
  review.claims.store = hostile;
  review.claims.items[0].name = "<script>alert(2)</script>";
  review.findings[0].message = "<b>bold</b> " + hostile;
  review.findings[0].severity = "constructor";
  review.findings[0].evidence = { note: hostile };
  const page = await startPage({ override: { ["POST /receipt_checker/sample/" + names.line]: { status: 200, body: review } } });
  page.el("sample-select").value = names.line;
  await fire(page.el("sample-button"), "click");
  const list = page.el("findings").children.find((child) => child.tagName === "UL");
  return {
    store: page.field("Store").value, firstItem: page.fields().find((field) => field.label === "Name").value,
    findingsText: page.el("findings").textContent, itemClass: list.children[0].className, badge: list.children[0].children[0].textContent,
    createdTags: Array.from(new Set(page.created)).sort(),
  };
};

scenarios.a_review_with_an_empty_list_and_numbers = async () => {
  const review = { review_id: fixtures.review_id, pack: "receipt_checker", status: "pending", edits: [], findings: [],
                   claims: { store: "S", items: [], count: 3, nested: { deep: null } } };
  const page = await startPage({ override: { ["POST /receipt_checker/sample/" + names.clean]: { status: 200, body: review } } });
  page.el("sample-select").value = names.clean;
  await fire(page.el("sample-button"), "click");
  return { fields: summary(page), findingsText: page.el("findings").textContent, itemsGroupText: page.el("edit-form").children.map((child) => child.textContent) };
};

function mascot(page) { return { src: page.el("mascot").src, alt: page.el("mascot").getAttribute("alt") }; }
scenarios.mascot_is_idle_before_a_result = async () => {
  const page = await startPage({});
  return { mascot: mascot(page) };
};
scenarios.mascot_alerts_when_there_are_findings = async () => {
  const page = await openLineReview();
  return { mascot: mascot(page), findingCount: page.el("findings").children.find((c) => c.tagName === "UL").children.length };
};
scenarios.mascot_succeeds_when_there_are_no_findings = async () => {
  const page = await startPage({});
  page.el("sample-select").value = names.clean;
  await fire(page.el("sample-button"), "click");
  const review = mascot(page);
  await fire(page.el("reject-button"), "click");
  await fire(page.el("restart-button"), "click");
  return { mascot: review, afterRestart: mascot(page), noProblems: page.el("findings").textContent };
};
scenarios.mascot_follows_the_findings_after_an_edit = async () => {
  const page = await openLineReview();
  const before = mascot(page);
  page.field("Total").element.value = "99.99";
  await fire(page.el("save-button"), "click");
  return { before, after: mascot(page) };
};
scenarios.the_theme_button_switches_modes_and_back = async () => {
  const page = await startPage({});
  const root = page.document.documentElement;
  const button = page.el("theme-button");
  const states = [{ theme: root.getAttribute("data-theme"), label: button.textContent, pressed: button.getAttribute("aria-pressed") }];
  await fire(button, "click");
  states.push({ theme: root.getAttribute("data-theme"), label: button.textContent, pressed: button.getAttribute("aria-pressed") });
  await fire(button, "click");
  states.push({ theme: root.getAttribute("data-theme"), label: button.textContent, pressed: button.getAttribute("aria-pressed") });
  return { states, requests: page.requestList(), disabled: button.disabled };
};
// ---- events for the ledger sheet ----------------------------------------------------------------------
scenarios.approve_dispatches_one_receipt_approved_event = async () => {
  const page = await openLineReview();
  const beforeApprove = page.eventList();
  await fire(page.el("approve-button"), "click");
  return { beforeApprove, events: page.eventList(), requests: page.requestList() };
};
scenarios.approve_with_unsaved_changes_dispatches_no_event_until_it_is_approved = async () => {
  const page = await openLineReview();
  page.field("Total").element.value = "99.99";
  await fire(page.el("approve-button"), "click");
  const afterFirst = page.eventList().filter((event) => event.type === "receipt-approved").length;
  await fire(page.el("approve-button"), "click");
  return { afterFirst, afterSecond: page.eventList().filter((event) => event.type === "receipt-approved").length };
};
scenarios.start_dispatches_pack_selected_for_the_first_pack = async () => {
  const page = await startPage({});
  return { events: page.eventList() };
};
scenarios.choosing_a_pack_dispatches_pack_selected = async () => {
  const page = await startPage({ override: twoPacks(false) });
  await choosePack(page, "repo_necromancer");
  return { events: page.eventList() };
};
scenarios.review_actions_other_than_approve_dispatch_nothing = async () => {
  const page = await openLineReview({ confirm: true });
  const base = page.eventList().length;
  page.field("Total").element.value = "99.99";
  await fire(page.el("save-button"), "click");
  const afterSave = page.eventList().length - base;
  await fire(page.el("reject-button"), "click");
  await fire(page.el("restart-button"), "click");
  return { afterSave, extra: page.eventList().length - base, requests: page.requestList() };
};
scenarios.a_failed_approve_dispatches_nothing = async () => {
  const page = await openLineReview();
  page.fetchOverride("POST /review/" + fixtures.review_id + "/approve", { status: 500, body: { stage: "store", message: "down" } });
  await fire(page.el("approve-button"), "click");
  return { approvedEvents: page.eventList().filter((event) => event.type === "receipt-approved").length };
};
// ---- more than one pack -------------------------------------------------------------------------------
const twoPacks = (live) => ({ "GET /health": { status: 200, body: { ...fixtures.two_health, live_extraction: live } } });
async function choosePack(page, name) {
  page.el("pack-select").value = name;
  await fire(page.el("pack-select"), "change");
}
function words(page) {
  return {
    title: page.el("page-title").textContent, documentTitle: page.document.title, intro: page.el("page-intro").textContent,
    inputHeading: page.el("input-heading").textContent, textLabel: page.el("text-label").textContent,
    readButton: page.el("read-button").textContent, samplesHeading: page.el("samples-heading").textContent,
    sampleLabel: page.el("sample-label").textContent, sampleButton: page.el("sample-button").textContent,
    restartButton: page.el("restart-button").textContent, photoHidden: page.el("photo-field").hidden,
    currencyHidden: page.el("currency-field").hidden, mascotAlt: page.el("mascot").getAttribute("alt"),
  };
}
scenarios.one_pack_has_no_chooser = async () => {
  const page = await startPage({});
  return { chooserHidden: page.el("pack-field").hidden, options: page.el("pack-select").children.map((o) => o.value) };
};
scenarios.two_packs_show_a_chooser_that_starts_on_the_first = async () => {
  const page = await startPage({ override: twoPacks(false) });
  const select = page.el("pack-select");
  return {
    chooserHidden: page.el("pack-field").hidden, values: select.children.map((o) => o.value), labels: select.children.map((o) => o.textContent),
    selected: select.value, requests: page.requestList(), words: words(page),
  };
};
scenarios.choosing_the_second_pack_changes_the_words_inputs_and_samples = async () => {
  const page = await startPage({ override: twoPacks(false) });
  await choosePack(page, "repo_necromancer");
  const select = page.el("sample-select");
  return {
    requests: page.requestList(), words: words(page), sampleValues: select.children.map((o) => o.value),
    sampleLabels: select.children.map((o) => o.textContent), preview: page.el("sample-preview").textContent,
    notice: page.el("notice").textContent, disabled: view(page).disabled,
  };
};
scenarios.a_sample_of_the_second_pack_runs_through_its_own_route = async () => {
  const page = await startPage({ override: twoPacks(false) });
  await choosePack(page, "repo_necromancer");
  page.el("sample-select").value = fixtures.names.repo;
  await fire(page.el("sample-select"), "change");
  await fire(page.el("sample-button"), "click");
  const list = page.el("findings").children.find((c) => c.tagName === "UL");
  return {
    requests: page.requestList(), ...view(page), findingsText: page.el("findings").textContent, fields: summary(page),
    itemClass: list ? list.children[0].className : null, mascotSrc: page.el("mascot").src,
  };
};
scenarios.reading_with_the_second_pack_sends_only_text = async () => {
  const page = await startPage({ override: twoPacks(true) });
  document_radio(page, "IDR").checked = true;
  document_radio(page, "USD").checked = false;
  await choosePack(page, "repo_necromancer");
  page.el("text").value = "  def f(x): return x  ";
  page.el("photo").files = [{ name: "a.png", type: "image/png", size: 10, dataUrl: "data:image/png;base64,QUJD" }];
  await fire(page.el("receipt-form"), "submit");
  const start = page.requests.filter((request) => request.path.endsWith("/start"));
  return { paths: start.map((r) => r.path), bodies: start.map((r) => r.body), ...view(page) };
};
scenarios.the_second_pack_asks_for_its_own_input_and_confirms_in_its_own_words = async () => {
  const page = await startPage({ override: twoPacks(true) });
  await choosePack(page, "repo_necromancer");
  await fire(page.el("receipt-form"), "submit");
  const message = page.el("notice").textContent;
  let asked = null;
  page.window.confirm = (question) => { asked = question; return false; };
  page.el("sample-select").value = fixtures.names.repo;
  await fire(page.el("sample-button"), "click");
  await fire(page.el("reject-button"), "click");
  return { message, asked, startRequests: page.requests.filter((r) => r.path.endsWith("/start")).length };
};
scenarios.switching_back_restores_the_first_pack_and_clears_the_input = async () => {
  const page = await startPage({ override: twoPacks(false) });
  const first = words(page);
  await choosePack(page, "repo_necromancer");
  page.el("text").value = "left over";
  await choosePack(page, "receipt_checker");
  return { first, again: words(page), text: page.el("text").value, requests: page.requestList() };
};
(async () => {
  const report = {};
  for (const [name, run] of Object.entries(scenarios)) {
    try { report[name] = await run(); } catch (error) { report[name] = { crashed: String(error && error.stack || error) }; }
  }
  process.stdout.write(JSON.stringify(report));
})();

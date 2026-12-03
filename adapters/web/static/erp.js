"use strict";

// The ERP dashboard page. It only reads from the /api/erp routes of this server, plus one
// POST that loads demo data. Everything that comes from the server is shown with textContent
// or setAttribute, never as markup. The chart is built with createElementNS and CSS classes.
(function () {
  const SVG_NS = "http://www.w3.org/2000/svg";
  const SEVERITIES = {
    error: { symbol: "\u2716", label: "Error" },
    warning: { symbol: "\u25B2", label: "Warning" },
    info: { symbol: "\u2139", label: "Info" },
  };
  const EXPORTS = {
    "export-records-json": "records.json",
    "export-records-csv": "records.csv",
    "export-products-json": "products.json",
    "export-products-csv": "products.csv",
  };
  const state = { source: "real", loadId: 0 };

  const $ = (id) => document.getElementById(id);

  function el(tag, text, className) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function svgEl(tag, attrs) {
    const node = document.createElementNS(SVG_NS, tag);
    Object.keys(attrs || {}).forEach((name) => node.setAttribute(name, String(attrs[name])));
    return node;
  }

  function clear(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  // ---- text helpers --------------------------------------------------------------------
  function day(value) {
    return value ? String(value).slice(0, 10) : "No date";
  }
  function moment(value) {
    return value ? String(value).replace("T", " ").slice(0, 19) : "";
  }
  function money(currency, value) {
    return currency + " " + value;
  }

  // ---- messages ------------------------------------------------------------------------
  function announce(message, isError) {
    const box = $("notice");
    box.textContent = message;
    box.className = "notice " + (isError ? "error" : "info");
    box.setAttribute("role", isError ? "alert" : "status");
    box.hidden = false;
  }

  function hideNotice() {
    $("notice").textContent = "";
    $("notice").hidden = true;
  }

  async function request(url, options) {
    let response;
    try {
      response = await fetch(url, options);
    } catch (error) {
      throw new Error("The server could not be reached.");
    }
    let data = null;
    try {
      data = await response.json();
    } catch (error) {
      data = null;
    }
    if (!response.ok) {
      const message = data && data.message ? data.message : "Something went wrong (" + response.status + ").";
      throw new Error(message);
    }
    return data;
  }

  function getJson(url) {
    return request(url);
  }

  function query(extra) {
    const parts = ["source=" + encodeURIComponent(state.source)];
    Object.keys(extra || {}).forEach((key) => parts.push(key + "=" + encodeURIComponent(extra[key])));
    return "?" + parts.join("&");
  }

  function focusHeading(id) {
    const heading = $(id);
    heading.focus();
  }

  // ---- table helpers -------------------------------------------------------------------
  function cell(row, text, className) {
    row.appendChild(el("td", text, className));
  }

  function buttonCell(row, label, name, handler) {
    const td = el("td");
    const button = el("button", label);
    button.type = "button";
    button.setAttribute("aria-label", label + ": " + name);
    button.addEventListener("click", handler);
    td.appendChild(button);
    row.appendChild(td);
  }

  // ---- receipts ------------------------------------------------------------------------
  function renderTotals(totals) {
    const box = $("totals");
    clear(box);
    totals.forEach((entry) => {
      const section = el("div", null, "currency-section");
      section.appendChild(el("h3", entry.currency));
      const count = entry.records === 1 ? "1 receipt" : entry.records + " receipts";
      section.appendChild(el("p", "Total: " + money(entry.currency, entry.total) + " across " + count));
      box.appendChild(section);
    });
  }

  function renderRecords(view) {
    const body = $("records-body");
    clear(body);
    view.records.forEach((record) => {
      const row = document.createElement("tr");
      cell(row, record.store);
      cell(row, day(record.date));
      cell(row, money(record.currency, record.total), "num");
      cell(row, moment(record.approved_at));
      cell(row, record.item_count, "num");
      cell(row, record.audit_entries, "num");
      cell(row, record.edits, "num");
      buttonCell(row, "View audit", record.store + " " + day(record.date), () => showAudit(record.record_id));
      body.appendChild(row);
    });
    renderTotals(view.totals);
  }

  function dataMessage(records, products) {
    const parts = [];
    const skipped = Math.max(records.skipped, products.skipped);
    if (skipped > 0) parts.push(skipped + " saved record(s) could not be read and are left out.");
    if (records.truncated || products.truncated) parts.push("Only the newest 500 records are shown.");
    const box = $("data-message");
    box.textContent = parts.join(" ");
    box.hidden = parts.length === 0;
  }

  // ---- products ------------------------------------------------------------------------
  function renderProducts(view) {
    const body = $("products-body");
    clear(body);
    view.products.forEach((product) => {
      const row = document.createElement("tr");
      cell(row, product.name);
      cell(row, product.currency);
      cell(row, money(product.currency, product.average_price), "num");
      cell(row, money(product.currency, product.last_price), "num");
      cell(row, product.total_quantity, "num");
      cell(row, product.purchases, "num");
      cell(row, day(product.last_purchased));
      buttonCell(row, "View movement", product.name + " in " + product.currency, () => showMovement(product));
      body.appendChild(row);
    });
  }

  // ---- movement and chart --------------------------------------------------------------
  function chartLabel(chart, currency, name) {
    const first = chart.points[0];
    const last = chart.points[chart.points.length - 1];
    return (
      "Price of " + name + " in " + currency + ". First: " + money(currency, first.price) + " on " + day(first.when) +
      ". Last: " + money(currency, last.price) + " on " + day(last.when) + "."
    );
  }

  function chartText(x, y, text, anchor, muted) {
    const node = svgEl("text", { x: x, y: y, "text-anchor": anchor, class: muted ? "chart-label-muted" : "chart-label" });
    node.textContent = text;
    return node;
  }

  function drawChart(chart, currency, name) {
    const box = $("chart-box");
    clear(box);
    if (!chart || chart.points.length === 0) return;
    const label = chartLabel(chart, currency, name);
    const svg = svgEl("svg", {
      viewBox: "0 0 " + chart.width + " " + chart.height, class: "chart", role: "img", "aria-label": label,
    });
    const title = svgEl("title", {});
    title.textContent = label;
    svg.appendChild(title);
    svg.appendChild(svgEl("line", { class: "chart-axis", x1: 24, y1: chart.height - 24, x2: chart.width - 24, y2: chart.height - 24 }));
    const coords = chart.points.map((point) => point.x + "," + point.y).join(" ");
    svg.appendChild(svgEl("polyline", { class: "chart-line", points: coords }));
    chart.points.forEach((point) => {
      const dot = svgEl("circle", { class: "chart-dot", cx: point.x, cy: point.y, r: 4 });
      const tip = svgEl("title", {});
      tip.textContent = day(point.when) + ": " + money(currency, point.price);
      dot.appendChild(tip);
      svg.appendChild(dot);
    });
    svg.appendChild(chartText(4, 10, currency + " " + chart.price_max, "start", false));
    svg.appendChild(chartText(4, chart.height - 2, currency + " " + chart.price_min, "start", true));
    svg.appendChild(chartText(chart.width - 4, 10, currency, "end", true));
    svg.appendChild(chartText(24, chart.height - 12, day(chart.first_when), "start", true));
    svg.appendChild(chartText(chart.width - 24, chart.height - 12, day(chart.last_when), "end", true));
    box.appendChild(svg);
  }

  function renderMovementTable(view) {
    const body = $("movement-body");
    clear(body);
    view.points.forEach((point) => {
      const row = document.createElement("tr");
      cell(row, day(point.when) + (point.estimated_when ? " (estimated)" : ""));
      cell(row, point.quantity, "num");
      cell(row, money(view.currency, point.unit_price), "num");
      cell(row, point.store);
      buttonCell(row, "View audit", point.store + " " + day(point.when), () => showAudit(point.record_id));
      body.appendChild(row);
    });
  }

  async function showMovement(product) {
    try {
      const view = await getJson("/api/erp/movement" + query({ name: product.name, currency: product.currency }));
      $("movement-summary").textContent =
        view.name + " in " + view.currency + ": " + view.points.length + " purchase(s), oldest first.";
      drawChart(view.chart, view.currency, view.name);
      renderMovementTable(view);
      $("movement-section").hidden = false;
      focusHeading("movement-heading");
    } catch (error) {
      announce(error.message, true);
    }
  }

  // ---- audit ---------------------------------------------------------------------------
  function summaryText(summary) {
    if (!summary) return "Not available.";
    return (
      summary.store + ", " + day(summary.date) + ", total " + money(summary.currency, summary.total) +
      ", " + summary.item_count + " item(s)"
    );
  }

  function renderFacts(view) {
    const facts = $("audit-facts");
    clear(facts);
    [
      ["Record", view.record_id],
      ["Approved at", moment(view.approved_at)],
      ["Model", view.model],
      ["Prompt version", view.prompt_version],
    ].forEach((pair) => {
      facts.appendChild(el("dt", pair[0]));
      facts.appendChild(el("dd", pair[1]));
    });
  }

  // Long values (the extraction JSON) wrap and scroll inside a box instead of widening the page.
  function valueCell(row, text) {
    const td = document.createElement("td");
    td.appendChild(el("div", text, "value-box"));
    row.appendChild(td);
  }

  function renderAuditEntries(entries) {
    const body = $("audit-body");
    clear(body);
    entries.forEach((entry) => {
      const row = document.createElement("tr");
      cell(row, moment(entry.at));
      cell(row, entry.kind);
      cell(row, entry.field_path);
      valueCell(row, entry.old_text === null ? "" : entry.old_text);
      valueCell(row, (entry.new_text === null ? "" : entry.new_text) + (entry.truncated ? " (shortened)" : ""));
      body.appendChild(row);
    });
  }

  function renderFindings(findings) {
    const list = $("audit-findings");
    clear(list);
    if (findings.length === 0) {
      list.appendChild(el("li", "No findings were stored with this record."));
      return;
    }
    findings.forEach((finding) => {
      const known = Object.prototype.hasOwnProperty.call(SEVERITIES, finding.severity);
      const severity = known ? SEVERITIES[finding.severity] : { symbol: "\u2022", label: finding.severity };
      list.appendChild(el("li", severity.symbol + " " + severity.label + ": " + finding.message + " (" + finding.rule_id + ")"));
    });
  }

  async function showAudit(recordId) {
    try {
      const view = await getJson("/api/erp/records/" + encodeURIComponent(recordId) + "/audit" + query());
      renderFacts(view);
      $("audit-read").textContent = summaryText(view.model_read);
      $("audit-final").textContent = summaryText(view.final);
      renderAuditEntries(view.entries);
      renderFindings(view.findings);
      $("audit-section").hidden = false;
      focusHeading("audit-heading");
    } catch (error) {
      announce(error.message, true);
    }
  }

  // ---- loading -------------------------------------------------------------------------
  function setExportLinks() {
    Object.keys(EXPORTS).forEach((id) => {
      $(id).setAttribute("href", "/api/erp/export/" + EXPORTS[id] + query());
    });
  }

  function hideDetails() {
    $("movement-section").hidden = true;
    $("audit-section").hidden = true;
  }

  function showSourceState(records) {
    const demo = state.source === "demo";
    $("demo-banner").hidden = !demo;
    $("empty-state").hidden = demo || records.records.length > 0;
  }

  async function load() {
    const loadId = ++state.loadId;
    hideDetails();
    setExportLinks();
    try {
      const [records, products] = await Promise.all([
        getJson("/api/erp/records" + query()),
        getJson("/api/erp/products" + query()),
      ]);
      if (loadId !== state.loadId) return;
      renderRecords(records);
      renderProducts(products);
      showSourceState(records);
      dataMessage(records, products);
      announce("Loaded " + records.records.length + " receipt(s) and " + products.products.length + " product(s).", false);
    } catch (error) {
      if (loadId === state.loadId) announce(error.message, true);
    }
  }

  function chooseSource(value) {
    state.source = value;
    document.querySelectorAll('input[name="source"]').forEach((radio) => {
      radio.checked = radio.value === value;
    });
    return load();
  }

  async function loadDemo() {
    try {
      const result = await request("/api/erp/demo", { method: "POST" });
      await chooseSource("demo");
      announce("Demo data ready: " + result.added + " added, " + result.total + " in total.", false);
    } catch (error) {
      announce(error.message, true);
    }
  }

  function toggleTheme() {
    const root = document.documentElement;
    const next = root.getAttribute("data-theme") === "halloween" ? "plain" : "halloween";
    root.setAttribute("data-theme", next);
    $("theme-button").setAttribute("aria-pressed", String(next === "halloween"));
    $("theme-button").textContent = "Halloween theme: " + (next === "halloween" ? "on" : "off");
  }

  // Reads "#source=real|demo&record=<id>". Unknown values are ignored.
  function readHash() {
    const raw = typeof location === "undefined" || !location || typeof location.hash !== "string" ? "" : location.hash;
    const found = { source: null, record: null };
    raw.replace(/^#/, "").split("&").forEach((part) => {
      const at = part.indexOf("=");
      if (at < 1) return;
      let value;
      try {
        value = decodeURIComponent(part.slice(at + 1));
      } catch (error) {
        return;
      }
      const key = part.slice(0, at);
      if (key === "source" && (value === "real" || value === "demo")) found.source = value;
      if (key === "record" && value !== "") found.record = value;
    });
    return found;
  }

  async function startFromHash() {
    const wanted = readHash();
    if (wanted.source) {
      state.source = wanted.source;
      document.querySelectorAll('input[name="source"]').forEach((radio) => {
        radio.checked = radio.value === wanted.source;
      });
    }
    await load();
    if (wanted.record) await showAudit(wanted.record);
  }

  function init() {
    document.querySelectorAll('input[name="source"]').forEach((radio) => {
      radio.addEventListener("change", () => {
        if (radio.checked) chooseSource(radio.value);
      });
    });
    $("demo-button").addEventListener("click", loadDemo);
    $("empty-demo-button").addEventListener("click", () => chooseSource("demo"));
    $("theme-button").addEventListener("click", toggleTheme);
    hideNotice();
    startFromHash();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();

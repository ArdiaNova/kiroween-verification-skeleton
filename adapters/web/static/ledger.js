"use strict";
// The ledger sheet on the main page. It reads GET /api/erp/ledger and draws one row per
// approved item. It listens to the DOM events "receipt-approved" and "pack-selected" from
// app.js. Everything that comes from the server is shown with textContent or setAttribute,
// never as markup.
(function () {
  const PACK = "receipt_checker";
  const state = { source: "real", pack: null, loadId: 0, hasRows: false };
  const $ = (id) => document.getElementById(id);
  function el(tag, text, className) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }
  function clear(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }
  function cell(text, className) {
    return el("td", text, className);
  }
  // ---- text helpers --------------------------------------------------------------------
  function dateText(line) {
    const text = line.date ? String(line.date).slice(0, 10) : "";
    return line.date_estimated ? text + " est." : text;
  }
  function addedMessage(count, store) {
    return "Added " + count + (count === 1 ? " row" : " rows") + " from " + store;
  }
  function auditHref(line) {
    return "/erp#source=" + state.source + "&record=" + encodeURIComponent(line.record_id);
  }
  // ---- messages ------------------------------------------------------------------------
  function say(message) {
    $("ledger-live").textContent = message;
  }
  function showError(message) {
    let box = $("ledger-error");
    if (!box) {
      box = el("p", "", "notice error");
      box.id = "ledger-error";
      box.setAttribute("role", "alert");
      $("ledger-live").insertAdjacentElement("afterend", box);
    }
    box.textContent = message;
    box.hidden = !message;
  }
  function renderNotes(view) {
    let box = $("ledger-notes");
    if (!box) {
      box = el("div");
      box.id = "ledger-notes";
      $("ledger-empty").insertAdjacentElement("beforebegin", box);
    }
    clear(box);
    if (view.skipped > 0) {
      const word = view.skipped === 1 ? "record" : "records";
      box.appendChild(el("p", view.skipped + " " + word + " could not be read.", "hint"));
    }
    if (view.truncated) {
      box.appendChild(el("p", "Only the newest 500 receipts are shown.", "hint"));
    }
  }
  // ---- rows ----------------------------------------------------------------------------
  function lineRow(line, highlightId, isFirstNew) {
    const row = el("tr");
    const isNew = highlightId !== null && line.record_id === highlightId;
    const number = cell(line.row);
    if (isNew) {
      row.className = "ledger-new";
      number.appendChild(el("span", "New", "ledger-new-badge"));
      if (isFirstNew) row.setAttribute("data-first-new", "true");
    }
    row.appendChild(number);
    row.appendChild(cell(dateText(line)));
    row.appendChild(cell(line.store));
    row.appendChild(cell(line.name));
    row.appendChild(cell(line.quantity, "num"));
    row.appendChild(cell(line.unit_price, "num"));
    row.appendChild(cell(line.line_total, "num"));
    row.appendChild(cell(line.currency));
    const receipt = cell("");
    if (line.first_of_receipt) {
      const link = el("a", "Audit");
      link.setAttribute("href", auditHref(line));
      link.setAttribute("target", "_blank"); // the /erp page opens in a new window
      link.setAttribute("rel", "noopener");
      receipt.appendChild(link);
    }
    row.appendChild(receipt);
    return row;
  }
  function renderRows(lines, highlightId) {
    const body = $("ledger-body");
    clear(body);
    const fragment = document.createDocumentFragment();
    let firstNew = null;
    lines.forEach((line) => {
      const isFirst = firstNew === null && highlightId !== null && line.record_id === highlightId;
      const row = lineRow(line, highlightId, isFirst);
      if (isFirst) firstNew = row;
      fragment.appendChild(row);
    });
    body.appendChild(fragment);
    return firstNew;
  }
  // ---- footer tables -------------------------------------------------------------------
  function summaryTable(caption, headers, rows) {
    const wrap = el("div", "", "ledger-summary");
    wrap.setAttribute("tabindex", "0");
    wrap.setAttribute("role", "region");
    wrap.setAttribute("aria-label", caption);
    const table = el("table", "", "ledger");
    table.appendChild(el("caption", caption));
    const head = el("tr");
    headers.forEach((name, index) => {
      const th = el("th", name, index === 0 ? "" : "num");
      th.setAttribute("scope", "col");
      head.appendChild(th);
    });
    table.appendChild(el("thead")).appendChild(head);
    const body = el("tbody");
    rows.forEach((values) => {
      const tr = el("tr");
      values.forEach((value, index) => tr.appendChild(cell(value, index === 0 ? "" : "num")));
      body.appendChild(tr);
    });
    table.appendChild(body);
    wrap.appendChild(table);
    return wrap;
  }
  function renderTotals(totals) {
    const box = $("ledger-totals");
    clear(box);
    if (!totals.length) return;
    const rows = totals.map((t) => [t.currency, t.line_total, t.receipts, t.items]);
    box.appendChild(
      summaryTable("Totals per currency", ["Currency", "Line total", "Receipts", "Items"], rows)
    );
  }
  function renderProducts(products) {
    const box = $("ledger-products");
    clear(box);
    const byCurrency = {};
    products.forEach((p) => {
      (byCurrency[p.currency] = byCurrency[p.currency] || []).push(p);
    });
    const headers = ["Product", "Quantity", "Average price", "Last price", "Purchases"];
    Object.keys(byCurrency).sort().forEach((currency) => {
      const rows = byCurrency[currency].map((p) => [
        p.name, p.total_quantity, p.average_price, p.last_price, p.purchases,
      ]);
      box.appendChild(summaryTable("Products in " + currency, headers, rows));
    });
  }
  // ---- whole sheet ---------------------------------------------------------------------
  function setExportLink() {
    $("ledger-export").setAttribute("href", "/api/erp/export/ledger.csv?source=" + state.source);
  }
  function render(view, highlightId) {
    state.hasRows = view.lines.length > 0;
    const demo = state.source === "demo";
    const firstNew = renderRows(view.lines, highlightId === undefined ? null : highlightId);
    renderTotals(view.totals);
    renderProducts(view.products);
    renderNotes(view);
    $("ledger-empty").hidden = state.hasRows;
    $("ledger-scroll").hidden = !state.hasRows;
    $("ledger-demo-banner").hidden = !demo;
    $("ledger-source-button").hidden = !demo;
    $("ledger-demo-button").hidden = demo || state.hasRows;
    setExportLink();
    return firstNew;
  }
  function scrollTo(row) {
    if (row && typeof row.scrollIntoView === "function") {
      row.scrollIntoView({ block: "nearest" });
    }
  }
  // ---- loading -------------------------------------------------------------------------
  // Returns the parsed view, or null when nothing was drawn (404, error, stale answer).
  async function fetchView() {
    const url = "/api/erp/ledger?source=" + encodeURIComponent(state.source);
    const response = await fetch(url, { headers: { Accept: "application/json" } });
    if (response.status === 404) return { missing: true };
    if (!response.ok) throw new Error("status " + response.status);
    return { view: await response.json() };
  }
  async function load(highlightId) {
    const myId = ++state.loadId;
    let answer;
    try {
      answer = await fetchView();
    } catch (error) {
      if (myId === state.loadId) {
        showError("The ledger could not be refreshed.");
        return null;
      }
      return null;
    }
    if (myId !== state.loadId) return null;
    if (answer.missing) {
      $("ledger-section").hidden = true;
      return null;
    }
    showError("");
    $("ledger-section").hidden = false;
    const firstNew = render(answer.view, highlightId);
    return { view: answer.view, firstNew: firstNew };
  }
  // ---- events --------------------------------------------------------------------------
  async function onApproved(event) {
    const detail = (event && event.detail) || {};
    if (detail.pack !== PACK) return;
    state.pack = PACK;
    state.source = "real";
    const recordId = detail.recordId === undefined ? null : detail.recordId;
    const result = await load(recordId);
    if (!result) return;
    const count = recordId === null ? 0 : result.view.lines.filter((l) => l.record_id === recordId).length;
    if (count > 0) say(addedMessage(count, detail.store));
    scrollTo(result.firstNew);
  }
  function onPackSelected(event) {
    const detail = (event && event.detail) || {};
    state.pack = detail.pack === undefined ? null : detail.pack;
    if (state.pack !== PACK) {
      state.loadId += 1;
      $("ledger-section").hidden = true;
      return;
    }
    load();
  }
  async function loadDemo() {
    const button = $("ledger-demo-button");
    button.disabled = true;
    try {
      const response = await fetch("/api/erp/demo", { method: "POST" });
      if (!response.ok) throw new Error("status " + response.status);
      state.source = "demo";
      await load();
    } catch (error) {
      showError("The ledger could not be refreshed.");
    } finally {
      button.disabled = false;
    }
  }
  function showReal() {
    state.source = "real";
    return load();
  }
  function start() {
    $("ledger-demo-button").addEventListener("click", loadDemo);
    $("ledger-source-button").addEventListener("click", showReal);
    document.addEventListener("receipt-approved", onApproved);
    document.addEventListener("pack-selected", onPackSelected);
    if (state.pack === null || state.pack === PACK) load();
  }
  start();
})();

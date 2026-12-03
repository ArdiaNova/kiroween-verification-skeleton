"use strict";

// The page for the web adapter. It only talks to the JSON routes of this server.
// Everything that comes from the server or the model is shown with textContent or an
// input's value, never as HTML.
(function () {
  const MAX_IMAGE_BYTES = 5 * 1024 * 1024;
  const IMAGE_TYPES = ["image/png", "image/jpeg", "image/webp"];
  const CAMERA_TYPES = ["image/heic", "image/heif"]; // some phones save camera photos like this
  const MAX_PHOTO_SIDE = 2000; // pixels on the long side after shrinking, enough to read a receipt
  const SHRINK_ABOVE = 3 * 1024 * 1024; // larger photos are shrunk: base64 adds a third, and hosts cap request size
  const SEVERITIES = {
    error: { symbol: "\u2716", label: "Error" },
    warning: { symbol: "\u25B2", label: "Warning" },
    info: { symbol: "\u2139", label: "Info" },
  };
  // The mascot state follows the result: idle before one, alert with any Finding, success with none.
  const MASCOT = {
    idle: { src: "/static/mascot/idle.svg", alt: "Ghost mascot, waiting for a receipt" },
    success: { src: "/static/mascot/success.svg", alt: "Ghost mascot, smiling: no problems found" },
    alert: { src: "/static/mascot/alert.svg", alt: "Ghost mascot, alarmed: there are things to check" },
  };
  // Words and inputs for each pack. The routes are the same for every pack. A pack without
  // an entry gets the generic words. "photo" and "currency" say which inputs the pack uses.
  const PROFILES = {
    receipt_checker: {
      title: "Receipt Checker", intro: "Read a receipt, check the numbers, and save it only when you approve.",
      inputHeading: "Add a receipt", textLabel: "Or paste the receipt text", readLabel: "Read receipt",
      samplesHeading: "No receipt at hand?", sampleLabel: "Sample receipt", sampleButton: "Try with a sample receipt",
      againLabel: "Add another receipt", waiting: "a receipt", photo: true, currency: true, reading: "Reading your receipt",
      noInput: "Add a photo or paste the receipt text.", discard: "Discard this receipt? Nothing will be saved.",
      offline: "Reading your own receipts is not available on this server. Try a sample receipt below.",
    },
    repo_necromancer: {
      title: "RepoNecromancer",
      intro: "Check whether a Python function does what its description says. Claims become tests, and the tests run in a sandbox.",
      inputHeading: "Add a function", textLabel: "Paste the description and the Python function", readLabel: "Check function",
      samplesHeading: "No function at hand?", sampleLabel: "Sample function", sampleButton: "Try with a sample function",
      againLabel: "Add another function", waiting: "a function", photo: false, currency: false, reading: "Checking your function",
      noInput: "Paste the description and the function.", discard: "Discard this function? Nothing will be saved.",
      offline: "Checking your own code is not available on this server. Try a sample function below.",
    },
  };
  function genericProfile(pack) {
    const name = prettify(pack);
    return {
      title: name, intro: "Extract, check, and save only what you approve.", inputHeading: "Add input",
      textLabel: "Paste the text", readLabel: "Read", samplesHeading: "No input at hand?", sampleLabel: "Sample",
      sampleButton: "Try with a sample", againLabel: "Add another", waiting: "input", photo: true, currency: false, reading: "Reading",
      noInput: "Add a photo or paste the text.", discard: "Discard this? Nothing will be saved.",
      offline: "Reading your own input is not available on this server. Try a sample below.",
    };
  }
  function profile() {
    return Object.prototype.hasOwnProperty.call(PROFILES, state.pack) ? PROFILES[state.pack] : genericProfile(state.pack);
  }
  const BUTTON_IDS = ["read-button", "sample-button", "save-button", "approve-button", "reject-button", "restart-button"]; // the theme button is never disabled

  const state = { pack: null, live: false, busy: false, reviewId: null, fields: [], samples: new Map(), previewUrl: null, photo: null, allSamples: [], readBy: "" };
  const SAMPLE_MODEL = "sample-replay";
  const NUMBER = /^-?\d+(\.\d+)?$/;
  const DATE_TIME = /^\d{4}-\d{2}-\d{2}T/;
  const DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/;
  const templates = {}; // list path -> keys and kinds of one entry, so an empty entry can be added
  let readSource = { text: "", photo: "" }; // what the current review was read from, shown beside the form
  let fieldCounter = 0;

  const $ = (id) => document.getElementById(id);

  function make(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function prettify(key) {
    const words = String(key).replace(/_/g, " ");
    return words.charAt(0).toUpperCase() + words.slice(1);
  }

  // ---- mascot and theme ----------------------------------------------------------------
  function mascotState(findings) {
    if (findings === null) return "idle";
    return findings.length > 0 ? "alert" : "success";
  }
  function showMascot(findings) {
    const mood = mascotState(findings);
    const picture = MASCOT[mood];
    $("mascot").src = picture.src;
    $("mascot").setAttribute("alt", mood === "idle" ? "Ghost mascot, waiting for " + profile().waiting : picture.alt);
  }
  function applyProfile() {
    const words = profile();
    document.title = words.title;
    $("page-title").textContent = words.title;
    $("page-intro").textContent = words.intro;
    $("input-heading").textContent = words.inputHeading;
    $("text-label").textContent = words.textLabel;
    $("read-button").textContent = words.readLabel;
    $("samples-heading").textContent = words.samplesHeading;
    $("sample-label").textContent = words.sampleLabel;
    $("sample-button").textContent = words.sampleButton;
    $("restart-button").textContent = words.againLabel;
    $("photo-field").hidden = !words.photo;
    $("currency-field").hidden = !words.currency;
    showMascot(null);
  }
  function toggleTheme() {
    const root = document.documentElement;
    const next = root.getAttribute("data-theme") === "halloween" ? "plain" : "halloween";
    root.setAttribute("data-theme", next);
    $("theme-button").setAttribute("aria-pressed", String(next === "halloween"));
    $("theme-button").textContent = "Halloween theme: " + (next === "halloween" ? "on" : "off");
  }

  // ---- messages and buttons ------------------------------------------------------------

  function showNotice(message, kind, action) {
    const box = $("notice");
    box.textContent = message;
    if (action) {
      const button = make("button", "notice-action", action.label);
      button.type = "button";
      button.addEventListener("click", action.run);
      box.appendChild(button);
    }
    box.className = "notice " + (kind || "info");
    box.setAttribute("role", kind === "error" ? "alert" : "status");
    box.hidden = false;
  }

  function hideNotice() {
    $("notice").textContent = "";
    $("notice").hidden = true;
  }

  function refreshButtons() {
    BUTTON_IDS.forEach((id) => {
      const unavailable = (id === "read-button" && !state.live) || (id === "sample-button" && state.samples.size === 0);
      $(id).disabled = state.busy || unavailable;
    });
  }

  async function guarded(task) {
    if (state.busy) return;
    state.busy = true;
    refreshButtons();
    hideNotice();
    try {
      await task();
    } catch (error) {
      showNotice(error.message || "Something went wrong.", "error");
    } finally {
      state.busy = false;
      refreshButtons();
    }
  }

  // ---- talking to the server -------------------------------------------------------------

  // Answers that come from the host, not from this app, have no JSON message.
  function hostMessage(status) {
    if (status === 504) return "Reading took too long. Try again, or try a sample receipt.";
    if (status === 413) return "The photo is too large to send. Use a smaller photo.";
    if (status === 502 || status === 503) return "The server is busy. Try again in a minute.";
    return "The server could not handle the request (" + status + ").";
  }

  async function api(method, path, body) {
    const init = { method: method, headers: {} };
    if (body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(body);
    }
    let response;
    try {
      response = await fetch(path, init);
    } catch (error) {
      throw new Error("Could not reach the server. Check your connection and try again.");
    }
    let data = null;
    try {
      data = await response.json();
    } catch (error) {
      data = null;
    }
    if (!response.ok) {
      const failure = new Error(data && data.message ? data.message : hostMessage(response.status));
      failure.status = response.status;
      failure.stage = data && data.stage ? data.stage : "";
      throw failure;
    }
    return data;
  }

  function readFileAsBase64(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => {
        const text = String(reader.result);
        const comma = text.indexOf(",");
        resolve(comma < 0 ? "" : text.slice(comma + 1));
      };
      reader.onerror = () => reject(new Error("The photo could not be read."));
      reader.readAsDataURL(file);
    });
  }

  function imageProblem(file) {
    if (IMAGE_TYPES.indexOf(file.type) < 0) return "Use a PNG, JPEG or WebP photo.";
    if (file.size > MAX_IMAGE_BYTES) return "The photo is larger than 5 MB.";
    return null;
  }

  function selectedCurrency() {
    const choices = document.getElementsByName("currency");
    for (let index = 0; index < choices.length; index += 1) {
      if (choices[index].checked) return choices[index].value;
    }
    return "";
  }

  async function buildStartBody() {
    const words = profile();
    const text = $("text").value.trim();
    if (state.photoReady) await state.photoReady; // a large photo may still be shrinking
    const file = words.photo ? (state.photo || $("photo").files[0]) : undefined;
    if (text && file) throw new Error("Use either a photo or text, not both.");
    if (!text && !file) throw new Error(words.noInput);
    const body = {};
    if (text) body.text = text;
    if (file) {
      const problem = imageProblem(file);
      if (problem) throw new Error(problem);
      body.image_base64 = await readFileAsBase64(file);
    }
    const currency = words.currency ? selectedCurrency() : "";
    if (currency) body.currency = currency;
    return body;
  }

  // ---- showing a review ------------------------------------------------------------------

  // "items.0.line_total" -> "Item 1 line total"
  function pathLabel(path) {
    return path.split(".").map((part) => (/^\d+$/.test(part) ? "Item " + (Number(part) + 1) : part.replace(/_/g, " ")))
      .join(" ").replace(/^./, (c) => c.toUpperCase()).replace(/ Item /, " item ").replace(/^Items /, "");
  }

  function fixButton(fix) {
    const text = Object.keys(fix).map((path) => pathLabel(path) + " " + fix[path]).join(", ");
    const button = make("button", "fix-action", "Use " + text);
    button.type = "button";
    button.addEventListener("click", () => guarded(() => applyFix(fix)));
    return button;
  }

  // A fix comes from the rule's own arithmetic, never from the model, and only a person applies it.
  async function applyFix(fix) {
    const changes = collectChanges();
    Object.keys(fix).forEach((path) => { changes[path] = fix[path]; });
    showReview(await api("POST", reviewPath("edit"), { changes: changes }));
    showNotice("Fixed with the rule's own numbers. The checks ran again.", "success");
  }

  function markFields(findings) {
    const flagged = new Set();
    findings.forEach((finding) => (finding.fields || []).forEach((path) => flagged.add(path)));
    state.fields.forEach((field) => {
      const on = flagged.has(field.path);
      field.input.className = on ? "flagged" : "";
      field.input.setAttribute("aria-invalid", on ? "true" : "false");
    });
  }

  function showSource() {
    $("review-text").textContent = readSource.text;
    $("review-text").hidden = !readSource.text;
    if (readSource.photo) $("review-photo").src = readSource.photo;
    $("review-photo").hidden = !readSource.photo;
    $("review-source").hidden = !readSource.text && !readSource.photo;
  }

  function renderFindings(findings) {
    const box = $("findings");
    box.replaceChildren();
    if (findings.length === 0) {
      box.appendChild(make("p", "no-findings", "\u2714 No problems found. Check the values below, then approve."));
      return;
    }
    box.appendChild(make("h3", "", findings.length === 1 ? "1 thing to check" : findings.length + " things to check"));
    const list = make("ul", "findings");
    findings.forEach((finding) => {
      const known = Object.prototype.hasOwnProperty.call(SEVERITIES, finding.severity);
      const severity = SEVERITIES[known ? finding.severity : "info"];
      const item = make("li", "finding severity-" + (known ? finding.severity : "info"));
      item.appendChild(make("span", "badge", severity.symbol + " " + severity.label));
      item.appendChild(make("p", "message", finding.message));
      if (finding.fields && finding.fields.length) {
        item.appendChild(make("p", "finding-fields", "Look at: " + finding.fields.map(pathLabel).join(", ")));
      }
      if (finding.fix) item.appendChild(fixButton(finding.fix));
      const details = make("details");
      details.appendChild(make("summary", "", "Evidence"));
      details.appendChild(make("pre", "", JSON.stringify(finding.evidence, null, 2)));
      item.appendChild(details);
      list.appendChild(item);
    });
    box.appendChild(list);
  }

  function isEntryList(value) {
    return Array.isArray(value) && value.every((entry) => entry !== null && typeof entry === "object" && !Array.isArray(entry));
  }

  function listButton(text, onClick) {
    const button = make("button", "list-action", text);
    button.type = "button";
    button.addEventListener("click", () => guarded(onClick));
    return button;
  }

  function renderValue(parent, label, path, value) {
    if (value !== null && typeof value === "object") {
      const group = make("fieldset", "group");
      group.appendChild(make("legend", "", label));
      const keys = Object.keys(value);
      if (keys.length === 0) group.appendChild(make("p", "hint", "(none)"));
      const entries = isEntryList(value);
      if (entries && value.length > 0) templates[path] = value[0];
      keys.forEach((key) => {
        const childLabel = Array.isArray(value) ? "Item " + (Number(key) + 1) : prettify(key);
        const child = renderValue(group, childLabel, path + "." + key, value[key]);
        if (entries) child.appendChild(listButton("Remove " + childLabel.toLowerCase(), () => changeList(path, Number(key), null)));
      });
      if (entries && templates[path]) group.appendChild(listButton("Add item", () => changeList(path, value.length, blankEntry(templates[path]))));
      parent.appendChild(group);
      return group;
    }
    fieldCounter += 1;
    const id = "field-" + fieldCounter;
    const row = make("div", "field");
    const caption = make("label", "", label);
    caption.setAttribute("for", id);
    const input = make("input");
    input.id = id;
    input.type = "text";
    input.value = value === null ? "" : String(value);
    input.setAttribute("autocomplete", "off");
    if (value === null) input.setAttribute("placeholder", "(none)");
    const text = value === null ? "" : String(value);
    const dated = DATE_TIME.test(text) || (value === null && /(^|\.)date$/.test(path));
    if (NUMBER.test(text)) input.setAttribute("inputmode", "decimal");
    if (dated && value === null) input.setAttribute("placeholder", "(none) YYYY-MM-DD");
    row.appendChild(caption);
    row.appendChild(input);
    parent.appendChild(row);
    // textual: a cleared box stays text (""), while a cleared number or date becomes null
    const textual = value !== null && typeof value === "string" && !NUMBER.test(text) && !dated;
    state.fields.push({ path: path, input: input, original: input.value, raw: value, textual: textual, dated: dated });
    return row;
  }

  function editedValue(field) {
    const current = field.input.value.trim();
    if (current === "") return field.textual ? "" : null;
    if (field.dated && DATE_ONLY.test(current)) return current + "T00:00:00Z"; // a day without a time: midnight UTC
    return current;
  }

  function currentValue(field) {
    return field.input.value.trim() === field.original.trim() ? field.raw : editedValue(field);
  }

  function blankEntry(template) {
    const entry = {};
    Object.keys(template).forEach((key) => {
      entry[key] = NUMBER.test(String(template[key])) ? "0" : "";
    });
    return entry;
  }

  // The list as it stands in the form, then one entry removed (entry null) or added.
  function listFromForm(path) {
    const list = [];
    state.fields.forEach((field) => {
      if (field.path.indexOf(path + ".") !== 0) return;
      const parts = field.path.slice(path.length + 1).split(".");
      const index = Number(parts[0]);
      list[index] = list[index] || {};
      let node = list[index];
      parts.slice(1, -1).forEach((part) => { node[part] = node[part] || {}; node = node[part]; });
      node[parts[parts.length - 1]] = currentValue(field);
    });
    return list.filter((entry) => entry !== undefined);
  }

  async function changeList(path, index, entry) {
    const list = listFromForm(path);
    if (entry === null) list.splice(index, 1);
    else list.push(entry);
    const changes = collectChanges();
    Object.keys(changes).forEach((key) => { if (key.indexOf(path + ".") === 0) delete changes[key]; });
    changes[path] = list;
    showReview(await api("POST", reviewPath("edit"), { changes: changes }));
    showNotice(entry === null ? "Removed. The checks ran again." : "Added an empty entry. Fill it in, then save.", "success");
  }

  function renderForm(claims) {
    const form = $("edit-form");
    form.replaceChildren();
    state.fields = [];
    Object.keys(claims).forEach((key) => renderValue(form, prettify(key), key, claims[key]));
  }

  // One line under the Review heading: who read the input, and that rules did the checking.
  function readByLine(model, seconds) {
    if (model === SAMPLE_MODEL) return "Sample: a recorded model answer, checked by the rules just now.";
    const time = seconds === null ? "" : " in " + seconds + " s";
    return "Read by " + model + time + ". The numbers were checked by rules, not by the model.";
  }

  function showReview(review, seconds) {
    if (seconds !== undefined) state.readBy = review.model ? readByLine(review.model, seconds) : "";
    $("read-by").textContent = state.readBy;
    $("read-by").hidden = !state.readBy;
    state.reviewId = review.review_id;
    renderFindings(review.findings);
    showMascot(review.findings);
    renderForm(review.claims);
    markFields(review.findings);
    showSource();
    hide("input-section");
    hide("done-section");
    show("review-section");
    $("review-heading").focus();
  }

  function show(id) {
    $(id).hidden = false;
  }

  function hide(id) {
    $(id).hidden = true;
  }

  function showDone(message) {
    state.reviewId = null;
    hide("review-section");
    hide("input-section");
    $("done-message").textContent = message;
    show("done-section");
    $("done-heading").focus();
  }

  function clearPreview() {
    if (state.previewUrl) URL.revokeObjectURL(state.previewUrl);
    state.previewUrl = null;
    state.photo = null;
    $("photo-preview").hidden = true;
  }

  function restart() {
    state.reviewId = null;
    hideNotice();
    hide("review-section");
    hide("done-section");
    show("input-section");
    $("text").value = "";
    $("photo").value = "";
    clearPreview();
    applyProfile();
  }

  // ---- actions -----------------------------------------------------------------------------

  // Other scripts (the ledger sheet) listen to these DOM events. Nothing else is shared.
  function announceEvent(name, detail) {
    if (typeof CustomEvent !== "function") return;
    document.dispatchEvent(new CustomEvent(name, { detail: detail }));
  }

  function reviewPath(action) {
    return "/review/" + encodeURIComponent(state.reviewId) + "/" + action;
  }

  function collectChanges() {
    const changes = {};
    state.fields.forEach((field) => {
      if (field.input.value.trim() !== field.original.trim()) changes[field.path] = editedValue(field);
    });
    return changes;
  }

  // A failed read leaves the form as it was, so the same read can simply be sent again.
  function canRetryRead(error) {
    if (error.status === undefined) return true; // the server could not be reached
    return error.status >= 500 || (error.status === 422 && error.stage === "extract");
  }
  function showReadFailed(error) {
    const plain = error.status === 422
      ? "The receipt could not be read this time. Nothing was saved."
      : error.message;
    showNotice(plain, "error", { label: "Try again", run: () => guarded(readReceipt) });
  }
  // A live read can take a while: the notice counts the seconds so the page does not look stuck.
  async function readReceipt() {
    const body = await buildStartBody();
    readSource = { text: body.text || "", photo: body.image_base64 ? state.previewUrl || "" : "" };
    const started = Date.now();
    const words = profile().reading;
    const tick = () => showNotice(words + "\u2026 " + Math.round((Date.now() - started) / 1000) + " s", "info");
    tick();
    const timer = typeof setInterval === "function" ? setInterval(tick, 1000) : null;
    let review;
    try {
      review = await api("POST", "/" + encodeURIComponent(state.pack) + "/start", body);
      if (timer !== null) clearInterval(timer);
      hideNotice();
    } catch (error) {
      if (timer !== null) clearInterval(timer);
      if (!canRetryRead(error)) throw error;
      showReadFailed(error);
      return;
    }
    showReview(review, Math.round((Date.now() - started) / 1000));
  }

  async function trySample() {
    const name = $("sample-select").value;
    if (!name) throw new Error("Choose a sample first.");
    readSource = { text: state.samples.get(name) ? state.samples.get(name).text : "", photo: "" };
    showReview(await api("POST", "/" + encodeURIComponent(state.pack) + "/sample/" + encodeURIComponent(name)), null);
  }

  async function saveEdits() {
    const changes = collectChanges();
    if (Object.keys(changes).length === 0) {
      showNotice("There are no changes to save.", "info");
      return;
    }
    showReview(await api("POST", reviewPath("edit"), { changes: changes }));
    showNotice("Changes saved. The checks ran again.", "success");
  }

  async function approve() {
    if (Object.keys(collectChanges()).length > 0) {
      showReview(await api("POST", reviewPath("edit"), { changes: collectChanges() }));
      showNotice("Your changes were saved and checked again. Look at the result, then press Approve.", "info");
      return;
    }
    const record = await api("POST", reviewPath("approve"));
    const count = record.audit.length;
    announceEvent("receipt-approved", {
      recordId: record.record_id, pack: record.pack, store: record.claims ? record.claims.store : "",
    });
    showDone("Saved as record " + record.record_id + ". The audit trail has " + count + (count === 1 ? " entry." : " entries."));
  }

  async function reject() {
    if (!window.confirm(profile().discard)) return;
    await api("POST", reviewPath("reject"));
    showDone("Discarded. Nothing was saved.");
  }

  // ---- the sample list and the photo picker ------------------------------------------------------

  function showSamplePreview() {
    const sample = state.samples.get($("sample-select").value);
    $("sample-preview").textContent = sample ? sample.text : "";
    $("sample-preview").hidden = !sample; // nothing is shown until a sample is chosen
  }

  // Sample names name their currency ("clean_usd", "clean_idr_service_charge"). With a
  // currency chosen, the list shows only that currency's samples. Others (EUR) always show.
  function sampleCurrency(name) {
    const parts = name.toUpperCase().split("_");
    return ["USD", "IDR"].find((code) => parts.indexOf(code) >= 0) || "";
  }

  function sampleFits(name, currency) {
    const own = sampleCurrency(name);
    return !currency || !own || own === currency;
  }

  function fillSamples(samples) {
    state.allSamples = samples;
    showSamples();
  }

  function showSamples() {
    const currency = profile().currency ? selectedCurrency() : "";
    const samples = state.allSamples.filter((sample) => sampleFits(sample.name, currency));
    const select = $("sample-select");
    select.replaceChildren();
    state.samples = new Map();
    if (samples.length > 0) {
      const placeholder = make("option", "", "Choose a sample");
      placeholder.value = "";
      select.appendChild(placeholder);
    }
    samples.forEach((sample) => {
      state.samples.set(sample.name, sample);
      const note = sample.expected_rejection ? " (is rejected on purpose)" : "";
      const option = make("option", "", prettify(sample.name) + note);
      option.value = sample.name;
      select.appendChild(option);
    });
    select.value = "";
    showSamplePreview();
  }

  // A phone camera photo is often larger than 3 MB, or saved as HEIC. Such a photo is
  // drawn smaller on a canvas and sent as JPEG. A smaller photo is sent as is.
  function needsShrinking(file) {
    const allowedType = IMAGE_TYPES.indexOf(file.type) >= 0;
    return (allowedType && file.size > SHRINK_ABOVE) || CAMERA_TYPES.indexOf(file.type) >= 0;
  }

  function loadImage(url) {
    return new Promise((resolve, reject) => {
      const image = new Image();
      image.onload = () => resolve(image);
      image.onerror = () => reject(new Error("The photo could not be read."));
      image.src = url;
    });
  }

  async function shrinkPhoto(file) {
    const url = URL.createObjectURL(file);
    try {
      const image = await loadImage(url);
      const scale = Math.min(1, MAX_PHOTO_SIDE / Math.max(image.naturalWidth, image.naturalHeight));
      const canvas = document.createElement("canvas");
      canvas.width = Math.max(1, Math.round(image.naturalWidth * scale));
      canvas.height = Math.max(1, Math.round(image.naturalHeight * scale));
      canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);
      const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.85));
      if (!blob) throw new Error("The photo could not be read.");
      return new File([blob], "photo.jpg", { type: "image/jpeg" });
    } finally {
      URL.revokeObjectURL(url);
    }
  }

  async function usePhoto(file, input) {
    clearPreview();
    if (!file) return;
    try {
      const photo = needsShrinking(file) ? await shrinkPhoto(file) : file;
      const problem = imageProblem(photo);
      if (problem) throw new Error(problem);
      state.photo = photo;
      state.previewUrl = URL.createObjectURL(photo);
      $("photo-preview").src = state.previewUrl;
      $("photo-preview").hidden = false;
    } catch (error) {
      input.value = "";
      showNotice(error.message, "error");
    }
  }

  function onPhotoChange() {
    state.photoReady = usePhoto($("photo").files[0], $("photo"));
    return state.photoReady;
  }

  function onCameraChange() {
    const camera = $("camera");
    const file = camera.files && camera.files[0];
    $("photo").value = ""; // the camera photo replaces any picked file
    state.photoReady = usePhoto(file, camera);
    return state.photoReady;
  }

  // "Take a photo" only makes sense on a touch screen. A laptop already has the file picker.
  function showCameraButton() {
    const touch = typeof window.matchMedia === "function" && window.matchMedia("(pointer: coarse)").matches;
    $("camera-button").hidden = !touch;
  }

  // ---- choosing a pack ---------------------------------------------------------------------------------
  function fillPacks(packs) {
    const select = $("pack-select");
    select.replaceChildren();
    packs.forEach((name) => {
      state.pack = name;
      const option = make("option", "", profile().title);
      option.value = name;
      select.appendChild(option);
    });
    select.value = packs[0];
    $("pack-field").hidden = packs.length < 2;
  }
  async function loadPack(name) {
    state.pack = name;
    applyProfile();
    const listing = await api("GET", "/" + encodeURIComponent(name) + "/samples");
    fillSamples(listing.samples);
    if (!state.live) showNotice(profile().offline, "info");
    announceEvent("pack-selected", { pack: name });
  }
  function changePack() {
    guarded(async () => {
      $("text").value = "";
      $("photo").value = "";
      clearPreview();
      await loadPack($("pack-select").value);
    });
  }
  // ---- start ----------------------------------------------------------------------------------------

  function wire() {
    $("receipt-form").addEventListener("submit", (event) => {
      event.preventDefault();
      guarded(readReceipt);
    });
    $("edit-form").addEventListener("submit", (event) => {
      event.preventDefault();
      guarded(saveEdits);
    });
    $("sample-button").addEventListener("click", () => guarded(trySample));
    $("sample-select").addEventListener("change", showSamplePreview);
    document.getElementsByName("currency").forEach((radio) => radio.addEventListener("change", showSamples));
    $("photo").addEventListener("change", onPhotoChange);
    $("camera-button").addEventListener("click", () => $("camera").click());
    $("camera").addEventListener("change", onCameraChange);
    $("save-button").addEventListener("click", () => guarded(saveEdits));
    $("approve-button").addEventListener("click", () => guarded(approve));
    $("reject-button").addEventListener("click", () => guarded(reject));
    $("restart-button").addEventListener("click", restart);
    $("theme-button").addEventListener("click", toggleTheme);
    $("pack-select").addEventListener("change", changePack);
  }

  async function init() {
    wire();
    showCameraButton();
    refreshButtons();
    const health = await api("GET", "/health");
    state.live = health.live_extraction === true;
    if (health.packs.length === 0) throw new Error("No receipt type is enabled on this server.");
    fillPacks(health.packs);
    await loadPack(health.packs[0]);
    refreshButtons();
  }

  init().catch((error) => showNotice(error.message || "The page could not start.", "error"));
})();

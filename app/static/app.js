// Fraud Detection UI: plain JavaScript, same-origin calls to the real API only.
// - GET /model                            -> model name, version, decision threshold
// - GET /static/sample_transactions.json  -> random sample of the REAL held-out test set
// - POST /predict                          -> the prediction shown on the page
"use strict";

const FIELDS = ["step", "type", "amount", "oldbalanceOrg", "newbalanceOrig", "oldbalanceDest", "newbalanceDest"];
const MONEY = FIELDS.slice(2);
// Extra keys a PaySim row may carry; ignored without a warning when pasting.
const KNOWN_EXTRA = ["isFraud", "test_row", "isFlaggedFraud", "nameOrig", "nameDest"];
const STORE = "fraud-ui-session";

const $ = (id) => document.getElementById(id);
const form = $("tx-form");

let sample = [];
let threshold = 0.5;
let current = null;      // {origin: "sample"|"pasted"|"manual", actual: 0|1|null, testRow, edited}
let session = loadSession();

// ---------- helpers ----------
function loadSession() {
  try {
    const s = JSON.parse(sessionStorage.getItem(STORE));
    if (s && Array.isArray(s.history)) return s;
  } catch (_) { /* fresh session */ }
  return { made: 0, known: 0, correct: 0, frauds: 0, caught: 0, history: [] };
}
function saveSession() { sessionStorage.setItem(STORE, JSON.stringify(session)); }
function fmtMoney(v) {
  return Number(v).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}
function fmtProb(p) { return (p * 100).toFixed(p < 0.001 && p > 0 ? 4 : 2) + "%"; }
function labelName(v) { return v === 1 ? "Fraudulent" : v === 0 ? "Legitimate" : "unknown"; }
function setText(id, text) { $(id).textContent = text; }

// ---------- model info ----------
async function loadModel() {
  try {
    const r = await fetch("/model");
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const m = await r.json();
    setText("model-name", `${m.name}${m.alias ? " @" + m.alias : ""}`);
    setText("model-version", `v${m.version}`);
    threshold = Number(m.decision_threshold);
    setText("model-threshold", threshold.toFixed(2));
    $("prob-threshold").style.left = `${threshold * 100}%`;
  } catch (e) {
    setText("model-name", `unavailable (${e.message})`);
  }
}

// ---------- sample of the real test set ----------
async function loadSample() {
  try {
    const r = await fetch("/static/sample_transactions.json");
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const s = await r.json();
    sample = s.transactions;
    setText("sample-info",
      `Sample: ${s.counts.legitimate} legitimate + ${s.counts.fraud} fraudulent real rows, drawn at random ` +
      `(random_state=${s.random_state}) from the held-out test set (${s.test_set_rows.toLocaleString()} rows, ` +
      `${s.test_set_frauds.toLocaleString()} frauds). Fraud is over-represented here so both classes show up.`);
    $("btn-random").disabled = sample.length === 0;
  } catch (e) {
    setText("sample-info", `Sample not available (${e.message}); you can still type or paste a transaction.`);
  }
}

function fillForm(row) {
  for (const f of FIELDS) {
    const el = form.elements[f];
    const v = row[f];
    if (f === "type" && v !== undefined && ![...el.options].some((o) => o.value === String(v))) {
      // Keep unsupported values visible (the API will reject them with 422).
      el.add(new Option(String(v), String(v)));
    }
    el.value = v === undefined || v === null ? "" : String(v);
    el.classList.remove("invalid");
  }
}

function describeSource() {
  const el = $("tx-source");
  el.textContent = "";
  if (!current) { el.textContent = "No transaction loaded: load one, type one, or paste JSON below."; return; }
  const parts = [];
  if (current.origin === "sample") parts.push(`Real test-set row #${current.testRow.toLocaleString()}`);
  else if (current.origin === "pasted") parts.push("Pasted JSON");
  else parts.push("Typed by hand");
  const strong = document.createElement("strong");
  strong.textContent = current.edited ? "unknown (row edited)" : labelName(current.actual);
  el.append(`${parts.join("")} · actual label: `, strong);
}

function loadRandom() {
  if (!sample.length) return;
  const row = sample[Math.floor(Math.random() * sample.length)];
  fillForm(row);
  current = { origin: "sample", actual: row.isFraud, testRow: row.test_row, edited: false };
  describeSource();
  clearMessages();
}

// Any manual edit means the dataset label no longer describes the transaction.
form.addEventListener("input", () => {
  if (!current) current = { origin: "manual", actual: null, edited: false };
  else if (current.actual !== null) current.edited = true;
  describeSource();
});

// ---------- paste JSON ----------
function usePasted() {
  const box = $("paste-error");
  box.hidden = true;
  let obj;
  try {
    obj = JSON.parse($("json-input").value);
  } catch (e) {
    box.textContent = `Not valid JSON: ${e.message}`;
    box.hidden = false;
    return;
  }
  if (Array.isArray(obj)) obj = obj[0];
  if (!obj || typeof obj !== "object") {
    box.textContent = "Expected a JSON object with the transaction fields.";
    box.hidden = false;
    return;
  }
  fillForm(obj);
  let actual = null;
  if (obj.isFraud === 0 || obj.isFraud === 1 || obj.isFraud === true || obj.isFraud === false) actual = Number(obj.isFraud);
  current = { origin: "pasted", actual, edited: false };
  describeSource();
  clearMessages();
  const ignored = Object.keys(obj).filter((k) => !FIELDS.includes(k) && !KNOWN_EXTRA.includes(k));
  const missing = FIELDS.filter((k) => !(k in obj));
  const notes = [];
  if (ignored.length) notes.push(`ignored unknown field(s): ${ignored.join(", ")}`);
  if (missing.length) notes.push(`missing: ${missing.join(", ")} (the API will reject the request)`);
  if (notes.length) { box.textContent = `Filled the form; ${notes.join("; ")}.`; box.hidden = false; }
}

// ---------- predict ----------
function payload() {
  // Send what was entered; numbers where the text is a number, otherwise the raw text,
  // so the API's own validation decides (and explains) what is wrong.
  const body = {};
  for (const f of FIELDS) {
    const raw = form.elements[f].value.trim();
    if (f === "type") body[f] = raw;
    else if (raw === "") body[f] = null;
    else body[f] = Number.isFinite(Number(raw)) ? Number(raw) : raw;
  }
  return body;
}

function clearMessages() {
  $("error-box").hidden = true;
  for (const f of FIELDS) form.elements[f].classList.remove("invalid");
}

function showErrors(title, items) {
  $("result").hidden = true;
  $("result-empty").hidden = true;
  setText("error-title", title);
  const ul = $("error-list");
  ul.textContent = "";
  for (const it of items) {
    const li = document.createElement("li");
    if (it.field) {
      const c = document.createElement("code");
      c.textContent = it.field;
      li.append(c, `: ${it.msg}`);
      if (form.elements[it.field]) form.elements[it.field].classList.add("invalid");
    } else {
      li.textContent = it.msg;
    }
    ul.append(li);
  }
  $("error-box").hidden = false;
}

async function predict(ev) {
  ev.preventDefault();
  clearMessages();
  const btn = $("btn-predict");
  btn.disabled = true;
  const started = performance.now();
  try {
    const r = await fetch("/predict", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload()),
    });
    const roundTrip = performance.now() - started;
    let data = null;
    try { data = await r.json(); } catch (_) { /* non-JSON error body */ }
    if (r.status === 422) {
      const detail = data && data.detail;
      const items = Array.isArray(detail)
        ? detail.map((d) => ({ field: (d.loc || []).filter((x) => x !== "body").join(".") || null, msg: d.msg }))
        : [{ msg: String(detail || "Validation failed") }];
      showErrors("The API rejected this transaction (HTTP 422 validation error)", items);
      return;
    }
    if (!r.ok) {
      showErrors(`Request failed: HTTP ${r.status}`, [{ msg: (data && data.detail) || r.statusText || "error" }]);
      return;
    }
    render(data, roundTrip);
  } catch (e) {
    showErrors("Could not reach the API", [{ msg: e.message }]);
  } finally {
    btn.disabled = false;
  }
}

function render(res, roundTrip) {
  const fraud = res.prediction === "Fraudulent";
  const actual = current && !current.edited ? current.actual : null;
  $("result-empty").hidden = true;
  $("result").hidden = false;

  const v = $("verdict");
  v.textContent = res.prediction;
  v.className = `verdict ${fraud ? "fraud" : "legit"}`;
  setText("prob-value", fmtProb(res.fraud_probability));
  const bar = $("prob-bar");
  bar.style.width = `${Math.max(res.fraud_probability * 100, 0.5)}%`;
  bar.className = `bar-fill${fraud ? " fraud" : ""}`;
  $("prob-bar-wrap").setAttribute("aria-label",
    `Fraud probability ${fmtProb(res.fraud_probability)}, threshold ${threshold}`);

  setText("actual", current && current.edited ? "unknown (row edited)" : labelName(actual));
  const correctEl = $("correct");
  correctEl.className = "";
  if (actual === null) {
    correctEl.textContent = "n/a (no actual label)";
  } else {
    const ok = (actual === 1) === fraud;
    correctEl.textContent = ok ? "Yes" : "No";
    correctEl.className = ok ? "ok" : "bad";
  }
  setText("latency", `${res.latency_ms.toFixed(1)} ms / ${roundTrip.toFixed(0)} ms`);
  setText("resp-version", `v${res.model_version}`);

  // session counters
  session.made += 1;
  if (actual !== null) {
    session.known += 1;
    if ((actual === 1) === fraud) session.correct += 1;
    if (actual === 1) {
      session.frauds += 1;
      if (fraud) session.caught += 1;
    }
  }
  const body = payload();
  session.history.unshift({
    n: session.made, type: body.type, amount: body.amount,
    prediction: res.prediction, p: res.fraud_probability, actual,
  });
  session.history = session.history.slice(0, 10);
  saveSession();
  renderSession();
}

function renderSession() {
  setText("c-made", session.made);
  setText("c-correct", session.correct);
  setText("c-correct-label", `correct (of ${session.known} with a known label)`);
  setText("c-caught", session.caught);
  setText("c-caught-label", `frauds caught (of ${session.frauds} actual frauds)`);
  const tbody = $("history-body");
  tbody.textContent = "";
  for (const h of session.history) {
    const tr = document.createElement("tr");
    const cells = [
      [String(h.n)], [h.type], [typeof h.amount === "number" ? fmtMoney(h.amount) : String(h.amount), "num"],
      [h.prediction, h.prediction === "Fraudulent" ? "bad" : "ok"], [fmtProb(h.p), "num"], [labelName(h.actual)],
    ];
    for (const [text, cls] of cells) {
      const td = document.createElement("td");
      td.textContent = text;
      if (cls) td.className = cls;
      tr.append(td);
    }
    tbody.append(tr);
  }
  $("history").hidden = session.history.length === 0;
}

// ---------- wire up ----------
$("btn-random").addEventListener("click", loadRandom);
$("btn-paste").addEventListener("click", usePasted);
$("btn-clear").addEventListener("click", () => {
  form.reset();
  current = null;
  describeSource();
  clearMessages();
});
$("btn-reset").addEventListener("click", () => {
  session = { made: 0, known: 0, correct: 0, frauds: 0, caught: 0, history: [] };
  saveSession();
  renderSession();
});
form.addEventListener("submit", predict);

renderSession();
loadModel();
loadSample();

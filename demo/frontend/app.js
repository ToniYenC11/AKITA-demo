"use strict";
const $ = (id) => document.getElementById(id);
const EM = "—";

// Build an element; every server string goes through textContent.
function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = text;
  return e;
}

// Read detail.message from a failed response.
async function httpError(res) {
  let body = null;
  try { body = await res.json(); } catch (e) { /* no JSON body */ }
  const d = body && body.detail;
  return d && typeof d === "object" && !Array.isArray(d) && d.message
    ? d.message : "Request failed (" + res.status + ")";
}

// Call the API. Throws an Error whose message is detail.message.
async function api(path, opts) {
  let res;
  try {
    res = await fetch(path, opts);
  } catch (e) {
    throw new Error("Cannot reach the server.");
  }
  if (!res.ok) throw new Error(await httpError(res));
  return res.json();
}

function showError(node, msg) { node.textContent = msg; node.hidden = false; }

async function loadHealth() {
  try {
    const h = await api("/api/health");
    $("health").textContent = h.documents + " documents, " + h.chunks + " passages. Model: " + h.llm +
      (h.llm_ready ? " (ready)." : " (not ready: run 'ollama pull " + h.llm + "').");
  } catch (e) {
    $("health").textContent = e.message;
  }
}

function docItem(d) {
  const li = el("li");
  li.append(el("div", "doc-title", d.title));
  li.append(el("div", "doc-meta", d.pages + " pages, " + d.chunks + " passages, added " +
    new Date(d.added_at).toLocaleDateString()));
  return li;
}

function renderLibrary(docs) {
  $("library-count").textContent = "(" + docs.length + (docs.length === 1 ? " paper)" : " papers)");
  $("library-empty").hidden = docs.length > 0;
  $("library-list").replaceChildren(...docs.map(docItem));
}

async function loadLibrary() {
  try {
    const { documents } = await api("/api/documents");
    $("library-error").hidden = true;
    renderLibrary(documents);
  } catch (e) {
    showError($("library-error"), e.message);
  }
}

const STAGES = { reading: "Reading pages...", splitting: "Splitting into passages...", saving: "Saving..." };

// Build one upload row: name, elapsed time, stage text, progress bar.
function upRow(name) {
  const li = el("li", "up-row");
  const head = el("div", "up-head");
  head.append(el("span", "up-name", name), el("span", "up-time", ""));
  const bar = el("div", "bar");
  bar.setAttribute("role", "progressbar");
  bar.setAttribute("aria-label", "Upload progress for " + name);
  bar.setAttribute("aria-valuemin", "0");
  bar.setAttribute("aria-valuemax", "100");
  bar.append(el("div", "bar-fill"));
  bar.hidden = true;
  li.append(head, el("div", "up-stage", "Waiting..."), bar);
  return li;
}

// Show a stage; a null pct means indeterminate.
function setStage(li, text, pct) {
  li.querySelector(".up-stage").textContent = text;
  const bar = li.querySelector(".bar"), fill = bar.firstChild;
  bar.hidden = false;
  fill.classList.toggle("indet", pct === null);
  fill.style.width = pct === null ? "" : pct + "%";
  if (pct === null) bar.removeAttribute("aria-valuenow");
  else bar.setAttribute("aria-valuenow", String(pct));
}

function finishRow(li, cls, text) {
  li.classList.add(cls);
  li.querySelector(".up-stage").textContent = text;
  li.querySelector(".bar").hidden = true;
}

async function uploadOne(file, li) {
  const t0 = Date.now();
  const time = li.querySelector(".up-time");
  const tick = () => { time.textContent = Math.floor((Date.now() - t0) / 1000) + " s"; };
  tick();
  const timer = setInterval(tick, 1000);
  setStage(li, STAGES.reading, null);
  let doc = null, failure = null;
  try {
    let res;
    try {
      res = await fetch("/api/documents/stream?filename=" + encodeURIComponent(file.name), {
        method: "POST", headers: { "Content-Type": "application/pdf" }, body: file,
      });
    } catch (e) {
      throw new Error("Cannot reach the server.");
    }
    if (!res.ok) throw new Error(await httpError(res));
    await readNdjson(res, (m) => {
      if (m.type === "progress") {
        if (m.stage === "embedding" && m.total) {
          setStage(li, "Indexing passages " + m.done + " of " + m.total + "...", Math.round(100 * m.done / m.total));
        } else if (STAGES[m.stage]) {
          setStage(li, STAGES[m.stage], null);
        }
      } else if (m.type === "done") {
        doc = m.document;
      } else if (m.type === "error") {
        failure = m.message;
      }
    });
    if (!doc && !failure) failure = "The connection closed before indexing finished.";
  } catch (e) {
    failure = e.message;
  }
  clearInterval(timer);
  tick();
  if (doc) {
    finishRow(li, "ok", "Added");
    $("library-list").prepend(docItem(doc));
    $("library-empty").hidden = true;
    const n = $("library-list").children.length;
    $("library-count").textContent = "(" + n + (n === 1 ? " paper)" : " papers)");
  } else {
    finishRow(li, "fail", failure);
  }
}

$("upload-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const files = Array.from($("files").files);
  if (!files.length) return;
  $("upload-btn").disabled = true;
  const overall = $("upload-overall");
  const items = files.map((f) => { const li = upRow(f.name); $("upload-status").append(li); return li; });
  for (let i = 0; i < files.length; i++) {
    overall.hidden = files.length < 2;
    overall.textContent = "File " + (i + 1) + " of " + files.length;
    await uploadOne(files[i], items[i]);
  }
  overall.textContent = files.length > 1 ? "Finished " + files.length + " files." : "";
  $("files").value = "";
  $("upload-btn").disabled = false;
  loadHealth();
});

function srcItem(s) {
  const li = el("li");
  li.append(el("div", "src-head", "[" + s.n + "] " + s.title + (s.section ? " " + EM + " " + s.section : "") + ", p. " + s.page));
  li.append(el("p", "snippet", s.snippet));
  return li;
}

function renderResult(r) {
  const cited = r.sources.filter((s) => s.cited);
  const other = r.sources.filter((s) => !s.cited);
  $("answer").textContent = r.answer;
  $("sources").hidden = false;
  $("cited-list").replaceChildren(...cited.map(srcItem));
  $("no-cited").hidden = cited.length > 0;
  $("other-list").replaceChildren(...other.map(srcItem));
  $("other-list").hidden = true;
  $("toggle-all").hidden = other.length === 0;
  $("toggle-all").textContent = "Show all retrieved (" + other.length + " more)";
  $("toggle-all").setAttribute("aria-expanded", "false");
  $("result").hidden = false;
}

$("toggle-all").addEventListener("click", () => {
  const open = $("other-list").hidden;
  $("other-list").hidden = !open;
  $("toggle-all").setAttribute("aria-expanded", String(open));
  $("toggle-all").textContent = open ? "Hide other retrieved" : "Show all retrieved (" + $("other-list").children.length + " more)";
});

// Read an NDJSON body; call onEvent per line, even when a line spans chunks.
async function readNdjson(res, onEvent) {
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    buf += dec.decode(value || new Uint8Array(), { stream: !done });
    const lines = buf.split("\n");
    buf = done ? "" : lines.pop();
    for (const line of lines) if (line.trim()) onEvent(JSON.parse(line));
    if (done) break;
  }
  if (buf.trim()) onEvent(JSON.parse(buf));
}

$("ask-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const question = $("question").value.trim();
  if (!question) return;
  const btn = $("ask-btn"), status = $("ask-status"), answer = $("answer");
  const t0 = Date.now();
  const secs = () => Math.floor((Date.now() - t0) / 1000);
  let phase = "Reading the passages... (this takes most of the time on this CPU)";
  const tick = () => { status.textContent = phase + " " + secs() + " s"; };
  btn.disabled = true;
  btn.textContent = "Thinking...";
  btn.classList.add("thinking");
  $("ask-error").hidden = true;
  $("result").hidden = true;
  $("sources").hidden = true;
  answer.textContent = "";
  status.hidden = false;
  tick();
  const timer = setInterval(tick, 1000);
  let finished = false;
  try {
    let res;
    try {
      res = await fetch("/api/ask/stream", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question }),
      });
    } catch (e) {
      throw new Error("Cannot reach the server.");
    }
    if (!res.ok) {
      throw new Error(await httpError(res));
    }
    await readNdjson(res, (m) => {
      if (m.type === "token") {
        phase = "Writing the answer...";
        answer.textContent += m.text;
        $("result").hidden = false;
        tick();
      } else if (m.type === "done") {
        finished = true;
        renderResult(m);
      } else if (m.type === "error") {
        finished = true;
        showError($("ask-error"), m.message);
        if (answer.textContent) answer.textContent += " [incomplete answer]";
      }
    });
    if (!finished) {
      showError($("ask-error"), "The connection closed before the answer finished.");
      if (answer.textContent) answer.textContent += " [incomplete answer]";
    }
    status.textContent = (finished && $("ask-error").hidden ? "Done in " : "Stopped after ") + secs() + " s.";
  } catch (e) {
    showError($("ask-error"), e.message);
    if (answer.textContent) answer.textContent += " [incomplete answer]";
    status.hidden = true;
  } finally {
    clearInterval(timer);
    btn.disabled = false;
    btn.textContent = "Ask";
    btn.classList.remove("thinking");
  }
});

loadHealth();
loadLibrary();

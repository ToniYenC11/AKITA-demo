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

// Call the API. Throws an Error whose message is detail.message.
async function api(path, opts) {
  let res;
  try {
    res = await fetch(path, opts);
  } catch (e) {
    throw new Error("Cannot reach the server.");
  }
  let body = null;
  try { body = await res.json(); } catch (e) { /* no JSON body */ }
  if (!res.ok) {
    const d = body && body.detail;
    throw new Error(d && typeof d === "object" && !Array.isArray(d) && d.message
      ? d.message : "Request failed (" + res.status + ")");
  }
  return body;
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

async function uploadOne(file, li) {
  li.className = "busy";
  li.textContent = file.name + ": adding...";
  try {
    const doc = await api("/api/documents?filename=" + encodeURIComponent(file.name), {
      method: "POST", headers: { "Content-Type": "application/pdf" }, body: file,
    });
    li.className = "ok";
    li.textContent = file.name + ": added.";
    $("library-list").prepend(docItem(doc));
    $("library-empty").hidden = true;
    const n = $("library-list").children.length;
    $("library-count").textContent = "(" + n + (n === 1 ? " paper)" : " papers)");
  } catch (e) {
    li.className = "fail";
    li.textContent = file.name + ": " + e.message;
  }
}

$("upload-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const files = Array.from($("files").files);
  if (!files.length) return;
  $("upload-btn").disabled = true;
  const items = files.map((f) => { const li = el("li", "busy", f.name + ": waiting..."); $("upload-status").append(li); return li; });
  for (let i = 0; i < files.length; i++) await uploadOne(files[i], items[i]);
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

$("ask-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const question = $("question").value.trim();
  if (!question) return;
  const btn = $("ask-btn");
  btn.disabled = true;
  btn.textContent = "Thinking...";
  btn.classList.add("thinking");
  $("ask-error").hidden = true;
  $("result").hidden = true;
  try {
    renderResult(await api("/api/ask", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
    }));
  } catch (e) {
    showError($("ask-error"), e.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "Ask";
    btn.classList.remove("thinking");
  }
});

loadHealth();
loadLibrary();

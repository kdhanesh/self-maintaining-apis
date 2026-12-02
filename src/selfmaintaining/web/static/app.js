"use strict";

const $ = (id) => document.getElementById(id);
const STEP_ORDER = ["diff", "scan", "fix", "patch", "pr"];
let current = null; // { runId, data }
let stepTimer = null;

function el(tag, props = {}, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else node.setAttribute(k, v);
  }
  for (const kid of kids) node.append(kid);
  return node;
}

async function api(path, options) {
  const res = await fetch(path, options);
  let body = null;
  try { body = await res.json(); } catch { /* non-JSON error body */ }
  if (!res.ok) throw new Error((body && (body.detail || body.error)) || `Request failed (${res.status})`);
  return body;
}

function setSteps(upTo, finished) {
  document.querySelectorAll("#steps li").forEach((li) => {
    const idx = STEP_ORDER.indexOf(li.dataset.step);
    li.classList.toggle("done", finished ? idx < STEP_ORDER.length - 1 : idx < upTo);
    li.classList.toggle("active", !finished && idx === upTo);
  });
}

function startStepAnimation() {
  let i = 0;
  setSteps(0, false);
  stepTimer = setInterval(() => { i = Math.min(i + 1, 3); setSteps(i, false); }, 350);
}
function stopStepAnimation(ok) {
  clearInterval(stepTimer);
  if (ok) setSteps(4, true);
  else document.querySelectorAll("#steps li").forEach((li) => li.classList.remove("active", "done"));
}

function showError(msg) {
  const box = $("error");
  box.textContent = msg || "";
  box.hidden = !msg;
}

function tile(value, label) {
  return el("div", { class: "tile" }, el("b", { text: String(value) }), el("span", { text: label }));
}

function renderTiles(d) {
  const tiles = $("tiles");
  tiles.replaceChildren(
    tile(d.changes.length, "breaking changes"),
    tile(d.impacts.length, "impacted files"),
    tile(d.edits.length, "fixes proposed"),
    tile(d.unfixable.length + d.edits.filter((e) => e.manual_review).length, "need a human look"),
  );
}

function renderChanges(d) {
  const list = $("changes");
  list.replaceChildren(...d.changes.map((c) => {
    const li = el("li");
    li.append(el("span", { class: `sev ${c.severity}`, text: c.severity }), el("span", { text: c.title }));
    const meta = el("div", { class: "meta" });
    c.endpoints.forEach((e) => meta.append(el("span", { class: "chip", text: e })));
    if (c.replacement) meta.append(el("span", { text: ` possible replacement: ${c.replacement}` }));
    if (c.files.length) meta.append(el("div", { text: `used in ${c.files.join(", ")}` }));
    else meta.append(el("div", { text: "no usages found in this repo" }));
    li.append(meta);
    return li;
  }));
}

function renderFiles(d) {
  const files = $("files");
  files.replaceChildren(...(d.impacts.length ? d.impacts.map((i) => {
    const li = el("li", {}, el("div", { class: "name", text: i.file }),
      el("div", { class: "meta", text: `${i.match_count} matching line${i.match_count === 1 ? "" : "s"}` }));
    const lines = el("div", { class: "lines" });
    i.matches.slice(0, 6).forEach((m) => lines.append(el("div", { class: "ln" }, el("em", { text: `L${m.line}` }), m.text)));
    if (i.matches.length > 6) lines.append(el("div", { class: "ln", text: `+${i.matches.length - 6} more` }));
    li.append(lines);
    return li;
  }) : [el("li", { class: "muted", text: "No files reference the changed API." })]));

  const manual = $("manual");
  const items = [
    ...d.unfixable.map((u) => `${u.file || ""}${u.lines ? ` line ${u.lines[0]}` : ""}: ${u.reason}`),
    ...d.edits.filter((e) => e.manual_review).map((e) => `${e.file}: ${e.rule} (${e.note}) placeholder, please verify`),
  ];
  manual.replaceChildren(...items.map((t) => el("li", { text: t })));
  $("manual-h").hidden = items.length === 0;
}

function renderDiff(patch, pre = $("diff")) {
  if (!patch) { pre.replaceChildren(el("span", { class: "l meta-l", text: "No changes proposed." })); return; }
  pre.replaceChildren(...patch.split("\n").map((line) => {
    let cls = "l";
    if (line.startsWith("diff --git")) cls += " file";
    else if (line.startsWith("+++") || line.startsWith("---") || line.startsWith("\\")) cls += " meta-l";
    else if (line.startsWith("@@")) cls += " hunk";
    else if (line.startsWith("+")) cls += " add";
    else if (line.startsWith("-")) cls += " del";
    return el("span", { class: cls, text: line || " " });
  }));
}

function render(d) {
  const empty = d.changes.length === 0;
  $("results").hidden = false;
  $("empty").hidden = !empty;
  $("cols").hidden = empty;
  $("patch-card").hidden = empty;
  renderTiles(d);
  renderChanges(d);
  renderFiles(d);
  renderDiff(d.patch);
  $("open-pr").disabled = empty || !d.patch;
  $("pr-hint").textContent = d.patch ? "" : "Nothing to open: no code changes were proposed.";
  $("pr-result").hidden = true;
  renderLLM(d);
}

function renderLLM(d) {
  const card = $("llm-card");
  card.hidden = !(d.llm_status || (d.llm_alternatives || []).length);
  if (card.hidden) return;
  const recorded = /recorded/i.test(d.llm_status || "");
  $("llm-badge").textContent = recorded ? "recorded, not a live call" : "live model output";
  $("llm-badge").className = `badge${recorded ? "" : " live"}`;
  $("llm-status").textContent = d.llm_status || "";
  $("llm-diffs").replaceChildren(...(d.llm_alternatives || []).flatMap((alt) => {
    const pre = el("pre", { class: "diff", tabindex: "0", "aria-label": `LLM suggestion for ${alt.file}` });
    renderDiff(alt.diff, pre);
    return [el("h3", { text: `${alt.file}: ${alt.note}` }), pre];
  }));
}

async function poll(runId) {
  for (let i = 0; i < 240; i++) {
    const run = await api(`/api/runs/${runId}`);
    if (run.status === "done") return run.result;
    if (run.status === "error") throw new Error(run.error);
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error("Analysis timed out");
}

async function analyze(ev) {
  ev.preventDefault();
  showError("");
  $("analyze").disabled = true;
  $("open-pr").disabled = true;
  startStepAnimation();
  try {
    const { run_id } = await api("/api/analyze", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        spec_v1: $("spec_v1").value, spec_v2: $("spec_v2").value, repo_path: $("repo_path").value, llm: $("llm").checked,
      }),
    });
    const data = await poll(run_id);
    current = { runId: run_id, data };
    stopStepAnimation(true);
    render(data);
    $("results").scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (err) {
    stopStepAnimation(false);
    showError(err.message);
  } finally {
    $("analyze").disabled = false;
  }
}

async function openPR() {
  if (!current) return;
  const btn = $("open-pr");
  const box = $("pr-result");
  btn.disabled = true;
  btn.textContent = "Opening…";
  box.hidden = true;
  try {
    const r = await api("/api/open-pr", {
      method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ run_id: current.runId }),
    });
    box.replaceChildren();
    box.className = `pr-result${r.opened ? " ok" : ""}`;
    if (r.opened) {
      box.append(el("div", {}, "Pull request opened: ", el("a", { href: r.pr_url, target: "_blank", rel: "noopener", text: r.pr_url })));
    } else {
      box.append(el("div", { text: r.real_pr && r.error ? `PR could not be opened (${r.error}). The PR body is below.` :
        "No GitHub token on this server, so no PR was opened. Here is the PR body that would be sent:" }));
      box.append(el("pre", { text: r.pr_body }));
      box.append(el("div", { class: "row" }, el("button", { type: "button", class: "ghost", id: "dl-body", text: "Download PR body" })));
      $("dl-body").onclick = () => save("pr-body.md", r.pr_body, "text/markdown");
    }
    box.hidden = false;
    btn.disabled = r.opened; // success: nothing more to do; failure: let the user retry
  } catch (err) {
    box.className = "pr-result";
    box.replaceChildren(el("div", { class: "error", text: err.message }));
    box.hidden = false;
    btn.disabled = false; // re-enable on failure, results stay on screen
  } finally {
    btn.textContent = "Open PR";
  }
}

function save(name, text, type) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = el("a", { href: url, download: name });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function init() {
  $("form").addEventListener("submit", analyze);
  $("open-pr").addEventListener("click", openPR);
  $("copy").addEventListener("click", async () => {
    if (!current) return;
    try { await navigator.clipboard.writeText(current.data.patch); $("copy").textContent = "Copied"; }
    catch { $("copy").textContent = "Copy failed"; }
    setTimeout(() => { $("copy").textContent = "Copy patch"; }, 1500);
  });
  $("download").addEventListener("click", () => current && save("patch.diff", current.data.patch, "text/x-diff"));
  $("report").addEventListener("click", () => current && save("report.md", current.data.report, "text/markdown"));
  try {
    const d = await api("/api/defaults");
    $("spec_v1").value = d.spec_v1; $("spec_v2").value = d.spec_v2; $("repo_path").value = d.repo_path;
    $("llm-wrap").hidden = !d.llm_available;
    if (d.llm_mode === "recorded") $("llm-wrap").lastChild.textContent = " LLM-assisted mode (recorded demo suggestions)";
    if (!d.urls_enabled) $("inputs-hint").textContent += " Public demo: only the bundled demo files are accepted.";
  } catch (err) { showError(err.message); }
}

init();

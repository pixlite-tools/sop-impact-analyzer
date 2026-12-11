"use strict";

const byId = (id) => document.getElementById(id);
const escapeHtml = (value) => String(value).replace(/[&<>"']/g, (character) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
})[character]);
const e = escapeHtml;
const state = { catalog: null, analysis: null, selected: null, path: 0, filter: "all", loading: false };
const dialog = byId("draft-dialog");
const draftForm = byId("draft-form");
const status = byId("message");
const kindCode = {
  Checklist: "CK", Training: "TR", Report: "RP", Equipment: "EQ", Workflow: "WF",
  "Safety record": "SR", Maintenance: "MT",
};

async function request(path, data) {
  const options = data === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  };
  const response = await fetch(path, options);
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "Could not read the graph store.");
  return result;
}

function showMessage(message) {
  status.textContent = message;
}

function updateSelect() {
  byId("revision").innerHTML = state.catalog.revisions.map((revision) => (
    `<option value="${e(revision.id)}">${e(revision.title)} · ${e(revision.version)}</option>`
  )).join("");
  if (state.analysis) byId("revision").value = state.analysis.revision.id;
}

function statusOf(item) {
  if (item.review) return "reviewed";
  return item.required ? "blocking" : "advisory";
}

function updateMetrics() {
  const { ready, stats, coverage, revision, changes } = state.analysis;
  const stateText = ready ? "Reviews complete" : "Hold";
  let reason = `${stats.pending} required review${stats.pending === 1 ? "" : "s"} open`;
  if (ready) reason = "All mapped required items reviewed";
  if (!changes.length) reason = "No wording changes";
  if (coverage.unmapped.length) reason = "Dependency mapping is incomplete";
  if (coverage.truncated) reason = "A dependency extends beyond the query limit";

  byId("metrics").innerHTML = `
    <article class="metric"><small>Impacted artifacts</small><strong>${stats.impacts}</strong>
      <p>of ${stats.catalog} mapped artifacts</p></article>
    <article class="metric"><small>Evidence paths</small><strong>${stats.paths}</strong>
      <p>Across ${changes.length} changed step${changes.length === 1 ? "" : "s"}</p></article>
    <article class="metric gate ${ready ? "ready" : ""}"><small>Review gate</small>
      <strong>${stateText}</strong><p>${e(reason)}</p></article>`;
  byId("queue-caption").textContent = `${revision.site} · ${revision.base} → ${revision.version}`;
}

function renderTrace() {
  const paths = state.analysis.impacts.flatMap((item) => item.paths);
  const sample = paths.find((path) => path.nodes.length === 3) || paths[0];
  const target = byId("hero-trace");
  if (!sample) {
    target.innerHTML = '<div class="trace-board"><p>No linked artifacts for this revision</p></div>';
    return;
  }
  const chips = sample.nodes.slice(0, 3).map((node) => (
    `<div class="trace-chip"><span>${e(node.kind === "Step" ? "Changed step" : node.kind)}</span>${e(node.name)}</div>`
  ));
  target.innerHTML = `<div class="trace-board"><p>Dependency from this revision</p>
    <div class="trace-chain">${chips.join('<span class="trace-arrow" aria-hidden="true">→</span>')}</div></div>`;
}

function filteredImpacts() {
  return state.analysis.impacts.filter((item) => (
    state.filter === "all" || statusOf(item) === state.filter
  ));
}

function renderList() {
  const visible = filteredImpacts();
  const list = byId("impact-list");
  if (!visible.some((item) => item.id === state.selected)) {
    state.selected = visible[0]?.id ?? null;
    state.path = 0;
  }
  const labels = { blocking: "Blocking", reviewed: "Reviewed", advisory: "Advisory" };
  list.innerHTML = visible.map((item) => {
    const label = statusOf(item);
    return `<button type="button" class="impact-row" data-id="${e(item.id)}"
        aria-pressed="${item.id === state.selected}">
      <span class="kind-icon" data-kind="${e(item.kind)}" aria-hidden="true">${e(kindCode[item.kind] || "AR")}</span>
      <span class="item-info"><strong>${e(item.name)}</strong>
        <small>${e(item.kind)} · ${item.paths.length} path${item.paths.length === 1 ? "" : "s"}</small></span>
      <span class="pill ${label}">${labels[label]}</span>
    </button>`;
  }).join("") || '<p class="empty">No artifacts match this filter.</p>';
}

function renderDetail() {
  const detail = byId("detail");
  const item = state.analysis.impacts.find((candidate) => candidate.id === state.selected);
  if (!item) {
    detail.innerHTML = '<h2>Review evidence</h2><p class="empty">Select an impacted artifact to see its evidence.</p>';
    return;
  }
  const path = item.paths[state.path] || item.paths[0];
  const steps = path.nodes.map((node, index) => {
    const link = path.links[index];
    return `<li><strong>${e(node.name)}</strong>${link ? `<small><span class="edge-label">
      ${e(link.kind.replaceAll("_", " "))}</span> ${e(link.why)}</small>` : ""}</li>`;
  });
  const tabs = item.paths.length > 1 ? `<div class="path-tabs" role="group" aria-label="Evidence paths">
    ${item.paths.map((_, index) => `<button type="button" data-path="${index}"
      aria-pressed="${index === state.path}">Path ${index + 1}</button>`).join("")}</div>` : "";
  const reviewed = item.review ? `<div class="reviewed-note"><strong>${item.review.state === "updated" ? "Update recorded" : "Verification recorded"}</strong>
      <p>${e(item.review.note)}</p><button type="button" class="btn secondary" id="reopen">Reopen review</button></div>` : "";
  detail.innerHTML = `<p class="eyebrow">Evidence &amp; review</p><h2>${e(item.name)}</h2>
    <p class="detail-meta">${e(item.owner)} · ${e(item.kind)}</p>
    <h3 class="section-title">Suggested next action</h3><p class="action-note">${e(item.action)}</p>
    <h3 class="section-title">Why it was flagged</h3>${tabs}<ol class="path-list">${steps.join("")}</ol>
    ${reviewed || `<form class="review-form" id="review-form">
      <label>Review note<input name="note" required maxlength="240" placeholder="Link or describe the evidence checked"></label>
      <div class="review-controls"><label><span class="sr-only">Decision</span>
        <select name="decision"><option value="updated">Updated</option><option value="verified">Verified as is</option></select>
      </label><button class="btn primary" type="submit">Save review</button></div>
    </form>`}`;
}

function renderDiff() {
  const { changes, coverage, revision } = state.analysis;
  const unmapped = coverage.unmapped.length
    ? `<p class="empty">No dependencies are mapped for ${e(coverage.unmapped.join(", "))}.</p>` : "";
  byId("changes").innerHTML = `<h2>Changed wording</h2>${unmapped}${changes.map((change) => (
    `<article class="diff-row"><h3>${e(change.name)}</h3><div class="diff">
      <p><span>Before · ${e(revision.base)}</span>${e(change.before)}</p>
      <p><span>After · ${e(revision.version)}</span>${e(change.after)}</p>
    </div></article>`
  )).join("") || '<p class="empty">This revision has no changed steps.</p>'}`;
}

function render() {
  byId("workspace").hidden = false;
  byId("revision").value = state.analysis.revision.id;
  updateMetrics();
  renderTrace();
  renderList();
  renderDetail();
  renderDiff();
}

function setBusy(busy) {
  state.loading = busy;
  byId("revision").disabled = busy;
  byId("draft-button").disabled = busy;
  byId("export-button").disabled = busy;
  byId("filter").disabled = busy;
  byId("impact-list").inert = busy;
  byId("detail").inert = busy;
}

async function loadRevision(id) {
  if (state.loading) return;
  setBusy(true);
  showMessage("");
  try {
    const analysis = await request(`/api/revisions/${encodeURIComponent(id)}`);
    state.analysis = analysis;
    state.selected = analysis.impacts.find((item) => item.id === "report")?.id ?? null;
    state.path = 0;
    state.filter = "all";
    byId("filter").value = "all";
    render();
  } catch (error) {
    showMessage(error.message);
    if (state.analysis) byId("revision").value = state.analysis.revision.id;
  } finally {
    setBusy(false);
  }
}

async function saveReview(payload) {
  if (state.loading) return;
  setBusy(true);
  showMessage("");
  let saved = false;
  try {
    const revision = state.analysis.revision.id;
    state.analysis = await request(`/api/revisions/${encodeURIComponent(revision)}/reviews`, {
      artifact: state.selected,
      ...payload,
    });
    render();
    showMessage(payload.decision === "reopen" ? "Review reopened." : "Review saved to Relate.");
    saved = true;
  } catch (error) {
    showMessage(error.message);
  } finally {
    setBusy(false);
    if (saved) byId("detail").querySelector("button, input")?.focus({ preventScroll: true });
  }
}

function csvCell(value) {
  const text = String(value ?? "");
  const safe = /^[\s]*[=+@-]|^[\r\n\t]/.test(text) ? "'" + text : text;
  return '"' + safe.replaceAll('"', '""') + '"';
}

function exportCsv() {
  const { impacts, revision } = state.analysis;
  const headers = ["Revision", "Artifact", "Type", "Owner", "Required", "Decision", "Review note",
    "Review UTC", "Suggested action", "Evidence chains"];
  const values = impacts.map((item) => [
    revision.id, item.name, item.kind, item.owner, item.required ? "Yes" : "No",
    item.review?.state || "Open", item.review?.note, item.review?.time, item.action,
    item.paths.map((path) => path.nodes.map((node, index) => {
      const link = path.links[index];
      return link ? `${node.name} [${link.kind}: ${link.why}]` : node.name;
    }).join(" → ")).join(" | "),
  ]);
  const csv = "\uFEFF" + [headers, ...values].map((row) => row.map(csvCell).join(",")).join("\r\n") + "\r\n";
  const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `sop-impact-${revision.id}.csv`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function updateBaseline() {
  const step = state.catalog.steps.find((item) => item.id === draftForm.elements.step.value);
  byId("draft-baseline").textContent = step?.baseline || "";
}

async function saveDraft(event) {
  event.preventDefault();
  if (state.loading) return;
  const submit = draftForm.querySelector('[type="submit"]');
  submit.disabled = true;
  setBusy(true);
  byId("draft-error").textContent = "";
  try {
    const payload = Object.fromEntries(new FormData(draftForm));
    const analysis = await request("/api/drafts", payload);
    state.analysis = analysis;
    const { id, title, version, site } = analysis.revision;
    if (!state.catalog.revisions.some((revision) => revision.id === id)) {
      state.catalog.revisions.push({ id, title, version, site });
    }
    updateSelect();
    state.selected = null;
    state.path = 0;
    state.filter = "all";
    byId("filter").value = "all";
    showMessage("");
    render();
    dialog.close();
  } catch (error) {
    byId("draft-error").textContent = error.message;
  } finally {
    submit.disabled = false;
    setBusy(false);
  }
}

byId("revision").addEventListener("change", (event) => loadRevision(event.target.value));
byId("filter").addEventListener("change", (event) => {
  state.filter = event.target.value;
  renderList();
  renderDetail();
});
byId("impact-list").addEventListener("click", (event) => {
  const button = event.target.closest("[data-id]");
  if (!button || state.loading) return;
  const id = button.dataset.id;
  state.selected = id;
  state.path = 0;
  renderList();
  renderDetail();
  byId("impact-list").querySelector('[aria-pressed="true"]')?.focus();
  if (matchMedia("(max-width: 690px)").matches) {
    byId("detail").scrollIntoView({ block: "nearest" });
  }
});
byId("detail").addEventListener("click", (event) => {
  const path = event.target.closest("[data-path]");
  if (path) {
    state.path = Number(path.dataset.path);
    renderDetail();
    byId("detail").querySelector('[aria-pressed="true"]')?.focus();
  }
  if (event.target.id === "reopen") saveReview({ decision: "reopen" });
});
byId("detail").addEventListener("submit", (event) => {
  event.preventDefault();
  saveReview(Object.fromEntries(new FormData(event.target)));
});
byId("export-button").addEventListener("click", exportCsv);
byId("draft-button").addEventListener("click", () => {
  draftForm.reset();
  byId("draft-error").textContent = "";
  updateBaseline();
  dialog.showModal();
});
byId("close-draft").addEventListener("click", () => dialog.close());
draftForm.elements.step.addEventListener("change", updateBaseline);
draftForm.addEventListener("submit", saveDraft);

async function start() {
  try {
    state.catalog = await request("/api/catalog");
    byId("engine").textContent = `${state.catalog.engine} · Local store`;
    draftForm.elements.step.innerHTML = state.catalog.steps.map((step) => (
      `<option value="${e(step.id)}">${e(step.name)}</option>`
    )).join("");
    updateSelect();
    await loadRevision(state.catalog.revisions[0].id);
  } catch (error) {
    showMessage(error.message);
    byId("engine").textContent = "Store unavailable";
  }
}

start();

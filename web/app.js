const app = document.querySelector("#app");
const escapeHTML = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (char) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        char
      ],
  );
const number = (value, digits = 1) =>
  Number(value).toLocaleString("en-CA", {
    maximumFractionDigits: digits,
    minimumFractionDigits: digits,
  });
const phaseLabels = {
  "baseline-v1": "Baseline v1",
  "release-v2": "Release v2",
  "drift-self-heal": "Live drift / self-heal",
  "failed-readiness-rollout": "Failed readiness rollout",
  "git-revert-recovery": "Git revert recovery",
  "unsafe-git-revision": "Admission rejected release",
  "policy-rejection-recovery": "Policy recovery",
};
const revisionPhases = [
  "baseline-v1",
  "release-v2",
  "failed-readiness-rollout",
  "git-revert-recovery",
  "unsafe-git-revision",
  "policy-rejection-recovery",
];
const revisionLabels = [
  "Baseline",
  "Release v2",
  "Failed rollout",
  "Revert rollout",
  "Rejected revision",
  "Revert rejection",
];
let data,
  verification,
  view = "releases",
  selected = 2,
  cursor = 1,
  playing = false,
  animation;

async function load(path) {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`${path}: HTTP ${response.status}`);
  return response.json();
}
function samples(phase = revisionPhases[selected]) {
  return data.observations.filter((row) => row.phase === phase);
}
function final(phase = revisionPhases[selected]) {
  return samples(phase).at(-1);
}
function stop() {
  playing = false;
  cancelAnimationFrame(animation);
}
function render() {
  document
    .querySelectorAll("[data-view]")
    .forEach((button) =>
      button.classList.toggle("active", button.dataset.view === view),
    );
  if (view === "releases") renderReleases();
  else if (view === "guardrails") renderGuardrails();
  else renderRecord();
}
function heading(title, eyebrow) {
  return `<div class="page-heading"><div><p class="eyebrow">${eyebrow}</p><h1>${title}</h1></div><div class="run-stamp"><strong>${data.checks.filter((row) => row.passed).length} checks passed</strong> / ${data.revisions.length} Git revisions<br>${escapeHTML(data.executed_at_utc.slice(0, 19).replace("T", " "))} UTC</div></div>`;
}
function renderReleases() {
  const phase = revisionPhases[selected],
    revision = data.revisions[selected],
    state = final();
  const intended = revision.manifest.items.find(
    (item) => item.kind === "Deployment",
  );
  const container = intended.spec.template.spec.containers[0];
  const bad = selected === 2 || selected === 4;
  const condition = state.deployment_conditions.find(
    (item) => item.reason === "ProgressDeadlineExceeded",
  );
  const requestBatch = data.traffic.find((batch) => batch.phase === phase);
  const assertions = data.checks.filter((row) => row.phase === phase);
  app.innerHTML = `<section class="page">${heading("Release history", "Local / release-probe / main")}
    <div class="commit-strip" aria-label="Git revisions">${data.revisions.map((row, index) => `<button class="commit ${index === selected ? "selected" : ""} ${index === 2 || index === 4 ? "bad" : ""}" data-revision="${index}" aria-pressed="${index === selected}" aria-label="Inspect ${revisionLabels[index]}"><span class="node" aria-hidden="true"></span><strong>${revisionLabels[index]}</strong><span class="hash">${row.sha.slice(0, 10)}</span><small class="${row.reverts ? "revert" : ""}">${row.reverts ? "reverts " + row.reverts.slice(0, 8) : index === 0 ? "initial commit" : "parent " + row.parents[0].slice(0, 8)}</small></button>`).join("")}</div>
    <article class="revision-panel"><div class="revision-heading"><div><h2>${phaseLabels[phase]}</h2><p>${revision.sha} · observed at ${number(state.at_ms / 1000)} s</p></div><div class="state-pair"><span class="badge ${state.health === "Degraded" ? "bad" : ""}">${state.health}</span><span class="badge ${state.sync !== "Synced" ? "bad" : "neutral"}">${state.sync}</span><span class="badge ${state.operation === "Failed" ? "bad" : "neutral"}">Sync ${state.operation}</span></div></div>
    <div class="revision-columns"><section class="intent"><p class="section-label"><span>Git intent</span><span class="number">01</span></p><dl class="spec-list"><dt>Release</dt><dd class="${bad ? "warning" : ""}">${escapeHTML(container.env.find((item) => item.name === "RELEASE_ID").value)}</dd><dt>Replicas</dt><dd>${intended.spec.replicas}</dd><dt>Max unavailable</dt><dd>${intended.spec.strategy.rollingUpdate.maxUnavailable}</dd><dt>Max surge</dt><dd>${intended.spec.strategy.rollingUpdate.maxSurge}</dd><dt>Progress deadline</dt><dd>${intended.spec.progressDeadlineSeconds} s</dd><dt>Readiness failure</dt><dd class="${revision.fail_readiness ? "warning" : ""}">${container.env.find((item) => item.name === "FAIL_READINESS").value}</dd><dt>Container limit</dt><dd>${container.resources.limits.cpu} / ${container.resources.limits.memory}</dd></dl><p class="digest"><strong>COMMITTED IMAGE</strong>${escapeHTML(container.image)}</p>
      ${condition ? `<div class="condition"><strong>${condition.reason}</strong><p>${escapeHTML(condition.message)}</p></div>` : selected === 4 ? `<div class="condition"><strong>Admission denied</strong><p>The Git revision requested an image without a digest. The API server rejected the Deployment update.</p></div>` : `<div class="condition good"><strong>${revision.reverts ? "Recovery committed to Git" : "Desired revision reconciled"}</strong><p>${revision.reverts ? "A new revert commit restored the previous healthy manifest. Argo CD applied that revision." : "The recorded Application and Deployment agree on this healthy release."}</p></div>`}
    </section><section class="live"><p class="section-label"><span>Observed workload</span><span class="number">02</span></p><div class="pod-heading"><strong>${state.ready_replicas}<small>ready replicas</small></strong><span>${state.ready_endpoints.length} Service endpoints</span></div><div class="pods">${state.pods.map((pod) => `<div class="pod ${pod.ready ? "" : "bad"}"><span class="pod-dot"></span><span class="pod-name">${escapeHTML(pod.name)}<small>${escapeHTML(pod.release)}</small></span><span class="pod-state">${pod.ready ? "READY" : "NOT READY"}</span></div>`).join("")}</div>
      <div class="service-traffic"><h3>Actual Service requests</h3><div class="requests" aria-label="${requestBatch.responses.length} successful responses">${requestBatch.responses.map((row) => `<span class="request" title="${escapeHTML(row.release + " / " + row.pod)}"></span>`).join("")}</div><p>${requestBatch.responses.length} / ${requestBatch.responses.length} responses returned <strong>${escapeHTML(requestBatch.expected_release)}</strong> through the ClusterIP Service.</p><p>Sampled local test traffic. This is not a continuous-availability claim.</p></div>
    </section><aside class="checks"><p class="section-label"><span>Assertions</span><span class="number">03</span></p><ul class="checks-list">${assertions.map((row) => `<li>${escapeHTML(row.name)}</li>`).join("")}</ul><p class="scope-note">Final state for this phase. Earlier controller observations remain in the recorded run.</p></aside></div>
    <section class="observation-panel"><div class="observation-toolbar"><h3>Rollout observations</h3><div class="controls"><button id="play" aria-label="Play recorded observations">Replay</button><span id="cursor-label"></span><input id="scrubber" type="range" min="0" max="1000" value="1000" aria-label="Recorded observation position"></div></div><div id="observation-chart">${chart()}</div><div class="chart-legend"><span>Ready replicas</span><span>Updated replicas</span><span>Desired replicas</span></div><p class="record-note">${samples().length} API observations in this phase. Lines connect sampled states; changes between samples are not resolved.</p></section></article>
    <div class="secondary-event"><span class="branch" aria-hidden="true">↳</span><div><strong>Live drift was corrected without a new commit</strong><small>replicas 2 → 3 → 2 · Git ${data.revisions[1].sha.slice(0, 10)}</small></div><button id="drift-toggle" aria-expanded="false">Inspect drift</button></div><div id="drift-detail" hidden></div>
  </section>`;
  app.querySelectorAll("[data-revision]").forEach((button) =>
    button.addEventListener("click", () => {
      stop();
      selected = Number(button.dataset.revision);
      cursor = 1;
      renderReleases();
    }),
  );
  const strip = app.querySelector(".commit-strip");
  if (strip.scrollWidth > strip.clientWidth) {
    const active = strip.querySelector(".selected");
    strip.scrollLeft =
      active.offsetLeft -
      strip.offsetLeft -
      strip.clientWidth / 2 +
      active.clientWidth / 2;
  }
  document.querySelector("#play").addEventListener("click", play);
  document.querySelector("#scrubber").addEventListener("input", (event) => {
    stop();
    cursor = Number(event.target.value) / 1000;
    updateCursor();
  });
  document.querySelector("#drift-toggle").addEventListener("click", (event) => {
    const detail = document.querySelector("#drift-detail");
    detail.hidden = !detail.hidden;
    event.target.setAttribute("aria-expanded", String(!detail.hidden));
    detail.innerHTML =
      `${number(data.drift.acknowledged_at_ms / 1000)} s · API patch response: replicas 3 · resourceVersion ${data.drift.patch_response.metadata.resourceVersion}<br>` +
      samples("drift-self-heal")
        .map(
          (row) =>
            `${number(row.at_ms / 1000)} s · GET desired ${row.desired_replicas} · ready ${row.ready_replicas} · ${row.sync} · ${row.git_revision.slice(0, 10)}`,
        )
        .join("<br>");
  });
  updateCursor();
}
function chart() {
  const rows = samples(),
    start = rows[0].at_ms,
    end = Math.max(start + 1, rows.at(-1).at_ms);
  const x = (at) => 38 + ((at - start) / (end - start)) * 924;
  const y = (count) => 114 - count * 29;
  const path = (key) =>
    rows
      .map((row, index) => `${index ? "L" : "M"}${x(row.at_ms)},${y(row[key])}`)
      .join(" ");
  return `<svg class="observation-chart" viewBox="0 0 1000 145" preserveAspectRatio="none" role="img" aria-label="Sampled desired, ready and updated replicas for ${phaseLabels[revisionPhases[selected]]}">${[0, 1, 2, 3].map((count) => `<line x1="38" x2="962" y1="${y(count)}" y2="${y(count)}" stroke="#dfe3d8"/><text x="12" y="${y(count) + 4}">${count}</text>`).join("")}<path d="${path("desired_replicas")}" fill="none" stroke="#aeb7aa" stroke-width="2" stroke-dasharray="4 4"/><path d="${path("updated_replicas")}" fill="none" stroke="#d7a56c" stroke-width="2"/><path d="${path("ready_replicas")}" fill="none" stroke="#2b7052" stroke-width="2.5"/>${rows.map((row) => `<circle cx="${x(row.at_ms)}" cy="${y(row.ready_replicas)}" r="2.3" fill="#2b7052"/>`).join("")}<line id="observation-cursor" x1="962" x2="962" y1="12" y2="122" stroke="#23352d" opacity=".5"/><text x="38" y="140">${number(start / 1000)} s</text><text x="962" y="140" text-anchor="end">${number(end / 1000)} s from run start</text></svg>`;
}
function updateCursor() {
  if (!document.querySelector("#cursor-label")) return;
  const rows = samples(),
    index = Math.min(rows.length - 1, Math.round(cursor * (rows.length - 1)));
  const row = rows[index];
  document.querySelector("#cursor-label").textContent =
    `${number(row.at_ms / 1000)} s / ${row.ready_replicas} ready`;
  document.querySelector("#scrubber").value = cursor * 1000;
  const start = rows[0].at_ms,
    end = Math.max(start + 1, rows.at(-1).at_ms),
    x = 38 + ((row.at_ms - start) / (end - start)) * 924;
  document.querySelector("#observation-cursor").setAttribute("x1", x);
  document.querySelector("#observation-cursor").setAttribute("x2", x);
  document.querySelector("#play").textContent = playing ? "Pause" : "Replay";
  document
    .querySelector("#play")
    .setAttribute(
      "aria-label",
      playing ? "Pause recorded observations" : "Play recorded observations",
    );
}
function play() {
  if (playing) {
    stop();
    updateCursor();
    return;
  }
  if (cursor >= 1) cursor = 0;
  playing = true;
  let before = performance.now();
  function frame(now) {
    cursor = Math.min(1, cursor + (now - before) / 7000);
    before = now;
    if (cursor === 1) playing = false;
    updateCursor();
    if (playing) animation = requestAnimationFrame(frame);
  }
  animation = requestAnimationFrame(frame);
}
function renderGuardrails() {
  const names = {
    "mutable-image": "Mutable image tag",
    "missing-readiness": "Missing readiness probe",
    "missing-resource-bounds": "Missing resource bounds",
    "writable-root": "Writable root filesystem",
    "excess-replicas": "Replica count above three",
    "mutable-init-image": "Mutable init-container image",
    "scale-subresource-bypass": "Scale subresource bypass",
    "privileged-pod": "Privileged Pod",
  };
  app.innerHTML = `<section class="page">${heading("Admission & access", "Actual API server responses")}<div class="guard-grid"><section><h2 class="guard-heading">Rejected manifests</h2>${data.admission.map((row) => `<details class="policy-row"><summary><span>${names[row.mutation] || escapeHTML(row.mutation)}</span><small>DENIED / EXIT ${row.exit_code}</small></summary><pre>${escapeHTML(row.response)}</pre></details>`).join("")}<p class="guard-notes">The negatives were submitted to the real Kubernetes API with server-side dry run. The unsafe Git revision was additionally attempted by Argo CD and failed synchronization.</p></section><section><h2 class="guard-heading">Authenticated reader identity</h2><table class="access-table"><thead><tr><th>API operation</th><th>HTTP result</th></tr></thead><tbody>${data.rbac.map((row) => `<tr class="${row.http_status === 403 ? "denied" : ""}"><td>${escapeHTML(row.operation)}</td><td>${row.http_status} ${row.http_status === 200 ? "allowed" : "forbidden"}</td></tr>`).join("")}</tbody></table><div class="identity">system:serviceaccount:release-lab:release-reader<br>Short-lived token · TLS verified · token omitted from artifacts</div><div class="guard-notes"><p>Deployment contracts use Kubernetes ValidatingAdmissionPolicy. A separate policy covers <code>deployments/scale</code>. Restricted Pod Security Admission rejects the privileged Pod.</p><p>The application project limits Git source, destination namespace and allowed resource kinds. The controller retains its upstream installation privileges.</p><p>Default kind networking does not enforce NetworkPolicy here. No network-isolation claim is made.</p></div><div class="artifact-links"><a href="evidence/commands.json" download>Command evidence</a><a href="tools.lock.json" download>Pinned tools</a></div></section></div></section>`;
}
function renderRecord() {
  app.innerHTML = `<section class="page">${heading("Run record", "Local execution / reproducible fixture")}<div class="run-grid"><section><h2 class="guard-heading">Executed phases</h2><ol class="phase-list">${data.phases.map((row, index) => `<li><span class="phase-no">${String(index + 1).padStart(2, "0")}</span><span>${escapeHTML(phaseLabels[row.name] || row.name.replaceAll("-", " "))}</span><small>${number(row.started_at_ms / 1000)} s</small></li>`).join("")}</ol><p class="guard-notes">The run created a uniquely named cluster, performed real Git commits and reconciliations, then removed its Git server and kind node. Global kubeconfig integrity was checked before and after.</p></section><section><div class="verification"><strong>${verification.checks} checks</strong><span>Independent verification against Git objects and recorded API states</span></div><dl class="environment-list"><dt>Kubernetes</dt><dd>${escapeHTML(data.kubernetes_version)}</dd><dt>Argo CD</dt><dd>${escapeHTML(data.argocd_version)}</dd><dt>Docker Engine</dt><dd>${escapeHTML(data.docker_engine)}</dd><dt>Host platform</dt><dd>${escapeHTML(data.platform)}</dd><dt>Elapsed</dt><dd>${number(data.elapsed_seconds)} s</dd><dt>Observations</dt><dd>${data.observations.length}</dd><dt>HTTP responses</dt><dd>${data.traffic.reduce((sum, batch) => sum + batch.responses.length, 0)} generated local requests</dd><dt>Cleanup</dt><dd>${data.cleanup_requested ? "Owned resources removed" : "Debug cluster retained"}</dd></dl><h3>Scope</h3><ul class="limitations">${data.limits.map((text) => `<li>${escapeHTML(text)}</li>`).join("")}</ul><div class="artifact-links"><a href="evidence/release-fixture.bundle" download>Actual Git bundle</a><a href="evidence/verification.json" download>Verification JSON</a></div></section></div></section>`;
}
document.querySelectorAll("[data-view]").forEach((button) =>
  button.addEventListener("click", () => {
    stop();
    view = button.dataset.view;
    render();
  }),
);
try {
  [data, verification] = await Promise.all([
    load("evidence/experiment.json"),
    load("evidence/verification.json"),
  ]);
  if (!data.success || !verification.passed)
    throw new Error("The recorded experiment or verification did not pass");
  document.querySelector("#environment").textContent =
    `RECORDED / KUBERNETES ${data.kubernetes_version}`;
  render();
} catch (error) {
  app.innerHTML = `<p class="error">${escapeHTML(error.message)}. Serve the repository with <code>python scripts/serve_inspector.py</code> after executing and verifying the lab.</p>`;
  console.error(error);
}

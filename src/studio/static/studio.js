const state = {
  csrf: "",
  jobs: [],
  selected: null,
  detail: null,
  platforms: [],
  tab: "media",
};

async function api(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (state.csrf && options.method && options.method !== "GET") {
    headers.set("x-csrf-token", state.csrf);
  }
  const response = await fetch(path, { ...options, headers });
  if (response.status === 401) {
    if (state.authRequired !== false) window.location.href = "/login";
    throw new Error("Authentication required");
  }
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(payload.detail || `Request failed: ${response.status}`);
  }
  return payload;
}

function mediaUrl(slug, name) {
  return `/api/media/${encodeURIComponent(slug)}/${name.split("/").map(encodeURIComponent).join("/")}`;
}

function setStatus(id, text) {
  document.getElementById(id).textContent = text || "";
}

function showToast(text) {
  const toast = document.getElementById("toast");
  toast.textContent = text;
  toast.classList.remove("hidden");
  clearTimeout(showToast.timer);
  showToast.timer = setTimeout(() => toast.classList.add("hidden"), 1400);
}

async function copyText(value) {
  if (!value) return;
  await navigator.clipboard.writeText(value);
  showToast("Copied");
}

function statusClass(status) {
  if (status === "completed" || status === "dry_run" || status === "approved") return "emerald";
  if (status === "failed") return "danger";
  if (status === "running" || status === "processing" || status === "pending_approval") return "amber";
  return "slate";
}

function displayStatus(status) {
  return status === "processing" ? "running" : status;
}

function setTab(name) {
  state.tab = name;
  document.querySelectorAll(".tab").forEach((tab) => {
    tab.classList.toggle("active", tab.dataset.tab === name);
  });
  document.querySelectorAll(".tab-panel").forEach((panel) => {
    panel.classList.toggle("hidden", panel.id !== `tab-${name}`);
  });
}

function renderJobs() {
  const list = document.getElementById("job-list");
  document.getElementById("job-count").textContent = String(state.jobs.length);
  list.innerHTML = "";
  if (!state.jobs.length) {
    list.innerHTML = `<p class="muted">No ready jobs yet.</p>`;
    return;
  }
  for (const job of state.jobs) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `job-card${state.selected === job.job_slug ? " active" : ""}`;
    button.innerHTML = `<strong title="${job.job_slug}">${job.job_slug}</strong>
      <span class="job-meta"><span class="pill ${statusClass(job.status)}">${displayStatus(job.status)}</span>
      <span class="brand-tag">${job.brand || "ready"}</span></span>`;
    button.addEventListener("click", () => selectJob(job.job_slug));
    list.appendChild(button);
  }
}

function setPlayer(video, slug, name) {
  if (!name) {
    video.removeAttribute("src");
    video.load();
    return;
  }
  video.src = mediaUrl(slug, name);
}

function renderVerticals(detail) {
  const strip = document.getElementById("vertical-strip");
  strip.innerHTML = "";
  const verticals = detail.artifacts.verticals || [];
  for (let index = 0; index < 3; index += 1) {
    const name = verticals[index];
    const card = document.createElement("figure");
    card.className = "vertical-card";
    card.innerHTML = `<figcaption>${name ? name.replace(`${detail.job_slug}_`, "") : `vertical_0${index + 1}`}</figcaption>`;
    const video = document.createElement("video");
    video.controls = true;
    video.playsInline = true;
    if (name) video.src = mediaUrl(detail.job_slug, name);
    card.appendChild(video);
    strip.appendChild(card);
  }
}

function renderPlatforms(detail) {
  const root = document.getElementById("platform-list");
  root.innerHTML = "";
  const byPlatform = Object.fromEntries((detail.publish || []).map((row) => [row.platform, row]));
  for (const platform of state.platforms) {
    const row = byPlatform[platform];
    const status = row ? row.status : "unqueued";
    const label = document.createElement("label");
    label.className = "platform-row";
    label.innerHTML = `<input type="checkbox" value="${platform}" ${row ? "checked" : ""}>
      <span>${platform}</span>
      <span class="pill ${statusClass(status)}">${status}</span>`;
    root.appendChild(label);
  }
}

function selectedPlatforms() {
  return [...document.querySelectorAll("#platform-list input:checked")].map((el) => el.value);
}

function renderDraft(detail) {
  const panel = document.getElementById("substack-panel");
  const draft = detail.packets?.substack?.draft || "";
  document.getElementById("substack-draft").textContent = draft;
  const download = document.getElementById("download-draft");
  if (draft) {
    panel.classList.remove("hidden");
    download.href = mediaUrl(detail.job_slug, "substack/draft.md");
  } else {
    panel.classList.add("hidden");
    download.removeAttribute("href");
  }
}

async function selectJob(slug) {
  state.selected = slug;
  renderJobs();
  const detail = await api(`/api/jobs/${encodeURIComponent(slug)}`);
  state.detail = detail;
  document.getElementById("empty-detail").classList.add("hidden");
  document.getElementById("job-stage").classList.remove("hidden");
  document.getElementById("job-title").textContent = detail.job_slug;
  document.getElementById("job-brand").textContent = detail.brand || "ready folder";
  const status = document.getElementById("job-status");
  status.textContent = displayStatus(detail.status);
  status.className = `pill ${statusClass(detail.status)}`;
  document.getElementById("fcpxml-path").value = detail.artifacts.fcpxml || "";
  document.getElementById("edl-path").value = detail.artifacts.markers_edl || "";
  document.getElementById("social-copy").value = detail.social_copy_text || "";
  setPlayer(document.getElementById("hero-player"), slug, detail.artifacts.hero);
  renderVerticals(detail);
  renderPlatforms(detail);
  renderDraft(detail);
  setTab(state.tab || "media");
}

async function refreshJobs() {
  const payload = await api("/api/jobs");
  state.jobs = payload.jobs || [];
  renderJobs();
  if (payload.ingest?.running) {
    setStatus("ingest-status", `Processing ${payload.ingest.source}…`);
    state.ingestWasRunning = true;
  } else if (payload.ingest?.error) {
    setStatus("ingest-status", payload.ingest.error);
    state.ingestWasRunning = false;
  } else if (state.ingestWasRunning) {
    setStatus("ingest-status", "Ingest finished.");
    state.ingestWasRunning = false;
    if (state.selected) await selectJob(state.selected);
  }
}

function setDrawer(open) {
  document.getElementById("ingest-drawer").classList.toggle("hidden", !open);
}

async function boot() {
  const session = await api("/api/session");
  state.csrf = session.csrf;
  state.authRequired = Boolean(session.auth_required);
  state.platforms = session.platforms || [];
  document.getElementById("dry-run-badge").hidden = !session.dry_run_only;
  document.getElementById("logout").hidden = !state.authRequired;
  const brands = await api("/api/brands");
  const select = document.getElementById("brand");
  const names = brands.brands || [];
  select.innerHTML = names.map((name) => `<option value="${name}">${name}</option>`).join("");
  if (names.includes("personal")) select.value = "personal";
  await refreshJobs();
  setInterval(refreshJobs, 4000);
}

document.getElementById("open-ingest").addEventListener("click", () => setDrawer(true));
document.querySelectorAll("[data-close-ingest]").forEach((el) => {
  el.addEventListener("click", () => setDrawer(false));
});
document.querySelectorAll(".tab").forEach((tab) => {
  tab.addEventListener("click", () => setTab(tab.dataset.tab));
});

document.getElementById("logout").addEventListener("click", async () => {
  await api("/logout", { method: "POST" });
  window.location.href = state.authRequired ? "/login" : "/";
});

document.getElementById("ingest-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = new FormData();
  form.set("brand", document.getElementById("brand").value);
  form.set("notes", document.getElementById("notes").value);
  form.set("render_master", "true");
  const media = document.getElementById("media").files[0];
  const cover = document.getElementById("cover").files[0];
  if (!media) {
    setStatus("ingest-status", "Choose a media file first.");
    return;
  }
  form.set("media", media);
  if (cover) form.set("cover", cover);
  setStatus("ingest-status", "Starting ingest…");
  try {
    const headers = { "x-csrf-token": state.csrf };
    const response = await fetch("/api/jobs/ingest", { method: "POST", headers, body: form });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.detail || "Ingest failed");
    setStatus("ingest-status", `Queued ${payload.source}`);
  } catch (error) {
    setStatus("ingest-status", error.message);
  }
});

document.getElementById("save-copy").addEventListener("click", async () => {
  if (!state.selected) return;
  await api(`/api/jobs/${encodeURIComponent(state.selected)}/social-copy`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text: document.getElementById("social-copy").value }),
  });
  showToast("Saved");
});

document.getElementById("queue-job").addEventListener("click", async () => {
  if (!state.selected) return;
  try {
    await api("/api/publish/queue", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ job_slug: state.selected }),
    });
    setStatus("publish-status", "Packets queued for approval.");
    await selectJob(state.selected);
  } catch (error) {
    setStatus("publish-status", error.message);
  }
});

document.getElementById("approve-job").addEventListener("click", async () => {
  if (!state.selected) return;
  try {
    await api("/api/publish/approve", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ job_slug: state.selected, platforms: selectedPlatforms() }),
    });
    setStatus("publish-status", "Selected platforms approved.");
    await selectJob(state.selected);
  } catch (error) {
    setStatus("publish-status", error.message);
  }
});

document.getElementById("dry-run-job").addEventListener("click", async () => {
  if (!state.selected) return;
  try {
    await api("/api/publish/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ job_slug: state.selected, dry_run: true, live: false }),
    });
    setStatus("publish-status", "Dry-run receipts written.");
    await selectJob(state.selected);
  } catch (error) {
    setStatus("publish-status", error.message);
  }
});

document.getElementById("copy-draft").addEventListener("click", async () => {
  await copyText(document.getElementById("substack-draft").textContent);
});

document.querySelectorAll("[data-copy]").forEach((button) => {
  button.addEventListener("click", () => copyText(document.getElementById(button.dataset.copy).value));
});

boot().catch((error) => {
  setStatus("ingest-status", error.message);
});

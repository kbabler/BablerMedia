const STYLES = ["ink_editorial", "graphic_novel", "flat_vector", "clay_studio"];
const POSES = ["neutral", "talking_a", "talking_b", "reaction_nod"];

const state = {
  csrf: "",
  jobs: [],
  selected: null,
  detail: null,
  platforms: [],
  tab: "media",
  sort: localStorage.getItem("studio-job-sort") || "date-desc",
  renaming: false,
  workspace: "jobs",
  brands: [],
  guests: [],
  bankKind: null,
  bankSlug: null,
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

function formatOriginDate(value) {
  if (!value) return "date unknown";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

function jobLabel(job) {
  return job.display_name || job.job_slug;
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function sortedJobs() {
  const jobs = [...state.jobs];
  const [key, direction] = state.sort.split("-");
  const factor = direction === "desc" ? -1 : 1;
  jobs.sort((left, right) => {
    const pick = (job) => {
      if (key === "name") return jobLabel(job).toLowerCase();
      if (key === "brand") return (job.brand || "").toLowerCase();
      if (key === "kind") return job.media_kind || "";
      if (key === "status") return job.status || "";
      return job.origin_date || "";
    };
    const a = pick(left);
    const b = pick(right);
    if (a < b) return -1 * factor;
    if (a > b) return 1 * factor;
    return left.job_slug.localeCompare(right.job_slug);
  });
  return jobs;
}

function renderJobs() {
  const list = document.getElementById("job-list");
  document.getElementById("job-count").textContent = String(state.jobs.length);
  const sort = document.getElementById("job-sort");
  if (sort && sort.value !== state.sort) sort.value = state.sort;
  list.innerHTML = "";
  if (!state.jobs.length) {
    list.innerHTML = `<p class="muted">No ready jobs yet.</p>`;
    return;
  }
  for (const job of sortedJobs()) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `job-card${state.selected === job.job_slug ? " active" : ""}`;
    const name = jobLabel(job);
    button.innerHTML = `<strong title="${escapeHtml(name)}">${escapeHtml(name)}</strong>
      <span class="job-facts tabular">${escapeHtml(formatOriginDate(job.origin_date))} · ${escapeHtml(job.media_kind || "media")} · ${escapeHtml(job.brand || "unassigned")}</span>
      <span class="job-meta"><span class="pill ${statusClass(job.status)}">${escapeHtml(displayStatus(job.status))}</span>
      <span class="brand-tag">${escapeHtml(job.job_slug)}</span></span>`;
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
  if (!state.renaming) {
    document.getElementById("job-title").value = detail.display_name || detail.job_slug;
  }
  document.getElementById("job-brand").textContent = detail.brand || "unassigned";
  renderJobBrandRef(detail.brand);
  document.getElementById("job-origin").textContent = `${formatOriginDate(detail.origin_date)} · ${detail.media_kind || "media"} · ${detail.job_slug}`;
  const status = document.getElementById("job-status");
  status.textContent = displayStatus(detail.status);
  status.className = `pill ${statusClass(detail.status)}`;
  document.getElementById("fcpxml-path").value = detail.artifacts.fcpxml || "";
  document.getElementById("edl-path").value = detail.artifacts.markers_edl || "";
  document.getElementById("social-copy").value = detail.social_copy_text || "";
  const mediaTab = document.getElementById("tab-media");
  const showBlock = document.getElementById("show-block");
  const showName = detail.artifacts.show;
  if (showName) {
    mediaTab.classList.add("has-show");
    showBlock.classList.remove("hidden");
    setPlayer(document.getElementById("show-player"), slug, showName);
  } else {
    mediaTab.classList.remove("has-show");
    showBlock.classList.add("hidden");
    setPlayer(document.getElementById("show-player"), slug, null);
  }
  setPlayer(document.getElementById("hero-player"), slug, detail.artifacts.hero);
  renderVerticals(detail);
  renderPlatforms(detail);
  renderDraft(detail);
  setTab(state.tab || "media");
}

async function refreshJobs() {
  if (state.renaming) return;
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
  await refreshBanks();
  const select = document.getElementById("brand");
  const names = state.brands.map((item) => item.slug);
  select.innerHTML = names.map((name) => `<option value="${name}">${name}</option>`).join("");
  if (names.includes("personal")) select.value = "personal";
  const sort = document.getElementById("job-sort");
  sort.value = state.sort;
  sort.addEventListener("change", () => {
    state.sort = sort.value;
    localStorage.setItem("studio-job-sort", state.sort);
    renderJobs();
  });
  await refreshJobs();
  setInterval(refreshJobs, 4000);
}

async function saveJobName() {
  if (!state.selected) return;
  const input = document.getElementById("job-title");
  const next = input.value.trim();
  const current = state.detail?.display_name || state.selected;
  state.renaming = false;
  if (!next || next === current) {
    input.value = current;
    return;
  }
  try {
    const payload = await api(`/api/jobs/${encodeURIComponent(state.selected)}/name`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ display_name: next }),
    });
    input.value = payload.display_name;
    if (state.detail) state.detail.display_name = payload.display_name;
    const listed = state.jobs.find((job) => job.job_slug === state.selected);
    if (listed) listed.display_name = payload.display_name;
    renderJobs();
    showToast("Renamed");
  } catch (error) {
    input.value = current;
    showToast(error.message);
  }
}

function brandBySlug(slug) {
  return state.brands.find((item) => item.slug === slug) || null;
}

function renderJobBrandRef(brandSlug) {
  const brand = brandBySlug(brandSlug);
  const style = brand?.defaults?.avatar_style || "ink_editorial";
  document.getElementById("job-brand-style").textContent = brandSlug
    ? `${brandSlug} · ${style}`
    : "Brand style is read-only here.";
}

function setWorkspace(name, brandSlug) {
  state.workspace = name;
  document.querySelectorAll(".workspace-btn").forEach((button) => {
    button.classList.toggle("active", button.dataset.workspace === name);
  });
  document.getElementById("jobs-workspace").classList.toggle("hidden", name !== "jobs");
  document.getElementById("bank-workspace").classList.toggle("hidden", name !== "bank");
  document.getElementById("open-ingest").hidden = name !== "jobs";
  if (name === "bank") {
    refreshBanks().then(() => {
      if (brandSlug) selectBank("brand", brandSlug);
    }).catch((error) => showToast(error.message));
  }
}

async function refreshBanks() {
  const brands = await api("/api/brands");
  const guests = await api("/api/guests");
  state.brands = brands.items || [];
  state.guests = guests.items || [];
  renderBankLists();
}

function renderBankLists() {
  renderPackList("brand-list", state.brands, "brand");
  renderPackList("guest-list", state.guests, "guest");
}

function renderPackList(elementId, items, kind) {
  const list = document.getElementById(elementId);
  list.innerHTML = "";
  if (!items.length) {
    list.innerHTML = `<p class="muted">None yet.</p>`;
    return;
  }
  for (const item of items) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `job-card${state.bankKind === kind && state.bankSlug === item.slug ? " active" : ""}`;
    const ready = STYLES.reduce((sum, style) => sum + (item.readiness?.[style]?.ready || 0), 0);
    button.innerHTML = `<strong>${escapeHtml(item.slug)}</strong>
      <span class="job-facts tabular">${ready}/16 poses</span>`;
    button.addEventListener("click", () => selectBank(kind, item.slug));
    list.appendChild(button);
  }
}

function selectBank(kind, slug) {
  state.bankKind = kind;
  state.bankSlug = slug;
  renderBankLists();
  const item = (kind === "guest" ? state.guests : state.brands).find((entry) => entry.slug === slug);
  document.getElementById("empty-bank").classList.add("hidden");
  document.getElementById("bank-stage").classList.remove("hidden");
  document.getElementById("bank-kind").textContent = kind;
  document.getElementById("bank-title").textContent = slug;
  const form = document.getElementById("brand-defaults-form");
  form.classList.toggle("hidden", kind !== "brand");
  document.getElementById("bank-matrix-title").textContent = kind === "guest" ? "Guest bank" : "Character bank";
  if (kind === "brand" && item?.defaults) fillBrandForm(item.defaults);
  renderBankMatrix(kind, item);
}

function fillBrandForm(defaults) {
  document.getElementById("brand-visualizer-mode").value = defaults.visualizer_mode || "showwaves";
  document.getElementById("brand-visualizer-opacity").value = defaults.visualizer_opacity ?? 0.68;
  document.getElementById("brand-visualizer-vignette").value = defaults.visualizer_vignette ?? 0;
  document.getElementById("brand-visualizer-grain").value = defaults.visualizer_grain ?? 0;
  document.getElementById("brand-cover-style").value = defaults.cover_style || "blur_square";
  document.getElementById("brand-avatar-style").value = defaults.avatar_style || "ink_editorial";
  const toggles = defaults.show_defaults || {};
  document.getElementById("toggle-title-card").checked = toggles.title_card !== false;
  document.getElementById("toggle-data-slide").checked = toggles.data_slide !== false;
  document.getElementById("toggle-ad-read").checked = toggles.ad_read !== false;
  document.getElementById("toggle-credits").checked = toggles.credits !== false;
}

function avatarUrl(kind, slug, style, pose) {
  const root = kind === "guest" ? "guests" : "brands";
  return `/api/${root}/${encodeURIComponent(slug)}/avatars/${encodeURIComponent(style)}/${encodeURIComponent(pose)}?t=${Date.now()}`;
}

function renderBankMatrix(kind, item) {
  const matrix = document.getElementById("bank-matrix");
  matrix.innerHTML = "";
  if (!item) return;
  for (const style of STYLES) {
    const readiness = item.readiness?.[style] || { ready: 0, total: 4, poses: {}, warnings: [] };
    const card = document.createElement("article");
    card.className = "bank-card";
    card.innerHTML = `<header><strong>${style}</strong> <span class="muted tabular">${readiness.ready}/${readiness.total} poses</span></header>`;
    const grid = document.createElement("div");
    grid.className = "pose-grid";
    for (const pose of POSES) {
      const info = readiness.poses?.[pose] || {};
      const slot = document.createElement("label");
      slot.className = "pose-slot";
      slot.innerHTML = `<span>${pose}</span>`;
      if (info.present) {
        const image = document.createElement("img");
        image.alt = `${style} ${pose}`;
        image.src = avatarUrl(kind, item.slug, style, pose);
        slot.appendChild(image);
      } else {
        const missing = document.createElement("span");
        missing.className = "missing";
        missing.textContent = info.fallback ? `falls back to ${info.fallback}` : "missing";
        slot.appendChild(missing);
      }
      const input = document.createElement("input");
      input.type = "file";
      input.accept = "image/png";
      input.hidden = true;
      input.addEventListener("change", () => {
        if (input.files[0]) uploadPose(kind, item.slug, style, pose, input.files[0]);
      });
      slot.appendChild(input);
      slot.addEventListener("click", (event) => {
        if (event.target !== input) input.click();
      });
      slot.addEventListener("dragover", (event) => {
        event.preventDefault();
        slot.classList.add("dragover");
      });
      slot.addEventListener("dragleave", () => slot.classList.remove("dragover"));
      slot.addEventListener("drop", (event) => {
        event.preventDefault();
        slot.classList.remove("dragover");
        const file = event.dataTransfer?.files?.[0];
        if (file) uploadPose(kind, item.slug, style, pose, file);
      });
      grid.appendChild(slot);
    }
    card.appendChild(grid);
    for (const warning of readiness.warnings || []) {
      const note = document.createElement("p");
      note.className = "bank-warning";
      note.textContent = warning;
      card.appendChild(note);
    }
    matrix.appendChild(card);
  }
}

async function uploadPose(kind, slug, style, pose, file) {
  const form = new FormData();
  form.set("file", file);
  const root = kind === "guest" ? "guests" : "brands";
  try {
    const response = await fetch(`/api/${root}/${encodeURIComponent(slug)}/avatars/${style}/${pose}`, {
      method: "POST",
      headers: { "x-csrf-token": state.csrf },
      body: form,
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(payload.detail || "Upload failed");
    await refreshBanks();
    selectBank(kind, slug);
    showToast("Uploaded");
  } catch (error) {
    showToast(error.message);
  }
}

async function createPack(kind) {
  const slug = window.prompt(kind === "guest" ? "Guest slug" : "Brand slug");
  if (!slug) return;
  try {
    await api(kind === "guest" ? "/api/guests" : "/api/brands", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ slug: slug.trim() }),
    });
    await refreshBanks();
    selectBank(kind, slug.trim());
  } catch (error) {
    showToast(error.message);
  }
}

document.querySelectorAll(".workspace-btn").forEach((button) => {
  button.addEventListener("click", () => setWorkspace(button.dataset.workspace));
});
document.getElementById("open-brand-bank").addEventListener("click", () => {
  setWorkspace("bank", state.detail?.brand || null);
});
document.getElementById("new-brand").addEventListener("click", () => createPack("brand"));
document.getElementById("new-guest").addEventListener("click", () => createPack("guest"));
document.getElementById("brand-defaults-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (state.bankKind !== "brand" || !state.bankSlug) return;
  try {
    await api(`/api/brands/${encodeURIComponent(state.bankSlug)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        visualizer_mode: document.getElementById("brand-visualizer-mode").value,
        visualizer_opacity: Number(document.getElementById("brand-visualizer-opacity").value),
        visualizer_vignette: Number(document.getElementById("brand-visualizer-vignette").value),
        visualizer_grain: Number(document.getElementById("brand-visualizer-grain").value),
        cover_style: document.getElementById("brand-cover-style").value,
        avatar_style: document.getElementById("brand-avatar-style").value,
        show_defaults: {
          title_card: document.getElementById("toggle-title-card").checked,
          data_slide: document.getElementById("toggle-data-slide").checked,
          ad_read: document.getElementById("toggle-ad-read").checked,
          credits: document.getElementById("toggle-credits").checked,
        },
      }),
    });
    await refreshBanks();
    selectBank("brand", state.bankSlug);
    setStatus("brand-save-status", "Saved");
  } catch (error) {
    setStatus("brand-save-status", error.message);
  }
});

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

document.getElementById("job-title").addEventListener("focus", () => {
  state.renaming = true;
});
document.getElementById("job-title").addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    saveJobName();
  }
  if (event.key === "Escape") {
    event.currentTarget.value = state.detail?.display_name || state.selected || "";
    state.renaming = false;
    event.currentTarget.blur();
  }
});
document.getElementById("job-title").addEventListener("blur", () => {
  saveJobName();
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

const STYLES = ["ink_editorial", "graphic_novel", "flat_vector", "clay_studio"];
const STYLE_FALLBACKS = {
  ink_editorial: "Ink Editorial",
  graphic_novel: "Graphic Novel",
  flat_vector: "Flat Vector",
  clay_studio: "Clay Studio",
};
const POSES = ["neutral", "talking_a", "talking_b", "reaction_nod"];
const TYPE_TILE_FONTS = ["Arial", "Georgia", "Impact", "Times New Roman", "Segoe UI", "Jersey 25"];
const TYPE_SWATCHES = ["#FFFFFF", "#F4EFE4", "#D6A15C", "#3DBE8C", "#E06B7A", "#7EB6FF", "#101418", "#000000"];
const TYPE_PAIRS = [
  { id: "night-gold", bg: "#101418", accent: "#D6A15C", text: "#FFFFFF" },
  { id: "paper-ink", bg: "#F4EFE4", accent: "#8A4B2F", text: "#1A1612" },
  { id: "signal", bg: "#10131B", accent: "#3DBE8C", text: "#FFFFFF" },
  { id: "ember", bg: "#1A1010", accent: "#E06B7A", text: "#FFFFFF" },
];
const TYPE_SCALES = [0.85, 1, 1.15, 1.3];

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
  previewStyle: "ink_editorial",
  saveTimer: null,
  styleTitles: {},
  renamingStyle: null,
  jobTypography: null,
  typeTarget: "subtitles",
  typeColorKey: "color",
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

function resetDeleteConfirms() {
  document.getElementById("delete-job-modal").classList.add("hidden");
  document.getElementById("delete-brand").classList.remove("hidden");
  document.getElementById("confirm-delete-brand").classList.add("hidden");
  setStatus("delete-brand-status", "");
}

function setDeleteJobModal(open) {
  document.getElementById("delete-job-modal").classList.toggle("hidden", !open);
  if (open) {
    const name = state.detail?.display_name || state.selected || "this job";
    document.getElementById("delete-job-copy").textContent = `Delete ${name}? This removes the job, ready files, and publish packets.`;
  }
}

function clearJobSelection() {
  state.selected = null;
  state.detail = null;
  state.renaming = false;
  document.getElementById("job-stage").classList.add("hidden");
  document.getElementById("empty-detail").classList.remove("hidden");
  setPlayer(document.getElementById("show-player"), "", null);
  setPlayer(document.getElementById("hero-player"), "", null);
  resetDeleteConfirms();
  renderJobs();
}

async function selectJob(slug) {
  state.selected = slug;
  resetDeleteConfirms();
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
  renderJobTypography(detail);
  document.getElementById("job-origin").textContent = `${formatOriginDate(detail.origin_date)} · ${detail.media_kind || "media"} · ${detail.job_slug}`;
  const status = document.getElementById("job-status");
  status.textContent = displayStatus(detail.status);
  status.className = `pill ${statusClass(detail.status)}`;
  const active = detail.status === "processing" || detail.status === "running";
  document.getElementById("delete-job").disabled = active;
  document.getElementById("confirm-delete-job").disabled = active;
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
  const titles = brand?.defaults?.style_titles || {};
  const label = styleLabel(style, titles);
  document.getElementById("job-brand-style").textContent = brandSlug
    ? `${brandSlug} · ${label}`
    : "Brand style is read-only here.";
}

function colorSwatchValue(value) {
  const raw = String(value || "#FFFFFF").replace("#", "");
  return `#${raw.slice(0, 6).toUpperCase()}`;
}

function cloneTypography(typography) {
  return {
    subtitles: { ...(typography?.subtitles || {}) },
    cards: { ...(typography?.cards || {}) },
  };
}

function currentJobTypography() {
  return cloneTypography(state.jobTypography || state.detail?.typography || {});
}

function tileFonts(current) {
  const fonts = [...TYPE_TILE_FONTS];
  if (current && !fonts.includes(current)) fonts.unshift(current);
  return fonts.slice(0, 6);
}

function typeColorRoles() {
  return state.typeTarget === "cards"
    ? [["text_color", "Text"], ["bg_color", "BG"], ["accent_color", "Accent"]]
    : [["color", "Fill"], ["outline_color", "Outline"], ["bg_color", "BG"]];
}

function activeTypeColor() {
  const group = currentJobTypography()[state.typeTarget] || {};
  return group[state.typeColorKey] || "#FFFFFF";
}

function setActiveTypeColor(value) {
  const next = cloneTypography(currentJobTypography());
  next[state.typeTarget][state.typeColorKey] = value;
  state.jobTypography = next;
  paintTypeSamples(next);
  renderTypePicker();
  saveJobTypography();
}

function sparseJobOverride(effective, brandType) {
  const override = { subtitles: {}, cards: {} };
  for (const key of Object.keys(effective.subtitles || {})) {
    if (String(effective.subtitles[key]) !== String(brandType?.subtitles?.[key])) {
      override.subtitles[key] = effective.subtitles[key];
    }
  }
  for (const key of Object.keys(effective.cards || {})) {
    if (String(effective.cards[key]) !== String(brandType?.cards?.[key])) {
      override.cards[key] = effective.cards[key];
    }
  }
  if (!Object.keys(override.subtitles).length) delete override.subtitles;
  if (!Object.keys(override.cards).length) delete override.cards;
  return override;
}

function paintTypeSamples(typography) {
  const sub = typography.subtitles || {};
  const cards = typography.cards || {};
  const frame = document.getElementById("type-sample-frame");
  frame.style.background = cards.bg_color || "#101418";
  const subtitle = document.getElementById("subtitle-sample");
  subtitle.style.fontFamily = `"${sub.font || "Arial"}", sans-serif`;
  subtitle.style.color = sub.color || "#FFFFFF";
  subtitle.style.background = sub.bg_color || "transparent";
  subtitle.style.textShadow = `0 0 2px ${sub.outline_color || "#000000"}`;
  subtitle.style.fontSize = `${Math.round(18 * (sub.scale || 1))}px`;
  const card = document.getElementById("card-sample");
  card.style.fontFamily = `"${cards.title_font || "Arial"}", sans-serif`;
  card.style.color = cards.text_color || "#FFFFFF";
  card.style.background = cards.bg_color || "#101418";
  card.querySelector("span").style.color = cards.accent_color || "#D6A15C";
}

function renderTypePicker() {
  const typography = currentJobTypography();
  const group = typography[state.typeTarget] || {};
  const currentFont = state.typeTarget === "cards" ? group.title_font : group.font;
  const fonts = document.getElementById("type-font-tiles");
  fonts.innerHTML = "";
  tileFonts(currentFont).forEach((font) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `font-tile${currentFont === font ? " active" : ""}`;
    button.style.fontFamily = `"${font}", sans-serif`;
    button.textContent = font;
    button.title = font;
    button.addEventListener("click", () => {
      const next = cloneTypography(currentJobTypography());
      if (state.typeTarget === "cards") next.cards.title_font = font;
      else next.subtitles.font = font;
      state.jobTypography = next;
      paintTypeSamples(next);
      renderTypePicker();
      saveJobTypography();
    });
    fonts.appendChild(button);
  });
  const roles = document.getElementById("type-role-chips");
  roles.innerHTML = "";
  typeColorRoles().forEach(([key, label]) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `ghost${state.typeColorKey === key ? " active" : ""}`;
    button.textContent = label;
    button.addEventListener("click", () => {
      state.typeColorKey = key;
      renderTypePicker();
    });
    roles.appendChild(button);
  });
  const swatches = document.getElementById("type-swatches");
  swatches.innerHTML = "";
  const current = colorSwatchValue(activeTypeColor());
  TYPE_SWATCHES.forEach((color) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `swatch-dot${current === color ? " active" : ""}`;
    button.style.background = color;
    button.title = color;
    button.addEventListener("click", () => setActiveTypeColor(color));
    swatches.appendChild(button);
  });
  document.getElementById("type-hex").value = current;
  const pairs = document.getElementById("type-pairs");
  pairs.innerHTML = "";
  TYPE_PAIRS.forEach((pair) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "pair-chip";
    button.title = `${pair.bg} / ${pair.accent}`;
    button.innerHTML = `<span style="background:${pair.bg}"></span><span style="background:${pair.accent}"></span>`;
    button.addEventListener("click", () => {
      const next = cloneTypography(currentJobTypography());
      next.cards.bg_color = pair.bg;
      next.cards.accent_color = pair.accent;
      next.cards.text_color = pair.text;
      next.subtitles.color = pair.text;
      next.subtitles.bg_color = pair.bg;
      state.jobTypography = next;
      paintTypeSamples(next);
      renderTypePicker();
      saveJobTypography();
    });
    pairs.appendChild(button);
  });
  const scales = document.getElementById("type-scale-chips");
  scales.innerHTML = "";
  scales.classList.toggle("hidden", state.typeTarget !== "subtitles");
  TYPE_SCALES.forEach((scale) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `ghost${Number(typography.subtitles?.scale || 1) === scale ? " active" : ""}`;
    button.textContent = `${scale}×`;
    button.addEventListener("click", () => {
      const next = cloneTypography(currentJobTypography());
      next.subtitles.scale = scale;
      state.jobTypography = next;
      paintTypeSamples(next);
      renderTypePicker();
      saveJobTypography();
    });
    scales.appendChild(button);
  });
  document.querySelectorAll("[data-type-target]").forEach((button) => {
    button.classList.toggle("active", button.dataset.typeTarget === state.typeTarget);
  });
}

function renderJobTypography(detail) {
  const hasBrand = Boolean(detail?.brand);
  document.getElementById("type-cards-toggle").classList.toggle("hidden", !hasBrand);
  if (!hasBrand) {
    document.getElementById("type-cards-panel").classList.add("hidden");
    state.jobTypography = null;
    return;
  }
  const brand = brandBySlug(detail.brand);
  const typography = detail.typography || detail.brand_typography || brand?.defaults?.typography || {};
  state.jobTypography = cloneTypography(typography);
  if (!typeColorRoles().some(([key]) => key === state.typeColorKey)) {
    state.typeColorKey = typeColorRoles()[0][0];
  }
  paintTypeSamples(state.jobTypography);
  renderTypePicker();
}

async function saveJobTypography({ reset = false, saveToBrand = false } = {}) {
  if (!state.selected || !state.detail?.brand) return;
  const effective = currentJobTypography();
  const override = reset ? {} : sparseJobOverride(effective, state.detail.brand_typography);
  try {
    const detail = await api(`/api/jobs/${encodeURIComponent(state.selected)}/typography`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        typography_override: override,
        reset,
        save_to_brand: saveToBrand,
      }),
    });
    state.detail = detail;
    renderJobTypography(detail);
    if (saveToBrand) await refreshBanks();
    setStatus("type-status", reset ? "Reset" : saveToBrand ? "Pushed to brand" : "");
  } catch (error) {
    setStatus("type-status", error.message);
  }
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
  document.getElementById("live-stage").classList.toggle("hidden", kind !== "brand");
  resetDeleteConfirms();
  if (kind === "brand" && item?.defaults) fillBrandForm(item.defaults);
  else state.styleTitles = {};
  renderStylePills();
  renderLivePreview(item);
  renderBankMatrix(kind, item);
}

function fillBrandForm(defaults) {
  state.previewStyle = defaults.avatar_style || "ink_editorial";
  document.getElementById("brand-visualizer-mode").value = defaults.visualizer_mode || "showwaves";
  document.getElementById("brand-visualizer-opacity").value = defaults.visualizer_opacity ?? 0.68;
  document.getElementById("brand-visualizer-vignette").value = defaults.visualizer_vignette ?? 0;
  document.getElementById("brand-visualizer-grain").value = defaults.visualizer_grain ?? 0;
  document.getElementById("brand-cover-style").value = defaults.cover_style || "blur_square";
  const toggles = defaults.show_defaults || {};
  document.querySelectorAll(".seg-pill").forEach((button) => {
    const key = button.dataset.segment;
    button.classList.toggle("active", toggles[key] !== false);
  });
  state.styleTitles = normalizeClientStyleTitles(defaults.style_titles || {});
}

function normalizeClientStyleTitles(titles) {
  const next = {};
  STYLES.forEach((style) => {
    next[style] = { label: styleLabel(style, titles) };
  });
  return next;
}

function styleLabel(style, titles) {
  const label = titles?.[style]?.label;
  if (label && label !== style) return label;
  return STYLE_FALLBACKS[style] || style;
}

function collectStyleTitles() {
  return normalizeClientStyleTitles(state.styleTitles);
}

function beginStyleRename(style) {
  if (state.bankKind !== "brand") return;
  state.renamingStyle = style;
  const label = document.querySelector(`.style-pill[data-style="${style}"] .style-chip-label`);
  if (!label) return;
  label.contentEditable = "true";
  label.focus();
  const range = document.createRange();
  range.selectNodeContents(label);
  const selection = window.getSelection();
  selection.removeAllRanges();
  selection.addRange(range);
}

function commitStyleRename(style, raw) {
  const label = String(raw || "").replace(/\s+/g, " ").trim() || STYLE_FALLBACKS[style] || style;
  state.styleTitles[style] = { label: label.slice(0, 40) };
  state.renamingStyle = null;
  const item = currentBankItem();
  if (item?.defaults) item.defaults.style_titles = collectStyleTitles();
  renderStylePills();
  renderBankMatrix(state.bankKind, currentBankItem());
  queueBrandSave();
}

function renderStylePills() {
  if (state.renamingStyle) return;
  const root = document.getElementById("style-pills");
  root.innerHTML = "";
  const titles = state.styleTitles && Object.keys(state.styleTitles).length
    ? state.styleTitles
    : currentBankItem()?.defaults?.style_titles || {};
  STYLES.forEach((style, index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `style-pill${state.previewStyle === style ? " active" : ""}`;
    button.dataset.style = style;
    button.title = style;
    button.innerHTML = `<span class="style-index">${index + 1}</span> <span class="style-chip-label">${escapeHtml(styleLabel(style, titles))}</span>`;
    button.addEventListener("click", (event) => {
      if (state.renamingStyle === style) {
        event.preventDefault();
        return;
      }
      if (state.previewStyle === style && event.target.closest(".style-chip-label")) {
        event.preventDefault();
        beginStyleRename(style);
        return;
      }
      setPreviewStyle(style);
    });
    const label = button.querySelector(".style-chip-label");
    label.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        commitStyleRename(style, label.textContent);
      }
      if (event.key === "Escape") {
        event.preventDefault();
        state.renamingStyle = null;
        renderStylePills();
      }
    });
    label.addEventListener("blur", () => {
      if (state.renamingStyle === style) commitStyleRename(style, label.textContent);
    });
    root.appendChild(button);
  });
}

function currentBankItem() {
  return (state.bankKind === "guest" ? state.guests : state.brands).find((entry) => entry.slug === state.bankSlug) || null;
}

function poseInfo(item, style, pose) {
  return item?.readiness?.[style]?.poses?.[pose] || {};
}

function previewSrc(item, style) {
  if (!item) return "";
  if (poseInfo(item, style, "neutral").present) {
    return avatarUrl(state.bankKind, item.slug, style, "neutral");
  }
  return "";
}

function renderLivePreview(item) {
  const image = document.getElementById("live-preview-image");
  const src = previewSrc(item, state.previewStyle);
  if (src) {
    image.src = src;
    image.hidden = false;
  } else {
    image.removeAttribute("src");
    image.hidden = true;
  }
}

function setPreviewStyle(style) {
  if (!STYLES.includes(style)) return;
  state.previewStyle = style;
  renderStylePills();
  renderLivePreview(currentBankItem());
  renderBankMatrix(state.bankKind, currentBankItem());
  if (state.bankKind === "brand") queueBrandSave();
}

function avatarUrl(kind, slug, style, pose) {
  const root = kind === "guest" ? "guests" : "brands";
  return `/api/${root}/${encodeURIComponent(slug)}/avatars/${encodeURIComponent(style)}/${encodeURIComponent(pose)}?t=${Date.now()}`;
}

function bindUploadTarget(tile, kind, slug, style, pose) {
  const input = document.createElement("input");
  input.type = "file";
  input.accept = "image/png";
  input.hidden = true;
  input.addEventListener("change", () => {
    if (input.files[0]) uploadPose(kind, slug, style, pose, input.files[0]);
  });
  input.addEventListener("click", (event) => event.stopPropagation());
  tile.appendChild(input);
  tile.addEventListener("click", () => input.click());
  tile.addEventListener("dragover", (event) => {
    event.preventDefault();
    tile.classList.add("dragover");
  });
  tile.addEventListener("dragleave", () => tile.classList.remove("dragover"));
  tile.addEventListener("drop", (event) => {
    event.preventDefault();
    tile.classList.remove("dragover");
    const file = event.dataTransfer?.files?.[0];
    if (file) uploadPose(kind, slug, style, pose, file);
  });
}

function renderBankMatrix(kind, item) {
  const matrix = document.getElementById("bank-matrix");
  matrix.innerHTML = "";
  if (!item) return;
  for (const style of STYLES) {
    const readiness = item.readiness?.[style] || { ready: 0, total: 4, poses: {} };
    const strip = document.createElement("article");
    strip.className = `contact-strip${state.previewStyle === style ? " active" : ""}`;
    const meta = document.createElement("div");
    meta.className = "contact-meta";
    const label = styleLabel(style, item.defaults?.style_titles || state.styleTitles || {});
    meta.innerHTML = `<strong title="${style}" data-style="${style}">${escapeHtml(label)}</strong><span class="pill slate tabular">${readiness.ready}/4</span>`;
    const poses = document.createElement("div");
    poses.className = "pose-strip";
    for (const pose of POSES) {
      const info = readiness.poses?.[pose] || {};
      const tile = document.createElement("div");
      tile.className = `pose-tile${pose === "neutral" ? " anchor" : ""}`;
      tile.title = pose;
      if (info.present) {
        const image = document.createElement("img");
        image.alt = `${style} ${pose}`;
        image.src = avatarUrl(kind, item.slug, style, pose);
        tile.appendChild(image);
      } else {
        const empty = document.createElement("div");
        empty.className = "pose-empty";
        tile.appendChild(empty);
        if (pose !== "neutral") {
          const tag = document.createElement("span");
          tag.className = "ghost-tag";
          tag.textContent = "→ neutral";
          tile.appendChild(tag);
        }
      }
      bindUploadTarget(tile, kind, item.slug, style, pose);
      poses.appendChild(tile);
    }
    strip.appendChild(meta);
    strip.appendChild(poses);
    matrix.appendChild(strip);
  }
}

function brandPayload() {
  const show_defaults = {};
  document.querySelectorAll(".seg-pill").forEach((button) => {
    show_defaults[button.dataset.segment] = button.classList.contains("active");
  });
  return {
    visualizer_mode: document.getElementById("brand-visualizer-mode").value,
    visualizer_opacity: Number(document.getElementById("brand-visualizer-opacity").value),
    visualizer_vignette: Number(document.getElementById("brand-visualizer-vignette").value),
    visualizer_grain: Number(document.getElementById("brand-visualizer-grain").value),
    cover_style: document.getElementById("brand-cover-style").value,
    avatar_style: state.previewStyle,
    show_defaults,
    style_titles: collectStyleTitles(),
  };
}

async function saveBrandNow() {
  if (state.bankKind !== "brand" || !state.bankSlug) return;
  try {
    await api(`/api/brands/${encodeURIComponent(state.bankSlug)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(brandPayload()),
    });
    await refreshBanks();
    const item = currentBankItem();
    if (state.renamingStyle) {
      setStatus("brand-save-status", "Saved");
      return;
    }
    if (item?.defaults) fillBrandForm(item.defaults);
    renderStylePills();
    renderLivePreview(item);
    renderBankMatrix("brand", item);
    setStatus("brand-save-status", "Saved");
  } catch (error) {
    setStatus("brand-save-status", error.message);
  }
}

function queueBrandSave() {
  if (state.bankKind !== "brand") return;
  setStatus("brand-save-status", "");
  clearTimeout(state.saveTimer);
  state.saveTimer = setTimeout(() => {
    saveBrandNow();
  }, 350);
}

function typingInField(target) {
  return Boolean(target && (target.closest("input, textarea, select, [contenteditable='true']") || target.isContentEditable));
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
document.getElementById("tune-toggle").addEventListener("click", () => {
  document.getElementById("tune-popover").classList.toggle("hidden");
  resetDeleteConfirms();
});
document.getElementById("delete-brand").addEventListener("click", () => {
  if (state.bankKind !== "brand" || !state.bankSlug) return;
  document.getElementById("delete-brand").classList.add("hidden");
  document.getElementById("confirm-delete-brand").classList.remove("hidden");
  setStatus("delete-brand-status", "Click again to quarantine this brand bank.");
});
document.getElementById("confirm-delete-brand").addEventListener("click", async () => {
  if (state.bankKind !== "brand" || !state.bankSlug) return;
  try {
    const payload = await api(`/api/brands/${encodeURIComponent(state.bankSlug)}`, { method: "DELETE" });
    await refreshBanks();
    state.bankKind = null;
    state.bankSlug = null;
    document.getElementById("bank-stage").classList.add("hidden");
    document.getElementById("empty-bank").classList.remove("hidden");
    document.getElementById("tune-popover").classList.add("hidden");
    resetDeleteConfirms();
    showToast(`Deleted ${payload.brand}`);
  } catch (error) {
    resetDeleteConfirms();
    setStatus("delete-brand-status", error.message);
    showToast(error.message);
  }
});
document.getElementById("delete-job").addEventListener("click", () => {
  if (!state.selected) return;
  setDeleteJobModal(true);
});
document.querySelectorAll("[data-close-delete-job]").forEach((el) => {
  el.addEventListener("click", () => setDeleteJobModal(false));
});
document.getElementById("confirm-delete-job").addEventListener("click", async () => {
  if (!state.selected) return;
  const slug = state.selected;
  try {
    await api(`/api/jobs/${encodeURIComponent(slug)}`, { method: "DELETE" });
    clearJobSelection();
    await refreshJobs();
    showToast("Job deleted");
  } catch (error) {
    resetDeleteConfirms();
    showToast(error.message);
  }
});
document.querySelectorAll("#tune-popover input, #tune-popover select").forEach((el) => {
  el.addEventListener("change", queueBrandSave);
});
document.getElementById("type-cards-toggle").addEventListener("click", () => {
  document.getElementById("type-cards-panel").classList.toggle("hidden");
});
document.querySelectorAll("[data-type-target]").forEach((button) => {
  button.addEventListener("click", () => {
    state.typeTarget = button.dataset.typeTarget;
    state.typeColorKey = typeColorRoles()[0][0];
    renderTypePicker();
  });
});
document.getElementById("type-hex-toggle").addEventListener("click", () => {
  document.getElementById("type-hex").classList.toggle("expanded");
  document.getElementById("type-hex").focus();
});
document.getElementById("type-hex").addEventListener("change", () => {
  const value = document.getElementById("type-hex").value.trim();
  if (/^#?[0-9A-Fa-f]{3,8}$/.test(value)) {
    setActiveTypeColor(value.startsWith("#") ? value.toUpperCase() : `#${value.toUpperCase()}`);
  }
});
document.getElementById("type-reset").addEventListener("click", () => saveJobTypography({ reset: true }));
document.getElementById("type-save-brand").addEventListener("click", () => saveJobTypography({ saveToBrand: true }));
document.querySelectorAll(".seg-pill").forEach((button) => {
  button.addEventListener("click", () => {
    button.classList.toggle("active");
    queueBrandSave();
  });
});
document.addEventListener("keydown", (event) => {
  if (state.workspace !== "bank" || typingInField(event.target)) return;
  if (event.key >= "1" && event.key <= "4") {
    event.preventDefault();
    setPreviewStyle(STYLES[Number(event.key) - 1]);
  }
  if (event.key === "s" || event.key === "S") {
    event.preventDefault();
    saveBrandNow();
  }
  if (event.key === "g" || event.key === "G") {
    event.preventDefault();
    const guest = state.guests[0];
    if (guest) selectBank("guest", guest.slug);
    else document.getElementById("guest-list").scrollIntoView({ block: "nearest" });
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

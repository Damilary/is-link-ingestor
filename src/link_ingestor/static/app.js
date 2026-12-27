"use strict";

(() => {
  const SESSION_KEY_NAME = "link_ingestor_api_key";

  const SAMPLE_PAYLOAD = {
    source: "browser-userscript",
    page: "https://example.org/social-feed",
    platform: "x",
    startDate: "2026-01-01",
    endDate: "2026-02-13",
    items: [
      {
        platform: "x",
        dateISO: "2026-01-12T10:30:00Z",
        url: "https://x.com/example/status/1000000000000000001",
        text: "Quarterly community update thread",
      },
      {
        platform: "instagram",
        dateISO: "2026-01-19T14:15:00Z",
        url: "https://www.instagram.com/p/EXAMPLE001/",
        text: "Behind the scenes reel recap",
      },
      {
        platform: "facebook",
        dateISO: "2026-02-02T09:00:00Z",
        url: "https://www.facebook.com/example/posts/1000000000000000002",
        text: "Workshop schedule announcement",
      },
      {
        platform: "tiktok",
        dateISO: "2026-02-10T18:45:00Z",
        url: "https://www.tiktok.com/@example/video/1000000000000000003",
        text: "60-second highlight clip",
      },
    ],
  };

  const state = {
    config: { app_title: "Link Ingestor", max_ingests: 50, auth_required: false },
    apiKey: "",
    ingests: [],
    totalLinks: 0,
    totalDuplicates: 0,
    activeTab: "links",
    search: "",
    platformFilter: "",
    confirmClearArmed: false,
    confirmClearTimer: null,
  };

  try {
    state.apiKey = sessionStorage.getItem(SESSION_KEY_NAME) || "";
  } catch {
    state.apiKey = "";
  }

  const el = {
    appTitle: document.getElementById("app-title"),
    healthDot: document.getElementById("health-dot"),
    utcClock: document.getElementById("utc-clock"),
    authToggleBtn: document.getElementById("auth-toggle-btn"),
    authBar: document.getElementById("auth-bar"),
    authForm: document.getElementById("auth-form"),
    apiKeyInput: document.getElementById("api-key-input"),
    authClearBtn: document.getElementById("auth-clear-btn"),
    banner: document.getElementById("status-banner"),
    bannerText: document.getElementById("status-banner-text"),
    bannerCloseBtn: document.getElementById("banner-close-btn"),
    statBatches: document.getElementById("stat-batches"),
    statLinks: document.getElementById("stat-links"),
    statDuplicates: document.getElementById("stat-duplicates"),
    statCapacity: document.getElementById("stat-capacity"),
    jsonUploadForm: document.getElementById("json-upload-form"),
    fileDropzone: document.getElementById("file-dropzone"),
    jsonFileInput: document.getElementById("json-file-input"),
    dropzoneLabel: document.getElementById("dropzone-label"),
    uploadBtn: document.getElementById("upload-btn"),
    loadSampleBtn: document.getElementById("load-sample-btn"),
    jsonPasteForm: document.getElementById("json-paste-form"),
    jsonPasteInput: document.getElementById("json-paste-input"),
    pasteIngestBtn: document.getElementById("paste-ingest-btn"),
    manualForm: document.getElementById("manual-form"),
    manualPlatform: document.getElementById("manual-platform"),
    manualDate: document.getElementById("manual-date"),
    manualSource: document.getElementById("manual-source"),
    manualUrls: document.getElementById("manual-urls"),
    manualLineCount: document.getElementById("manual-line-count"),
    manualSaveBtn: document.getElementById("manual-save-btn"),
    tabLinks: document.getElementById("tab-links"),
    tabBatches: document.getElementById("tab-batches"),
    linksPanel: document.getElementById("links-panel"),
    batchesPanel: document.getElementById("batches-panel"),
    linksTbody: document.getElementById("links-tbody"),
    linksEmpty: document.getElementById("links-empty"),
    batchesTbody: document.getElementById("batches-tbody"),
    batchesEmpty: document.getElementById("batches-empty"),
    searchInput: document.getElementById("search-input"),
    platformFilter: document.getElementById("platform-filter"),
    resetFiltersBtn: document.getElementById("reset-filters-btn"),
    refreshBtn: document.getElementById("refresh-btn"),
    downloadLatestBtn: document.getElementById("download-latest-btn"),
    downloadAllBtn: document.getElementById("download-all-btn"),
    clearAllBtn: document.getElementById("clear-all-btn"),
  };

  function safeHttpUrl(raw) {
    if (typeof raw !== "string" || !raw.trim()) return null;
    try {
      const parsed = new URL(raw.trim());
      if (parsed.protocol === "http:" || parsed.protocol === "https:") {
        return parsed.href;
      }
      return null;
    } catch {
      return null;
    }
  }

  function showBanner(message, kind = "info") {
    el.bannerText.textContent = message;
    el.banner.classList.remove("hidden", "error", "success");
    if (kind === "error") {
      el.banner.classList.add("error");
      el.banner.setAttribute("role", "alert");
    } else {
      el.banner.setAttribute("role", "status");
      if (kind === "success") {
        el.banner.classList.add("success");
      }
    }
  }

  function hideBanner() {
    el.banner.classList.add("hidden");
  }

  function updateClock() {
    const now = new Date();
    const hh = String(now.getUTCHours()).padStart(2, "0");
    const mm = String(now.getUTCMinutes()).padStart(2, "0");
    const ss = String(now.getUTCSeconds()).padStart(2, "0");
    el.utcClock.textContent = `UTC ${hh}:${mm}:${ss}`;
  }

  function authHeaders(extra = {}) {
    const headers = { ...extra };
    if (state.apiKey) {
      headers["Authorization"] = `Bearer ${state.apiKey}`;
    }
    return headers;
  }

  async function apiFetch(url, options = {}) {
    const response = await fetch(url, {
      ...options,
      headers: authHeaders(options.headers || {}),
    });
    if (response.status === 401 && state.config.auth_required) {
      el.authBar.classList.remove("hidden");
      el.authToggleBtn.classList.remove("hidden");
    }
    return response;
  }

  async function parseError(response) {
    try {
      const data = await response.json();
      if (typeof data.detail === "string") return data.detail;
      if (Array.isArray(data.detail)) {
        return data.detail.map((d) => d.msg || "Validation error").join("; ");
      }
    } catch {
      // fall through
    }
    return `Request failed (${response.status})`;
  }

  function makeCell(text, className = "", titleText = "") {
    const td = document.createElement("td");
    if (className) td.className = className;
    if (titleText) td.setAttribute("title", titleText);
    td.textContent = text;
    return td;
  }

  function flattenItems() {
    const rows = [];
    for (const batch of state.ingests) {
      const items = Array.isArray(batch.items) ? batch.items : [];
      for (const item of items) {
        rows.push({
          batchId: batch.id || "",
          receivedAt: batch.received_at || "",
          source: batch.source || "",
          page: batch.page || "",
          platform: item.platform || batch.platform || "unknown",
          dateISO: item.dateISO || "",
          url: item.url || "",
          text: item.text || "",
        });
      }
    }
    return rows;
  }

  function updatePlatformOptions() {
    const platforms = new Set();
    for (const batch of state.ingests) {
      if (batch.platform) platforms.add(String(batch.platform).toLowerCase());
      const items = Array.isArray(batch.items) ? batch.items : [];
      for (const item of items) {
        if (item.platform) platforms.add(String(item.platform).toLowerCase());
      }
    }
    const current = state.platformFilter;
    const sorted = Array.from(platforms).sort();
    el.platformFilter.replaceChildren();

    const allOpt = document.createElement("option");
    allOpt.value = "";
    allOpt.textContent = "All platforms";
    el.platformFilter.appendChild(allOpt);

    for (const p of sorted) {
      const opt = document.createElement("option");
      opt.value = p;
      opt.textContent = p;
      el.platformFilter.appendChild(opt);
    }
    el.platformFilter.value = sorted.includes(current) ? current : "";
    state.platformFilter = el.platformFilter.value;
  }

  function matchesFilter(fields) {
    const term = state.search.trim().toLowerCase();
    const plat = state.platformFilter;
    if (plat && String(fields.platform || "").toLowerCase() !== plat) {
      return false;
    }
    if (!term) return true;
    const haystack = [
      fields.url,
      fields.text,
      fields.platform,
      fields.source,
      fields.page,
      fields.batchId,
    ]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();
    return haystack.includes(term);
  }

  function renderLinksTable() {
    const rows = flattenItems().filter(matchesFilter);
    el.linksTbody.replaceChildren();

    if (rows.length === 0) {
      el.linksEmpty.classList.remove("hidden");
      return;
    }
    el.linksEmpty.classList.add("hidden");

    const fragment = document.createDocumentFragment();
    for (const row of rows) {
      const tr = document.createElement("tr");

      const platTd = document.createElement("td");
      const badge = document.createElement("span");
      badge.className = "badge";
      badge.textContent = row.platform || "unknown";
      platTd.appendChild(badge);
      tr.appendChild(platTd);

      const urlTd = document.createElement("td");
      urlTd.className = "cell-url";
      const safeUrl = safeHttpUrl(row.url);
      if (safeUrl) {
        const link = document.createElement("a");
        link.setAttribute("href", safeUrl);
        link.setAttribute("target", "_blank");
        link.setAttribute("rel", "noopener noreferrer");
        link.setAttribute("title", safeUrl);
        link.textContent = safeUrl;
        urlTd.appendChild(link);
      } else {
        urlTd.textContent = row.url || "";
      }
      tr.appendChild(urlTd);

      const caption = row.text || "";
      tr.appendChild(makeCell(caption || "-", "cell-text", caption));
      tr.appendChild(makeCell(row.dateISO || "-", "cell-mono"));
      tr.appendChild(makeCell(row.source || "-", "cell-mono"));
      fragment.appendChild(tr);
    }
    el.linksTbody.appendChild(fragment);
  }

  function renderBatchesTable() {
    const batches = state.ingests.filter((b) =>
      matchesFilter({
        batchId: b.id,
        platform: b.platform,
        source: b.source,
        page: b.page,
        url: "",
        text: "",
      })
    );
    el.batchesTbody.replaceChildren();

    if (batches.length === 0) {
      el.batchesEmpty.classList.remove("hidden");
      return;
    }
    el.batchesEmpty.classList.add("hidden");

    const fragment = document.createDocumentFragment();
    for (const batch of batches) {
      const tr = document.createElement("tr");
      tr.appendChild(makeCell(batch.id || "", "cell-mono"));
      tr.appendChild(makeCell(batch.received_at || "", "cell-mono"));

      const platTd = document.createElement("td");
      const badge = document.createElement("span");
      badge.className = "badge";
      badge.textContent = batch.platform || "unknown";
      platTd.appendChild(badge);
      tr.appendChild(platTd);

      tr.appendChild(makeCell(batch.source || "-", "cell-mono"));
      tr.appendChild(makeCell(String(batch.count ?? 0), "cell-mono"));
      tr.appendChild(makeCell(String(batch.duplicate_count ?? 0), "cell-mono"));
      tr.appendChild(makeCell(batch.page || "-", "cell-text", batch.page || ""));

      const actionTd = document.createElement("td");
      const wrap = document.createElement("div");
      wrap.className = "cell-actions";

      const csvBtn = document.createElement("button");
      csvBtn.type = "button";
      csvBtn.className = "btn btn-secondary btn-xs";
      csvBtn.textContent = "CSV";
      csvBtn.addEventListener("click", () => {
        downloadCsv(`/download/${encodeURIComponent(batch.id)}.csv`, `batch-${batch.id}.csv`);
      });

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "btn btn-danger-outline btn-xs";
      delBtn.textContent = "Delete";
      delBtn.addEventListener("click", () => deleteBatch(batch.id));

      wrap.appendChild(csvBtn);
      wrap.appendChild(delBtn);
      actionTd.appendChild(wrap);
      tr.appendChild(actionTd);
      fragment.appendChild(tr);
    }
    el.batchesTbody.appendChild(fragment);
  }

  function renderAll() {
    el.statBatches.textContent = String(state.ingests.length);
    el.statLinks.textContent = String(state.totalLinks);
    el.statDuplicates.textContent = String(state.totalDuplicates);
    el.statCapacity.textContent = `${state.ingests.length} / ${state.config.max_ingests}`;
    updatePlatformOptions();
    renderLinksTable();
    renderBatchesTable();
  }

  async function loadConfigAndHealth() {
    try {
      const [cfgRes, healthRes] = await Promise.all([
        fetch("/api/config"),
        fetch("/health"),
      ]);
      if (cfgRes.ok) {
        const cfg = await cfgRes.json();
        state.config = cfg;
        document.title = cfg.app_title || "Link Ingestor";
        el.appTitle.textContent = cfg.app_title || "Link Ingestor";
        if (cfg.auth_required) {
          el.authToggleBtn.classList.remove("hidden");
          if (!state.apiKey) {
            el.authBar.classList.remove("hidden");
          }
        }
      }
      if (healthRes.ok) {
        el.healthDot.classList.add("online");
        el.healthDot.classList.remove("offline");
        el.healthDot.setAttribute("title", "Service healthy");
      } else {
        throw new Error("unhealthy");
      }
    } catch {
      el.healthDot.classList.remove("online");
      el.healthDot.classList.add("offline");
      el.healthDot.setAttribute("title", "Service unreachable");
    }
  }

  async function fetchIngests(quiet = false) {
    try {
      const res = await apiFetch("/api/ingests");
      if (!res.ok) {
        if (!quiet) {
          showBanner(await parseError(res), "error");
        }
        return;
      }
      const data = await res.json();
      state.ingests = Array.isArray(data.ingests) ? data.ingests : [];
      state.totalLinks = Number(data.total_links || 0);
      state.totalDuplicates = Number(data.total_duplicates || 0);
      if (typeof data.max === "number") {
        state.config.max_ingests = data.max;
      }
      renderAll();
    } catch {
      if (!quiet) {
        showBanner("Could not reach the server to refresh ingests.", "error");
      }
    }
  }

  async function downloadCsv(endpoint, fallbackName) {
    try {
      const res = await apiFetch(endpoint);
      if (!res.ok) {
        showBanner(await parseError(res), "error");
        return;
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.setAttribute("href", url);
      a.setAttribute("download", fallbackName);
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch {
      showBanner("CSV download failed.", "error");
    }
  }

  async function deleteBatch(id) {
    try {
      const res = await apiFetch(`/api/ingests/${encodeURIComponent(id)}`, {
        method: "DELETE",
      });
      if (!res.ok) {
        showBanner(await parseError(res), "error");
        return;
      }
      showBanner(`Deleted batch ${id}.`, "success");
      await fetchIngests(true);
    } catch {
      showBanner("Failed to delete batch.", "error");
    }
  }

  function disarmClearButton() {
    state.confirmClearArmed = false;
    if (state.confirmClearTimer) {
      clearTimeout(state.confirmClearTimer);
      state.confirmClearTimer = null;
    }
    el.clearAllBtn.textContent = "Clear all";
    el.clearAllBtn.classList.remove("btn-danger-solid");
    el.clearAllBtn.classList.add("btn-danger-outline");
  }

  function setTab(tabName) {
    state.activeTab = tabName;
    const isLinks = tabName === "links";
    el.tabLinks.classList.toggle("active", isLinks);
    el.tabBatches.classList.toggle("active", !isLinks);
    el.tabLinks.setAttribute("aria-selected", String(isLinks));
    el.tabBatches.setAttribute("aria-selected", String(!isLinks));
    el.linksPanel.classList.toggle("hidden", !isLinks);
    el.batchesPanel.classList.toggle("hidden", isLinks);
  }

  function updateManualCounter() {
    const lines = el.manualUrls.value
      .split(/\r?\n/)
      .map((s) => s.trim())
      .filter(Boolean);
    el.manualLineCount.textContent = `${lines.length} ${lines.length === 1 ? "line" : "lines"}`;
  }

  function formatSaveSummary(data, prefix) {
    const parts = [`${prefix}: saved ${data.count} unique ${data.count === 1 ? "link" : "links"}`];
    if (data.duplicate_count > 0) {
      parts.push(`${data.duplicate_count} duplicate${data.duplicate_count === 1 ? "" : "s"} skipped`);
    }
    if (data.skipped_invalid > 0) {
      parts.push(`${data.skipped_invalid} invalid skipped`);
    }
    return parts.join(", ") + ".";
  }

  el.authToggleBtn.addEventListener("click", () => {
    el.authBar.classList.toggle("hidden");
  });

  el.authForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const key = el.apiKeyInput.value.trim();
    state.apiKey = key;
    try {
      sessionStorage.setItem(SESSION_KEY_NAME, key);
    } catch {
      // ignore storage failure
    }
    el.authBar.classList.add("hidden");
    showBanner("API key stored for this browser tab.", "success");
    await fetchIngests();
  });

  el.authClearBtn.addEventListener("click", () => {
    state.apiKey = "";
    el.apiKeyInput.value = "";
    try {
      sessionStorage.removeItem(SESSION_KEY_NAME);
    } catch {
      // ignore
    }
    showBanner("Cleared stored API key.", "info");
  });

  el.bannerCloseBtn.addEventListener("click", hideBanner);

  el.loadSampleBtn.addEventListener("click", () => {
    el.jsonPasteInput.value = JSON.stringify(SAMPLE_PAYLOAD, null, 2);
    showBanner("Loaded fictional sample payload. Click 'Ingest pasted JSON' to submit.", "info");
  });

  el.jsonFileInput.addEventListener("change", () => {
    const file = el.jsonFileInput.files && el.jsonFileInput.files[0];
    el.dropzoneLabel.textContent = file
      ? file.name
      : "Drop a JSON file here or click to browse";
  });

  ["dragenter", "dragover"].forEach((evt) => {
    el.fileDropzone.addEventListener(evt, (e) => {
      e.preventDefault();
      el.fileDropzone.classList.add("dragover");
    });
  });

  ["dragleave", "drop"].forEach((evt) => {
    el.fileDropzone.addEventListener(evt, (e) => {
      e.preventDefault();
      el.fileDropzone.classList.remove("dragover");
    });
  });

  el.fileDropzone.addEventListener("drop", (e) => {
    if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      el.jsonFileInput.files = e.dataTransfer.files;
      el.dropzoneLabel.textContent = e.dataTransfer.files[0].name;
    }
  });

  el.jsonUploadForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const file = el.jsonFileInput.files && el.jsonFileInput.files[0];
    if (!file) {
      showBanner("Select a JSON file before uploading.", "error");
      return;
    }
    const formData = new FormData();
    formData.append("file", file);
    el.uploadBtn.disabled = true;
    try {
      const res = await apiFetch("/upload", { method: "POST", body: formData });
      if (!res.ok) {
        showBanner(await parseError(res), "error");
        return;
      }
      const data = await res.json();
      el.jsonFileInput.value = "";
      el.dropzoneLabel.textContent = "Drop a JSON file here or click to browse";
      showBanner(formatSaveSummary(data, "Upload saved"), "success");
      await fetchIngests(true);
    } catch {
      showBanner("Upload failed due to a network error.", "error");
    } finally {
      el.uploadBtn.disabled = false;
    }
  });

  el.jsonPasteForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const raw = el.jsonPasteInput.value.trim();
    if (!raw) {
      showBanner("Paste a JSON payload first.", "error");
      return;
    }
    let parsed;
    try {
      parsed = JSON.parse(raw);
    } catch {
      showBanner("Pasted text is not valid JSON.", "error");
      return;
    }
    el.pasteIngestBtn.disabled = true;
    try {
      const res = await apiFetch("/ingest", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(parsed),
      });
      if (!res.ok) {
        showBanner(await parseError(res), "error");
        return;
      }
      const data = await res.json();
      el.jsonPasteInput.value = "";
      showBanner(formatSaveSummary(data, "Payload ingested"), "success");
      await fetchIngests(true);
    } catch {
      showBanner("JSON ingest failed due to a network error.", "error");
    } finally {
      el.pasteIngestBtn.disabled = false;
    }
  });

  el.manualUrls.addEventListener("input", updateManualCounter);

  el.manualForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const urls = el.manualUrls.value.trim();
    if (!urls) {
      showBanner("Paste at least one URL.", "error");
      return;
    }
    const formData = new FormData();
    formData.append("platform", el.manualPlatform.value);
    formData.append("dateISO", el.manualDate.value.trim());
    formData.append("source", el.manualSource.value.trim() || "manual");
    formData.append("urls", urls);
    el.manualSaveBtn.disabled = true;
    try {
      const res = await apiFetch("/manual", { method: "POST", body: formData });
      if (!res.ok) {
        showBanner(await parseError(res), "error");
        return;
      }
      const data = await res.json();
      el.manualUrls.value = "";
      updateManualCounter();
      showBanner(formatSaveSummary(data, "Manual batch saved"), "success");
      await fetchIngests(true);
    } catch {
      showBanner("Manual save failed due to a network error.", "error");
    } finally {
      el.manualSaveBtn.disabled = false;
    }
  });

  el.tabLinks.addEventListener("click", () => setTab("links"));
  el.tabBatches.addEventListener("click", () => setTab("batches"));

  el.searchInput.addEventListener("input", () => {
    state.search = el.searchInput.value;
    renderLinksTable();
    renderBatchesTable();
  });

  el.platformFilter.addEventListener("change", () => {
    state.platformFilter = el.platformFilter.value;
    renderLinksTable();
    renderBatchesTable();
  });

  el.resetFiltersBtn.addEventListener("click", () => {
    state.search = "";
    state.platformFilter = "";
    el.searchInput.value = "";
    el.platformFilter.value = "";
    renderLinksTable();
    renderBatchesTable();
  });

  el.refreshBtn.addEventListener("click", () => fetchIngests());
  el.downloadLatestBtn.addEventListener("click", () =>
    downloadCsv("/download/latest.csv", "latest.csv")
  );
  el.downloadAllBtn.addEventListener("click", () =>
    downloadCsv("/download/all.csv", "all-links.csv")
  );

  el.clearAllBtn.addEventListener("click", async () => {
    if (!state.confirmClearArmed) {
      state.confirmClearArmed = true;
      el.clearAllBtn.textContent = "Confirm clear";
      el.clearAllBtn.classList.remove("btn-danger-outline");
      el.clearAllBtn.classList.add("btn-danger-solid");
      state.confirmClearTimer = setTimeout(disarmClearButton, 4000);
      return;
    }
    disarmClearButton();
    try {
      const res = await apiFetch("/api/ingests", { method: "DELETE" });
      if (!res.ok) {
        showBanner(await parseError(res), "error");
        return;
      }
      const data = await res.json();
      showBanner(`Cleared ${data.removed} stored ${data.removed === 1 ? "batch" : "batches"}.`, "success");
      await fetchIngests(true);
    } catch {
      showBanner("Failed to clear stored batches.", "error");
    }
  });

  updateClock();
  setInterval(updateClock, 1000);
  updateManualCounter();
  loadConfigAndHealth().then(() => fetchIngests(true));
})();

/* =====================================================================
   WaveTube — frontend logic (vanilla JS, no build step)
   ===================================================================== */
(() => {
  "use strict";

  // ---------------------------------------------------------------- utils
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  const esc = (s) =>
    String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  const fmtTime = (sec) => {
    if (!isFinite(sec) || sec < 0) return "0:00";
    sec = Math.floor(sec);
    const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
    return h ? `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}` : `${m}:${String(s).padStart(2, "0")}`;
  };

  const thumb = (t) => (t && t.thumbnail) || (t && t.video_id ? `https://i.ytimg.com/vi/${t.video_id}/hqdefault.jpg` : "");
  const FALLBACK_IMG =
    "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 80 80'%3E%3Crect width='80' height='80' fill='%231d1d28'/%3E%3Cpath d='M32 52V30l18-3v20' stroke='%236f6f82' stroke-width='3' fill='none'/%3E%3Ccircle cx='28' cy='52' r='4' fill='%236f6f82'/%3E%3Ccircle cx='46' cy='48' r='4' fill='%236f6f82'/%3E%3C/svg%3E";

  const store = {
    get(key, fallback) {
      try { const v = localStorage.getItem("wavetube:" + key); return v === null ? fallback : JSON.parse(v); } catch { return fallback; }
    },
    set(key, value) { try { localStorage.setItem("wavetube:" + key, JSON.stringify(value)); } catch { /* ignore */ } },
  };

  async function api(path, { method = "GET", body, signal } = {}) {
    let res;
    try {
      res = await fetch(path, {
        method,
        headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
        body: body !== undefined ? JSON.stringify(body) : undefined,
        signal,
      });
    } catch (err) {
      if (err.name === "AbortError") throw err;
      throw new Error("Cannot reach the WaveTube server. Is it still running?");
    }
    let data = null;
    const text = await res.text();
    try { data = text ? JSON.parse(text) : null; } catch { data = null; }
    if (!res.ok) {
      let detail = data && data.detail;
      if (Array.isArray(detail)) detail = detail.map((d) => d.msg).join(", ");
      throw new Error(detail || `Request failed (HTTP ${res.status})`);
    }
    return data;
  }

  const trackPayload = (t) => ({
    video_id: t.video_id,
    title: t.title || "Untitled",
    artist: t.artist || "Unknown artist",
    duration: t.duration ?? null,
    thumbnail: t.thumbnail || null,
  });

  // ---------------------------------------------------------------- icons
  const I = {
    play: '<svg viewBox="0 0 24 24"><path d="M8 5.5v13l11-6.5z"/></svg>',
    heart: '<svg viewBox="0 0 24 24"><path d="M12 21s-7.5-4.6-9.6-9.2C.8 8.3 3 4.5 6.6 4.5c2 0 3.4 1 4.4 2.4l1 1.3 1-1.3c1-1.4 2.4-2.4 4.4-2.4 3.6 0 5.8 3.8 4.2 7.3C19.5 16.4 12 21 12 21z"/></svg>',
    queue: '<svg viewBox="0 0 24 24"><path d="M4 6h16M4 12h10M4 18h10"/><path d="M19 14v6M16 17h6"/></svg>',
    plus: '<svg viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg>',
    more: '<svg viewBox="0 0 24 24"><circle cx="5" cy="12" r="1.4" fill="currentColor"/><circle cx="12" cy="12" r="1.4" fill="currentColor"/><circle cx="19" cy="12" r="1.4" fill="currentColor"/></svg>',
    trash: '<svg viewBox="0 0 24 24"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/></svg>',
    up: '<svg viewBox="0 0 24 24"><path d="m6 15 6-6 6 6"/></svg>',
    down: '<svg viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg>',
    grip: '<svg viewBox="0 0 24 24"><circle cx="9" cy="6" r="1.3" fill="currentColor"/><circle cx="15" cy="6" r="1.3" fill="currentColor"/><circle cx="9" cy="12" r="1.3" fill="currentColor"/><circle cx="15" cy="12" r="1.3" fill="currentColor"/><circle cx="9" cy="18" r="1.3" fill="currentColor"/><circle cx="15" cy="18" r="1.3" fill="currentColor"/></svg>',
    edit: '<svg viewBox="0 0 24 24"><path d="M4 20h4l10.5-10.5a2.1 2.1 0 0 0-3-3L5 17z"/></svg>',
    shuffle: '<svg viewBox="0 0 24 24"><path d="M16 3h5v5M4 20 21 3M21 16v5h-5M15 15l6 6M4 4l5 5"/></svg>',
    music: '<svg viewBox="0 0 24 24"><path d="M9 18V6l10-2v12"/><circle cx="6.5" cy="18" r="2.5"/><circle cx="16.5" cy="16" r="2.5"/></svg>',
    search: '<svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>',
    alert: '<svg viewBox="0 0 24 24"><path d="M12 3 2 20h20z"/><path d="M12 9v5M12 17.5v.1"/></svg>',
    clock: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.5 2"/></svg>',
    list: '<svg viewBox="0 0 24 24"><path d="M8 6h13M8 12h13M8 18h13M3.5 6h.01M3.5 12h.01M3.5 18h.01"/></svg>',
    x: '<svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18"/></svg>',
    clear: '<svg viewBox="0 0 24 24"><path d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14"/><path d="m10 11 4 4M14 11l-4 4"/></svg>',
  };

  // ---------------------------------------------------------------- state
  const state = {
    view: { name: "home" },
    playlists: [],
    likes: [],
    likedIds: new Set(),
    history: [],
    searchResults: [],
    searchQuery: "",
    searchLoading: false,
    queue: [],
    index: -1,
    queueSource: "",
    shuffle: store.get("shuffle", false),
    repeat: store.get("repeat", "off"), // off | all | one
    volume: store.get("volume", 0.8),
    muted: store.get("muted", false),
    playToken: 0,
    errorSkips: 0,
    loading: false,
    skipTimer: null,
    failedIds: new Set(),
    seeking: false,
  };

  const audio = $("#audio");
  const content = $("#content");

  // ---------------------------------------------------------------- toasts
  function toast(message, { type = "", actionLabel, onAction, duration = 3500 } = {}) {
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.innerHTML = `<span>${esc(message)}</span>`;
    if (actionLabel) {
      const b = document.createElement("button");
      b.className = "toast-action";
      b.textContent = actionLabel;
      b.onclick = () => { dismiss(); onAction && onAction(); };
      el.appendChild(b);
    }
    $("#toasts").appendChild(el);
    const timer = setTimeout(dismiss, duration);
    function dismiss() {
      clearTimeout(timer);
      if (!el.isConnected) return;
      el.classList.add("out");
      setTimeout(() => el.remove(), 260);
    }
    return dismiss;
  }

  // ---------------------------------------------------------------- modal
  function openModal(html) {
    const backdrop = $("#modalBackdrop");
    $("#modal").innerHTML = html;
    backdrop.classList.remove("hidden");
    return $("#modal");
  }
  function closeModal() { $("#modalBackdrop").classList.add("hidden"); $("#modal").innerHTML = ""; }

  function promptModal({ title, description = "", value = "", placeholder = "", confirmLabel = "Save" }) {
    return new Promise((resolve) => {
      const m = openModal(`
        <h3>${esc(title)}</h3>
        ${description ? `<p>${esc(description)}</p>` : ""}
        <input type="text" id="modalInput" maxlength="100" value="${esc(value)}" placeholder="${esc(placeholder)}" />
        <div class="modal-actions">
          <button class="btn" data-act="cancel">Cancel</button>
          <button class="btn primary" data-act="ok">${esc(confirmLabel)}</button>
        </div>`);
      const input = $("#modalInput", m);
      setTimeout(() => { input.focus(); input.select(); }, 30);
      const done = (v) => { closeModal(); resolve(v); };
      m.onclick = (e) => {
        const act = e.target.closest("[data-act]")?.dataset.act;
        if (act === "cancel") done(null);
        if (act === "ok") done(input.value.trim() || null);
      };
      input.onkeydown = (e) => {
        if (e.key === "Enter") done(input.value.trim() || null);
        if (e.key === "Escape") done(null);
      };
    });
  }

  function confirmModal({ title, description = "", confirmLabel = "Confirm", danger = true }) {
    return new Promise((resolve) => {
      const m = openModal(`
        <h3>${esc(title)}</h3>
        ${description ? `<p>${esc(description)}</p>` : "<p></p>"}
        <div class="modal-actions">
          <button class="btn" data-act="cancel">Cancel</button>
          <button class="btn ${danger ? "danger" : "primary"}" data-act="ok">${esc(confirmLabel)}</button>
        </div>`);
      const done = (v) => { closeModal(); resolve(v); };
      m.onclick = (e) => {
        const act = e.target.closest("[data-act]")?.dataset.act;
        if (act) done(act === "ok");
      };
      m.onkeydown = (e) => { if (e.key === "Escape") done(false); };
      setTimeout(() => $('[data-act="ok"]', m)?.focus(), 30);
    });
  }

  $("#modalBackdrop").addEventListener("mousedown", (e) => { if (e.target.id === "modalBackdrop") closeModal(); });

  // ---------------------------------------------------------------- popover
  function openPopover(anchor, html) {
    const pop = $("#popover");
    pop.innerHTML = html;
    pop.classList.remove("hidden");
    const r = anchor.getBoundingClientRect();
    const pw = pop.offsetWidth, ph = pop.offsetHeight;
    let left = Math.min(r.right - pw, window.innerWidth - pw - 8);
    let top = r.bottom + 6;
    if (top + ph > window.innerHeight - 8) top = Math.max(8, r.top - ph - 6);
    pop.style.left = Math.max(8, left) + "px";
    pop.style.top = top + "px";
    return pop;
  }
  function closePopover() { $("#popover").classList.add("hidden"); }
  document.addEventListener("mousedown", (e) => {
    if (!e.target.closest("#popover") && !e.target.closest("[data-popover-anchor]")) closePopover();
  });
  window.addEventListener("resize", closePopover);

  // ---------------------------------------------------------------- library data
  async function loadLibrary() {
    try {
      const [playlists, likes, history] = await Promise.all([api("/api/playlists"), api("/api/likes"), api("/api/history?limit=50")]);
      state.playlists = playlists;
      state.likes = likes;
      state.likedIds = new Set(likes.map((l) => l.video_id));
      state.history = history;
    } catch (err) {
      toast(err.message, { type: "error" });
    }
    renderSidebar();
  }

  async function refreshPlaylists() {
    try { state.playlists = await api("/api/playlists"); } catch (err) { toast(err.message, { type: "error" }); }
    renderSidebar();
  }

  // ---------------------------------------------------------------- sidebar
  function coverHtml(covers, fallbackIcon = I.music) {
    if (!covers || !covers.length) return fallbackIcon;
    if (covers.length >= 4) {
      return `<div class="mosaic-inner" style="display:contents">${covers.slice(0, 4).map((c) => `<img src="${esc(c)}" alt="" loading="lazy" onerror="this.src='${FALLBACK_IMG}'">`).join("")}</div>`;
    }
    return `<img src="${esc(covers[0])}" alt="" loading="lazy" onerror="this.src='${FALLBACK_IMG}'">`;
  }

  function renderSidebar() {
    $$(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.view === state.view.name));
    $("#likedCount").textContent = state.likes.length ? state.likes.length : "";
    const list = $("#playlistList");
    if (!state.playlists.length) {
      list.innerHTML = `<div class="sidebar-empty">No playlists yet. Create one to save your favourite songs.</div>`;
      return;
    }
    list.innerHTML = state.playlists
      .map(
        (p) => `
        <button class="playlist-item ${state.view.name === "playlist" && state.view.id === p.id ? "active" : ""}" data-playlist="${p.id}">
          <span class="pl-cover ${p.covers && p.covers.length >= 4 ? "mosaic" : ""}">${coverHtml(p.covers)}</span>
          <span class="pl-meta">
            <span class="pl-name">${esc(p.name)}</span>
            <span class="pl-sub">Playlist · ${p.track_count} song${p.track_count === 1 ? "" : "s"}</span>
          </span>
        </button>`
      )
      .join("");
  }

  $("#playlistList").addEventListener("click", (e) => {
    const item = e.target.closest("[data-playlist]");
    if (item) navigate({ name: "playlist", id: Number(item.dataset.playlist) });
  });
  $$(".nav-item, .brand").forEach((b) => b.addEventListener("click", (e) => { e.preventDefault(); navigate({ name: b.dataset.view }); }));

  async function createPlaylistFlow(thenAddTrack = null) {
    const name = await promptModal({ title: "New playlist", placeholder: "My playlist", confirmLabel: "Create" });
    if (!name) return null;
    try {
      const pl = await api("/api/playlists", { method: "POST", body: { name } });
      if (thenAddTrack) {
        await api(`/api/playlists/${pl.id}/tracks`, { method: "POST", body: trackPayload(thenAddTrack) });
        toast(`Added to "${pl.name}"`, { type: "success" });
      } else {
        toast(`Playlist "${pl.name}" created`, { type: "success" });
      }
      await refreshPlaylists();
      if (!thenAddTrack) navigate({ name: "playlist", id: pl.id });
      return pl;
    } catch (err) {
      toast(err.message, { type: "error" });
      return null;
    }
  }
  $("#newPlaylistBtn").onclick = () => createPlaylistFlow();
  $("#newPlaylistBtn2").onclick = () => createPlaylistFlow();

  // ---------------------------------------------------------------- views
  const MOODS = [
    { label: "Lo-fi Chill", q: "lofi hip hop beats to relax", emoji: "🌙", c: ["#6366f1", "#8b5cf6"] },
    { label: "Bollywood Hits", q: "latest bollywood songs", emoji: "🎬", c: ["#f97316", "#ef4444"] },
    { label: "Acoustic", q: "acoustic covers popular songs", emoji: "🎸", c: ["#d97706", "#f59e0b"] },
    { label: "Synthwave", q: "synthwave mix", emoji: "🌆", c: ["#ec4899", "#8b5cf6"] },
    { label: "Focus Piano", q: "relaxing piano music for studying", emoji: "🎹", c: ["#0ea5e9", "#6366f1"] },
    { label: "Deep House", q: "deep house mix", emoji: "🎧", c: ["#14b8a6", "#0ea5e9"] },
    { label: "Kannada Hits", q: "kannada hit songs", emoji: "🎶", c: ["#eab308", "#f97316"] },
    { label: "Workout", q: "workout motivation music", emoji: "💪", c: ["#ef4444", "#f43f5e"] },
  ];

  function navigate(view, { push = true } = {}) {
    state.view = view;
    if (push) {
      const hash = view.name === "playlist" ? `#/playlist/${view.id}` : view.name === "search" ? `#/search/${encodeURIComponent(view.q || "")}` : `#/${view.name}`;
      if (location.hash !== hash) history.pushState(null, "", hash);
    }
    $("#sidebar").classList.remove("open");
    renderSidebar();
    renderView();
    content.scrollTop = 0;
  }

  function viewFromHash() {
    const h = location.hash.replace(/^#\/?/, "");
    if (h.startsWith("playlist/")) return { name: "playlist", id: Number(h.split("/")[1]) };
    if (h.startsWith("search/")) return { name: "search", q: decodeURIComponent(h.slice(7)) };
    if (["liked", "recent", "home"].includes(h)) return { name: h };
    return { name: "home" };
  }
  window.addEventListener("popstate", () => navigate(viewFromHash(), { push: false }));

  function renderView() {
    const v = state.view;
    if (v.name === "home") return renderHome();
    if (v.name === "search") return renderSearch(v.q);
    if (v.name === "liked") return renderLiked();
    if (v.name === "recent") return renderRecent();
    if (v.name === "playlist") return renderPlaylist(v.id);
    renderHome();
  }

  function greeting() {
    const h = new Date().getHours();
    return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
  }

  function libCardHtml({ action, iconClass, icon, title, sub }) {
    return `
      <button class="lib-card" data-lib="${action}">
        <span class="lib-icon ${iconClass}">${icon}</span>
        <span><span class="lib-title">${esc(title)}</span><div class="lib-sub">${esc(sub)}</div></span>
      </button>`;
  }

  function renderHome() {
    const current = currentTrack();
    const recentCards = state.history.slice(0, 12).map((t, i) => cardHtml(t, i, "history")).join("");
    content.innerHTML = `
      <div class="view">
        <div class="hero">
          <h1>${greeting()}, <span>what’s the vibe?</span></h1>
          <p>Search any song by name — it streams instantly, with no ads and no downloads.</p>
        </div>
        <div class="chips">
          ${MOODS.map((m, i) => `<button class="chip" data-mood="${i}" style="--c1:${m.c[0]};--c2:${m.c[1]}"><span class="chip-emoji">${m.emoji}</span>${esc(m.label)}</button>`).join("")}
        </div>

        <div class="section-head"><h2>Your library</h2></div>
        <div class="lib-cards">
          ${libCardHtml({ action: "liked", iconClass: "liked", icon: I.heart, title: "Liked Songs", sub: `${state.likes.length} song${state.likes.length === 1 ? "" : "s"}` })}
          ${libCardHtml({ action: "recent", iconClass: "recent", icon: I.clock, title: "Recently Played", sub: `${state.history.length} song${state.history.length === 1 ? "" : "s"}` })}
          ${state.playlists.slice(0, 4).map((p) => libCardHtml({ action: "pl-" + p.id, iconClass: "", icon: p.cover ? `<img src="${esc(p.cover)}" alt="" onerror="this.src='${FALLBACK_IMG}'">` : I.list, title: p.name, sub: `Playlist · ${p.track_count} song${p.track_count === 1 ? "" : "s"}` })).join("")}
          ${libCardHtml({ action: "new", iconClass: "new", icon: I.plus, title: "New Playlist", sub: "Create a collection" })}
        </div>

        ${state.history.length ? `
          <div class="section-head"><h2>Jump back in</h2><button class="link" data-lib="recent">See all</button></div>
          <div class="cards">${recentCards}</div>` : ""}
      </div>`;
    highlightPlaying();
    void current;
  }

  function cardHtml(t, i, source) {
    return `
      <button class="card" data-card-index="${i}" data-card-source="${source}" data-vid="${esc(t.video_id)}">
        <span class="card-art">
          <img src="${esc(thumb(t))}" alt="" loading="lazy" onerror="this.src='${FALLBACK_IMG}'">
          <span class="card-play">${I.play}</span>
        </span>
        <span class="card-title">${esc(t.title)}</span>
        <span class="card-sub">${esc(t.artist || "")}${t.duration_text ? " · " + esc(t.duration_text) : ""}</span>
      </button>`;
  }

  content.addEventListener("click", async (e) => {
    const mood = e.target.closest("[data-mood]");
    if (mood) { const m = MOODS[Number(mood.dataset.mood)]; runSearch(m.q); return; }

    const lib = e.target.closest("[data-lib]");
    if (lib) {
      const a = lib.dataset.lib;
      if (a === "new") return createPlaylistFlow();
      if (a.startsWith("pl-")) return navigate({ name: "playlist", id: Number(a.slice(3)) });
      return navigate({ name: a });
    }

    const card = e.target.closest("[data-card-index]");
    if (card) {
      const list = card.dataset.cardSource === "history" ? state.history : state.searchResults;
      playFromList(list, Number(card.dataset.cardIndex), card.dataset.cardSource === "history" ? "Recently Played" : "Search results");
      return;
    }

    const actionBtn = e.target.closest("[data-action]");
    if (actionBtn) { e.stopPropagation(); return handleTrackAction(actionBtn, e); }

    const row = e.target.closest(".track-row");
    if (row && !e.target.closest("button")) {
      const list = currentViewTracks();
      const idx = Number(row.dataset.index);
      if (list) playFromList(list.tracks, idx, list.source);
    }
  });

  // Context of the list currently displayed (for click-to-play → sequential queue)
  let viewContext = null;
  function currentViewTracks() { return viewContext; }

  function skeletonHtml(n = 8) {
    return `<div class="skeleton-list">${Array.from({ length: n }, (_, i) => `
      <div class="skeleton-row"><div class="sk thumb"></div>
        <div style="flex:1;display:flex;flex-direction:column;gap:8px">
          <div class="sk line" style="width:${55 + ((i * 13) % 35)}%"></div>
          <div class="sk line" style="width:${25 + ((i * 7) % 20)}%;height:10px"></div>
        </div></div>`).join("")}</div>`;
  }

  function stateHtml({ icon, title, text, error = false, action = "" }) {
    return `<div class="state ${error ? "error" : ""}"><div class="state-icon">${icon}</div><h3>${esc(title)}</h3><p>${esc(text)}</p>${action}</div>`;
  }

  // ---------------------------------------------------------------- search
  const searchInput = $("#searchInput");
  const searchClear = $("#searchClear");
  let searchAbort = null;

  $("#searchForm").addEventListener("submit", (e) => {
    e.preventDefault();
    runSearch(searchInput.value);
  });
  searchInput.addEventListener("input", () => searchClear.classList.toggle("hidden", !searchInput.value));
  searchClear.onclick = () => {
    searchInput.value = "";
    searchClear.classList.add("hidden");
    searchInput.focus();
  };

  function runSearch(q) {
    const query = (q || "").trim();
    searchInput.value = query;
    searchClear.classList.toggle("hidden", !query);
    if (!query) {
      toast("Type a song name to search.", { type: "error" });
      searchInput.focus();
      return;
    }
    navigate({ name: "search", q: query });
    searchInput.blur();
  }

  async function renderSearch(q) {
    state.searchQuery = q || "";
    viewContext = null;
    searchInput.value = state.searchQuery;
    searchClear.classList.toggle("hidden", !state.searchQuery);
    if (!state.searchQuery) {
      content.innerHTML = stateHtml({ icon: I.search, title: "Search for a song", text: "Type a song name, artist or mood in the search bar above." });
      return;
    }
    content.innerHTML = `
      <div class="view">
        <div class="view-head"><div><h1>Searching…</h1><p>Looking for “${esc(state.searchQuery)}” on YouTube</p></div></div>
        ${skeletonHtml()}
      </div>`;
    if (searchAbort) searchAbort.abort();
    searchAbort = new AbortController();
    const query = state.searchQuery;
    try {
      const data = await api(`/api/search?q=${encodeURIComponent(query)}&limit=20`, { signal: searchAbort.signal });
      if (state.view.name !== "search" || state.view.q !== query) return;
      state.searchResults = data.results || [];
      if (!state.searchResults.length) {
        content.innerHTML = `<div class="view"><div class="view-head"><div><h1>No results</h1><p>for “${esc(query)}”</p></div></div>
          ${stateHtml({ icon: I.search, title: "No songs found", text: "Try a different spelling, add the artist name, or pick one of the moods on the Home page." })}</div>`;
        return;
      }
      viewContext = { tracks: state.searchResults, source: `Search: ${query}` };
      content.innerHTML = `
        <div class="view">
          <div class="view-head">
            <div><h1>Results for “${esc(query)}”</h1><p>${state.searchResults.length} songs from YouTube</p></div>
            <div class="view-actions">
              <button class="btn primary" data-action="play-all">${I.play} Play all</button>
              <button class="btn" data-action="shuffle-all">${I.shuffle} Shuffle</button>
            </div>
          </div>
          ${trackListHtml(state.searchResults, { context: "search" })}
        </div>`;
      highlightPlaying();
    } catch (err) {
      if (err.name === "AbortError") return;
      content.innerHTML = `<div class="view"><div class="view-head"><div><h1>Search failed</h1><p>for “${esc(query)}”</p></div></div>
        ${stateHtml({ icon: I.alert, error: true, title: "Couldn't search YouTube", text: err.message + " If this keeps happening, update yt-dlp (pip install -U yt-dlp) and restart.", action: `<button class="btn" data-retry-search>Try again</button>` })}</div>`;
      $("[data-retry-search]")?.addEventListener("click", () => renderSearch(query));
    }
  }

  // ---------------------------------------------------------------- track list rendering
  function trackListHtml(tracks, { context }) {
    const isPlaylist = context === "playlist";
    return `
      <div class="track-list">
        <div class="track-list-header">
          <div style="text-align:center">#</div><div>Title</div><div>Channel</div><div class="col-dur">${I.clock.replace("<svg", '<svg style="width:15px;height:15px;display:inline"')}</div><div></div>
        </div>
        ${tracks.map((t, i) => trackRowHtml(t, i, context)).join("")}
      </div>`;
    void isPlaylist;
  }

  function trackRowHtml(t, i, context) {
    const liked = state.likedIds.has(t.video_id);
    const playlistActions = context === "playlist" ? `
        <button class="icon-btn secondary-action" data-action="move-up" title="Move up" ${i === 0 ? "disabled" : ""}>${I.up}</button>
        <button class="icon-btn secondary-action" data-action="move-down" title="Move down">${I.down}</button>
        <button class="icon-btn" data-action="remove" title="Remove from playlist">${I.trash}</button>` : "";
    const historyActions = context === "recent" ? "" : "";
    return `
      <div class="track-row" data-index="${i}" data-vid="${esc(t.video_id)}" ${isPlaylistRow(context) ? `draggable="true" data-row-id="${t.id}"` : ""}>
        <div class="col-index">
          <span class="num">${i + 1}</span>
          <span class="eq"><span></span><span></span><span></span></span>
          <span class="row-play">${I.play}</span>
        </div>
        <div class="col-title" title="Play">
          <span class="t-thumb"><img src="${esc(thumb(t))}" alt="" loading="lazy" onerror="this.src='${FALLBACK_IMG}'"></span>
          <span class="t-text">
            <div class="t-title">${esc(t.title)}</div>
            <div class="t-artist-mobile">${esc(t.artist || "")}${t.duration_text ? " · " + esc(t.duration_text) : ""}</div>
          </span>
        </div>
        <div class="col-artist">${esc(t.artist || "")}</div>
        <div class="col-dur">${esc(t.duration_text || fmtTime(t.duration) || "")}</div>
        <div class="col-actions">
          <button class="icon-btn like-btn ${liked ? "liked" : ""}" data-action="like" title="${liked ? "Remove from Liked Songs" : "Save to Liked Songs"}">${I.heart}</button>
          <button class="icon-btn secondary-action" data-action="enqueue" title="Add to queue">${I.queue}</button>
          <button class="icon-btn secondary-action" data-action="add-to-playlist" data-popover-anchor title="Add to playlist">${I.plus}</button>
          ${playlistActions}${historyActions}
          ${isPlaylistRow(context) ? `<span class="icon-btn drag-handle secondary-action" title="Drag to reorder">${I.grip}</span>` : ""}
        </div>
      </div>`;
  }
  const isPlaylistRow = (context) => context === "playlist";

  function highlightPlaying() {
    const cur = currentTrack();
    $$(".track-row").forEach((r) => {
      const isCur = !!cur && r.dataset.vid === cur.video_id;
      r.classList.toggle("current", isCur);
      $(".eq", r)?.classList.toggle("paused", audio.paused);
    });
    $$(".card").forEach((c) => c.classList.toggle("playing", !!cur && c.dataset.vid === cur.video_id));
  }

  async function handleTrackAction(btn, e) {
    const action = btn.dataset.action;
    if (action === "play-all" || action === "shuffle-all") {
      const ctx = viewContext;
      if (!ctx || !ctx.tracks.length) return toast("Nothing to play here yet.");
      if (action === "shuffle-all" && !state.shuffle) toggleShuffle(true);
      playFromList(ctx.tracks, action === "shuffle-all" ? Math.floor(Math.random() * ctx.tracks.length) : 0, ctx.source);
      return;
    }
    const row = btn.closest(".track-row");
    const ctx = viewContext;
    if (!row || !ctx) return;
    const idx = Number(row.dataset.index);
    const track = ctx.tracks[idx];
    if (!track) return;

    if (action === "like") return toggleLike(track);
    if (action === "enqueue") {
      enqueue(track);
      return;
    }
    if (action === "add-to-playlist") return showPlaylistPicker(btn, track);
    if (action === "remove") return removeFromPlaylist(ctx.playlistId, track);
    if (action === "move-up") return moveTrack(ctx.playlistId, idx, idx - 1);
    if (action === "move-down") return moveTrack(ctx.playlistId, idx, idx + 1);
    void e;
  }

  function showPlaylistPicker(anchor, track) {
    const items = state.playlists
      .map((p) => `<button class="popover-item" data-pick="${p.id}">${I.list}<span>${esc(p.name)}</span></button>`)
      .join("");
    const pop = openPopover(anchor, `
      <div class="popover-title">Add to playlist</div>
      <button class="popover-item" data-pick="new">${I.plus}<span>New playlist</span></button>
      ${items ? '<div class="popover-sep"></div><div class="popover-scroll">' + items + "</div>" : ""}`);
    pop.onclick = async (ev) => {
      const pick = ev.target.closest("[data-pick]")?.dataset.pick;
      if (!pick) return;
      closePopover();
      if (pick === "new") return createPlaylistFlow(track);
      const pl = state.playlists.find((p) => p.id === Number(pick));
      try {
        await api(`/api/playlists/${pick}/tracks`, { method: "POST", body: trackPayload(track) });
        toast(`Added to "${pl ? pl.name : "playlist"}"`, { type: "success" });
        await refreshPlaylists();
        if (state.view.name === "playlist" && state.view.id === Number(pick)) renderPlaylist(Number(pick));
      } catch (err) {
        toast(err.message, { type: "error" });
      }
    };
  }

  // ---------------------------------------------------------------- likes
  async function toggleLike(track) {
    const liked = state.likedIds.has(track.video_id);
    try {
      if (liked) {
        await api(`/api/likes/${encodeURIComponent(track.video_id)}`, { method: "DELETE" });
        state.likedIds.delete(track.video_id);
        toast("Removed from Liked Songs");
      } else {
        await api(`/api/likes/${encodeURIComponent(track.video_id)}`, { method: "POST", body: trackPayload(track) });
        state.likedIds.add(track.video_id);
        toast("Added to Liked Songs", { type: "success" });
      }
      state.likes = await api("/api/likes");
      renderSidebar();
      if (state.view.name === "liked") renderLiked();
      else syncLikeButtons();
    } catch (err) {
      toast(err.message, { type: "error" });
    }
  }

  function syncLikeButtons() {
    $$(".track-row").forEach((r) => {
      const b = $('.like-btn', r);
      if (b) b.classList.toggle("liked", state.likedIds.has(r.dataset.vid));
    });
    const cur = currentTrack();
    $("#playerLike").classList.toggle("liked", !!cur && state.likedIds.has(cur.video_id));
  }

  $("#playerLike").onclick = () => { const cur = currentTrack(); if (cur) toggleLike(cur); };

  // ---------------------------------------------------------------- collection views
  function collectionHero({ kind, name, stats, coverClass, coverInner, actions }) {
    return `
      <div class="playlist-hero">
        <div class="playlist-cover ${coverClass}">${coverInner}</div>
        <div class="playlist-info">
          <div class="playlist-kind">${esc(kind)}</div>
          <div class="playlist-name">${esc(name)}</div>
          <div class="playlist-stats">${stats}</div>
        </div>
      </div>
      <div class="playlist-toolbar">${actions}</div>`;
  }

  function totalDurationText(tracks) {
    const total = tracks.reduce((s, t) => s + (t.duration || 0), 0);
    if (!total) return "";
    const h = Math.floor(total / 3600), m = Math.round((total % 3600) / 60);
    return " · " + (h ? `${h} hr ${m} min` : `${m} min`);
  }

  async function renderLiked() {
    viewContext = null;
    try { state.likes = await api("/api/likes"); state.likedIds = new Set(state.likes.map((l) => l.video_id)); } catch (err) { toast(err.message, { type: "error" }); }
    if (state.view.name !== "liked") return;
    renderSidebar();
    const tracks = state.likes;
    viewContext = { tracks, source: "Liked Songs" };
    content.innerHTML = `
      <div class="view playlist-view">
        ${collectionHero({
          kind: "Playlist", name: "Liked Songs",
          stats: `${tracks.length} song${tracks.length === 1 ? "" : "s"}${totalDurationText(tracks)}`,
          coverClass: "liked", coverInner: I.heart,
          actions: `
            <button class="big-play" data-action="play-all" title="Play all" ${tracks.length ? "" : "disabled"}>${I.play}</button>
            <button class="btn" data-action="shuffle-all" ${tracks.length ? "" : "disabled"}>${I.shuffle} Shuffle</button>`,
        })}
        ${tracks.length ? trackListHtml(tracks, { context: "liked" }) : stateHtml({ icon: I.heart, title: "Songs you like will appear here", text: "Tap the heart next to any song to save it to your Liked Songs." })}
      </div>`;
    highlightPlaying();
  }

  async function renderRecent() {
    viewContext = null;
    try { state.history = await api("/api/history?limit=50"); } catch (err) { toast(err.message, { type: "error" }); }
    if (state.view.name !== "recent") return;
    const tracks = state.history;
    viewContext = { tracks, source: "Recently Played" };
    content.innerHTML = `
      <div class="view playlist-view">
        ${collectionHero({
          kind: "History", name: "Recently Played",
          stats: `${tracks.length} song${tracks.length === 1 ? "" : "s"}`,
          coverClass: "recent", coverInner: I.clock,
          actions: `
            <button class="big-play" data-action="play-all" title="Play all" ${tracks.length ? "" : "disabled"}>${I.play}</button>
            <button class="btn" data-action="shuffle-all" ${tracks.length ? "" : "disabled"}>${I.shuffle} Shuffle</button>
            ${tracks.length ? `<button class="btn danger" id="clearHistoryBtn">${I.trash} Clear history</button>` : ""}`,
        })}
        ${tracks.length ? trackListHtml(tracks, { context: "recent" }) : stateHtml({ icon: I.clock, title: "Nothing played yet", text: "Songs you play will show up here so you can quickly find them again." })}
      </div>`;
    $("#clearHistoryBtn")?.addEventListener("click", async () => {
      const ok = await confirmModal({ title: "Clear recently played?", description: "This removes your listening history.", confirmLabel: "Clear" });
      if (!ok) return;
      try { await api("/api/history", { method: "DELETE" }); toast("History cleared"); renderRecent(); } catch (err) { toast(err.message, { type: "error" }); }
    });
    highlightPlaying();
  }

  // ---------------------------------------------------------------- playlist view
  let currentPlaylist = null;

  async function renderPlaylist(id) {
    viewContext = null;
    content.innerHTML = `<div class="view">${skeletonHtml(6)}</div>`;
    let pl;
    try {
      pl = await api(`/api/playlists/${id}`);
    } catch (err) {
      if (state.view.name !== "playlist" || state.view.id !== id) return;
      content.innerHTML = stateHtml({ icon: I.alert, error: true, title: "Playlist unavailable", text: err.message, action: '<button class="btn" onclick="location.hash=\'#/home\'">Back to Home</button>' });
      return;
    }
    if (state.view.name !== "playlist" || state.view.id !== id) return;
    currentPlaylist = pl;
    const tracks = pl.tracks || [];
    viewContext = { tracks, source: pl.name, playlistId: pl.id };
    const covers = pl.covers || [];
    const coverInner = covers.length ? coverHtml(covers, I.list) : I.list;
    content.innerHTML = `
      <div class="view playlist-view">
        ${collectionHero({
          kind: "Playlist", name: pl.name,
          stats: `${tracks.length} song${tracks.length === 1 ? "" : "s"}${totalDurationText(tracks)}`,
          coverClass: covers.length >= 4 ? "mosaic" : "", coverInner,
          actions: `
            <button class="big-play" data-action="play-all" title="Play all" ${tracks.length ? "" : "disabled"}>${I.play}</button>
            <button class="btn" data-action="shuffle-all" ${tracks.length ? "" : "disabled"}>${I.shuffle} Shuffle</button>
            <button class="btn" id="renamePlaylistBtn">${I.edit} Rename</button>
            <button class="btn" id="clearPlaylistBtn" ${tracks.length ? "" : "disabled"} title="Remove all songs from this playlist">${I.clear} Clear playlist</button>
            <button class="btn danger" id="deletePlaylistBtn">${I.trash} Delete</button>`,
        })}
        ${tracks.length
          ? trackListHtml(tracks, { context: "playlist" })
          : stateHtml({ icon: I.list, title: "This playlist is empty", text: "Search for songs and use the + button on any track to add it here.", action: '<button class="btn primary" id="emptySearchBtn">Find songs</button>' })}
      </div>`;

    $("#emptySearchBtn")?.addEventListener("click", () => { searchInput.focus(); });
    $("#renamePlaylistBtn").onclick = async () => {
      const name = await promptModal({ title: "Rename playlist", value: pl.name, confirmLabel: "Rename" });
      if (!name || name === pl.name) return;
      try {
        await api(`/api/playlists/${pl.id}`, { method: "PATCH", body: { name } });
        toast("Playlist renamed", { type: "success" });
        await refreshPlaylists();
        renderPlaylist(pl.id);
      } catch (err) { toast(err.message, { type: "error" }); }
    };
    $("#deletePlaylistBtn").onclick = async () => {
      const ok = await confirmModal({ title: `Delete "${pl.name}"?`, description: "This permanently deletes the playlist and its song list.", confirmLabel: "Delete" });
      if (!ok) return;
      try {
        await api(`/api/playlists/${pl.id}`, { method: "DELETE" });
        toast(`Deleted "${pl.name}"`);
        await refreshPlaylists();
        navigate({ name: "home" });
      } catch (err) { toast(err.message, { type: "error" }); }
    };
    $("#clearPlaylistBtn").onclick = () => clearPlaylist(pl);
    highlightPlaying();
    enableDragReorder(pl.id);
  }

  async function clearPlaylist(pl) {
    const snapshot = (pl.tracks || []).map(trackPayload);
    if (!snapshot.length) return;
    const ok = await confirmModal({
      title: `Clear "${pl.name}"?`,
      description: `This removes all ${snapshot.length} song${snapshot.length === 1 ? "" : "s"} from the playlist. The playlist itself is kept, and you can undo right after.`,
      confirmLabel: "Clear playlist",
    });
    if (!ok) return;
    try {
      await api(`/api/playlists/${pl.id}/tracks`, { method: "DELETE" });
      await refreshPlaylists();
      if (state.view.name === "playlist" && state.view.id === pl.id) renderPlaylist(pl.id);
      toast(`Cleared ${snapshot.length} song${snapshot.length === 1 ? "" : "s"} from "${pl.name}"`, {
        duration: 8000,
        actionLabel: "Undo",
        onAction: async () => {
          try {
            await api(`/api/playlists/${pl.id}/tracks/restore`, { method: "POST", body: snapshot });
            toast("Playlist restored", { type: "success" });
            await refreshPlaylists();
            if (state.view.name === "playlist" && state.view.id === pl.id) renderPlaylist(pl.id);
          } catch (err) { toast(err.message, { type: "error" }); }
        },
      });
    } catch (err) { toast(err.message, { type: "error" }); }
  }

  async function removeFromPlaylist(playlistId, track) {
    try {
      await api(`/api/playlists/${playlistId}/tracks/${track.id}`, { method: "DELETE" });
      toast(`Removed "${track.title}"`);
      await refreshPlaylists();
      renderPlaylist(playlistId);
    } catch (err) { toast(err.message, { type: "error" }); }
  }

  async function saveOrder(playlistId, rowIds) {
    try {
      await api(`/api/playlists/${playlistId}/reorder`, { method: "PUT", body: { track_ids: rowIds } });
    } catch (err) { toast(err.message, { type: "error" }); }
    renderPlaylist(playlistId);
  }

  function moveTrack(playlistId, from, to) {
    const tracks = currentPlaylist && currentPlaylist.id === playlistId ? currentPlaylist.tracks : null;
    if (!tracks || to < 0 || to >= tracks.length) return;
    const ids = tracks.map((t) => t.id);
    const [moved] = ids.splice(from, 1);
    ids.splice(to, 0, moved);
    saveOrder(playlistId, ids);
  }

  function enableDragReorder(playlistId) {
    let dragRow = null;
    $$(".track-row[draggable]").forEach((row) => {
      row.addEventListener("dragstart", (e) => {
        dragRow = row;
        row.classList.add("dragging");
        e.dataTransfer.effectAllowed = "move";
        try { e.dataTransfer.setData("text/plain", row.dataset.rowId); } catch { /* ignore */ }
      });
      row.addEventListener("dragend", () => { row.classList.remove("dragging"); $$(".drag-over").forEach((r) => r.classList.remove("drag-over")); dragRow = null; });
      row.addEventListener("dragover", (e) => { if (!dragRow || dragRow === row) return; e.preventDefault(); row.classList.add("drag-over"); });
      row.addEventListener("dragleave", () => row.classList.remove("drag-over"));
      row.addEventListener("drop", (e) => {
        e.preventDefault();
        row.classList.remove("drag-over");
        if (!dragRow || dragRow === row) return;
        moveTrack(playlistId, Number(dragRow.dataset.index), Number(row.dataset.index));
      });
    });
  }

  // =====================================================================
  //  Playback engine
  // =====================================================================
  const currentTrack = () => (state.index >= 0 && state.index < state.queue.length ? state.queue[state.index] : null);

  function shuffledOrder(tracks, startIdx) {
    const rest = tracks.map((_, i) => i).filter((i) => i !== startIdx);
    for (let i = rest.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [rest[i], rest[j]] = [rest[j], rest[i]]; }
    return [startIdx, ...rest].map((i) => ({ ...tracks[i] }));
  }

  /** Load a list (search results, playlist, liked songs…) sequentially into the queue and start at startIdx. */
  function playFromList(tracks, startIdx, source) {
    if (!tracks || !tracks.length) return;
    startIdx = Math.max(0, Math.min(startIdx, tracks.length - 1));
    state.queue = state.shuffle ? shuffledOrder(tracks, startIdx) : tracks.map((t) => ({ ...t }));
    state.index = state.shuffle ? 0 : startIdx;
    state.queueSource = source || "";
    state.errorSkips = 0;
    state.failedIds.clear();
    playCurrent();
  }

  function enqueue(track) {
    if (!state.queue.length || state.index < 0) {
      state.queue = [{ ...track }];
      state.index = 0;
      state.queueSource = "Queue";
      playCurrent();
      return;
    }
    state.queue.push({ ...track });
    toast(`Added "${track.title}" to queue`);
    renderQueue();
    persistQueue();
  }

  function playCurrent({ autoplay = true } = {}) {
    const t = currentTrack();
    if (!t) return;
    const token = ++state.playToken;
    clearTimeout(state.skipTimer);
    if (embed.active) stopEmbed();
    audio.src = `/api/stream/${encodeURIComponent(t.video_id)}?t=${Date.now()}`;
    audio.load();
    updatePlayerUI();
    renderQueue();
    highlightPlaying();
    persistQueue();
    if (autoplay) {
      setLoading(true);
      audio.play().then(() => {
        if (token !== state.playToken) return;
      }).catch((err) => {
        setLoading(false);
        if (err && err.name === "NotAllowedError") toast("Press play to start listening.");
      });
    }
    api("/api/history", { method: "POST", body: trackPayload(t) })
      .then(() => api("/api/history?limit=50"))
      .then((h) => { state.history = h; if (state.view.name === "home") renderHome(); })
      .catch(() => {});
  }

  function needsReload() {
    // Media error, nothing loaded yet, or a source that never produced data -> reload instead of calling play() on a dead element.
    if (audio.error) return true;
    if (!audio.getAttribute("src") || !audio.src) return true;
    if (audio.networkState === HTMLMediaElement.NETWORK_NO_SOURCE) return true;
    if (audio.readyState === 0 && audio.paused && !state.loading) return true;
    return false;
  }

  function togglePlay() {
    if (!currentTrack()) {
      if (state.history.length) { playFromList(state.history, 0, "Recently Played"); }
      else toast("Search for a song to start listening.");
      return;
    }
    if (embed.active) {
      if (embed.playing) embed.player.pauseVideo(); else embed.player.playVideo();
      return;
    }
    if (needsReload()) {
      state.errorSkips = 0;
      clearTimeout(state.skipTimer);
      playCurrent();
      return;
    }
    if (audio.paused || audio.ended) {
      if (audio.ended) audio.currentTime = 0;
      setLoading(true);
      const token = state.playToken;
      audio.play().catch((err) => {
        if (token !== state.playToken) return;
        setLoading(false);
        if (err && err.name === "NotAllowedError") {
          toast("Your browser blocked playback. Click play again.");
        } else if (err && err.name !== "AbortError") {
          // The element could not resume (e.g. source failed) -> reload the track.
          playCurrent();
        }
      });
    } else {
      audio.pause();
    }
  }

  function next({ auto = false } = {}) {
    if (!state.queue.length) return;
    if (auto && state.repeat === "one") {
      if (embed.active) { embed.player.seekTo(0, true); embed.player.playVideo(); }
      else { audio.currentTime = 0; audio.play().catch(() => {}); }
      return;
    }
    if (state.index < state.queue.length - 1) {
      state.index++;
    } else if (state.repeat === "all" || (!auto && state.queue.length > 1)) {
      state.index = 0;
    } else {
      if (auto) { audio.pause(); audio.currentTime = 0; updateProgress(); }
      else toast("End of queue");
      updatePlayerUI();
      return;
    }
    playCurrent();
  }

  function prev() {
    if (!state.queue.length) return;
    if (embed.active ? embedTime() > 3 : audio.currentTime > 3) {
      if (embed.active) embed.player.seekTo(0, true); else audio.currentTime = 0;
      return;
    }
    if (state.index > 0) state.index--;
    else if (state.repeat === "all") state.index = state.queue.length - 1;
    else { if (embed.active) embed.player.seekTo(0, true); else audio.currentTime = 0; return; }
    playCurrent();
  }

  function setLoading(v) {
    state.loading = v;
    $("#playBtn").classList.toggle("loading", v);
    const artist = $("#playerArtist");
    const t = currentTrack();
    if (t) artist.textContent = v ? "Loading audio…" : t.artist || "";
  }

  function updatePlayButton() {
    const playing = embed.active ? embed.playing : (!audio.paused && !audio.ended);
    $(".icon-play", $("#playBtn")).classList.toggle("hidden", playing);
    $(".icon-pause", $("#playBtn")).classList.toggle("hidden", !playing);
    $("#playBtn").setAttribute("aria-label", playing ? "Pause" : "Play");
    $$(".track-row.current .eq").forEach((eq) => eq.classList.toggle("paused", !playing));
  }

  function updatePlayerUI() {
    const t = currentTrack();
    const art = $("#playerArt");
    if (!t) {
      art.innerHTML = I.music;
      $("#playerTitle").textContent = "Nothing playing";
      $("#playerArtist").textContent = "Search for a song to start";
      $("#playerLike").disabled = true;
      document.title = "WaveTube — Ad-free YouTube Music Player";
    } else {
      art.innerHTML = `<img src="${esc(thumb(t))}" alt="" onerror="this.src='${FALLBACK_IMG}'">`;
      $("#playerTitle").textContent = t.title;
      $("#playerTitle").title = t.title;
      $("#playerArtist").textContent = t.artist || "";
      $("#playerLike").disabled = false;
      document.title = `${t.title} · WaveTube`;
      if ("mediaSession" in navigator) {
        try {
          navigator.mediaSession.metadata = new MediaMetadata({ title: t.title, artist: t.artist || "", artwork: [{ src: thumb(t), sizes: "480x360", type: "image/jpeg" }] });
        } catch { /* ignore */ }
      }
    }
    syncLikeButtons();
    const upcoming = Math.max(0, state.queue.length - state.index - 1);
    $("#queueBadge").textContent = upcoming;
    $("#queueBadge").classList.toggle("hidden", upcoming === 0);
    $("#shuffleBtn").classList.toggle("active", state.shuffle);
    $("#repeatBtn").classList.toggle("active", state.repeat !== "off");
    $("#repeatBtn").title = `Repeat: ${state.repeat}`;
    $("#repeatOne").classList.toggle("hidden", state.repeat !== "one");
    updatePlayButton();
  }

  function updateProgress() {
    const dur = embed.active ? (embedDuration() || currentTrack()?.duration || 0)
      : (isFinite(audio.duration) && audio.duration > 0 ? audio.duration : currentTrack()?.duration || 0);
    const cur = embed.active ? embedTime() : (audio.currentTime || 0);
    if (!state.seeking) {
      const pct = dur ? Math.min(100, (cur / dur) * 100) : 0;
      $("#seekFill").style.width = pct + "%";
      $("#seekThumb").style.left = pct + "%";
      $("#timeCurrent").textContent = fmtTime(cur);
    }
    $("#timeTotal").textContent = fmtTime(dur);
    try {
      if (audio.buffered.length && dur) {
        $("#seekBuffer").style.width = Math.min(100, (audio.buffered.end(audio.buffered.length - 1) / dur) * 100) + "%";
      }
    } catch { /* ignore */ }
  }

  // ---- audio events
  audio.addEventListener("play", () => { updatePlayButton(); });
  audio.addEventListener("pause", () => { updatePlayButton(); });
  audio.addEventListener("playing", () => { setLoading(false); state.errorSkips = 0; updatePlayButton(); });
  audio.addEventListener("waiting", () => setLoading(true));
  audio.addEventListener("canplay", () => setLoading(false));
  audio.addEventListener("timeupdate", updateProgress);
  audio.addEventListener("durationchange", updateProgress);
  audio.addEventListener("progress", updateProgress);
  audio.addEventListener("ended", () => { state.errorSkips = 0; next({ auto: true }); });
  const stripAnsi = (s) => String(s ?? "").replace(/(?:\u001b|\x1b|\\x1b|\\u001b|\\033)\[[0-9;]*[A-Za-z]/g, "").replace(/\u001b/g, "").trim();

  audio.addEventListener("error", async () => {
    if (!audio.getAttribute("src") || !currentTrack()) return;
    setLoading(false);
    const t = currentTrack();
    const token = state.playToken;
    let reason = "This track couldn't be streamed.";
    try {
      // The <audio> element hides HTTP status codes, so probe the endpoint for a readable error.
      const res = await fetch(`/api/stream/${encodeURIComponent(t.video_id)}`, { headers: { Range: "bytes=0-1" } });
      if (!res.ok) {
        const data = await res.json().catch(() => null);
        if (data && data.detail) reason = data.detail;
      } else {
        reason = "The audio stream was interrupted or is in an unsupported format.";
      }
      try { await res.body?.cancel(); } catch { /* ignore */ }
    } catch { reason = "Cannot reach the WaveTube server."; }
    if (token !== state.playToken) return;
    clientLog("server_stream_failed", { video_id: t.video_id, reason });
    if (embed.failedIds.has(t.video_id) || !(await startEmbed(t, token))) {
      if (token !== state.playToken) return;
      handleStreamFailure(t, stripAnsi(reason));
    }
  });

  // If a track stalls for a long time while loading, tell the user instead of appearing frozen.
  let stallTimer = null;
  audio.addEventListener("waiting", () => {
    clearTimeout(stallTimer);
    stallTimer = setTimeout(() => {
      if (state.loading && currentTrack()) toast("Still loading audio… YouTube can take a few seconds to respond.", { duration: 3000 });
    }, 8000);
  });
  audio.addEventListener("playing", () => clearTimeout(stallTimer));

  function handleStreamFailure(track, reason) {
    state.failedIds.add(track.video_id);
    // Look for the next track in the queue that has not already failed.
    let nextIdx = -1;
    for (let i = state.index + 1; i < state.queue.length; i++) {
      if (!state.failedIds.has(state.queue[i].video_id)) { nextIdx = i; break; }
    }
    state.errorSkips++;
    if (nextIdx >= 0 && state.errorSkips <= 3) {
      toast(`"${track.title}" failed: ${reason} Skipping to the next track…`, {
        type: "error", duration: 6000, actionLabel: "Retry",
        onAction: () => { clearTimeout(state.skipTimer); state.errorSkips = 0; state.failedIds.delete(track.video_id); if (currentTrack() === track) playCurrent(); },
      });
      clearTimeout(state.skipTimer);
      state.skipTimer = setTimeout(() => {
        if (currentTrack() !== track) return;
        state.index = nextIdx;
        playCurrent();
      }, 1500);
    } else {
      toast(`"${track.title}" failed: ${reason} Press play to retry.`, {
        type: "error", duration: 10000, actionLabel: "Retry",
        onAction: () => { state.errorSkips = 0; state.failedIds.clear(); playCurrent(); },
      });
    }
    updatePlayButton();
  }


  // ---------------------------------------------------------------------
  // Browser playback fallback.
  // If the server cannot fetch audio from YouTube (e.g. YouTube refuses streams to cloud
  // servers), play the track with YouTube's embedded player inside this page instead.
  // The phone/PC browser talks to YouTube directly, so the server's IP does not matter.
  // ---------------------------------------------------------------------
  function clientLog(event, data = {}) {
    try {
      const body = JSON.stringify({ event, page: location.host, secure: location.protocol === "https:", ...data });
      if (navigator.sendBeacon) navigator.sendBeacon("/api/client-log", new Blob([body], { type: "application/json" }));
      else fetch("/api/client-log", { method: "POST", headers: { "Content-Type": "application/json" }, body, keepalive: true }).catch(() => {});
    } catch { /* logging must never break playback */ }
  }

  const embed = { active: false, playing: false, player: null, ready: null, failedIds: new Set(), tick: null, videoId: null };

  function embedTime() { try { return embed.player?.getCurrentTime?.() || 0; } catch { return 0; } }
  function embedDuration() { try { return embed.player?.getDuration?.() || 0; } catch { return 0; } }

  function loadYouTubeApi() {
    if (embed.ready) return embed.ready;
    embed.ready = new Promise((resolve, reject) => {
      if (window.YT && window.YT.Player) { resolve(window.YT); return; }
      const prev = window.onYouTubeIframeAPIReady;
      window.onYouTubeIframeAPIReady = () => { if (typeof prev === "function") prev(); resolve(window.YT); };
      const tag = document.createElement("script");
      tag.src = "https://www.youtube.com/iframe_api";
      tag.onerror = () => { embed.ready = null; reject(new Error("Could not load the YouTube player.")); };
      document.head.appendChild(tag);
      setTimeout(() => { if (!(window.YT && window.YT.Player)) { embed.ready = null; reject(new Error("YouTube player timed out.")); } }, 15000);
    });
    return embed.ready;
  }

  function stopEmbed() {
    embed.active = false;
    embed.playing = false;
    clearInterval(embed.tick);
    try { embed.player?.stopVideo?.(); } catch { /* ignore */ }
    $("#ytFallback")?.classList.add("hidden");
  }

  async function startEmbed(track, token) {
    let YT;
    try { YT = await loadYouTubeApi(); } catch { return false; }
    if (token !== state.playToken) return true;
    const box = $("#ytFallback");
    box.classList.remove("hidden");
    try {
      if (!embed.player) {
        embed.player = await new Promise((resolve, reject) => {
          const player = new YT.Player("ytFallbackPlayer", {
            width: "100%", height: "100%", videoId: track.video_id,
            playerVars: { autoplay: 1, playsinline: 1, controls: 1, rel: 0, origin: location.origin },
            events: {
              onReady: (e) => resolve(e.target),
              onStateChange: onEmbedState,
              onError: (e) => { if (!embed.player) reject(new Error("embed error")); else onEmbedError(e); },
            },
          });
        });
      } else {
        embed.player.loadVideoById(track.video_id);
      }
    } catch (err) { clientLog("browser_embed_setup_failed", { video_id: track.video_id, error: String(err) }); box.classList.add("hidden"); return false; }
    if (token !== state.playToken) { stopEmbed(); return true; }
    embed.active = true;
    embed.videoId = track.video_id;
    try { embed.player.setVolume(Math.round((state.muted ? 0 : state.volume) * 100)); } catch { /* ignore */ }
    try { embed.player.playVideo(); } catch { /* ignore */ }
    setLoading(false);
    clearInterval(embed.tick);
    embed.tick = setInterval(updateProgress, 500);
    state.errorSkips = 0;
    clientLog("browser_embed_started", { video_id: track.video_id });
    toast("Server couldn't fetch this song from YouTube, so it's playing through YouTube in your browser.", { duration: 5000 });
    // Give the player a moment; if it reports an error, onEmbedError falls back to the normal failure flow.
    return true;
  }

  function onEmbedState(e) {
    if (!embed.active || !window.YT) return;
    const S = YT.PlayerState;
    embed.playing = e.data === S.PLAYING || e.data === S.BUFFERING;
    if (e.data === S.PLAYING) { embed.failedIds.delete(embed.videoId); setLoading(false); }
    updatePlayButton();
    updateProgress();
    if (e.data === S.ENDED) { embed.playing = false; next({ auto: true }); }
  }

  function onEmbedError(e) {
    const code = e && e.data;
    clientLog("browser_embed_error", { video_id: embed.videoId, code, active: embed.active });
    if (!embed.active) return;
    const t = currentTrack();
    if (t) embed.failedIds.add(t.video_id);
    stopEmbed();
    if (t) handleStreamFailure(t, "This track can't be played from YouTube here.");
  }

  $("#ytFallbackClose")?.addEventListener("click", () => $("#ytFallback").classList.add("hidden"));

  // ---- controls
  $("#playBtn").onclick = togglePlay;
  $("#nextBtn").onclick = () => next();
  $("#prevBtn").onclick = prev;

  function toggleShuffle(force) {
    state.shuffle = typeof force === "boolean" ? force : !state.shuffle;
    store.set("shuffle", state.shuffle);
    const cur = currentTrack();
    if (cur && state.queue.length > 1) {
      const upcoming = state.queue.filter((_, i) => i !== state.index);
      if (state.shuffle) {
        for (let i = upcoming.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [upcoming[i], upcoming[j]] = [upcoming[j], upcoming[i]]; }
      }
      state.queue = [cur, ...upcoming];
      state.index = 0;
    }
    updatePlayerUI();
    renderQueue();
    persistQueue();
    toast(state.shuffle ? "Shuffle on" : "Shuffle off", { duration: 1500 });
  }
  $("#shuffleBtn").onclick = () => toggleShuffle();

  $("#repeatBtn").onclick = () => {
    state.repeat = state.repeat === "off" ? "all" : state.repeat === "all" ? "one" : "off";
    store.set("repeat", state.repeat);
    updatePlayerUI();
    toast(`Repeat: ${state.repeat}`, { duration: 1500 });
  };

  // ---- sliders
  function bindSlider(el, onChange, { onStart, onEnd } = {}) {
    const ratio = (e) => {
      const r = el.getBoundingClientRect();
      return Math.max(0, Math.min(1, (e.clientX - r.left) / r.width));
    };
    let dragging = false;
    el.addEventListener("pointerdown", (e) => {
      dragging = true;
      el.classList.add("dragging");
      el.setPointerCapture(e.pointerId);
      onStart && onStart();
      onChange(ratio(e), false);
    });
    el.addEventListener("pointermove", (e) => { if (dragging) onChange(ratio(e), false); });
    const end = (e) => {
      if (!dragging) return;
      dragging = false;
      el.classList.remove("dragging");
      onChange(ratio(e), true);
      onEnd && onEnd();
    };
    el.addEventListener("pointerup", end);
    el.addEventListener("pointercancel", end);
  }

  let seekPreview = 0;
  bindSlider($("#seekSlider"), (r, final) => {
    const dur = isFinite(audio.duration) && audio.duration > 0 ? audio.duration : currentTrack()?.duration || 0;
    seekPreview = r * dur;
    $("#seekFill").style.width = r * 100 + "%";
    $("#seekThumb").style.left = r * 100 + "%";
    $("#timeCurrent").textContent = fmtTime(seekPreview);
    if (final && dur && audio.src) {
      if (embed.active) { try { embed.player.seekTo(seekPreview, true); } catch { /* ignore */ } }
      else { try { audio.currentTime = seekPreview; } catch { /* ignore */ } }
    }
  }, {
    onStart: () => { state.seeking = true; },
    onEnd: () => { state.seeking = false; updateProgress(); },
  });

  function applyVolume() {
    audio.volume = state.muted ? 0 : state.volume;
    if (embed.active && embed.player && embed.player.setVolume) {
      try { embed.player.setVolume(Math.round(audio.volume * 100)); } catch { /* ignore */ }
    }
    const shown = state.muted ? 0 : state.volume;
    $("#volumeFill").style.width = shown * 100 + "%";
    $("#volumeThumb").style.left = shown * 100 + "%";
    $(".icon-vol").classList.toggle("hidden", state.muted || state.volume === 0);
    $(".icon-muted").classList.toggle("hidden", !(state.muted || state.volume === 0));
    store.set("volume", state.volume);
    store.set("muted", state.muted);
  }
  bindSlider($("#volumeSlider"), (r) => { state.volume = r; state.muted = false; applyVolume(); });
  $("#muteBtn").onclick = () => { state.muted = !state.muted; applyVolume(); };

  // ---- queue drawer
  function renderQueue() {
    const body = $("#queueBody");
    const cur = currentTrack();
    $("#queueSource").textContent = state.queueSource ? `Playing from ${state.queueSource}` : "";
    if (!state.queue.length) {
      body.innerHTML = '<div class="queue-empty">Your queue is empty.<br>Play a song or add tracks with the queue button.</div>';
      return;
    }
    const item = (t, i, removable) => `
      <div class="queue-item ${i === state.index ? "current" : ""}" data-qindex="${i}">
        <img src="${esc(thumb(t))}" alt="" loading="lazy" onerror="this.src='${FALLBACK_IMG}'">
        <div class="q-text"><div class="q-title">${esc(t.title)}</div><div class="q-artist">${esc(t.artist || "")}</div></div>
        ${removable ? `<button class="icon-btn" data-qremove="${i}" title="Remove from queue">${I.x}</button>` : ""}
      </div>`;
    let html = "";
    if (cur) html += `<div class="queue-label">Now playing</div>${item(cur, state.index, false)}`;
    const upNext = state.queue.map((t, i) => [t, i]).filter(([, i]) => i > state.index);
    html += `<div class="queue-label">Next up · ${upNext.length}</div>`;
    html += upNext.length ? upNext.map(([t, i]) => item(t, i, true)).join("") : '<div class="queue-empty">No more tracks in the queue.</div>';
    const played = state.queue.map((t, i) => [t, i]).filter(([, i]) => i < state.index);
    if (played.length) {
      html += `<div class="queue-label">Already played</div>` + played.map(([t, i]) => item(t, i, true)).join("");
    }
    body.innerHTML = html;
  }

  $("#queueBody").addEventListener("click", (e) => {
    const rm = e.target.closest("[data-qremove]");
    if (rm) {
      const i = Number(rm.dataset.qremove);
      state.queue.splice(i, 1);
      if (i < state.index) state.index--;
      renderQueue(); updatePlayerUI(); persistQueue();
      return;
    }
    const it = e.target.closest("[data-qindex]");
    if (it) {
      const i = Number(it.dataset.qindex);
      if (i === state.index) return;
      state.index = i;
      state.errorSkips = 0;
      playCurrent();
    }
  });

  function setQueueOpen(open) {
    $("#queueDrawer").classList.toggle("open", open);
    $("#queueDrawer").setAttribute("aria-hidden", String(!open));
    $("#queueBtn").classList.toggle("active", open);
    if (open) renderQueue();
  }
  $("#queueBtn").onclick = () => setQueueOpen(!$("#queueDrawer").classList.contains("open"));
  $("#queueClose").onclick = () => setQueueOpen(false);
  $("#queueClear").onclick = () => {
    const cur = currentTrack();
    state.queue = cur ? [cur] : [];
    state.index = cur ? 0 : -1;
    renderQueue(); updatePlayerUI(); persistQueue();
    toast("Queue cleared");
  };

  function persistQueue() {
    store.set("queue", { queue: state.queue, index: state.index, source: state.queueSource, time: audio.currentTime || 0 });
  }
  setInterval(() => { if (currentTrack() && !audio.paused) persistQueue(); }, 5000);

  function restoreQueue() {
    const saved = store.get("queue", null);
    if (saved && Array.isArray(saved.queue) && saved.queue.length) {
      state.queue = saved.queue;
      state.index = Math.max(0, Math.min(saved.index ?? 0, saved.queue.length - 1));
      state.queueSource = saved.source || "";
      const t = currentTrack();
      if (t) {
        audio.src = `/api/stream/${encodeURIComponent(t.video_id)}`;
        audio.addEventListener("loadedmetadata", () => {
          if (saved.time && saved.time < audio.duration) audio.currentTime = saved.time;
        }, { once: true });
      }
    }
    updatePlayerUI();
    renderQueue();
  }

  // ---- keyboard shortcuts
  document.addEventListener("keydown", (e) => {
    const tag = (e.target.tagName || "").toLowerCase();
    const typing = tag === "input" || tag === "textarea" || e.target.isContentEditable;
    if (e.key === "Escape") { closePopover(); if (!$("#modalBackdrop").classList.contains("hidden")) closeModal(); if (typing) e.target.blur(); return; }
    if (typing) return;
    if (!$("#modalBackdrop").classList.contains("hidden")) return;
    if (e.key === "/") { e.preventDefault(); searchInput.focus(); searchInput.select(); return; }
    if (e.code === "Space") { e.preventDefault(); togglePlay(); return; }
    if (e.key === "ArrowRight" && !e.shiftKey) { e.preventDefault(); if (embed.active) embed.player.seekTo(embedTime() + 5, true); else if (audio.src) audio.currentTime = Math.min(audio.duration || Infinity, audio.currentTime + 5); return; }
    if (e.key === "ArrowLeft" && !e.shiftKey) { e.preventDefault(); if (embed.active) embed.player.seekTo(Math.max(0, embedTime() - 5), true); else if (audio.src) audio.currentTime = Math.max(0, audio.currentTime - 5); return; }
    if (e.shiftKey && (e.key === "N" || e.code === "KeyN")) { e.preventDefault(); next(); return; }
    if (e.shiftKey && (e.key === "P" || e.code === "KeyP")) { e.preventDefault(); prev(); return; }
    if (e.key === "m" || e.key === "M") { state.muted = !state.muted; applyVolume(); }
  });

  $("#sidebarToggle").onclick = () => $("#sidebar").classList.toggle("open");

  if ("mediaSession" in navigator) {
    try {
      navigator.mediaSession.setActionHandler("play", () => audio.play());
      navigator.mediaSession.setActionHandler("pause", () => audio.pause());
      navigator.mediaSession.setActionHandler("nexttrack", () => next());
      navigator.mediaSession.setActionHandler("previoustrack", () => prev());
    } catch { /* ignore */ }
  }

  // ---------------------------------------------------------------- boot
  (async function init() {
    applyVolume();
    restoreQueue();
    await loadLibrary();
    const v = viewFromHash();
    navigate(v, { push: false });
    if (v.name === "search" && v.q) { searchInput.value = v.q; }
    api("/api/health").catch(() => toast("Backend is not responding.", { type: "error" }));
  })();

  // Expose a tiny hook for debugging/testing
  window.WaveTube = { state, playFromList, next, prev, embed };
})();

// AnimeMonitor web app: shows docs/data.json, saves toggles to docs/settings.json via the GitHub API.
const REPO = "Brejslav/AnimeMonitor";
const SETTINGS_PATH = "docs/settings.json";

let data = { franchises: [] };
let ai = { reviews: {}, suggestions: [] };
const AI_HIDE = ["sestrih", "nekanon"];
const VERDICT_CZ = { ok: "hlavní děj", spinoff: "spin-off", sestrih: "sestřih", nekanon: "nekánon", kompilace: "sestřih" };

// "What changed since I last looked": the bot stamps entry.changed, this device remembers what was seen.
const ACK_KEY = "acked_changes";
const ackAtLoad = JSON.parse(localStorage.getItem(ACK_KEY) || "{}");
const openedNow = new Set();  // folders opened in this visit: their dot goes out, rows stay lit
const isChanged = (e) => !e.seen && !isHidden(e) && !!e.changed && e.changed > (ackAtLoad[e.id] || "");
const dotted = (list) => list.some((e) => isChanged(e) && !openedNow.has(e.id));
function ack(list) {
  const a = JSON.parse(localStorage.getItem(ACK_KEY) || "{}");
  for (const e of list) if (e.changed) a[e.id] = e.changed;
  localStorage.setItem(ACK_KEY, JSON.stringify(a));
}
let settings = { franchises: {} };
let settingsSha = null;
let filter = "news";
let query = "";

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

function token() { return localStorage.getItem("gh_token") || ""; }

async function loadSettings() {
  if (token()) {
    const r = await fetch(`https://api.github.com/repos/${REPO}/contents/${SETTINGS_PATH}`, {
      headers: { Authorization: `Bearer ${token()}`, Accept: "application/vnd.github+json" },
      cache: "no-store",
    });
    if (r.ok) {
      const j = await r.json();
      settingsSha = j.sha;
      settings = JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(j.content.replace(/\n/g, "")), (c) => c.charCodeAt(0))));
      return;
    }
    status(`Klíč z GitHubu nefunguje (HTTP ${r.status}). Zkontroluj ho v nastavení.`);
  }
  const r = await fetch(`settings.json?t=${Date.now()}`);
  if (r.ok) settings = await r.json();
}

let saveTimer = null;
function scheduleSave() {
  if (!token()) {
    status("Změna platí jen v tomto okně. Pro uložení vlož v nastavení (⚙) klíč z GitHubu.");
    return;
  }
  status("Ukládám…");
  clearTimeout(saveTimer);
  saveTimer = setTimeout(saveSettings, 800);
}

async function saveSettings() {
  const text = JSON.stringify(settings, null, 2) + "\n";
  const content = btoa(String.fromCharCode(...new TextEncoder().encode(text)));
  const r = await fetch(`https://api.github.com/repos/${REPO}/contents/${SETTINGS_PATH}`, {
    method: "PUT",
    headers: { Authorization: `Bearer ${token()}`, Accept: "application/vnd.github+json" },
    body: JSON.stringify({ message: "Změna sledování v appce", content, sha: settingsSha }),
  });
  if (r.ok) {
    settingsSha = (await r.json()).content.sha;
    status("Uloženo.");
  } else if (r.status === 409) {
    status("Nastavení se mezitím změnilo, načítám znovu…");
    const mine = settings;
    await loadSettings();
    settings.franchises = { ...settings.franchises, ...mine.franchises };
    for (const k of ["hidden_entries", "shown_entries", "dismissed_suggestions", "added_suggestions", "western", "anilist_extra", "waiting"]) {
      if (mine[k]) settings[k] = mine[k];
    }
    saveSettings();
  } else {
    status(`Uložení selhalo (HTTP ${r.status}).`);
  }
}

function status(msg) {
  const el = $("#save-status");
  el.hidden = !msg;
  el.textContent = msg;
}

function pref(key) {
  return { watch: true, priority: false, ...(settings.franchises?.[key] || {}) };
}

function stars(n) {
  if (!n) return "";
  return `<span class="stars" title="Moje hodnocení ${n}/5">${[1, 2, 3, 4, 5].map((i) => starChar(i, n)).join("")}</span>`;
}

// The i-th star of a rating n, drawn by halves.
function starChar(i, n) {
  const r = Math.round(n * 2) / 2;
  return i <= r ? "★" : i - 0.5 === r ? `<span class="half">☆</span>` : "☆";
}

const has = (k, id) => (settings[k] || []).includes(id);
const review = (e) => ai.reviews?.[e.id];
const aiHidden = (e) => AI_HIDE.includes(review(e)?.verdict) && !has("shown_entries", e.id);
const isHidden = (e) => has("hidden_entries", e.id) || aiHidden(e);
function toggleList(k, id, on) {
  const s = new Set(settings[k] || []);
  on ? s.add(id) : s.delete(id);
  settings[k] = [...s];
}
const openTips = () => (ai.suggestions || []).filter((t) => !has("dismissed_suggestions", t.id) && !has("added_suggestions", t.id));
const tipsOf = (f) => openTips().filter((t) => t.franchise_key === f.key);
function news(f) { return f.entries.filter((e) => e.is_new && !isHidden(e)); }
function older(f) { return f.entries.filter((e) => !e.seen && !e.is_new && !isHidden(e)); }
function hiddenOf(f) { return f.entries.filter(isHidden); }

function visible(f) {
  const p = pref(f.key);
  if (query && !f.title.toLowerCase().includes(query) &&
      !f.entries.some((e) => (e.title || "").toLowerCase().includes(query))) return false;
  switch (filter) {
    case "news": return p.watch && (news(f).length > 0 || tipsOf(f).length > 0);
    case "priority": return p.watch && p.priority;
    case "sleeping": return !p.watch;
    default: return p.watch;
  }
}

function reason(e) {
  if (e.seen) return "";
  if (has("hidden_entries", e.id)) return "Skryl jsi ručně.";
  const r = review(e);
  if (!r || r.verdict === "ok") return "";
  return r.note || "";
}

function entryRow(e) {
  const why = reason(e);
  return `<li class="${e.seen ? "seen" : ""} ${isChanged(e) ? "changed" : ""}" data-id="${esc(e.id)}">
    ${isChanged(e) ? `<span class="dot" title="Změna od tvé poslední návštěvy"></span>` : ""}
    ${e.seen ? "✓" : `<span class="badge ${esc(e.status)}">${esc(e.status_cz)}</span>`}
    <a href="${esc(e.url)}" target="_blank" rel="noopener">${esc(e.title)}</a>
    <span class="muted">${esc(e.format)}</span>
    ${e.seen ? stars(e.my_score) : `<span class="date">${esc(e.date)}</span>`}
    ${!e.seen && e.vod ? `<span class="muted">VOD ${esc(e.vod)}</span>` : ""}
    ${!e.seen && review(e) && review(e).verdict !== "ok" ? `<span class="ai ${esc(review(e).verdict)}" title="${esc(review(e).note)}">AI: ${esc(VERDICT_CZ[review(e).verdict] || review(e).verdict)}</span>` : ""}
    ${e.seen ? "" : `<button class="ghost small" data-hide="${esc(e.id)}" title="${isHidden(e) ? "Vrátit zpět" : "Skrýt (sestřih, nekánon…)"}">${isHidden(e) ? "vrátit" : "skrýt"}</button>`}
    ${why ? `<span class="why">${esc(why)}</span>` : ""}
  </li>`;
}

function tipRow(t) {
  const canAdd = t.add && (t.add.anilist_id || !t.franchise_key || western(t.franchise_key) ||
    !String(t.franchise_key).startsWith("tmdb-"));
  return `<li class="tip">
    <span class="ai">AI tip</span>
    ${t.url ? `<a href="${esc(t.url)}" target="_blank" rel="noopener">${esc(t.title)}</a>` : esc(t.title)}
    <span class="muted">${esc(t.note)}</span>
    ${canAdd ? `<button class="small" data-tip-add="${esc(t.id)}">přidat</button>` : ""}
    <button class="ghost small" data-tip-dismiss="${esc(t.id)}">${canAdd ? "nezajímá" : "beru na vědomí"}</button>
  </li>`;
}

function western(key) {
  return (settings.western || []).find((w) => `tmdb-${w.tmdb_type}-${w.tmdb_id}` === key);
}

function addTip(t) {
  const w = t.franchise_key && western(t.franchise_key);
  if (t.add.anilist_id) {
    settings.anilist_extra = [...new Set([...(settings.anilist_extra || []), t.add.anilist_id])];
  } else if (w) {
    w.extra = [...(w.extra || []), { ...t.add, seen: false }];
  } else {
    settings.western = [...(settings.western || []),
      { name: t.title, query: t.title, tmdb_type: t.add.tmdb_type, tmdb_id: t.add.tmdb_id, seen: [] }];
  }
  toggleList("added_suggestions", t.id, true);
}

function folder(name, list) {
  if (!list.length) return "";
  return `<details data-ids="${esc(list.map((e) => e.id).join(" "))}">
    <summary>${dotted(list) ? `<span class="dot" title="Něco se tu změnilo"></span>` : ""}${name} (${list.length})</summary>
    <ul class="entries">${list.map(entryRow).join("")}</ul></details>`;
}

function card(f) {
  const p = pref(f.key);
  const fresh = news(f);
  const seen = f.entries.filter((e) => e.seen);
  const old = older(f);
  const hid = hiddenOf(f);
  const tips = tipsOf(f);
  return `<article class="card ${p.priority ? "priority" : ""} ${p.watch ? "" : "sleeping"}">
    ${f.cover ? `<img src="${esc(f.cover)}" alt="" loading="lazy">` : `<img alt="">`}
    <div>
      <div class="head">
        <h2>${dotted([...older(f), ...hiddenOf(f)]) ? `<span class="dot" title="Něco se tu změnilo"></span>` : ""}<a href="${esc(f.url)}" target="_blank" rel="noopener">${esc(f.title)}</a> ${stars(f.my_score)}</h2>
        <div class="toggles">
          <label><input type="checkbox" data-key="${esc(f.key)}" data-pref="watch" ${p.watch ? "checked" : ""}> Sledovat</label>
          <label><input type="checkbox" data-key="${esc(f.key)}" data-pref="priority" ${p.priority ? "checked" : ""}> Priorita</label>
        </div>
      </div>
      ${fresh.length ? `<ul class="entries">${fresh.map(entryRow).join("")}</ul>` : `<p class="muted">Žádné nové díly zatím nevíme.</p>`}
      ${tips.length ? `<ul class="entries">${tips.map(tipRow).join("")}</ul>` : ""}
      ${folder("Starší, co jsem neviděl", old)}
      ${folder("Skryté", hid)}
      ${seen.length ? `<details><summary>Viděl jsem (${seen.length})</summary><ul class="entries">${seen.map(entryRow).join("")}</ul></details>` : ""}
    </div>
  </article>`;
}

// ---------------------------------------------------------------- "Očekávám"

const waitingLive = {};  // rows for titles added since the last weekly run, read straight from AniList
const waitingRow = (w) => (data.waiting || []).find((e) => e.id === w.id && (e.media || !w.anilist_id)) || waitingLive[w.id] ||
  { id: w.id, title: w.name, status: "UNKNOWN", status_cz: "bot ho dohledá při příští kontrole", date: "datum zatím neznámé" };
const waitingRows = () => (settings.waiting || []).map(waitingRow);

function exactDate(text) {
  const m = String(text || "").match(/^(\d+)\. (\d+)\. (\d{4})$/);
  return m ? new Date(Number(m[3]), m[2] - 1, Number(m[1])) : null;
}

// Exact dates first, then the ones with at least a year, unknown last.
function waitingOrder(e) {
  const d = exactDate(e.date);
  if (d) return d.getTime();
  const y = String(e.date).match(/\d{4}/);
  return y ? new Date(Number(y[0]), 11, 31).getTime() : Infinity;
}

function countdown(e) {
  const d = exactDate(e.date);
  if (!d) return e.status === "NOT_YET_RELEASED" && /\d{4}/.test(e.date) ? "přesný den se zatím neví" : "";
  const days = Math.round((d - new Date().setHours(0, 0, 0, 0)) / 86400000);
  if (days < 0) return "";
  return days === 0 ? "dnes!" : days === 1 ? "zítra" : days < 5 ? `za ${days} dny` : `za ${days} dní`;
}

function waitingCard(e) {
  return `<article class="card waiting">
    ${e.cover ? `<img src="${esc(e.cover)}" alt="" loading="lazy">` : `<img alt="">`}
    <div>
      <div class="head">
        <h2>${isChanged(e) ? `<span class="dot" title="Změna od tvé poslední návštěvy"></span>` : ""}${e.url
          ? `<a href="${esc(e.url)}" target="_blank" rel="noopener">${esc(e.title)}</a>` : esc(e.title)}</h2>
        <button class="ghost small" data-unwait="${esc(e.id)}">odebrat</button>
      </div>
      <ul class="entries"><li>
        <span class="badge ${esc(e.status)}">${esc(e.status_cz)}</span>
        <span class="muted">${esc(e.format)}</span>
        <span class="date">${esc(e.date)}</span>
        <span class="muted">${esc(countdown(e))}</span>
        ${e.note ? `<span class="why">${esc(e.note)}${e.note_url
          ? ` <a href="${esc(e.note_url)}" target="_blank" rel="noopener">zdroj</a>` : ""}</span>` : ""}
      </li></ul>
    </div>
  </article>`;
}

function renderWaiting() {
  const list = waitingRows().filter((e) => !query || e.title.toLowerCase().includes(query))
    .sort((a, b) => (waitingOrder(a) - waitingOrder(b)) || a.title.localeCompare(b.title, "cs"));
  $("#list").innerHTML = list.length ? list.map(waitingCard).join("")
    : `<p class="empty muted">${query ? "Nic tu není." : "Zatím na nic nečekáš. Přidej první název nahoře."}</p>`;
}

const WAITING_FIELDS = `id format status title { romaji english } startDate { year month day } season seasonYear
  coverImage { large medium } siteUrl`;
const STATUS_CZ = { NOT_YET_RELEASED: "ohlášeno", RELEASING: "vychází", FINISHED: "vyšlo", HIATUS: "pozastaveno", CANCELLED: "zrušeno" };
const FORMAT_CZ = { TV: "seriál", TV_SHORT: "krátký seriál", MOVIE: "film", ONA: "web seriál" };
const MONTHS_CZ = ["leden", "únor", "březen", "duben", "květen", "červen", "červenec", "srpen", "září", "říjen", "listopad", "prosinec"];
const SEASONS_CZ = { WINTER: "zima", SPRING: "jaro", SUMMER: "léto", FALL: "podzim" };

// Same wording as date_text() in bot/monitor.py.
function dateText(m) {
  const { year: y, month: mo, day: d } = m.startDate || {};
  if (y && mo && d) return `${d}. ${mo}. ${y}`;
  if (y && mo) return `${MONTHS_CZ[mo - 1]} ${y}`;
  if (m.season && (m.seasonYear || y)) return `${SEASONS_CZ[m.season]} ${m.seasonYear || y}`;
  return y ? String(y) : "datum zatím neznámé";
}

function liveRow(id, m) {
  return { id, title: m.title.english || m.title.romaji, cover: m.coverImage?.large, url: m.siteUrl,
    format: FORMAT_CZ[m.format] || m.format || "", status: m.status, status_cz: STATUS_CZ[m.status] || m.status, date: dateText(m) };
}

// Titles the weekly run has not seen yet.
async function loadWaitingLive() {
  const known = new Set((data.waiting || []).filter((e) => e.media).map((e) => e.id));
  const missing = (settings.waiting || []).filter((w) => w.anilist_id && !known.has(w.id) && !waitingLive[w.id]);
  if (!missing.length) return;
  try {
    const d = await anilistQuery(`query ($ids: [Int]) { Page(perPage: 50) { media(id_in: $ids) { ${WAITING_FIELDS} } } }`,
      { ids: missing.map((w) => w.anilist_id) });
    for (const w of missing) {
      const m = d.Page.media.find((x) => x.id === w.anilist_id);
      if (m) waitingLive[w.id] = liveRow(w.id, m);
    }
    if (filter === "waiting") render();
  } catch (e) { /* the weekly run fills it in */ }
}

const wait = { results: [], timer: null, run: 0 };

function renderWaitingResults() {
  const q = $("#waiting-query").value.trim();
  $("#waiting-results").innerHTML = q.length < 2 ? "" : wait.results.map((m, i) => `<li data-i="${i}">
    ${m.coverImage?.medium ? `<img src="${esc(m.coverImage.medium)}" alt="">` : `<img alt="">`}
    <span><b>${esc(m.title.english || m.title.romaji)}</b><br><span class="muted">${esc([FORMAT_CZ[m.format] || m.format,
      STATUS_CZ[m.status], dateText(m)].filter(Boolean).join(" · "))}</span></span></li>`).join("") +
    `<li data-i="name"><span>Přidat jen název <b>${esc(q)}</b><br><span class="muted">Když v seznamu není. Bot ho bude každý týden hledat.</span></span></li>`;
}

async function searchWaiting() {
  const q = $("#waiting-query").value.trim();
  const run = ++wait.run;
  wait.results = [];
  $("#waiting-status").textContent = "";
  if (q.length >= 2) {
    try {
      const d = await anilistQuery(`query ($s: String) { Page(perPage: 8) { media(search: $s, type: ANIME, sort: SEARCH_MATCH,
        status_in: [NOT_YET_RELEASED, RELEASING]) { ${WAITING_FIELDS} } } }`, { s: q });
      if (run !== wait.run) return;  // a newer search is running
      wait.results = d.Page.media;
    } catch (e) {
      if (run !== wait.run) return;
      $("#waiting-status").textContent = `Hledání selhalo: ${e.message}`;
    }
  }
  renderWaitingResults();
}

function addWaiting(name, m) {
  const slug = name.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "-").replace(/^-|-$/g, "");
  const id = m ? `wait-al-${m.id}` : `wait-${slug}`;
  const list = settings.waiting || [];
  if (list.some((w) => w.id === id || (m && w.anilist_id === m.id))) {
    $("#waiting-status").textContent = `${name} už v seznamu je.`;
    return;
  }
  settings.waiting = [...list, m ? { id, name, anilist_id: m.id } : { id, name }];
  if (m) waitingLive[id] = liveRow(id, m);
  $("#waiting-query").value = "";
  wait.run++;
  wait.results = [];
  renderWaitingResults();
  $("#waiting-status").textContent = `Přidáno: ${name}.`;
  scheduleSave();
  render();
}

$("#waiting-query").addEventListener("input", () => { clearTimeout(wait.timer); wait.timer = setTimeout(searchWaiting, 400); });
$("#waiting-results").addEventListener("click", (ev) => {
  const i = ev.target.closest("li")?.dataset.i;
  if (i === undefined) return;
  const m = wait.results[Number(i)];
  if (i === "name") addWaiting($("#waiting-query").value.trim());
  else if (m) addWaiting(m.title.english || m.title.romaji, m);
});

function render() {
  const isWaiting = filter === "waiting";
  $("#waiting-add").hidden = !isWaiting;
  document.querySelector('[data-filter="waiting"]').innerHTML =
    `${dotted(waitingRows()) ? `<span class="dot" title="Něco se tu změnilo"></span>` : ""}Očekávám`;
  const list = data.franchises.filter(visible)
    .sort((a, b) => (pref(b.key).priority - pref(a.key).priority) || a.title.localeCompare(b.title, "cs"));
  const loose = filter === "news" ? openTips().filter((t) => !data.franchises.some((f) => f.key === t.franchise_key)) : [];
  $("#tips").innerHTML = loose.length ? `<h2>Tipy od AI</h2><ul class="entries">${loose.map(tipRow).join("")}</ul>` : "";
  $("#tips").hidden = !loose.length;
  if (isWaiting) renderWaiting();
  else $("#list").innerHTML = list.length ? list.map(card).join("")
    : `<p class="empty muted">${data.franchises.length ? "Nic tu není." : "Zatím žádná data. Bot je stáhne při prvním běhu."}</p>`;
  // Opening a folder counts as having seen its changes.
$("#list").addEventListener("toggle", (ev) => {
  const d = ev.target;
  if (d.tagName !== "DETAILS" || !d.open || !d.dataset.ids) return;
  const ids = new Set(d.dataset.ids.split(" "));
  const list = data.franchises.flatMap((f) => f.entries).filter((e) => ids.has(e.id));
  list.forEach((e) => openedNow.add(e.id));
  ack(list);
  d.querySelector("summary .dot")?.remove();
  const card = d.closest(".card");
  if (card && !card.querySelector("details summary .dot")) card.querySelector("h2 .dot")?.remove();
}, true);

document.querySelectorAll(".toolbar .filters button").forEach((b) => b.classList.toggle("active", b.dataset.filter === filter));
}

$("#list").addEventListener("click", (ev) => {
  const d = ev.target.dataset || {};
  if (d.tipAdd || d.tipDismiss) {
    const t = (ai.suggestions || []).find((x) => x.id === (d.tipAdd || d.tipDismiss));
    if (!t) return;
    if (d.tipAdd) { addTip(t); status("Přidáno. Bot ho načte při příštím běhu."); }
    else toggleList("dismissed_suggestions", t.id, true);
    scheduleSave();
    render();
    return;
  }
  if (d.unwait) {
    settings.waiting = (settings.waiting || []).filter((w) => w.id !== d.unwait);
    scheduleSave();
    render();
    return;
  }
  const id = d.hide;
  if (!id) return;
  const e = { id };
  if (isHidden(e)) {
    toggleList("hidden_entries", id, false);
    if (aiHidden(e)) toggleList("shown_entries", id, true);
  } else {
    toggleList("hidden_entries", id, true);
  }
  scheduleSave();
  render();
});
$("#list").addEventListener("change", (ev) => {
  const t = ev.target;
  if (!t.dataset.key) return;
  settings.franchises ||= {};
  settings.franchises[t.dataset.key] = { ...pref(t.dataset.key), [t.dataset.pref]: t.checked };
  scheduleSave();
  render();
});
// Opening a folder counts as having seen its changes.
$("#list").addEventListener("toggle", (ev) => {
  const d = ev.target;
  if (d.tagName !== "DETAILS" || !d.open || !d.dataset.ids) return;
  const ids = new Set(d.dataset.ids.split(" "));
  const list = data.franchises.flatMap((f) => f.entries).filter((e) => ids.has(e.id));
  list.forEach((e) => openedNow.add(e.id));
  ack(list);
  d.querySelector("summary .dot")?.remove();
  const card = d.closest(".card");
  if (card && !card.querySelector("details summary .dot")) card.querySelector("h2 .dot")?.remove();
}, true);

document.querySelectorAll(".toolbar .filters button").forEach((b) => b.addEventListener("click", () => {
  filter = b.dataset.filter;
  if (filter === "waiting") {  // opening the tab counts as having seen its changes
    const rows = waitingRows();
    rows.forEach((e) => openedNow.add(e.id));
    ack(rows);
  }
  render();
}));
$("#search").addEventListener("input", (ev) => { query = ev.target.value.trim().toLowerCase(); render(); });
$("#settings-btn").addEventListener("click", () => {
  $("#token").value = token();
  $("#tmdb-token").value = localStorage.getItem("tmdb_token") || "";
  $("#anilist-client").value = anilistClient();
  $("#anilist-state").textContent = localStorage.getItem("al_token")
    ? "Přihlášeno. Appka umí zapisovat hodnocení na tvůj AniList." : "Nepřihlášeno.";
  $("#anilist-secret").hidden = !localStorage.getItem("al_token");
  $("#settings").showModal();
});
$("#anilist-copy").addEventListener("click", async () => {
  await navigator.clipboard.writeText(localStorage.getItem("al_token") || "");
  $("#anilist-copy").textContent = "Zkopírováno";
});
$("#anilist-login").addEventListener("click", () => {
  const id = $("#anilist-client").value.trim() || anilistClient();
  if (!id) { $("#anilist-state").textContent = "Nejdřív v jednorázovém nastavení vlož ID klienta."; return; }
  localStorage.setItem("al_client", id);
  location.href = `https://anilist.co/api/v2/oauth/authorize?client_id=${encodeURIComponent(id)}&response_type=token`;
});
$("#settings").addEventListener("close", async () => {
  if ($("#settings").returnValue !== "save") return;
  localStorage.setItem("gh_token", $("#token").value.trim());
  localStorage.setItem("tmdb_token", $("#tmdb-token").value.trim());
  const client = $("#anilist-client").value.trim();
  if (client) localStorage.setItem("al_client", client);
  await loadSettings();
  status(token() ? "Klíč uložen." : "");
  render();
});

// ---------------------------------------------------------------- "Viděl jsem" (add a watched title)

function anilistClient() { return localStorage.getItem("al_client") || String(settings.anilist_client_id || ""); }

// AniList login comes back as #access_token=… on this page.
(function takeAnilistToken() {
  const m = location.hash.match(/access_token=([^&]+)/);
  if (!m) return;
  localStorage.setItem("al_token", decodeURIComponent(m[1]));
  history.replaceState(null, "", location.pathname + location.search);
  setTimeout(() => status("Přihlášeno k AniListu."), 0);
})();

async function anilistQuery(query, variables, auth) {
  const headers = { "Content-Type": "application/json", Accept: "application/json" };
  if (auth) headers.Authorization = `Bearer ${localStorage.getItem("al_token")}`;
  const r = await fetch("https://graphql.anilist.co", { method: "POST", headers, body: JSON.stringify({ query, variables }) });
  const j = await r.json();
  if (j.errors) throw new Error(j.errors.map((e) => e.message).join(", "));
  return j.data;
}

async function tmdbGet(path) {
  const r = await fetch(`https://api.themoviedb.org/3${path}`, {
    headers: { Authorization: `Bearer ${localStorage.getItem("tmdb_token")}`, Accept: "application/json" } });
  if (!r.ok) throw new Error(`TMDB HTTP ${r.status}`);
  return r.json();
}

const add = { src: "anilist", results: [], pick: null, stars: 0, timer: null };

function addStatus(msg) { $("#add-status").textContent = msg || ""; }

function renderStars() {
  $("#add-stars").innerHTML = [1, 2, 3, 4, 5].map((n) =>
    `<button type="button" data-star="${n}" title="${n}/5, levá půlka ${n - 0.5}/5">${starChar(n, add.stars)}</button>`).join("");
  $("#add-save").disabled = !(add.pick && add.stars);
}

function renderResults() {
  $("#add-results").innerHTML = add.results.map((r, i) => `<li data-i="${i}" class="${add.pick === r ? "active" : ""}">
    ${r.img ? `<img src="${esc(r.img)}" alt="">` : `<img alt="">`}
    <span><b>${esc(r.title)}</b><br><span class="muted">${esc(r.sub)}</span></span></li>`).join("");
}

async function search() {
  const q = $("#add-query").value.trim();
  add.results = []; add.pick = null; $("#add-pick").hidden = true; renderStars();
  if (q.length < 2) { renderResults(); return; }
  addStatus("Hledám…");
  try {
    if (add.src === "anilist") {
      const d = await anilistQuery(`query ($s: String) { Page(perPage: 10) { media(search: $s, type: ANIME, sort: SEARCH_MATCH) {
        id format title { romaji english } startDate { year } coverImage { medium } } } }`, { s: q });
      add.results = d.Page.media.map((m) => ({ src: "anilist", id: m.id, title: m.title.english || m.title.romaji,
        sub: [m.title.english && m.title.romaji, m.format, m.startDate?.year].filter(Boolean).join(" · "), img: m.coverImage?.medium }));
    } else {
      if (!localStorage.getItem("tmdb_token")) { addStatus("Nejdřív vlož v nastavení (⚙) token z TMDB."); return; }
      const d = await tmdbGet(`/search/multi?language=cs-CZ&query=${encodeURIComponent(q)}`);
      add.results = d.results.filter((r) => r.media_type === "tv" || r.media_type === "movie").slice(0, 10).map((r) => ({
        src: "tmdb", type: r.media_type, id: r.id, title: r.name || r.title,
        query: r.original_name || r.original_title || r.name || r.title,
        year: Number((r.first_air_date || r.release_date || "").slice(0, 4)) || null,
        sub: [r.media_type === "tv" ? "seriál" : "film", (r.first_air_date || r.release_date || "").slice(0, 4)].filter(Boolean).join(" · "),
        img: r.poster_path ? `https://image.tmdb.org/t/p/w92${r.poster_path}` : null }));
    }
    addStatus(add.results.length ? "" : "Nic nenalezeno.");
  } catch (e) { addStatus(`Hledání selhalo: ${e.message}`); }
  renderResults();
}

async function saveAdd() {
  const r = add.pick;
  if (!r || !add.stars) return;
  $("#add-save").disabled = true;
  try {
    if (r.src === "anilist") {
      if (!localStorage.getItem("al_token")) { addStatus("Nejdřív se v nastavení (⚙) přihlas k AniListu."); return; }
      await anilistQuery(`mutation ($id: Int, $score: Int) { SaveMediaListEntry(mediaId: $id, status: COMPLETED, scoreRaw: $score) { id } }`,
        { id: r.id, score: add.stars * 20 }, true);
      addStatus(`Zapsáno na AniList: ${r.title}, ${add.stars}/5. Do přehledu se dostane při příští kontrole.`);
    } else {
      if (!token()) { addStatus("Pro uložení západního díla vlož v nastavení (⚙) klíč z GitHubu."); return; }
      const seasons = r.type === "tv"
        ? ($("#add-seasons").value.match(/\d+/g) || ["1"]).map(Number) : [];
      settings.western ||= [];
      const old = settings.western.find((w) => w.tmdb_type === r.type && w.tmdb_id === r.id);
      if (old) { old.rating = add.stars; if (r.type === "tv") old.seen = [...new Set([...(old.seen || []), ...seasons])]; }
      else settings.western.push({ name: r.title, query: r.query, year: r.year, tmdb_type: r.type, tmdb_id: r.id, seen: seasons, rating: add.stars });
      scheduleSave();
      addStatus(`Přidáno do sledování: ${r.title}, ${add.stars}/5. Do přehledu se dostane při příští kontrole.`);
    }
    add.pick = null; add.stars = 0; $("#add-pick").hidden = true; renderResults();
  } catch (e) {
    addStatus(`Uložení selhalo: ${e.message}`);
    $("#add-save").disabled = false;
  }
}

$("#add-btn").addEventListener("click", () => { addStatus(""); $("#add").showModal(); $("#add-query").focus(); });
$("#add-query").addEventListener("input", () => { clearTimeout(add.timer); add.timer = setTimeout(search, 400); });
$("#add-source").addEventListener("click", (ev) => {
  const src = ev.target.dataset?.src;
  if (!src) return;
  add.src = src;
  document.querySelectorAll("#add-source button").forEach((b) => b.classList.toggle("active", b.dataset.src === src));
  const shot = src === "shot";
  $("#add-shot").hidden = !shot;
  $("#add-query").hidden = shot;
  $("#add-results").hidden = shot;
  $("#add-save").hidden = shot;
  if (shot) { $("#add-pick").hidden = true; addStatus(""); return; }
  search();
});
$("#add-results").addEventListener("click", (ev) => {
  const li = ev.target.closest("li");
  if (!li) return;
  add.pick = add.results[Number(li.dataset.i)];
  $("#add-title").textContent = `${add.pick.title} (${add.pick.sub})`;
  $("#add-seasons-row").hidden = add.pick.type !== "tv";
  $("#add-pick").hidden = false;
  renderResults(); renderStars();
});
$("#add-stars").addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-star]");
  if (!b) return;
  const box = b.getBoundingClientRect();
  const left = ev.detail > 0 && ev.clientX < box.left + box.width / 2; // detail 0 = keyboard
  add.stars = Number(b.dataset.star) - (left ? 0.5 : 0);
  renderStars();
});
$("#add-save").addEventListener("click", saveAdd);

// Screenshots go to inbox/ in the repo; the Friday AI check reads them.
async function uploadShot(file) {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  const ext = (file.name.match(/\.(png|jpe?g|webp)$/i)?.[1] || "png").toLowerCase();
  const name = `inbox/${new Date().toISOString().replace(/[:.]/g, "-")}-${Math.random().toString(36).slice(2, 6)}.${ext}`;
  const r = await fetch(`https://api.github.com/repos/${REPO}/contents/${name}`, {
    method: "PUT",
    headers: { Authorization: `Bearer ${token()}`, Accept: "application/vnd.github+json" },
    body: JSON.stringify({ message: "Screenshot hodnocení z ČSFD", content: btoa(bin) }),
  });
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
}

// Screenshots waiting in inbox/ until the Friday run.
async function loadPending() {
  const headers = { Accept: "application/vnd.github+json" };
  if (token()) headers.Authorization = `Bearer ${token()}`;
  let files = [];
  try {
    const r = await fetch(`https://api.github.com/repos/${REPO}/contents/inbox?ref=main&t=${Date.now()}`, { headers, cache: "no-store" });
    if (r.ok) files = (await r.json()).filter((f) => /\.(png|jpe?g|webp)$/i.test(f.name));
  } catch (e) { /* offline: just don't show it */ }
  const unclear = Object.fromEntries((ai.inbox || []).filter((i) => i.unclear).map((i) => [i.file, i.note]));
  $("#pending").hidden = !files.length;
  $("#pending").innerHTML = files.length ? `<h2>Čeká na zpracování (${files.length})</h2>
    <p class="muted">Screenshoty z ČSFD přečte AI v pátek dopoledne a ve 12:00 se zapíšou.</p>
    <ul class="entries">${files.map((f) => `<li>
      <a href="${esc(f.html_url)}" target="_blank" rel="noopener"><img class="thumb" src="${esc(f.download_url)}" alt=""></a>
      <span class="muted">nahráno ${esc(f.name.slice(0, 10).split("-").reverse().map(Number).join(". "))}</span>
      ${unclear[f.path] ? `<span class="why">AI to minule nepřečetla: ${esc(unclear[f.path])}</span>` : ""}
    </li>`).join("")}</ul>` : "";
}

async function uploadFiles(files) {
  if (!files.length) return;
  if (!token()) { addStatus("Pro nahrání vlož v nastavení (⚙) klíč z GitHubu."); return; }
  let ok = 0;
  for (const f of files) {
    addStatus(`Nahrávám ${ok + 1}/${files.length}…`);
    try { await uploadShot(f); ok++; } catch (e) { addStatus(`Nahrání ${f.name} selhalo: ${e.message}`); return; }
  }
  $("#add-file").value = "";
  addStatus(`Nahráno ${ok}. V pátek to AI přečte a zapíše, do té doby to uvidíš nahoře v „Čeká na zpracování“.`);
  setTimeout(loadPending, 1500);
}

$("#add-file").addEventListener("change", (ev) => uploadFiles([...ev.target.files]));

// Ctrl+V: only while "Viděl jsem" is open on the ČSFD screenshot tab.
document.addEventListener("paste", (ev) => {
  if (!$("#add").open || add.src !== "shot") return;
  const files = [...(ev.clipboardData?.items || [])]
    .filter((i) => i.kind === "file" && i.type.startsWith("image/"))
    .map((i, n) => { const f = i.getAsFile(); return new File([f], `schranka-${n}.${(f.type.split("/")[1] || "png")}`, { type: f.type }); });
  if (!files.length) return;
  ev.preventDefault();
  uploadFiles(files);
});

(async function init() {
  try {
    const r = await fetch(`data.json?t=${Date.now()}`);
    if (r.ok) data = await r.json();
  } catch (e) { /* no data yet */ }
  try {
    const r = await fetch(`ai.json?t=${Date.now()}`);
    if (r.ok) ai = await r.json();
  } catch (e) { /* no AI review yet */ }
  await loadSettings();
  if (data.updated) $("#updated").textContent = `Naposledy zkontrolováno ${new Date(data.updated).toLocaleString("cs-CZ")}` +
    (ai.updated ? ` · AI kontrola ${new Date(ai.updated).toLocaleDateString("cs-CZ")}` : "");
  render();
  loadPending();
  loadWaitingLive();
  // New entries shown straight in the cards count as seen once the page has been opened.
  ack(data.franchises.flatMap((f) => news(f)));
})();

// AnimeMonitor web app: shows docs/data.json, saves toggles to docs/settings.json via the GitHub API.
const REPO = "Brejslav/AnimeMonitor";
const SETTINGS_PATH = "docs/settings.json";

let data = { franchises: [] };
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
    const mine = settings.franchises, myHidden = settings.hidden_entries;
    await loadSettings();
    settings.franchises = { ...settings.franchises, ...mine };
    if (myHidden) settings.hidden_entries = myHidden;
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
  const full = Math.round(n);
  return `<span class="stars" title="Moje hodnocení ${n}/5">${"★".repeat(full)}${"☆".repeat(5 - full)}</span>`;
}

const isHidden = (e) => (settings.hidden_entries || []).includes(e.id);
function news(f) { return f.entries.filter((e) => e.is_new && !isHidden(e)); }
function older(f) { return f.entries.filter((e) => !e.seen && !e.is_new && !isHidden(e)); }
function hiddenOf(f) { return f.entries.filter(isHidden); }

function visible(f) {
  const p = pref(f.key);
  if (query && !f.title.toLowerCase().includes(query) &&
      !f.entries.some((e) => (e.title || "").toLowerCase().includes(query))) return false;
  switch (filter) {
    case "news": return p.watch && news(f).length > 0;
    case "priority": return p.watch && p.priority;
    case "sleeping": return !p.watch;
    default: return p.watch;
  }
}

function entryRow(e) {
  return `<li class="${e.seen ? "seen" : ""}">
    ${e.seen ? "✓" : `<span class="badge ${esc(e.status)}">${esc(e.status_cz)}</span>`}
    <a href="${esc(e.url)}" target="_blank" rel="noopener">${esc(e.title)}</a>
    <span class="muted">${esc(e.format)}</span>
    ${e.seen ? stars(e.my_score) : `<span class="date">${esc(e.date)}</span>`}
    ${e.seen ? "" : `<button class="ghost small" data-hide="${esc(e.id)}" title="${isHidden(e) ? "Vrátit zpět" : "Skrýt (sestřih, nekánon…)"}">${isHidden(e) ? "vrátit" : "skrýt"}</button>`}
  </li>`;
}

function card(f) {
  const p = pref(f.key);
  const fresh = news(f);
  const seen = f.entries.filter((e) => e.seen);
  const old = older(f);
  const hid = hiddenOf(f);
  return `<article class="card ${p.priority ? "priority" : ""} ${p.watch ? "" : "sleeping"}">
    ${f.cover ? `<img src="${esc(f.cover)}" alt="" loading="lazy">` : `<img alt="">`}
    <div>
      <div class="head">
        <h2><a href="${esc(f.url)}" target="_blank" rel="noopener">${esc(f.title)}</a> ${stars(f.my_score)}</h2>
        <div class="toggles">
          <label><input type="checkbox" data-key="${esc(f.key)}" data-pref="watch" ${p.watch ? "checked" : ""}> Sledovat</label>
          <label><input type="checkbox" data-key="${esc(f.key)}" data-pref="priority" ${p.priority ? "checked" : ""}> Priorita</label>
        </div>
      </div>
      ${fresh.length ? `<ul class="entries">${fresh.map(entryRow).join("")}</ul>` : `<p class="muted">Žádné nové díly zatím nevíme.</p>`}
      ${old.length ? `<details><summary>Starší, co jsem neviděl (${old.length})</summary><ul class="entries">${old.map(entryRow).join("")}</ul></details>` : ""}
      ${hid.length ? `<details><summary>Skryté (${hid.length})</summary><ul class="entries">${hid.map(entryRow).join("")}</ul></details>` : ""}
      ${seen.length ? `<details><summary>Viděl jsem (${seen.length})</summary><ul class="entries">${seen.map(entryRow).join("")}</ul></details>` : ""}
    </div>
  </article>`;
}

function render() {
  const list = data.franchises.filter(visible)
    .sort((a, b) => (pref(b.key).priority - pref(a.key).priority) || a.title.localeCompare(b.title, "cs"));
  $("#list").innerHTML = list.length ? list.map(card).join("")
    : `<p class="empty muted">${data.franchises.length ? "Nic tu není." : "Zatím žádná data. Bot je stáhne při prvním běhu."}</p>`;
  document.querySelectorAll(".filters button").forEach((b) => b.classList.toggle("active", b.dataset.filter === filter));
}

$("#list").addEventListener("click", (ev) => {
  const id = ev.target.dataset?.hide;
  if (!id) return;
  const list = new Set(settings.hidden_entries || []);
  list.has(id) ? list.delete(id) : list.add(id);
  settings.hidden_entries = [...list];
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
document.querySelectorAll(".filters button").forEach((b) => b.addEventListener("click", () => { filter = b.dataset.filter; render(); }));
$("#search").addEventListener("input", (ev) => { query = ev.target.value.trim().toLowerCase(); render(); });
$("#settings-btn").addEventListener("click", () => { $("#token").value = token(); $("#settings").showModal(); });
$("#settings").addEventListener("close", async () => {
  if ($("#settings").returnValue !== "save") return;
  localStorage.setItem("gh_token", $("#token").value.trim());
  await loadSettings();
  status(token() ? "Klíč uložen." : "");
  render();
});

(async function init() {
  try {
    const r = await fetch(`data.json?t=${Date.now()}`);
    if (r.ok) data = await r.json();
  } catch (e) { /* no data yet */ }
  await loadSettings();
  if (data.updated) $("#updated").textContent = `Naposledy zkontrolováno ${new Date(data.updated).toLocaleString("cs-CZ")}`;
  render();
})();

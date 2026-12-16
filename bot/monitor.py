#!/usr/bin/env python3
"""AnimeMonitor: weekly check for new seasons, films and spin-offs.

Reads the user's anime list from AniList, walks the relations of every
watched title, adds western titles from TMDB, writes docs/data.json for
the web app and sends a WhatsApp message (CallMeBot) when something changed.

Standard library only, so the GitHub Action needs no installs.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SETTINGS_FILE = ROOT / "docs" / "settings.json"
DATA_FILE = ROOT / "docs" / "data.json"
STATE_FILE = ROOT / "state" / "notified.json"

ANILIST_URL = "https://graphql.anilist.co"
TMDB_URL = "https://api.themoviedb.org/3"

# Relations that mean "the same story continues or branches off".
FOLLOW_RELATIONS = {"SEQUEL", "PREQUEL", "PARENT", "SIDE_STORY", "SPIN_OFF"}
# Only these are walked further; a spin-off is shown but not crawled (stops crossovers leaking in).
CHAIN_RELATIONS = {"SEQUEL", "PREQUEL", "PARENT"}
NEW_WINDOW_DAYS = 365  # released within this window still counts as news
MIN_DURATION = 10  # minutes per episode; shorter "mini" shorts are skipped
# Formats the user wants to hear about (no OVA, specials, music videos).
WANTED_FORMATS = {"TV", "TV_SHORT", "MOVIE", "ONA"}
SEEN_STATUSES = {"COMPLETED", "CURRENT", "PAUSED", "DROPPED", "REPEATING"}
STATUS_CZ = {
    "NOT_YET_RELEASED": "ohlášeno",
    "RELEASING": "vychází",
    "FINISHED": "vyšlo",
    "HIATUS": "pozastaveno",
    "CANCELLED": "zrušeno",
}
FORMAT_CZ = {"TV": "seriál", "TV_SHORT": "krátký seriál", "MOVIE": "film", "ONA": "web seriál"}
MONTHS_CZ = ["leden", "únor", "březen", "duben", "květen", "červen", "červenec",
             "srpen", "září", "říjen", "listopad", "prosinec"]

ANILIST_DELAY = 2.2  # seconds; AniList currently allows 30 requests a minute


def log(*args):
    print(*args, file=sys.stderr, flush=True)


def http_json(url, data=None, headers=None, method=None, retries=3):
    body = json.dumps(data).encode() if data is not None else None
    hdrs = {"Accept": "application/json", "User-Agent": "AnimeMonitor/1.0"}
    if body is not None:
        hdrs["Content-Type"] = "application/json"
    hdrs.update(headers or {})
    for attempt in range(retries):
        req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode())
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < retries - 1:
                wait = int(e.headers.get("Retry-After", "60"))
                log(f"Rate limited, waiting {wait}s")
                time.sleep(wait + 1)
                continue
            raise


# ---------------------------------------------------------------- AniList

_last_anilist = 0.0


def anilist(query, variables):
    global _last_anilist
    wait = ANILIST_DELAY - (time.time() - _last_anilist)
    if wait > 0:
        time.sleep(wait)
    _last_anilist = time.time()
    res = http_json(ANILIST_URL, {"query": query, "variables": variables})
    if res.get("errors"):
        raise RuntimeError(f"AniList error: {res['errors']}")
    return res["data"]


MEDIA_FIELDS = """
  id type format status episodes duration siteUrl
  title { romaji english }
  coverImage { large }
  startDate { year month day }
  season seasonYear
  nextAiringEpisode { airingAt episode }
  relations { edges { relationType(version: 2) node { id type } } }
"""

USER_LIST_QUERY = """
query ($user: String) {
  MediaListCollection(userName: $user, type: ANIME) {
    lists { entries { status score(format: POINT_5) media { id } } }
  }
}
"""

MEDIA_PAGE_QUERY = """
query ($ids: [Int], $page: Int) {
  Page(page: $page, perPage: 50) {
    pageInfo { hasNextPage }
    media(id_in: $ids, type: ANIME) { %s }
  }
}
""" % MEDIA_FIELDS


def fetch_user_list(user):
    data = anilist(USER_LIST_QUERY, {"user": user})
    entries = {}
    for lst in data["MediaListCollection"]["lists"]:
        for e in lst["entries"]:
            entries[e["media"]["id"]] = {"status": e["status"], "score": e["score"]}
    return entries


def fetch_media(ids):
    """Fetch media by id, 50 per request."""
    out = {}
    ids = list(ids)
    for i in range(0, len(ids), 50):
        chunk = ids[i:i + 50]
        page = 1
        while True:
            data = anilist(MEDIA_PAGE_QUERY, {"ids": chunk, "page": page})
            for m in data["Page"]["media"]:
                out[m["id"]] = m
            if not data["Page"]["pageInfo"]["hasNextPage"]:
                break
            page += 1
    return out


def crawl_franchises(seen_ids):
    """Walk relations from every seen title. Returns all media found."""
    media = {}
    expand = set(seen_ids)  # titles whose relations we follow
    todo = set(seen_ids)
    while todo:
        log(f"AniList: fetching {len(todo)} titles")
        fetched = fetch_media(todo)
        media.update(fetched)
        todo = set()
        for m in fetched.values():
            if m["id"] not in expand:
                continue
            for edge in m["relations"]["edges"]:
                node = edge["node"]
                if edge["relationType"] not in FOLLOW_RELATIONS or node["type"] != "ANIME":
                    continue
                if edge["relationType"] in CHAIN_RELATIONS:
                    expand.add(node["id"])
                if node["id"] not in media:
                    todo.add(node["id"])
        todo -= set(media)
    return media


def group_franchises(media):
    """Connected components over the followed relations."""
    parent = {mid: mid for mid in media}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for m in media.values():
        for edge in m["relations"]["edges"]:
            other = edge["node"]["id"]
            if edge["relationType"] in FOLLOW_RELATIONS and other in media:
                a, b = find(m["id"]), find(other)
                if a != b:
                    parent[max(a, b)] = min(a, b)
    groups = {}
    for mid in media:
        groups.setdefault(find(mid), []).append(mid)
    return groups


def date_key(m):
    d = m.get("startDate") or {}
    return (d.get("year") or 9999, d.get("month") or 13, d.get("day") or 32)


def date_text(d, season=None, season_year=None):
    """Human readable (possibly approximate) date in Czech."""
    d = d or {}
    y, mo, day = d.get("year"), d.get("month"), d.get("day")
    if y and mo and day:
        return f"{day}. {mo}. {y}"
    if y and mo:
        return f"{MONTHS_CZ[mo - 1]} {y}"
    seasons = {"WINTER": "zima", "SPRING": "jaro", "SUMMER": "léto", "FALL": "podzim"}
    if season and (season_year or y):
        return f"{seasons.get(season, season)} {season_year or y}"
    if y:
        return str(y)
    return "datum zatím neznámé"


def is_recent(status, d):
    """Upcoming, airing, or released within NEW_WINDOW_DAYS."""
    if status in ("NOT_YET_RELEASED", "RELEASING"):
        return True
    if status != "FINISHED" or not d or not d.get("year"):
        return False
    start = datetime(d["year"], d.get("month") or 1, d.get("day") or 1, tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - start).days <= NEW_WINDOW_DAYS


def iso_to_fuzzy(s):
    if not s:
        return None
    y, m, d = s.split("-")
    return {"year": int(y), "month": int(m), "day": int(d)}


def title_of(m):
    t = m["title"]
    return t.get("english") or t.get("romaji")


def build_anilist_franchises(user_list, media):
    groups = group_franchises(media)
    franchises = []
    for root, ids in groups.items():
        items = [media[i] for i in ids]
        seen = [m for m in items if user_list.get(m["id"], {}).get("status") in SEEN_STATUSES]
        if not seen:
            continue
        items.sort(key=date_key)
        main = next((m for m in seen if m["format"] == "TV"),
                    next((m for m in items if m["format"] == "TV"), items[0]))
        scores = [user_list[m["id"]]["score"] for m in seen if user_list[m["id"]]["score"]]
        entries = []
        for m in items:
            ul = user_list.get(m["id"], {})
            seen_it = ul.get("status") in SEEN_STATUSES
            if not seen_it and (m["format"] not in WANTED_FORMATS
                                or (m.get("duration") or 99) < MIN_DURATION):
                continue
            entries.append({
                "id": f"al-{m['id']}",
                "title": title_of(m),
                "format": FORMAT_CZ.get(m["format"], m["format"]),
                "status": m["status"],
                "status_cz": STATUS_CZ.get(m["status"], m["status"]),
                "date": date_text(m["startDate"], m.get("season"), m.get("seasonYear")),
                "seen": seen_it,
                "is_new": not seen_it and is_recent(m["status"], m["startDate"]),
                "my_score": ul.get("score") or None,
                "url": m["siteUrl"],
            })
        franchises.append({
            "key": f"al-{root}",
            "title": title_of(main),
            "cover": main["coverImage"]["large"],
            "source": "AniList",
            "url": main["siteUrl"],
            "my_score": round(sum(scores) / len(scores), 1) if scores else None,
            "entries": entries,
        })
    return franchises


# ---------------------------------------------------------------- TMDB

def tmdb(path, token, **params):
    url = f"{TMDB_URL}{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    return http_json(url, headers={"Authorization": f"Bearer {token}"})


def tmdb_date(s):
    if not s:
        return "datum zatím neznámé"
    y, m, d = s.split("-")
    return f"{int(d)}. {int(m)}. {y}"


def build_tmdb_franchise(item, token):
    """One western title from settings → franchise with its seasons or films."""
    kind = item["tmdb_type"]
    if not item.get("tmdb_id"):
        found = tmdb(f"/search/{kind}", token, query=item["query"],
                     **({"first_air_date_year": item["year"]} if kind == "tv" else {"year": item["year"]}))
        if not found["results"]:
            log(f"TMDB: nothing found for {item['query']}")
            return None
        item["tmdb_id"] = found["results"][0]["id"]
    seen = set(item.get("seen", []))
    entries = []
    if kind == "tv":
        show = tmdb(f"/tv/{item['tmdb_id']}", token, language="cs-CZ")
        title = show.get("name")
        cover = show.get("poster_path")
        url = f"https://www.themoviedb.org/tv/{item['tmdb_id']}"
        for s in show.get("seasons", []):
            if s["season_number"] == 0:
                continue  # specials
            air = s.get("air_date")
            released = bool(air) and air <= datetime.now(timezone.utc).strftime("%Y-%m-%d")
            entries.append({
                "id": f"tmdb-tv-{item['tmdb_id']}-s{s['season_number']}",
                "title": f"{title}: {s['season_number']}. řada",
                "format": "seriál",
                "status": "FINISHED" if released else "NOT_YET_RELEASED",
                "status_cz": "vyšlo" if released else "ohlášeno",
                "date": tmdb_date(air),
                "seen": s["season_number"] in seen,
                "is_new": s["season_number"] not in seen and (not released or is_recent("FINISHED", iso_to_fuzzy(air))),
                "my_score": item.get("rating") if s["season_number"] in seen else None,
                "url": f"{url}/season/{s['season_number']}",
            })
        if show.get("status") in ("Planned", "In Production") and not entries:
            entries.append({"id": f"tmdb-tv-{item['tmdb_id']}-next", "title": f"{title}: další řada",
                            "format": "seriál", "status": "NOT_YET_RELEASED", "status_cz": "ohlášeno",
                            "date": "datum zatím neznámé", "seen": False, "is_new": True,
                            "my_score": None, "url": url})
    else:
        movie = tmdb(f"/movie/{item['tmdb_id']}", token, language="cs-CZ")
        title = movie.get("title")
        cover = movie.get("poster_path")
        url = f"https://www.themoviedb.org/movie/{item['tmdb_id']}"
        films = [movie]
        coll = movie.get("belongs_to_collection")
        if coll:
            films = tmdb(f"/collection/{coll['id']}", token, language="cs-CZ").get("parts", [movie])
        for f in sorted(films, key=lambda f: f.get("release_date") or "9999"):
            rd = f.get("release_date")
            released = bool(rd) and rd <= datetime.now(timezone.utc).strftime("%Y-%m-%d")
            is_seen = f["id"] == item["tmdb_id"] or f["id"] in seen
            entries.append({
                "id": f"tmdb-movie-{f['id']}",
                "title": f.get("title"),
                "format": "film",
                "status": "FINISHED" if released else "NOT_YET_RELEASED",
                "status_cz": "vyšlo" if released else "ohlášeno",
                "date": tmdb_date(rd),
                "seen": is_seen,
                "is_new": not is_seen and (not released or is_recent("FINISHED", iso_to_fuzzy(rd))),
                "my_score": item.get("rating") if is_seen else None,
                "url": f"https://www.themoviedb.org/movie/{f['id']}",
            })
    return {
        "key": f"tmdb-{kind}-{item['tmdb_id']}",
        "title": item.get("name") or title,
        "cover": f"https://image.tmdb.org/t/p/w342{cover}" if cover else None,
        "source": "TMDB",
        "url": url,
        "my_score": item.get("rating"),
        "entries": entries,
    }


# ---------------------------------------------------------------- notify

def news_of(franchises, settings):
    """Unseen entries in watched franchises, keyed by entry id → state string."""
    prefs = settings.get("franchises", {})
    hidden = set(settings.get("hidden_entries", []))
    news = {}
    for f in franchises:
        p = prefs.get(f["key"], {})
        if not p.get("watch", True):
            continue
        for e in f["entries"]:
            if not e.get("is_new") or e["id"] in hidden:
                continue
            news[e["id"]] = {
                "state": f"{e['status']}|{e['date']}",
                "line": f"{f['title']}: {e['title']} ({e['format']}) – {e['status_cz']}, {e['date']}",
                "priority": p.get("priority", False),
            }
    return news


def changes(news, old_state):
    out = []
    for eid, n in news.items():
        if old_state.get(eid) != n["state"]:
            out.append(n)
    out.sort(key=lambda n: (not n["priority"], n["line"]))
    return out


def send_whatsapp(text):
    phone = os.environ.get("CALLMEBOT_PHONE")
    key = os.environ.get("CALLMEBOT_APIKEY")
    if not phone or not key:
        log("WhatsApp not configured, message:\n" + text)
        return
    url = "https://api.callmebot.com/whatsapp.php?" + urllib.parse.urlencode(
        {"phone": phone, "text": text, "apikey": key})
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "AnimeMonitor/1.0"}),
                                timeout=30) as r:
        log(f"WhatsApp sent: HTTP {r.status}")


def format_message(changed, app_url):
    lines = ["AnimeMonitor: novinky"]
    for c in changed[:25]:
        lines.append(("⭐ " if c["priority"] else "• ") + c["line"])
    if len(changed) > 25:
        lines.append(f"… a dalších {len(changed) - 25}")
    lines.append(app_url)
    return "\n".join(lines)


# ---------------------------------------------------------------- main

def load_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    settings = load_json(SETTINGS_FILE, {})
    user = settings.get("anilist_user", "Brejslav")
    franchises = []

    user_list = fetch_user_list(user)
    seen_ids = [mid for mid, e in user_list.items() if e["status"] in SEEN_STATUSES]
    log(f"AniList: {len(seen_ids)} seen titles for {user}")
    media = crawl_franchises(seen_ids)
    franchises += build_anilist_franchises(user_list, media)

    token = os.environ.get("TMDB_TOKEN")
    if token:
        for item in settings.get("western", []):
            try:
                f = build_tmdb_franchise(item, token)
                if f:
                    franchises.append(f)
            except Exception as e:  # one broken title must not stop the run
                log(f"TMDB failed for {item.get('query')}: {e}")
        save_json(SETTINGS_FILE, settings)  # keeps resolved tmdb_id values
    else:
        log("TMDB_TOKEN missing, skipping western titles")

    franchises.sort(key=lambda f: f["title"].lower())
    now = datetime.now(timezone.utc).isoformat(timespec="minutes")
    save_json(DATA_FILE, {"updated": now, "franchises": franchises})

    old_state = load_json(STATE_FILE, {})
    news = news_of(franchises, settings)
    changed = changes(news, old_state)
    first_run = not STATE_FILE.exists()
    if changed and not first_run:
        send_whatsapp(format_message(changed, settings.get("app_url", "")))
    elif first_run:
        send_whatsapp(f"AnimeMonitor je nastavený. Hlídám {len(franchises)} franšíz, "
                      f"známých novinek je {len(news)}. Přehled: {settings.get('app_url', '')}")
    else:
        log("No changes")
    save_json(STATE_FILE, {eid: n["state"] for eid, n in news.items()})


if __name__ == "__main__":
    main()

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
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SETTINGS_FILE = ROOT / "docs" / "settings.json"
DATA_FILE = ROOT / "docs" / "data.json"
STATE_FILE = ROOT / "state" / "notified.json"
CHANGES_FILE = ROOT / "state" / "changes.json"  # entry id → fingerprint + since when
AI_FILE = ROOT / "docs" / "ai.json"  # weekly AI review (written by the Claude task)
AI_HIDE = {"sestrih", "nekanon"}  # AI verdicts hidden unless the user shows them again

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
    lists { entries { status score(format: POINT_100) media { id } } }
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
            entries[e["media"]["id"]] = {"status": e["status"], "score": round(e["score"] / 10) / 2}  # 0–100 → stars, by halves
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


def crawl_franchises(seen_ids, extra_ids=()):
    """Walk relations from every seen title. Returns all media found.

    extra_ids are titles added by hand (AI tips) that AniList links only one way;
    they are fetched but not crawled further.
    """
    media = {}
    expand = set(seen_ids)  # titles whose relations we follow
    todo = set(seen_ids) | set(extra_ids)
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
            # Fresh announcements often have no format yet; keep those.
            if not seen_it and ((m["format"] not in WANTED_FORMATS and m["format"] is not None)
                                or (m.get("duration") or 99) < MIN_DURATION):
                continue
            entries.append({
                "id": f"al-{m['id']}",
                "title": title_of(m),
                "format": FORMAT_CZ.get(m["format"], m["format"]) or "formát zatím neznámý",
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


# ---------------------------------------------------------------- "Očekávám" (titles the user waits for)

WAITING_QUERY = """
query ($s: String) {
  Page(perPage: 10) {
    media(search: $s, type: ANIME, status_in: [NOT_YET_RELEASED, RELEASING]) { %s synonyms }
  }
}
""" % MEDIA_FIELDS


def plain(s):
    """Lower case letters and digits only, so "Historié" matches "historie"."""
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in s.lower() if c.isalnum())


def exact_date(text):
    """"9. 1. 2027" → "2027-01-09"; anything less precise → None."""
    try:
        d, mo, y = (int(x) for x in (text or "").replace(" ", "").split("."))
        return f"{y:04d}-{mo:02d}-{d:02d}"
    except ValueError:
        return None


def find_waiting(name):
    """AniList title for a name typed by hand; only an exact match counts."""
    want = plain(name)
    if not want:
        return None
    for m in anilist(WAITING_QUERY, {"s": name})["Page"]["media"]:
        names = [m["title"].get("english"), m["title"].get("romaji"), *(m.get("synonyms") or [])]
        if want in {plain(n) for n in names}:
            return m
    return None


def collect_waiting(settings, ai):
    """settings["waiting"] → rows with the best known release date.

    A name without anilist_id is searched every week until AniList knows it. When AniList
    has no exact date, the one the AI check found on the web is used (ai.json → "waiting").
    """
    items = settings.get("waiting", [])
    media = fetch_media([w["anilist_id"] for w in items if w.get("anilist_id")])
    out = []
    for w in items:
        m = media.get(w.get("anilist_id"))
        if not m and not w.get("anilist_id"):
            try:
                m = find_waiting(w["name"])
            except Exception as e:  # one failed search must not stop the run
                log(f"Waiting search failed for {w['name']}: {e}")
            if m:
                w["anilist_id"] = m["id"]
        row = {"id": w["id"], "title": title_of(m) if m else w["name"], "waiting": True, "seen": False, "is_new": True}
        if m:
            row.update(media=f"al-{m['id']}", cover=m["coverImage"]["large"], url=m["siteUrl"],
                       format=FORMAT_CZ.get(m["format"], m["format"]) or "formát zatím neznámý",
                       status=m["status"], status_cz=STATUS_CZ.get(m["status"], m["status"]),
                       date=date_text(m["startDate"], m.get("season"), m.get("seasonYear")))
        else:
            row.update(media=None, cover=None, url=None, format="", status="UNKNOWN",
                       status_cz="na AniListu zatím není", date=date_text(None))
        found = ai.get("waiting", {}).get(w["id"], {})
        if found.get("date") and row["status"] in ("NOT_YET_RELEASED", "UNKNOWN") and not exact_date(row["date"]):
            row["date"] = found["date"]
        row["note"] = found.get("note", "")
        row["note_url"] = found.get("url", "")
        out.append(row)
    return out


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


def today():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def tv_entries(show, show_id, seen, rating):
    """Season rows of one TMDB show (specials skipped)."""
    title = show.get("name")
    url = f"https://www.themoviedb.org/tv/{show_id}"
    entries = []
    for s in show.get("seasons", []):
        if s["season_number"] == 0:
            continue  # specials
        air = s.get("air_date")
        released = bool(air) and air <= today()
        is_seen = s["season_number"] in seen
        entries.append({
            "id": f"tmdb-tv-{show_id}-s{s['season_number']}",
            "title": f"{title}: {s['season_number']}. řada",
            "format": "seriál",
            "status": "FINISHED" if released else "NOT_YET_RELEASED",
            "status_cz": "vyšlo" if released else "ohlášeno",
            "date": tmdb_date(air),
            "seen": is_seen,
            "is_new": not is_seen and (not released or is_recent("FINISHED", iso_to_fuzzy(air))),
            "my_score": rating if is_seen else None,
            "url": f"{url}/season/{s['season_number']}",
        })
    if show.get("status") in ("Planned", "In Production") and not entries:
        entries.append({"id": f"tmdb-tv-{show_id}-next", "title": f"{title}: další řada",
                        "format": "seriál", "status": "NOT_YET_RELEASED", "status_cz": "ohlášeno",
                        "date": "datum zatím neznámé", "seen": False, "is_new": True,
                        "my_score": None, "url": url})
    return entries


def movie_entry(f, is_seen, rating):
    rd = f.get("release_date")
    released = bool(rd) and rd <= today()
    return {
        "id": f"tmdb-movie-{f['id']}",
        "title": f.get("title"),
        "format": "film",
        "status": "FINISHED" if released else "NOT_YET_RELEASED",
        "status_cz": "vyšlo" if released else "ohlášeno",
        "date": tmdb_date(rd),
        "seen": is_seen,
        "is_new": not is_seen and (not released or is_recent("FINISHED", iso_to_fuzzy(rd))),
        "my_score": rating if is_seen else None,
        "url": f"https://www.themoviedb.org/movie/{f['id']}",
    }


def build_tmdb_franchise(item, token):
    """One western title from settings → franchise with its seasons or films.

    item["extra"] lists further TMDB titles of the same franchise that TMDB itself
    does not link (e.g. a second film outside the collection), added from AI tips.
    """
    kind = item["tmdb_type"]
    if not item.get("tmdb_id"):
        found = tmdb(f"/search/{kind}", token, query=item["query"],
                     **({"first_air_date_year": item["year"]} if kind == "tv" else {"year": item["year"]}))
        if not found["results"]:
            log(f"TMDB: nothing found for {item['query']}")
            return None
        item["tmdb_id"] = found["results"][0]["id"]
    seen = set(item.get("seen", []))
    rating = item.get("rating")
    if kind == "tv":
        show = tmdb(f"/tv/{item['tmdb_id']}", token, language="cs-CZ")
        title = show.get("name")
        cover = show.get("poster_path")
        url = f"https://www.themoviedb.org/tv/{item['tmdb_id']}"
        entries = tv_entries(show, item["tmdb_id"], seen, rating)
    else:
        movie = tmdb(f"/movie/{item['tmdb_id']}", token, language="cs-CZ")
        title = movie.get("title")
        cover = movie.get("poster_path")
        url = f"https://www.themoviedb.org/movie/{item['tmdb_id']}"
        films = [movie]
        coll = movie.get("belongs_to_collection")
        if coll:
            films = tmdb(f"/collection/{coll['id']}", token, language="cs-CZ").get("parts", [movie])
        entries = [movie_entry(f, f["id"] == item["tmdb_id"] or f["id"] in seen, rating)
                   for f in films]
    known = {e["id"] for e in entries}
    for x in item.get("extra", []):
        try:
            if x["tmdb_type"] == "tv":
                show = tmdb(f"/tv/{x['tmdb_id']}", token, language="cs-CZ")
                new = tv_entries(show, x["tmdb_id"], set(x.get("seen", [])), x.get("rating"))
            else:
                f = tmdb(f"/movie/{x['tmdb_id']}", token, language="cs-CZ")
                new = [movie_entry(f, bool(x.get("seen")), x.get("rating"))]
        except Exception as e:  # one broken extra must not drop the franchise
            log(f"TMDB extra {x} failed: {e}")
            continue
        entries += [e for e in new if e["id"] not in known]
        known |= {e["id"] for e in new}
    return {
        "key": f"tmdb-{kind}-{item['tmdb_id']}",
        "title": item.get("name") or title,
        "cover": f"https://image.tmdb.org/t/p/w342{cover}" if cover else None,
        "source": "TMDB",
        "url": url,
        "my_score": rating,
        "entries": entries,
    }


def vod_date(movie_id, token):
    """First digital (VOD) release of a TMDB film, anywhere in the world."""
    res = tmdb(f"/movie/{movie_id}/release_dates", token).get("results", [])
    by_country = {}
    for c in res:
        dates = sorted(r["release_date"][:10] for r in c.get("release_dates", []) if r.get("type") == 4)
        if dates:
            by_country[c["iso_3166_1"]] = dates[0]
    if not by_country:
        return None
    return min(by_country.values())


def add_vod_dates(franchises, token):
    """Unseen recent or upcoming films get "vod" (digital release) from TMDB."""
    for f in franchises:
        for e in f["entries"]:
            if e["seen"] or e["format"] != "film" or not e["is_new"]:
                continue
            try:
                if e["id"].startswith("tmdb-movie-"):
                    mid = int(e["id"].rsplit("-", 1)[1])
                else:
                    year = e["date"].rsplit(" ", 1)[-1]
                    if not year.isdigit():
                        continue  # no year yet: too easy to match the wrong film
                    found = tmdb("/search/movie", token, query=e["title"],
                                 primary_release_year=year).get("results", [])
                    found = [x for x in found if (x.get("release_date") or "")[:4] == year]
                    if not found:
                        continue
                    mid = found[0]["id"]
                d = vod_date(mid, token)
            except Exception as ex:  # VOD date is a bonus, never fail the run
                log(f"TMDB VOD lookup failed for {e['title']}: {ex}")
                continue
            if d:
                e["vod"] = tmdb_date(d)


# ---------------------------------------------------------------- notify

def is_hidden(eid, settings, ai):
    """Hidden by hand, or by the AI review unless the user un-hid it."""
    if eid in settings.get("hidden_entries", []):
        return True
    verdict = ai.get("reviews", {}).get(eid, {}).get("verdict")
    return verdict in AI_HIDE and eid not in settings.get("shown_entries", [])


def open_suggestions(ai, settings):
    """AI tips the user has neither added nor dismissed."""
    done = set(settings.get("dismissed_suggestions", [])) | set(settings.get("added_suggestions", []))
    return [s for s in ai.get("suggestions", []) if s.get("id") not in done]


def news_of(franchises, settings, ai=None, waiting=()):
    """Unseen entries in watched franchises, keyed by entry id → state string."""
    ai = ai or {}
    prefs = settings.get("franchises", {})
    news = {}
    titles = {}
    for f in franchises:
        titles[f["key"]] = f["title"]
        p = prefs.get(f["key"], {})
        if not p.get("watch", True):
            continue
        for e in f["entries"]:
            if not e.get("is_new") or is_hidden(e["id"], settings, ai):
                continue
            news[e["id"]] = {
                "state": f"{e['status']}|{e['date']}" + (f"|vod {e['vod']}" if e.get("vod") else ""),
                "line": f"{f['title']}: {e['title']} ({e['format']}) – {e['status_cz']}, {e['date']}"
                        + (f", VOD {e['vod']}" if e.get("vod") else ""),
                "priority": p.get("priority", False),
            }
    for e in waiting:
        if e["media"] in news:
            continue  # already reported with its franchise
        out = e["status"] in ("RELEASING", "FINISHED")
        news[e["id"]] = {
            "state": "vyšlo" if out else f"{e['status']}|{e['date']}",
            "line": f"Očekávám: {e['title']} – {e['status_cz']}, {e['date']}",
            "priority": False,
        }
    for sug in open_suggestions(ai, settings):
        fk = sug.get("franchise_key")
        if fk and not prefs.get(fk, {}).get("watch", True):
            continue
        where = titles.get(fk, sug.get("franchise", ""))
        news[f"ai-{sug['id']}"] = {
            "state": "tip",
            "line": f"Tip od AI ({where}): {sug['title']} – {sug.get('note', '')}".rstrip(" –"),
            "priority": prefs.get(fk, {}).get("priority", False),
        }
    return news


def changes(news, old_state):
    out = []
    for eid, n in news.items():
        if eid.startswith("wait-") and eid not in old_state:
            continue  # just added by the user, who saw its date in the app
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


def collect(settings, token):
    """Fetch everything and return the franchise list (no writing, no messages)."""
    user = settings.get("anilist_user", "Brejslav")
    user_list = fetch_user_list(user)
    seen_ids = [mid for mid, e in user_list.items() if e["status"] in SEEN_STATUSES]
    log(f"AniList: {len(seen_ids)} seen titles for {user}")
    media = crawl_franchises(seen_ids, settings.get("anilist_extra", []))
    franchises = build_anilist_franchises(user_list, media)
    if token:
        for item in settings.get("western", []):
            try:
                f = build_tmdb_franchise(item, token)
                if f:
                    franchises.append(f)
            except Exception as e:  # one broken title must not stop the run
                log(f"TMDB failed for {item.get('query')}: {e}")
    franchises.sort(key=lambda f: f["title"].lower())
    return franchises


def stamp_changes(franchises, ai, now):
    """Set entry["changed"] to the time its status, date, VOD, folder or AI verdict last changed.

    The app lights up entries (and the folders holding them) changed since the user last looked.
    On the very first run nothing is marked, so the app does not light up everything at once.
    Only fields known on both sides are compared, so adding a new field never lights up everything.
    """
    old = load_json(CHANGES_FILE, None)
    reviews = ai.get("reviews", {})
    new = {}
    for f in franchises:
        for e in f["entries"]:
            fields = {"status": e["status"], "date": e["date"], "vod": e.get("vod", ""),
                      "is_new": e["is_new"], "seen": e["seen"],
                      "verdict": reviews.get(e["id"], {}).get("verdict", "")}
            prev = (old or {}).get(e["id"])
            if prev is None:
                since = now if old is not None and not e.get("waiting") else None
            else:
                pf = prev.get("f")
                if pf is None:  # old format "status|date|…": compare what it had
                    parts = prev.get("fp", "").split("|")
                    pf = {"status": parts[0], "date": parts[1] if len(parts) > 1 else ""}
                # Moving to "Starší" just because a year passed is not news: is_new is not compared.
                same = all(pf[k] == fields[k] for k in pf if k in fields and k != "is_new")
                since = prev.get("since") if same else now
            new[e["id"]] = {"f": fields, "since": since}
            e["changed"] = since
    save_json(CHANGES_FILE, new)


def main():
    settings = load_json(SETTINGS_FILE, {})
    token = os.environ.get("TMDB_TOKEN")
    if not token:
        log("TMDB_TOKEN missing, skipping western titles")
    franchises = collect(settings, token)
    if token:
        save_json(SETTINGS_FILE, settings)  # keeps resolved tmdb_id values
        add_vod_dates(franchises, token)

    now = datetime.now(timezone.utc).isoformat(timespec="minutes")
    ai = load_json(AI_FILE, {})
    waiting = collect_waiting(settings, ai)
    save_json(SETTINGS_FILE, settings)  # keeps ids found for names in "waiting"
    stamp_changes(franchises + [{"entries": waiting}], ai, now)
    save_json(DATA_FILE, {"updated": now, "franchises": franchises, "waiting": waiting})

    old_state = load_json(STATE_FILE, {})
    news = news_of(franchises, settings, ai, waiting)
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

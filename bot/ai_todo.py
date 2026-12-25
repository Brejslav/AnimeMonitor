#!/usr/bin/env python3
"""Helper for the weekly AI review (see ai/INSTRUKCE.md).

  python bot/ai_todo.py          → JSON on stdout: what the AI should look at this week
  python bot/ai_todo.py --check  → validates docs/ai.json, exit code 1 on error

Fetches AniList fresh (same logic as the bot), so titles the bot will find on
Friday are reviewed before it sends the WhatsApp message. Western titles come
from TMDB when TMDB_TOKEN is set, otherwise from the last docs/data.json.
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import monitor as m  # noqa: E402

VERDICTS = {"ok", "spinoff", "sestrih", "kompilace", "nekanon"}


def todo():
    settings = m.load_json(m.SETTINGS_FILE, {})
    ai = m.load_json(m.AI_FILE, {})
    token = os.environ.get("TMDB_TOKEN")
    franchises = m.collect(settings, token)
    if not token:
        old = m.load_json(m.DATA_FILE, {}).get("franchises", [])
        franchises += [f for f in old if f.get("source") == "TMDB"]
    reviewed = ai.get("reviews", {})
    done = m.load_json(m.ROOT / "state" / "inbox_done.json", {})
    inbox = sorted(str(p.relative_to(m.ROOT)) for p in (m.ROOT / "inbox").glob("*")
                   if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"))
    prefs = settings.get("franchises", {})
    waiting = m.collect_waiting(settings, {})  # AniList only, without what the AI found last time
    out = {"to_review": [], "franchises": [], "existing_suggestions": ai.get("suggestions", []),
           "dismissed_suggestions": settings.get("dismissed_suggestions", []),
           "added_suggestions": settings.get("added_suggestions", []),
           "inbox_screenshots": [f for f in inbox if f not in done],
           "waiting": [{"id": w["id"], "title": w["title"], "status": w["status"], "date": w["date"], "url": w["url"],
                        "exact": bool(m.exact_date(w["date"])), "ai_last_time": ai.get("waiting", {}).get(w["id"])}
                       for w in waiting]}
    for f in franchises:
        watch = prefs.get(f["key"], {}).get("watch", True)
        out["franchises"].append({
            "key": f["key"], "title": f["title"], "source": f["source"], "url": f["url"],
            "watching": watch,
            "seen": [e["title"] for e in f["entries"] if e["seen"]],
            "unseen": [e["title"] for e in f["entries"] if not e["seen"]],
        })
        for e in f["entries"]:
            if e["seen"] or e["id"] in reviewed:
                continue
            out["to_review"].append({"id": e["id"], "franchise": f["title"], "title": e["title"],
                                     "format": e["format"], "date": e["date"], "url": e["url"]})
    return out


def check():
    ai = m.load_json(m.AI_FILE, None)
    errors = []
    if not isinstance(ai, dict):
        errors.append("docs/ai.json chybí nebo není objekt")
    else:
        for eid, r in ai.get("reviews", {}).items():
            if r.get("verdict") not in VERDICTS:
                errors.append(f"{eid}: neplatný verdict {r.get('verdict')!r}")
            if not r.get("note"):
                errors.append(f"{eid}: chybí note")
        ids = set()
        for s in ai.get("suggestions", []):
            for k in ("id", "title", "note"):
                if not s.get(k):
                    errors.append(f"tip {s}: chybí {k}")
            if s.get("id") in ids:
                errors.append(f"tip {s.get('id')}: duplicitní id")
            ids.add(s.get("id"))
            add = s.get("add")
            if add and not (isinstance(add.get("anilist_id"), int) or (
                    add.get("tmdb_type") in ("tv", "movie") and isinstance(add.get("tmdb_id"), int))):
                errors.append(f"tip {s.get('id')}: add potřebuje anilist_id, nebo tmdb_type tv/movie a tmdb_id")
        for i in ai.get("inbox", []):
            if not i.get("file") or not i.get("title"):
                errors.append(f"inbox {i}: chybí file nebo title")
            elif not i.get("unclear") and not (
                    isinstance(i.get("anilist_id"), int) or (i.get("tmdb_type") in ("tv", "movie")
                                                             and isinstance(i.get("tmdb_id"), int))):
                errors.append(f"inbox {i['file']}: potřebuje anilist_id, nebo tmdb_type a tmdb_id (jinak unclear)")
            elif not i.get("unclear") and i.get("stars") not in {n / 2 for n in range(1, 11)}:
                errors.append(f"inbox {i['file']}: stars musí být 0.5–5 po půlkách")
        for wid, w in ai.get("waiting", {}).items():
            if not w.get("date") or not w.get("url"):
                errors.append(f"waiting {wid}: chybí date nebo url")
    for e in errors:
        print(e, file=sys.stderr)
    print("OK" if not errors else f"{len(errors)} chyb")
    return not errors


if __name__ == "__main__":
    if "--check" in sys.argv:
        sys.exit(0 if check() else 1)
    json.dump(todo(), sys.stdout, ensure_ascii=False, indent=1)
    print()

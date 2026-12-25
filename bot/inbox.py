#!/usr/bin/env python3
"""Apply ratings the AI read from ČSFD screenshots (docs/ai.json → "inbox").

Runs in the Friday workflow before monitor.py:
- anime: SaveMediaListEntry on AniList (needs the ANILIST_TOKEN secret)
- western: add or update the title in docs/settings.json → "western"
Processed screenshots are deleted from inbox/; unclear ones stay for the next week.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import monitor as m  # noqa: E402

INBOX = m.ROOT / "inbox"
DONE_FILE = m.ROOT / "state" / "inbox_done.json"

SAVE = """
mutation ($id: Int, $score: Int) {
  SaveMediaListEntry(mediaId: $id, status: COMPLETED, scoreRaw: $score) { id }
}
"""


def save_anilist(media_id, stars, token):
    res = m.http_json(m.ANILIST_URL, {"query": SAVE, "variables": {"id": media_id, "score": round(stars * 20)}},
                      headers={"Authorization": f"Bearer {token}"})
    if res.get("errors"):
        raise RuntimeError(res["errors"])


def add_western(settings, item, stars):
    western = settings.setdefault("western", [])
    kind, tid = item["tmdb_type"], item["tmdb_id"]
    seasons = item.get("seasons") or ([1] if kind == "tv" else [])
    for w in western:
        if w.get("tmdb_type") == kind and w.get("tmdb_id") == tid:
            w["rating"] = stars
            w["seen"] = sorted(set(w.get("seen", [])) | set(seasons))
            return
    western.append({"name": item["title"], "query": item.get("query") or item["title"], "year": item.get("year"),
                    "tmdb_type": kind, "tmdb_id": tid, "seen": seasons, "rating": stars})


def main():
    ai = m.load_json(m.AI_FILE, {})
    settings = m.load_json(m.SETTINGS_FILE, {})
    done = m.load_json(DONE_FILE, {})
    token = os.environ.get("ANILIST_TOKEN")
    report, changed_settings = [], False
    for item in ai.get("inbox", []):
        f = item.get("file", "")
        if f in done or item.get("unclear") or not item.get("stars"):
            continue
        path = m.ROOT / f
        try:
            if item.get("anilist_id"):
                if not token:
                    m.log(f"ANILIST_TOKEN missing, leaving {f} for later")
                    continue
                save_anilist(item["anilist_id"], item["stars"], token)
                where = "AniList"
            elif item.get("tmdb_id"):
                add_western(settings, item, item["stars"])
                changed_settings = True
                where = "sledování (TMDB)"
            else:
                continue
        except Exception as e:  # keep the screenshot, try again next week
            m.log(f"Inbox {f} failed: {e}")
            continue
        done[f] = item["title"]
        if path.exists() and path.parent == INBOX:
            path.unlink()
        if not item.get("quiet"):  # bulk corrections are not worth a message
            report.append(f"• {item['title']} – {item['stars']}/5 → {where}")
    if changed_settings:
        m.save_json(m.SETTINGS_FILE, settings)
    m.save_json(DONE_FILE, done)
    unclear = [i for i in ai.get("inbox", []) if i.get("unclear") and i.get("file") not in done]
    if report or unclear:
        lines = ["AnimeMonitor: zapsáno ze screenshotů"] + report
        lines += [f"? {i.get('file')}: {i.get('note', 'nepodařilo se přečíst')}" for i in unclear]
        m.send_whatsapp("\n".join(lines))
    m.log(f"Inbox: {len(report)} zapsáno, {len(unclear)} nejasných")


if __name__ == "__main__":
    main()

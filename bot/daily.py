#!/usr/bin/env python3
"""Daily 9:00 (Prague) check: WhatsApp "Dnes vychází: …".

Reports the start of a series (not every episode), a film's premiere and a film's
VOD release. Uses the data from the weekly run (docs/data.json); only exact dates
("d. m. yyyy") count. Each event is sent once (state/released.json).
"""
from __future__ import annotations

import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import monitor as m  # noqa: E402

RELEASED_FILE = m.ROOT / "state" / "released.json"
SEND_HOUR = 9  # Prague time; GitHub runs this at 7 and 8 UTC, the earlier one is skipped in winter


def main():
    now = datetime.now(ZoneInfo("Europe/Prague"))
    if now.hour < SEND_HOUR and "--now" not in sys.argv:
        m.log(f"Prague time {now:%H:%M}, waiting for {SEND_HOUR}:00")
        return
    today = now.strftime("%Y-%m-%d")
    if "--date" in sys.argv:  # testing: pretend it is another day
        today = sys.argv[sys.argv.index("--date") + 1]
    data = m.load_json(m.DATA_FILE, {})
    settings = m.load_json(m.SETTINGS_FILE, {})
    ai = m.load_json(m.AI_FILE, {})
    sent = m.load_json(RELEASED_FILE, {})
    prefs = settings.get("franchises", {})
    lines = []
    for f in data.get("franchises", []):
        p = prefs.get(f["key"], {})
        if not p.get("watch", True):
            continue
        for e in f["entries"]:
            if e["seen"] or m.is_hidden(e["id"], settings, ai):
                continue
            if m.exact_date(e["date"]) == today:
                what = "film v kinech (premiéra)" if e["format"] == "film" else f"{e['format']}, začíná vycházet"
                key = e["id"]
            elif e.get("vod") and m.exact_date(e["vod"]) == today:
                what = "film vychází na VOD"
                key = e["id"] + "-vod"
            else:
                continue
            if key in sent:
                continue
            sent[key] = today
            lines.append((not p.get("priority", False),
                          ("⭐ " if p.get("priority") else "• ") + f"{f['title']}: {e['title']} – {what}"))
    for e in data.get("waiting", []):
        if e["id"] in sent or e["media"] in sent or m.exact_date(e["date"]) != today:
            continue
        if not any(w["id"] == e["id"] for w in settings.get("waiting", [])):
            continue  # removed in the app since the weekly run
        sent[e["id"]] = today
        lines.append((False, f"⏳ {e['title']} – na tohle čekáš" + (f" ({e['format']})" if e["format"] else "")))
    if not lines:
        m.log(f"{today}: nothing released today")
        return
    text = "AnimeMonitor: dnes vychází\n" + "\n".join(t for _, t in sorted(lines)) + "\n" + settings.get("app_url", "")
    m.send_whatsapp(text)
    # Keep the file small: forget entries older than a year.
    cutoff = f"{int(today[:4]) - 1}{today[4:]}"
    m.save_json(RELEASED_FILE, {k: v for k, v in sent.items() if v >= cutoff})


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Build the weekly Instagram reel "Diese Woche in Berlin" from the public feed.

Reads data/items.json, picks the tournaments, events and Open Gyms of one week (Mon-Sun),
renders a 9:16 reel (1080x1920, 30 fps) with the template week.html and one of the
approved music beds, and writes:

  media/reel-woche-<monday>.mp4   the reel (public URL for Metricool once pushed)
  media/reel-woche-<monday>.txt   the caption

Prints one JSON line with the result. Exit code 3 if the week has fewer than 2 entries
(no reel then), 0 on success.

Needs: python3, playwright with a Chromium/Chrome, ffmpeg.
Usage: python3 tools/reel/build_week_reel.py [--week YYYY-MM-DD] [--site DIR]
"""
import argparse
import datetime
import json
import pathlib
import re
import shutil
import subprocess
import sys
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Berlin")
HERE = pathlib.Path(__file__).resolve().parent
WD = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
WD2 = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
HOOK, CARD, OUTRO, FPS = 1.8, 3.0, 2.4, 30   # 100 BPM: 3 / 5 / 4 beats
KIND = {"turnier": ("Turnier", "turnier", 0), "event": ("Event", "event", 1), "gym": ("Open Gym", "gym", 2)}


def parse(s):
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2}))?", s or "") if isinstance(s, str) else None
    if not m:
        return None, None
    d = datetime.date(int(m[1]), int(m[2]), int(m[3]))
    return d, (f"{m[4]}:{m[5]}" if m[4] else None)


def cancelled(it):
    return str(it.get("status") or "").lower() in ("abgesagt", "pausiert")


def rec_days(rec):
    if isinstance(rec.get("weekdays"), list) and rec["weekdays"]:
        return [int(x) for x in rec["weekdays"]]
    return [int(rec["weekday"])] if isinstance(rec.get("weekday"), int) else []


def rec_on_day(rec, d):
    k = d.isoformat()
    if k in (rec.get("extra") or []):
        return True
    js_wd = (d.weekday() + 1) % 7
    if rec.get("freq") == "irregular" or js_wd not in rec_days(rec):
        return False
    if rec.get("since") and k < rec["since"]:
        return False
    if k in (rec.get("except") or []):
        return False
    if rec.get("skipFirstSince") and k >= rec["skipFirstSince"] and d.day <= 7:
        return False
    return rec.get("freq") != "monthly-first" or d.day <= 7


def short_venue(it):
    v = str(it.get("venue") or "").split(",")[0].strip()
    return v


def occurrences(items, monday):
    days = [monday + datetime.timedelta(i) for i in range(7)]
    out = []
    for it in items:
        if it.get("type") not in KIND or cancelled(it) or not it.get("title"):
            continue
        if not it.get("district"):          # nur Berlin und Umland
            continue
        rec = it.get("recurring")
        if isinstance(rec, dict):
            for d in days:
                if rec_on_day(rec, d):
                    out.append({"it": it, "day": d, "from": rec.get("from"), "to": rec.get("to"), "rec": True})
            continue
        s, st = parse(it.get("start"))
        e, et = parse(it.get("end"))
        if not s:
            continue
        e = e or s
        if et and st and (e - s).days == 1 and et <= "06:00":
            e = s                            # Nacht-Event (z. B. 22:30-01:30) zählt als ein Abend
        if (e - s).days > 10:                # Saison-Einträge (z. B. Heimspiele Nov-Apr) nicht jede Woche
            continue
        if e < days[0] or s > days[-1]:
            continue
        out.append({"it": it, "day": max(s, days[0]), "from": st, "to": et if e == s and et else None,
                    "rec": False, "end": e, "start": s})
    out.sort(key=lambda o: (KIND[o["it"]["type"]][2] + (1 if o["rec"] else 0), o["day"], o["from"] or ""))
    return out


def fmt_time(o):
    if o["from"] and o["to"]:
        return f"{o['from']}–{o['to']} Uhr"
    if o["from"]:
        return f"ab {o['from']} Uhr"
    return ""


def entry(o):
    it = o["it"]
    cat, kind, _ = KIND[it["type"]]
    meta = []
    t = fmt_time(o)
    if not o["rec"] and o.get("end") and o["end"] != o.get("start"):
        s, e = o["start"], o["end"]
        t = f"{WD2[s.weekday()]} {s.day:02d}.{s.month:02d}. bis {WD2[e.weekday()]} {e.day:02d}.{e.month:02d}." + (f", {o['from']} Uhr" if o["from"] else "")
    if t:
        meta.append(["clock", t])
    place = ", ".join(x for x in [short_venue(it), it.get("district")] if x)
    if place:
        meta.append(["pin", place])
    return {"kind": kind, "cat": cat, "title": it["title"], "meta": meta}


def day_cards(occ, max_cards=5, per_card=3):
    by_day = {}
    for o in occ:
        by_day.setdefault(o["day"], []).append(o)
    cards = []
    for d in sorted(by_day)[:max_cards]:
        lst = sorted(by_day[d], key=lambda o: (KIND[o["it"]["type"]][2], o["from"] or ""))
        n = len(lst)
        cards.append({"date": f"{d.day:02d}.{d.month:02d}.", "wd": WD[d.weekday()],
                      "count": f"{n} Termin{'e' if n != 1 else ''}",
                      "entries": [entry(o) for o in lst[:per_card]],
                      "plus": f"+ {n - per_card} weitere in der App" if n > per_card else ""})
    rest_days = len(by_day) - len(cards)
    return cards, rest_days


def caption(occ, monday):
    sunday = monday + datetime.timedelta(6)
    lines = [f"Diese Woche in Berlin 🏀 ({monday.day:02d}.{monday.month:02d}. bis {sunday.day:02d}.{sunday.month:02d}.)", ""]
    for o in sorted(occ, key=lambda o: (o["day"], o["from"] or "")):
        it, d = o["it"], o["day"]
        bits = [f"{WD2[d.weekday()]} {d.day:02d}.{d.month:02d}.", it["title"]]
        v = short_venue(it)
        if v and v.lower() not in it["title"].lower():
            bits.append(v)
        if o["from"]:
            bits.append(f"{o['from']} Uhr")
        lines.append(" · ".join(bits))
    lines += ["", "Anmeldung, Orte und alle Infos findest du über den Link in Bio. Mit dem Kalender-Abo in der App "
              "landen neue Termine von selbst in deinem Kalender.", "",
              "Alle Angaben ohne Gewähr, maßgeblich sind die Veranstalter.", "",
              "#3x3 #basketballberlin #streetball #opengym #berlin"]
    return "\n".join(lines)


def render(cfg, out_mp4, bed):
    from playwright.sync_api import sync_playwright
    chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
    tmp = out_mp4.with_suffix(".tmp.mp4")
    total = None
    with sync_playwright() as p:
        kw = {"args": ["--disable-dev-shm-usage", "--allow-file-access-from-files"]}
        if chrome:
            kw["executable_path"] = chrome
        b = p.chromium.launch(**kw)
        pg = b.new_page(viewport={"width": 1080, "height": 1920})
        pg.goto((HERE / "week.html").as_uri())
        pg.evaluate("document.fonts.ready")
        total = pg.evaluate("cfg => build(cfg)", cfg)
        pg.wait_for_timeout(400)
        n = int(round(total * FPS))
        ff = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-y", "-f", "image2pipe", "-framerate", str(FPS),
                               "-c:v", "mjpeg", "-i", "-", "-stream_loop", "-1", "-i", str(bed),
                               "-filter_complex", f"[1:a]atrim=0:{total:.3f},afade=t=out:st={max(0, total - 1.2):.3f}:d=1.2[a]",
                               "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
                               "-pix_fmt", "yuv420p", "-r", str(FPS), "-c:a", "aac", "-b:a", "160k", "-shortest",
                               "-movflags", "+faststart", str(tmp)], stdin=subprocess.PIPE)
        for i in range(n):
            pg.evaluate("t => frame(t)", i / FPS)
            ff.stdin.write(pg.screenshot(type="jpeg", quality=90))
        ff.stdin.close()
        rc = ff.wait()
        b.close()
    if rc != 0:
        raise SystemExit(f"ffmpeg fehlgeschlagen ({rc})")
    tmp.replace(out_mp4)
    return total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--week", help="Montag der Woche, YYYY-MM-DD (Standard: aktuelle Woche)")
    ap.add_argument("--site", default=str(HERE.parent.parent))
    a = ap.parse_args()
    site = pathlib.Path(a.site)
    today = datetime.datetime.now(TZ).date()
    monday = datetime.date.fromisoformat(a.week) if a.week else today - datetime.timedelta(today.weekday())
    if monday.weekday() != 0:
        sys.exit("--week muss ein Montag sein")
    items = json.loads((site / "data" / "items.json").read_text(encoding="utf-8"))["items"]
    occ = occurrences(items, monday)
    res = {"week": monday.isoformat(), "entries": len(occ)}
    if len(occ) < 2:
        res["skipped"] = "weniger als 2 Termine in dieser Woche"
        print(json.dumps(res, ensure_ascii=False))
        sys.exit(3)
    cards, rest_days = day_cards(occ)
    sunday = monday + datetime.timedelta(6)
    n_t = sum(1 for o in occ if o["it"]["type"] == "turnier")
    n_g = sum(1 for o in occ if o["it"]["type"] == "gym")
    n_e = len(occ) - n_t - n_g
    sub = " · ".join(x for x in [f"{n_t} Turnier{'e' if n_t != 1 else ''}" if n_t else "",
                                  f"{n_g} Open Gym{'s' if n_g != 1 else ''}" if n_g else "",
                                  f"{n_e} Event{'s' if n_e != 1 else ''}" if n_e else ""] if x)
    cfg = {"range": f"{monday.day:02d}.{monday.month:02d}. – {sunday.day:02d}.{sunday.month:02d}.{sunday.year}",
           "sub": sub, "cards": cards,
           "more": f"+ {rest_days} weitere Tage mit Terminen in der App" if rest_days else "",
           "ticker": "Diese Woche in Berlin • Link in Bio • Kalender-Abo", "hook": HOOK, "card": CARD, "outro": OUTRO}
    media = site / "media"
    media.mkdir(exist_ok=True)
    out = media / f"reel-woche-{monday.isoformat()}.mp4"
    beds = sorted((HERE / "beds").glob("*.m4a"))
    bed = beds[monday.isocalendar()[1] % len(beds)]
    total = render(cfg, out, bed)
    cap = caption(occ, monday)
    out.with_suffix(".txt").write_text(cap + "\n", encoding="utf-8")
    res.update({"video": str(out.relative_to(site)), "caption": str(out.with_suffix('.txt').relative_to(site)),
                "seconds": round(total, 1), "days": [c["wd"] + " " + c["date"] for c in cfg["cards"]],
                "url": f"https://checkballberlin.github.io/{out.relative_to(site).as_posix()}"})
    print(json.dumps(res, ensure_ascii=False))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Static pages so search engines can find Checkball's events.

The app itself renders in the browser, which search engines read poorly. This writes
plain HTML next to it, regenerated with every feed export:

  data/termine/index.html   list of all upcoming tournaments and events
  data/termine/<id>.html    one page per event with schema.org Event data (Google event results)
  data/sitemap.xml          app, list, event pages, legal pages (announced in robots.txt)

Everything lives under data/ because the scheduled web updates publish exactly that folder.
termine/index.html at the site root is a static forward to data/termine/.

Only public items (already filtered by export_data.py), only types "turnier" and "event",
only events that have not ended more than KEEP_DAYS ago. Pages of older events are removed.

Usage: imported by export_data.py, or python3 tools/seo_pages.py [SITE_DIR] to rebuild
from SITE_DIR/data/items.json.
"""
import datetime
import html
import json
import pathlib
import re
import sys
from zoneinfo import ZoneInfo

SITE_URL = "https://checkballberlin.github.io/"
TZ = ZoneInfo("Europe/Berlin")
KEEP_DAYS = 7
TYPES = {"turnier": "Turnier", "event": "Event"}
WD = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
MONTHS = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September",
          "Oktober", "November", "Dezember"]
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,80}$")


def esc(s):
    return html.escape(str(s or ""), quote=True)


def parse(s):
    if not isinstance(s, str):
        return None, False
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2}))?", s)
    if not m:
        return None, False
    y, mo, d = int(m[1]), int(m[2]), int(m[3])
    try:
        if m[4]:
            return datetime.datetime(y, mo, d, int(m[4]), int(m[5]), tzinfo=TZ), True
        return datetime.date(y, mo, d), False
    except ValueError:
        return None, False


def day(v):
    return v.date() if isinstance(v, datetime.datetime) else v


def iso(v):
    return v.isoformat(timespec="minutes") if isinstance(v, datetime.datetime) else v.isoformat()


def safe_url(u):
    return u if isinstance(u, str) and u.startswith("https://") else ""


def cancelled(item):
    return str(item.get("status") or "").lower() in ("abgesagt", "pausiert")


def when_text(start, has_t, end, end_t):
    sd, ed = day(start), day(end) if end else None
    t = f"{WD[sd.weekday()]}, {sd.day}. {MONTHS[sd.month - 1]} {sd.year}"
    if ed and ed != sd:
        t = f"{WD[sd.weekday()]}, {sd.day}.{sd.month}. bis {WD[ed.weekday()]}, {ed.day}.{ed.month}.{ed.year}"
    if has_t:
        t += f" · {start:%H:%M}"
        if end and end_t and day(end) == sd:
            t += f"–{end:%H:%M}"
        t += " Uhr"
    return t


def price_offer(item):
    url = safe_url(item.get("regUrl")) or safe_url(item.get("sourceUrl"))
    p = str(item.get("price") or "").strip()
    offer = {"@type": "Offer", "url": url, "priceCurrency": "EUR"} if url else None
    if offer is None:
        return None
    free = re.search(r"kostenlos|kostenfrei|eintritt frei|gratis|^0\s*€", p, re.I)
    amounts = [float(a.replace(",", ".")) for a in re.findall(r"(\d+(?:[.,]\d{1,2})?)\s*€", p)]
    if free and not amounts:
        offer["price"] = 0
    elif amounts and not free:
        offer["price"] = min(amounts)  # "ab 5 €", mehrere Preise: der niedrigste
    return offer  # gemischte Angaben (teils kostenlos, teils mit Preis): kein Preis, nur Link


def event_ld(item, start, end):
    loc_name = item.get("venue") or item.get("district") or "Berlin"
    addr = ", ".join(x for x in [item.get("venue"), item.get("district")] if x)
    ld = {
        "@context": "https://schema.org",
        "@type": "Event",
        "name": item["title"],
        "startDate": iso(start),
        "eventStatus": "https://schema.org/EventCancelled" if cancelled(item) else "https://schema.org/EventScheduled",
        "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode",
        "location": {"@type": "Place", "name": loc_name, "address": addr or loc_name},
        "image": [SITE_URL + "icons/icon-512.png"],
        "description": item.get("summary") or "",
        "url": f"{SITE_URL}data/termine/{item['id']}.html",
    }
    if end:
        ld["endDate"] = iso(end)
    if item.get("organizer"):
        org = {"@type": "Organization", "name": item["organizer"]}
        if safe_url(item.get("sourceUrl")):
            org["url"] = item["sourceUrl"]
        ld["organizer"] = org
    offer = price_offer(item)
    if offer:
        ld["offers"] = offer
    return ld


HEAD = """<!doctype html>
<html lang="de">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="{desc}">
<link rel="canonical" href="{canonical}">
<meta name="color-scheme" content="light dark">
<link rel="icon" href="../../icons/favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="../../legal.css">
<style>
.ev{{display:grid;gap:4px;padding:14px 0;border-top:1px solid var(--line)}}
.ev:first-child{{border-top:0;padding-top:0}}
.ev a.t{{font-size:18px;text-decoration:none;color:var(--ink)}}
.ev span,.meta{{color:var(--muted);font-size:14px}}
.cta{{display:inline-block;margin:14px 10px 0 0;padding:10px 16px;border-radius:12px;background:#EF5A1E;color:#14171C;text-decoration:none}}
.cta.sec{{background:transparent;border:1px solid var(--line);color:var(--ink)}}
.x{{color:#B42318;font-weight:700}}
dl{{display:grid;grid-template-columns:auto 1fr;gap:6px 14px;margin:14px 0 0}} dt{{color:var(--muted)}} dd{{margin:0}}
</style>
{ld}</head>
<body>
<main>
<a class="back" href="{back}">← {backlabel}</a>
"""
FOOT = """<p class="meta" style="margin-top:28px">Alle Angaben ohne Gewähr, Quelle jeweils verlinkt. Gefunden von <a href="../../">Checkball Berlin</a>, der App für 3x3-Basketball in Berlin. <a href="../../impressum.html">Impressum</a> · <a href="../../datenschutz.html">Datenschutz</a></p>
</main>
</body>
</html>
"""


def event_page(item, start, has_t, end, end_t):
    ld = json.dumps(event_ld(item, start, end), ensure_ascii=False).replace("</", "<\\/")
    when = when_text(start, has_t, end, end_t)
    place = ", ".join(x for x in [item.get("venue"), item.get("district")] if x)
    desc = f"{TYPES[item['type']]} am {when}" + (f" in {place}" if place else "") + ". " + (item.get("summary") or "")
    h = HEAD.format(title=esc(f"{item['title']} · {day(start):%d.%m.%Y} · Checkball Berlin"), desc=esc(desc[:300]),
                    canonical=f"{SITE_URL}data/termine/{item['id']}.html",
                    ld=f'<script type="application/ld+json">{ld}</script>\n', back="./", backlabel="Alle Termine")
    h += f"<h1>{esc(item['title'])}</h1>\n<div class=\"card\">\n"
    if cancelled(item):
        h += f"<p class=\"x\">Abgesagt{': ' + esc(item.get('cancelNote')) if item.get('cancelNote') else ''}</p>\n"
    h += f"<p><b>{esc(when)}</b><br>{esc(place)}</p>\n"
    if item.get("summary"):
        h += f"<p>{esc(item['summary'])}</p>\n"
    facts = [("Für", item.get("audience")), ("Klassen", ", ".join(item.get("categories") or [])),
             ("Level", item.get("level")), ("Kosten", item.get("price")), ("Veranstalter", item.get("organizer"))]
    facts = [(k, v) for k, v in facts if v]
    if facts:
        h += "<dl>" + "".join(f"<dt>{esc(k)}</dt><dd>{esc(v)}</dd>" for k, v in facts) + "</dl>\n"
    reg, src = safe_url(item.get("regUrl")), safe_url(item.get("sourceUrl"))
    if reg and not cancelled(item):
        h += f'<a class="cta" href="{esc(reg)}" rel="noopener" target="_blank">Zur Anmeldung</a>'
    if src:
        h += f'<a class="cta sec" href="{esc(src)}" rel="noopener" target="_blank">Quelle: {esc(item.get("sourceName") or "Veranstalter")}</a>'
    h += '<a class="cta sec" href="../../">In der Checkball-App öffnen</a>\n</div>\n'
    return h + FOOT


def collect(items, today):
    out = []
    for it in items:
        if it.get("type") not in TYPES or not isinstance(it.get("id"), str) or not ID_RE.match(it["id"]):
            continue
        start, has_t = parse(it.get("start"))
        if not start or not it.get("title"):
            continue
        end, end_t = parse(it.get("end"))
        last = day(end) if end else day(start)
        if last < today - datetime.timedelta(days=KEEP_DAYS):
            continue
        out.append((it, start, has_t, end, end_t))
    out.sort(key=lambda x: (day(x[1]), x[0]["title"]))
    return out


def list_page(evs, today):
    h = HEAD.format(title="3x3-Turniere und Basketball-Events in Berlin · Checkball Berlin",
                    desc="Alle kommenden 3x3-Turniere, Streetball-Nights und Basketball-Events in Berlin und Umland, "
                         "mit Datum, Ort und Anmeldelink. Zweimal täglich aktualisiert.",
                    canonical=f"{SITE_URL}data/termine/", ld="", back="../../", backlabel="Zur Checkball-App")
    h += "<h1>3x3-Termine in Berlin</h1>\n"
    h += ("<p>Alle kommenden 3x3-Turniere und Basketball-Events in Berlin und Umland. Checkball sucht die Termine "
          "zweimal täglich aus öffentlichen Quellen zusammen. Open Gyms und den Kalender zum Abonnieren findest du "
          "<a href=\"../../\">in der App</a>.</p>\n")
    month = None
    upcoming = [e for e in evs if (day(e[3]) if e[3] else day(e[1])) >= today]
    if not upcoming:
        h += '<div class="card"><p>Gerade sind keine Termine eingetragen. Schau bald wieder rein.</p></div>\n'
    for it, start, has_t, end, end_t in upcoming:
        sd = day(start)
        if (sd.year, sd.month) != month:
            if month:
                h += "</div>\n"
            month = (sd.year, sd.month)
            h += f"<h2>{MONTHS[sd.month - 1]} {sd.year}</h2>\n<div class=\"card\">\n"
        place = ", ".join(x for x in [it.get("venue"), it.get("district")] if x)
        x = ' <span class="x">abgesagt</span>' if cancelled(it) else ""
        h += (f'<div class="ev"><a class="t" href="{esc(it["id"])}.html">{esc(it["title"])}</a>{x}'
              f'<span>{esc(when_text(start, has_t, end, end_t))}{" · " + esc(place) if place else ""}</span></div>\n')
    if month:
        h += "</div>\n"
    return h + FOOT


def write_all(items, site):
    site = pathlib.Path(site)
    today = datetime.datetime.now(TZ).date()
    evs = collect(items, today)
    folder = site / "data" / "termine"
    folder.mkdir(parents=True, exist_ok=True)
    keep = {"index.html"}
    for e in evs:
        name = f"{e[0]['id']}.html"
        keep.add(name)
        (folder / name).write_text(event_page(*e), encoding="utf-8")
    (folder / "index.html").write_text(list_page(evs, today), encoding="utf-8")
    for f in folder.glob("*.html"):
        if f.name not in keep:
            f.unlink()
    urls = [(SITE_URL, "daily"), (SITE_URL + "data/termine/", "daily")]
    urls += [(f"{SITE_URL}data/termine/{e[0]['id']}.html", "weekly") for e in evs]
    urls += [(SITE_URL + "impressum.html", "yearly"), (SITE_URL + "datenschutz.html", "yearly")]
    sm = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    sm += [f"<url><loc>{esc(u)}</loc><lastmod>{today.isoformat()}</lastmod><changefreq>{c}</changefreq></url>" for u, c in urls]
    sm.append("</urlset>")
    (site / "data" / "sitemap.xml").write_text("\n".join(sm) + "\n", encoding="utf-8")
    return len(evs)


if __name__ == "__main__":
    site = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parent.parent
    data = json.loads((site / "data" / "items.json").read_text(encoding="utf-8"))
    print(f"{write_all(data['items'], site)} Terminseiten geschrieben")

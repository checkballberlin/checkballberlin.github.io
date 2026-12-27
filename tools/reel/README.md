# Wochen-Reel „Diese Woche in Berlin“

`python3 tools/reel/build_week_reel.py [--week YYYY-MM-DD]` baut aus `data/items.json` ein 9:16-Reel
(1080×1920, 30 fps) mit einer Karte pro Tag und schreibt `media/reel-woche-<montag>.mp4` und die
Caption `media/reel-woche-<montag>.txt`. Weniger als 2 Termine in der Woche: Exit-Code 3, kein Reel.

- Vorlage: `week.html` (Schriften aus `fonts/`), Musik: `beds/` (aus den freigegebenen Reels vom Dezember 2026)
- Braucht Playwright mit Chrome/Chromium und ffmpeg. Dauer etwa 30 Sekunden.
- Nur öffentliche Einträge (die stehen in `data/items.json`), nur Berlin und Umland, abgesagte und
  monatelange Saison-Einträge werden übersprungen.

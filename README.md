# buttoc.c3re.de – Button Operation Center

Upload-Seite für die Buttonmaschine des c3RE auf dem 40C3.
Besucher:innen laden am Handy oder Laptop eine Grafik hoch und geben einen **Wunschnamen** an.
Der Server wandelt das Bild in PNG um und legt es als `<Wunschname>.png` in einem Nextcloud-Ordner ab
(öffentliche Freigabe auf cloud.c3re.de, Upload per WebDAV). Die Crew an der Maschine holt sich die
Datei dort ab und setzt sie selbst in die Button-Vorlage.

Design nach dem [40C3-Styleguide](https://events.ccc.de/congress/2026/infos/styleguide/) (CC0):
Palette, Schriften Jersey 10 + Hack, Logo und Muster liegen unter `app/static/`.

## Verhalten

- **Formate:** JPG, PNG, HEIC/HEIF (iPhone), WebP, AVIF, GIF (erstes Bild), BMP, TIFF, SVG.
- **Umwandlung:** EXIF-Drehung wird angewendet, Transparenz bleibt erhalten, CMYK → RGB,
  längste Kante max. 4000 px, SVG wird auf 2400 px gerendert. Metadaten (GPS usw.) werden entfernt,
  ein eingebettetes Farbprofil bleibt.
- **Dateiname:** Wunschname wird bereinigt (Buchstaben inkl. Umlaute, Ziffern, Leerzeichen, `-_.()+!&,`,
  max. 60 Zeichen; Pfadtrenner/Steuerzeichen werden zu `_`). Ist der Name belegt, wird `-2`, `-3` …
  angehängt – **es wird nie eine vorhandene Datei überschrieben** (WebDAV `If-None-Match: *`).
  Der endgültige Name wird nach dem Upload angezeigt.
- **Grenzen:** 30 MB pro Datei, 110 MP, 40 Uploads je IP in 10 Minuten, 2 gleichzeitige Umwandlungen.
- **SVG-Sicherheit:** cairosvg mit `unsafe=False`: keine XML-Entities, externe Verweise
  (`file:`, `http:`, andere Dateien) werden nicht geladen, nur `data:`-URLs.
- Ohne JavaScript funktioniert das Formular auch (klassischer POST, HTML-Antwort).

## Entwicklung

```sh
uv venv -p 3.13 .venv && uv pip install -p .venv -r requirements-dev.txt
# macOS: cairo per Homebrew, Pfad für cairocffi setzen
DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib .venv/bin/python -m pytest -q
DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib NC_SHARE_URL=https://cloud.example.org/s/TOKEN \
  .venv/bin/uvicorn app.main:app --port 8765
```

Konfiguration per Umgebungsvariablen, siehe `.env.example` (`NC_SHARE_URL` ist Pflicht).

## Betrieb

Läuft auf **wau02** hinter Traefik. Details, Deploy und Rückweg: [docs/SERVER.md](docs/SERVER.md).

# buttoc.c3re.de – Button Operation Center

Button-Studio für die Buttonmaschinen des c3RE auf dem 40C3 (große 59-mm- und kleine 25-mm-Buttons).
Besucher:innen scannen am Stand einen QR-Code, wählen am Handy ein Bild, **schieben und zoomen es
selbst in einen Button-Kreis** und schicken es mit einem **Wunschnamen** ab. Die Crew prüft die Motive
unter `/admin`, gibt sie frei, legt Größe und Stückzahl fest und lädt einen **A4-Druckbogen als PDF** im Raster
der jeweiligen Vorlage (siehe [Druckformate](#druckformate)).
Am Stand bekommen die Besucher:innen ihr ausgedrucktes Motiv und **pressen ihren Button selbst** an der
Maschine – die Crew bereitet vor (prüfen, drucken) und leitet an.
Jedes Motiv landet zusätzlich als `<Wunschname>.png` (Kreis, außen transparent) in einem Nextcloud-Ordner.

Design nach dem [40C3-Styleguide](https://events.ccc.de/congress/2026/infos/styleguide/) (CC0):
Palette, Schriften Jersey 10 + Hack, Muster unter `app/static/`; Kopf-Logo ist das c3RE-Logo.

## Ablauf

1. **Bild wählen** → `POST /api/prepare`: Server liest das Bild (JPG, PNG, HEIC/HEIF, WebP, AVIF, GIF,
   BMP, TIFF, SVG), wendet die EXIF-Drehung an, entfernt Metadaten, legt eine Arbeitskopie (max. 4000 px,
   SVG auf 4000 px gerendert) und eine WebP-Vorschau an. Arbeitskopien verfallen nach 1 h.
   SVGs werden in einem eigenen Prozess mit harter Zeitgrenze (`SVG_TIMEOUT`, 10 s) gerendert, ohne externe
   Verweise; zu aufwendige SVGs werden mit der Bitte um ein PNG abgelehnt.
2. **Platzieren** (Canvas, `app/static/app.js`): Ziehen, Pinch mit zwei Fingern, Mausrad, Regler,
   90°-Drehung. Gezeigt werden der Rand **Ø 70 mm** (Perforation, wird umgeklappt) und die sichtbare
   Vorderseite **Ø 55 mm**. Das Bild **muss den äußeren Rand ganz füllen** (Zoom/Verschieben sind darauf
   begrenzt, der Server prüft es nochmal). Transparente Bilder dürfen kleiner sein, der Rest wird mit
   einer wählbaren Hintergrundfarbe gefüllt.
3. **Schärfe:** effektive Auflösung über den Druckkreis, groß unter dem Kreis angezeigt (Zahl + Balken).
   Ab 300 dpi „scharf“, 200–299 dpi „geht noch“, unter 200 dpi deutliche Warnung („niedrige Auflösung“,
   Knopf „Trotzdem abschicken“) – **abschicken bleibt immer möglich**, der Admin markiert solche Motive.
   Technische Untergrenze ist nur ein Ausschnitt von 64 px (bzw. das ganze Bild, wenn es kleiner ist).
   Hochskalierte oder verwackelte Fotos erkennt das nicht – dafür schaut die Crew drauf.
4. **Abschicken** → `POST /api/submit {token, name, crop{x,y,size}, rot, bg}`: Der Server schneidet aus der
   Arbeitskopie in voller Auflösung zu (Ø 72 mm = 70 mm + 1 mm Beschnitt ringsum, 300–600 dpi),
   prüft auf Hate-Symbole, speichert den Auftrag und legt das PNG in der Nextcloud ab
   (Name belegt → `-2`, `-3` …, nie überschreiben).

Nach dem Abschicken zeigt die Fertig-Seite eine **freiwillige Spendenbox**: Hinweis auf die Spendendose am Stand,
Bankverbindung des c3RE e.V. mit Kopierknöpfen (IBAN, Verwendungszweck) und einen aufklappbaren **GiroCode**
(EPC-QR ohne Betrag) für Banking-Apps. Der GiroCode ist eine feste Grafik (`app/static/img/girocode.svg`),
erzeugt mit `tools/girocode.py` – kein QR-Dienst. Bankdaten ändern: `tools/girocode.py` und `index.html` anpassen,
`.venv/bin/python tools/girocode.py` ausführen; `tests/test_donate.py` prüft, dass alles übereinstimmt.

Koordinatenvertrag Browser ↔ Server: siehe Kopf von `app/crop.py`.

## Admin (`/admin`)

- Liste aller Motive mit Vorschau (Klick = volle Auflösung), Namenssuche, Filter Neu/Ausgewählt.
- **Auswählen** (früher „Freigeben“), **Größe** (groß 59 / klein 25, Standard groß), **Stückzahl** (Standard 1), **Löschen**
  (lokal und in der Nextcloud).
- **Druckbogen:** zwei Knöpfe, **PDF große Buttons** (59 mm) und **PDF kleine Buttons** (25 mm), jeweils mit
  Übersicht und eigenem „Erster Platz“ (für angebrochene Bögen). Ins PDF kommen alle ausgewählten Motive
  **dieser Größe** mit Stückzahl > 0, nacheinander auf die Plätze (6 bzw. 12), mehrere Seiten nach Bedarf.
  Kein Versatz-Feld im Admin; die API (`/api/admin/pdf`) nimmt `dx`/`dy` in mm aber noch an. Der Dateiname nennt das Format
  (`buttoc-<Zeit>-25mm-13x.pdf`), damit das richtige Papier eingelegt wird.
  **Keine Linien oder Marken.** Im PDF ist `PrintScaling=None` gesetzt;
  trotzdem im Druckdialog **100 % / Tatsächliche Größe** wählen. Nach dem PDF werden die gedruckten Buttons
  gezählt und **alle Motive dieses Formats abgewählt** (Auswahl weg, Stückzahl wieder 1): Für den nächsten
  Bogen muss jedes Motiv bewusst neu ausgewählt werden. Motive des anderen Formats bleiben ausgewählt.
- Ohne `ADMIN_PASSWORD` ist der Bereich offen (nur Testbetrieb – **vor dem Congress setzen**). Mit Passwort:
  HTTP Basic Auth (Benutzername = `ADMIN_USER`, wenn gesetzt, sonst egal); nach 40 Fehlversuchen pro IP in 10 min gibt es 429, auch mit
  richtigem Passwort. Ändernde Anfragen verlangen zusätzlich den Header `X-Buttoc-Admin: 1`.

## Druckformate

Ein Motiv, zwei Größen: Der Editor arbeitet immer im 59-mm-Maß (Ø 70 Rand, Ø 55 sichtbar), gespeichert wird
das Quadrat um Ø 72 mm. Für 59 mm wird es in Originalgröße gedruckt, aber wie in der Vorlage genau auf den
Ø-70-Kreis beschnitten (kein Beschnittrand mehr). Für 25 mm wird dasselbe PNG maßstäblich verkleinert (Faktor 32/70), sodass der
Ø-70-Schnittkreis auf den Ø-32-Stanzkreis fällt und der sichtbare Ø-55-Bereich auf die Ø-25-Vorderseite
(55/70 ≈ 25/32). Raster in `app/pdf.py` (`FORMATS`), Mittelpunkte in mm ab oben links:

| Format | Vorlage | Plätze | Mittelpunkte | gedruckt |
|---|---|---|---|---|
| 59 mm | Badgematic „Bedruck_mich_Papier_Vorlage_59_mm_Button.studio3“: Rand 20, Abstände 30 waagerecht / 20 senkrecht | 6 (2 × 3) | x 55/155, y 55/145/235 | Ø 70, kein Beschnitt |
| 25 mm | Badgematic „Bedruck_mich_Papier_Vorlage_25_mm_Button.studio3“: Rand und Abstände 30 | 12 (3 × 4) | x 46/108/170, y 46/108/170/232 | Ø 32,9 (Stanzkreis 32, Vorderseite 25) |

Quelle sind die Maßangaben der Badgematic-Originale (Silhouette Studio, https://www.badgematic.de/media/…), die
die Stanzung des „Bedruck mich“-Papiers beschreiben; die eingebettete Geometrie ist binär, die Vorschau zu grob
zum Nachmessen. Gegengeprüft mit den Affinity-Vorlagen: Die 59-mm-Vorlage („mehrfachnutzen button 59 mm 12_2026.pdf“) ist ein Affinity-Export auf 210,14 × 297,01 mm; ihre Kreise liegen bei
x 55,07/155,07 (waagerecht mittig), y 54,96/144,96/234,96, auf echtem A4 also 55/155 × 55/145/235 (Abweichung ≤ 0,07 mm, per Render-
Vergleich geprüft). Ein Druckversatz landet damit direkt an der Perforation.
Die 25-mm-Affinity-Vorlage („VORLAGE 1–3 mehrfachnutzen button 25mm 12_2026.pdf“) zeichnet y 107,9/169,73/231,67,
beschriftet aber selbst „30 mm“ – gedruckt wird nach der Beschriftung bzw. Badgematic (≤ 0,33 mm Unterschied). Die Vorlage nennt außerdem „Motivgröße 23 mm“: Wichtiges, das im Editor ganz am
Ø-55-Ring liegt, sitzt beim kleinen Button knapp an der Kante der Vorderseite.

## Hate-Symbol-Erkennung (lokal)

`models/hate-symbols.onnx` (YOLO11n, 11 Klassen) läuft mit onnxruntime im Container – **kein Bild verlässt
den Server**. Die in onnxruntime eingebaute Microsoft-Telemetrie ist abgeschaltet (`ORT_DISABLE_TELEMETRY=1`
im Dockerfile und erzwungen in `app/detect.py`).
Trainiert mit `tools/hate_detector/train.py` auf dem Roboflow-Universe-Datensatz
[„hate symbol“ von SeraCV](https://universe.roboflow.com/seracv/hate-symbol) (Version 3, **CC BY 4.0**).
Gemeldet werden alle Klassen außer „Antifa“ (Vorgabe c3RE: wird mitgelernt, aber nie gemeldet).
Treffer werden im Admin markiert, nicht automatisch gelöscht; gedruckt wird nur, was die Crew ausgewählt
hat. Fehlt das Modell, zeigt der Admin „Prüfung aus“. Messwerte, Grenzen (u. a. schwächere
Hakenkreuz-Erkennung als das erste Modell) und Training: [models/README.md](models/README.md).

## Entwicklung

```sh
uv venv -p 3.13 .venv && uv pip install -p .venv -r requirements-dev.txt
# macOS: cairo per Homebrew, Pfad für cairocffi setzen
DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib .venv/bin/python -m pytest -q
DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib DATA_DIR=/tmp/buttoc-data \
  .venv/bin/uvicorn app.main:app --port 8765
```

Konfiguration per Umgebungsvariablen, siehe `.env.example`. Ohne `NC_SHARE_URL` läuft alles lokal,
nur die Nextcloud-Kopie entfällt.

## Betrieb

Läuft auf **wau02** hinter Traefik, Daten im Volume `./data`. Details, Deploy und Rückweg:
[docs/SERVER.md](docs/SERVER.md).

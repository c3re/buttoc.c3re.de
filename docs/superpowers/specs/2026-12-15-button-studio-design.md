# Button-Studio: Motiv im Kreis platzieren, Admin-Druck als PDF

Stand: 2026-12-15 · Entscheidungen vom Auftraggeber im Chat bestätigt („den Rest kannst du so bauen“).

## Warum

Am c3RE-Stand auf dem 40C3 steht eine Buttonmaschine (59-mm-Buttons). Besucher:innen scannen einen
QR-Code, landen auf buttoc.c3re.de und sollen ihr Motiv **selbst** in einen Button-Kreis setzen, vor
allem am Handy. Die Crew prüft die Motive, legt Stückzahlen fest und druckt ein PDF auf
**vorperforiertes A4-Papier**. Bisher wurden nur Rohbilder gesammelt; Zuschnitt und Platzierung
mussten von Hand passieren.

## Ziele

- Upload-Seite zeigt **einen** Button-Kreis. Das Bild wird mit den Fingern (Pinch/Drag) bzw. Maus
  (Rad/Drag, Zoom-Regler) verschoben und skaliert, bis es den **äußeren Ring (Ø 70 mm)** füllt.
- Es ist technisch **unmöglich**, den äußeren Ring nicht zu füllen (Zoom/Position werden begrenzt).
- **Schärfe-Prüfung** über die effektive Auflösung im Kreis: ≥ 300 dpi gut, 200–299 dpi Warnung,
  < 200 dpi deutliche Warnung – abschicken bleibt erlaubt (Änderung 15.12.2026 auf Wunsch c3RE, vorher
  abgelehnt); technische Untergrenze nur ein Ausschnitt von 64 px. SVG ist immer scharf.
- Wunschname bleibt Pflicht.
- **/admin**: Liste aller Motive mit Vorschau, Freigeben/Ablehnen/Löschen, Stückzahl je Motiv,
  „PDF erstellen“ → A4-PDF im Raster der Vorlage (6 Plätze), mehrere Motive teilen sich Bögen.
  Das PDF wird lokal per Doppelklick geöffnet und gedruckt.
- **Hate-Symbol-Erkennung, komplett selbst betrieben**: YOLO-Modell, trainiert auf dem
  Roboflow-Datensatz `seracv/hate-symbol` (CC BY 4.0), läuft per onnxruntime im Container.
  Treffer werden im Admin markiert (nicht automatisch blockiert); gedruckt wird nur Freigegebenes.

## Nicht-Ziele / Anti-Ziele

- **Nichts geht nach außen**: keine Cloud-Moderation (AWS, OpenAI, Google …), keine Hash-Dienste,
  keine externen Schriften/Skripte. Modelle werden einmalig beim Bauen/Trainieren geladen, Uploads
  verlassen den Server nie (außer in die eigene Nextcloud cloud.c3re.de).
- **Im Druck keine Linien, Ringe, Schnittmarken** – das Papier ist vorperforiert.
- Keine automatische CSAM-Erkennung (selbst betrieben nicht verfügbar); die manuelle Freigabe ist die
  Schutzschicht.
- Klasse „Antifa“ aus dem Datensatz wird **nicht** erkannt/markiert.
- Kein Nutzerkonto, kein Tracking.

## Vorlage (Quelle: „Buttons  59mm template.svg“, Inkscape, A4)

- 6 Plätze, Mittelpunkte (mm): x = 55 / 155, y = 55 / 145 / 235; Reihenfolge lo, ro, lm, rm, lu, ru.
- Ø 70 mm = Perforation/Zuschnitt (wird umgeklappt), Ø 55 mm = sichtbare Vorderseite.
- Druck mit **1 mm Beschnitt** (Ø 72 mm), kreisförmig beschnitten, damit leichte Druckerversätze
  keinen weißen Rand an der Perforation erzeugen. Der Editor erzwingt die Abdeckung von Ø 72 mm.
- PDF in exakter Größe (A4, 1:1); Hinweis im Admin „Drucken mit 100 % / Tatsächliche Größe“,
  zusätzlich `PrintScaling=None` im PDF. Optionaler Versatz dx/dy (mm) zum Justieren vor Ort und
  Start-Platz (für angebrochene Bögen).

## Ansätze (betrachtet)

1. **Zuschnitt im Browser (Canvas) und nur das Ergebnis hochladen** – einfach, aber HEIC kann nur
   Safari dekodieren, Qualität hängt vom Gerät ab.
2. **Zweistufig über den Server (gewählt)** – Datei hochladen → Server normalisiert (HEIC/SVG/CMYK,
   EXIF-Drehung) und liefert eine Vorschau; Browser liefert nur die Transformation (Ausschnitt,
   Drehung, Hintergrundfarbe); der Server schneidet aus dem Original in voller Auflösung zu. Gleiche
   Ergebnisse auf allen Geräten, Schärfeprüfung serverseitig verifizierbar.
3. Externe Editor-Bibliothek (Cropper.js o. ä.) – unnötige Abhängigkeit; Kreis-Abdeckung und
   dpi-Logik müssten ohnehin selbst gebaut werden.

Moderation: Cloud-Dienste verworfen (Vorgabe „alles selbst gehostet“). Gewählt: eigenes YOLO-Modell
auf `seracv/hate-symbol` + verpflichtende manuelle Freigabe.

## Ablauf

**Upload-Seite**
1. Datei wählen → `POST /api/prepare` → Server erzeugt Arbeitskopie (normalisiertes RGBA, max. 6000 px;
   SVG gerendert auf 4000 px) + Vorschau (≤ 2048 px) unter einem Zufalls-Token (1 h gültig).
2. Editor: Kreis-Bühne (quadratisch, Bildschirmbreite), Außenbereich abgedunkelt, Ø 70 als Rand,
   Ø 55 gestrichelt („sichtbar“), Zone dazwischen „wird umgeklappt“. Pinch/Drag/Rad/Regler, Drehen um
   90°, Hintergrundfarbe für transparente Bilder (Weiß + Styleguide-Farben). Ampel mit dpi.
3. Wunschname → `POST /api/submit {token, name, crop{x,y,size}, rot, bg}` → Server prüft Abdeckung und
   dpi, schneidet aus der Arbeitskopie zu (Ø 72 mm, 600 dpi wenn vorhanden, mind. 300 dpi
   Ausgabe), erkennt Symbole, speichert Auftrag, spiegelt `Wunschname.png` (Kreis, transparent außen)
   in die Nextcloud (nie überschreiben, `-2` …), löscht die Arbeitskopie.

**Admin `/admin`** (vorerst ohne Passwort; `ADMIN_PASSWORD` gesetzt → HTTP Basic Auth)
- Liste: Vorschau, Name, Zeit, dpi, Prüfergebnis (⚠ Klasse + Konfidenz), Status
  (neu/freigegeben/abgelehnt), Stückzahl, bisher gedruckt.
- Freigeben, Ablehnen (= Dateien lokal + in der Nextcloud löschen), Stückzahl setzen.
- „PDF erstellen“ aus allen freigegebenen Motiven mit Stückzahl > 0, Start-Platz, dx/dy → PDF-Download;
  danach wird „gedruckt“ hochgezählt und die Stückzahl auf 0 gesetzt.
- Admin-POSTs verlangen einen eigenen Header (Schutz gegen Cross-Site-Formulare).

## Technik

- FastAPI wie bisher; neue Module `crop.py` (Arbeitskopie, Zuschnitt, dpi), `store.py` (SQLite +
  Dateien unter `/data`), `pdf.py` (reportlab, Kreis-Clip, exakte mm-Positionen), `detect.py`
  (onnxruntime, YOLO-Ausgabe + NMS, Klassenfilter), `admin.py` (Routen).
- Daten: `/data/buttoc.db`, `/data/jobs/<id>.png` (Ø 72 mm Quadrat, Hintergrund eingerechnet),
  `/data/work/<token>/`. Container-Volume `./data:/data` (Besitzer UID 10001).
- Modell: `models/hate-symbols.onnx` im Repo (YOLO11n, 640 px), Training mit `tools/hate_detector/`
  (ultralytics, lokal auf dem Mac, Klasse „Antifa“ entfernt). Ohne Modell ist die Erkennung aus und
  der Admin zeigt „Prüfung aus“.
- Bisherige Härtungen bleiben (Größen-/Pixelgrenzen, SVG ohne externe Verweise, Rate-Limit, CSP).

## Dem Umsetzenden überlassen / eigene Entscheidungen

- Schwellen: Konfidenz für Markierung 0,35; dpi-Grenzen 200/300; Beschnitt 1 mm.
- Ausgabe-PNG mit 600 dpi Obergrenze (Ø 72 mm → max. 1701 px).
- Aufbewahrung: Arbeitskopien 1 h; Aufträge bis zum manuellen Löschen.
- Admin ohne Passwort ist öffentlich erreichbar – **vor dem Aushängen des QR-Codes Passwort setzen**.

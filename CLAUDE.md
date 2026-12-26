# buttoc.c3re.de

Button-Studio für die c3RE-Buttonmaschinen auf dem 40C3: Kreis-Editor (Canvas), öffentliche Bibliothek und Status,
/admin mit Freigabe und A4-PDF (reportlab) im Raster der 59-mm-Vorlage (6 Plätze) oder 25-mm-Vorlage (12 Plätze),
lokale Hate-Symbol-Erkennung (onnxruntime), Kopie in eine Nextcloud-Freigabe per WebDAV. Überblick: README.md, Betrieb: docs/SERVER.md.

- Tests: `DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib .venv/bin/python -m pytest -q` (macOS braucht cairo aus Homebrew).
- Deploy: **Push auf `main` geht nach 1–3 Minuten live** (Timer `buttoc-autodeploy` auf wau02, siehe docs/SERVER.md).
  Vor dem Push Tests laufen lassen, Unfertiges auf einen Branch.
- wau02: Zugriffe bündeln, möglichst eine SSH-Sitzung pro Aufgabe.
- Der Nextcloud-Freigabelink ist ein Geheimnis: nur in `/opt/docker/buttoc/.env`, nie ins Repo (auch nicht in Tests), nie in Logs.
- Koordinatenvertrag Editor ↔ Server steht oben in `app/crop.py`; `app.js` und `crop.py` nur zusammen ändern,
  `test_end_to_end_marker_position` sichert ihn ab.
- Nichts nach außen schicken: keine Cloud-Moderation, keine externen Skripte/Schriften (Vorgabe c3RE).
  onnxruntime telefoniert sonst nach Hause (1DS → mobile.events.data.microsoft.com): `ORT_DISABLE_TELEMETRY=1`
  bleibt in `app/detect.py` und im Dockerfile gesetzt; bei Paket-Updates Startlog auf `telemetry` prüfen.
- Spendenbox (Fertig-Seite): Bankdaten in `tools/girocode.py` und `index.html` gleich halten, GiroCode-SVG neu
  erzeugen (`.venv/bin/python tools/girocode.py`); Spende bleibt freiwillig, kein Betrag im QR, kein Zahlungsdienst.
- Im Druck-PDF nur Motive und darunter der eindeutige Name, keine Linien/Marken (Papier ist vorperforiert).
  Klasse „Antifa“ wird nie gemeldet.
- Gedruckt werden volle Bögen (`Store.take_sheet`), nicht volle nur mit extra Bestätigung der Crew (`partial`). `copies` = bestellt, `printed` = auf gezogenen Bögen,
  ausgelegt erst mit `sheets.ready` – nur dann sagt /status „liegt bereit“ (Leute kommen auch außerhalb der Öffnungszeiten).
- Namen sind eindeutig (Index auf `jobs.name_key`) und zugleich die ID für /status; dort nie ein Bild zeigen.
- Bibliothek: nur mit Einwilligung (`public`, kommt nur vom Upload) UND Auswahl durch die Crew; nach außen nur der Kreis.
- Raster nach den Badgematic-Originalen (`Bedruck_mich_Papier_Vorlage_{59,25}_mm_Button.studio3`, Maße in README).
  59 mm: PNG (Quadrat um Ø 72) in Originalgröße, Clip Ø 70 (Stanzkreis), kein Beschnitt.
  25 mm = dasselbe PNG verkleinert (Ø 70 → Ø 32), Editor/`crop.py` bleiben im 59-mm-Maß; Raster in `app/pdf.py` `FORMATS`.
- DB-Schema nur additiv ändern und in `Store._migrate` per `ALTER TABLE` nachziehen (Live-DB auf wau02 bleibt bestehen).
- `compose`-Änderungen brauchen einen manuellen Schritt auf wau02 (Kopie außerhalb des Klons), siehe docs/SERVER.md.
- Statische Dateien haben keine Cache-Header: bei Änderungen an CSS/JS `?v=` in allen HTML-Seiten hochzählen.
- Design: 40C3-Styleguide (Palette, Jersey 10 + Hack). Eingabefelder ≥ 16 px (iOS-Zoom).


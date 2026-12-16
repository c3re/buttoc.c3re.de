# buttoc.c3re.de

Button-Studio für die c3RE-Buttonmaschinen auf dem 40C3: Kreis-Editor (Canvas), /admin mit Freigabe und
A4-PDF (reportlab) im Raster der 59-mm-Vorlage (6 Plätze) oder 25-mm-Vorlage (12 Plätze, Größe pro Motiv),
lokale Hate-Symbol-Erkennung (onnxruntime), Kopie in eine Nextcloud-Freigabe per WebDAV. Überblick: README.md, Betrieb: docs/SERVER.md.

- Tests: `DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib .venv/bin/python -m pytest -q` (macOS braucht cairo aus Homebrew).
- Deploy: Push auf `main` → c3re-Updater auf wau02 baut nachts neu. Sofort: siehe docs/SERVER.md.
- wau02: Zugriffe bündeln, möglichst eine SSH-Sitzung pro Aufgabe.
- Der Nextcloud-Freigabelink ist ein Geheimnis: nur in `/opt/docker/buttoc/.env`, nie ins Repo (auch nicht in Tests), nie in Logs.
- Koordinatenvertrag Editor ↔ Server steht oben in `app/crop.py`; `app.js` und `crop.py` nur zusammen ändern,
  `test_end_to_end_marker_position` sichert ihn ab.
- Nichts nach außen schicken: keine Cloud-Moderation, keine externen Skripte/Schriften (Vorgabe c3RE).
  onnxruntime telefoniert sonst nach Hause (1DS → mobile.events.data.microsoft.com): `ORT_DISABLE_TELEMETRY=1`
  bleibt in `app/detect.py` und im Dockerfile gesetzt; bei Paket-Updates Startlog auf `telemetry` prüfen.
- Spendenbox (Fertig-Seite): Bankdaten in `tools/girocode.py` und `index.html` gleich halten, GiroCode-SVG neu
  erzeugen (`.venv/bin/python tools/girocode.py`); Spende bleibt freiwillig, kein Betrag im QR, kein Zahlungsdienst.
- Im Druck-PDF keine Linien/Marken (Papier ist vorperforiert). Klasse „Antifa“ wird nie gemeldet.
- Raster nach den Badgematic-Originalen (`Bedruck_mich_Papier_Vorlage_{59,25}_mm_Button.studio3`, Maße in README).
  59 mm: PNG (Quadrat um Ø 72) in Originalgröße, Clip Ø 70 (Stanzkreis), kein Beschnitt.
  25 mm = dasselbe PNG verkleinert (Ø 70 → Ø 32), Editor/`crop.py` bleiben im 59-mm-Maß; Raster in `app/pdf.py` `FORMATS`.
- DB-Schema nur additiv ändern und in `Store.__init__` per `ALTER TABLE` nachziehen (Live-DB auf wau02 bleibt bestehen).
- `compose`-Änderungen brauchen einen manuellen Schritt auf wau02 (Kopie außerhalb des Klons), siehe docs/SERVER.md.
- Design: 40C3-Styleguide (Palette, Jersey 10 + Hack). Eingabefelder ≥ 16 px (iOS-Zoom).


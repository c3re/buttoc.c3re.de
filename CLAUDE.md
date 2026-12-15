# buttoc.c3re.de

Upload-Seite für die c3RE-Buttonmaschine auf dem 40C3 (FastAPI + Pillow/pillow-heif/cairosvg,
Upload in eine Nextcloud-Freigabe per WebDAV). Überblick: README.md, Betrieb: docs/SERVER.md.

- Tests: `DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib .venv/bin/python -m pytest -q` (macOS braucht cairo aus Homebrew).
- Deploy: Push auf `main` → c3re-Updater auf wau02 baut nachts neu. Sofort: siehe docs/SERVER.md.
- wau02: pro Aufgabe nur eine SSH-Sitzung mit einem `sudo -n bash -s` (jeder sudo meldet sich bei den Admins).
- Der Nextcloud-Freigabelink ist ein Geheimnis (voller Schreib-/Löschzugriff): nur in `/opt/docker/buttoc/.env`, nie ins Repo, nie in Logs.
- Design: 40C3-Styleguide (Palette, Jersey 10 + Hack). Eingabefelder ≥ 16 px (iOS-Zoom).

## Linear

Team Kolja Sagorski (KOL), Projekt: noch anzulegen (Linear-Anbindung war bei der Ersteinrichtung am 2026-12-15 nicht angemeldet).

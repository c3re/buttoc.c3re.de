# Server: buttoc.c3re.de auf wau02

Stand: 2026-12-26 abends (Auto-Deploy bei Push auf `main`; Button-Studio: Kreis-Editor, /admin mit je einem PDF-Knopf für 59 und 25 mm, Raster nach Badgematic-Vorlagen, 59 mm mit Ø 70 ohne Beschnitt, lokale Symbol-Erkennung)

| | |
|---|---|
| Host | wau02.c3re.de, x86_64 |
| DNS | `buttoc.c3re.de` → wau02 |
| Projektordner | `/opt/docker/buttoc/` (root:root) |
| Compose | `/opt/docker/buttoc/docker-compose.yml` (= `deploy/docker-compose.yml` aus diesem Repo) |
| Quelle | `/opt/docker/buttoc/buttoc/` = Git-Klon von `https://github.com/c3re/buttoc.c3re.de` (Build-Kontext) |
| Geheimnis | `/opt/docker/buttoc/.env` (0600, root): `NC_SHARE_URL` = Nextcloud-Freigabelink, `ADMIN_USER` und `ADMIN_PASSWORD` (Admin-Login, gesetzt seit 16.12.). **Nie ins Repo.** |
| Daten | `/opt/docker/buttoc/data/` → `/data` im Container (Besitzer UID 10001): `buttoc.db` (SQLite, Aufträge und gezogene Bögen), `jobs/` (Druck-PNG + Vorschau), `work/` (Arbeitskopien, verfallen nach 1 h) |
| Proxy | Traefik v3 (`/opt/docker/traefik`), Netz `traefik_proxy`, Router `buttoc`/`buttoc-secure`, Zertifikat über Resolver `http` (Let's Encrypt HTTP-01) |
| Container | Dienst `app`, Port 8000 intern, `mem_limit: 2g`, `restart: always`, Healthcheck `/healthz` (schlägt fehl, wenn `/data` nicht beschreibbar ist) |
| Ablage | Nextcloud-Freigabe auf cloud.c3re.de (Ordner mit Schreibrecht) |

## Updates

**Ein Push auf `main` geht automatisch nach etwa 1–3 Minuten live.** Der Timer `buttoc-autodeploy.timer` auf wau02
vergleicht jede Minute `main` auf GitHub mit dem zuletzt behandelten Commit und ruft bei einem neuen Stand
`c3re-docker-update --project buttoc` auf: `git pull --ff-only`, `compose build --pull`, Healthcheck, Rückfall auf das
alte Image, Meldung wie beim nächtlichen Lauf. In GitHub liegt dafür kein Schlüssel, wau02 fragt nur selbst ab.

- Ein gescheiterter Commit wird nicht jede Minute neu versucht, sondern beim nächsten Push oder nachts.
- Der Rückfall setzt nur das Image zurück, nicht die Datenbank.
- Pause während des Backups und von 03:20 bis 03:30. Ist der Updater gerade belegt, geht es in der nächsten Minute weiter.
- Der nächtliche Lauf (03:30) bleibt und hält das Basis-Image `python:3.13-slim` aktuell.
- Skript und Units liegen in `deploy/autodeploy/`, installiert als root-eigene Kopien in `/usr/local/sbin` und
  `/etc/systemd/system`. Änderungen daran werden **nicht** automatisch übernommen, sondern von Hand kopiert
  (danach `systemctl daemon-reload`). Das ist Absicht: ein Push soll kein root-Code auf dem Host werden.

```sh
systemctl list-timers buttoc-autodeploy.timer            # läuft der Timer?
journalctl -u buttoc-autodeploy.service --since today    # was wurde ausgerollt?
systemctl disable --now buttoc-autodeploy.timer          # Automatik abschalten
rm /var/lib/buttoc-autodeploy/last-sha                   # aktuellen Stand erneut ausrollen
```

Von Hand ausrollen (nur falls die Automatik aus ist):

```sh
ssh <admin>@wau02.c3re.de 'sudo -n bash -s' <<'EOF'
cd /opt/docker/buttoc/buttoc && git pull --ff-only && cd .. && docker compose up -d --build && docker compose ps
EOF
```

Im `bash -s`-Heredoc jedes `docker compose exec -T …` mit `</dev/null` aufrufen, sonst liest `exec` den Rest des
Skripts von stdin und die folgenden Befehle laufen stillschweigend nicht (passiert am 16.12.).

Achtung: `docker-compose.yml` liegt als Kopie **außerhalb** des Klons. Ändert sich `deploy/docker-compose.yml`
(z. B. Volumes), muss die Kopie von Hand nachgezogen werden – der Updater tut das nicht:

```sh
ssh <admin>@wau02.c3re.de 'sudo -n bash -s' <<'EOF'
cd /opt/docker/buttoc && git -C buttoc pull --ff-only && cp buttoc/deploy/docker-compose.yml docker-compose.yml \
  && install -d -o 10001 -g 10001 -m 0750 data && docker compose up -d --build && docker compose ps
EOF
```

Achtung: Lokale Änderungen im Klon auf dem Server blockieren den Updater („Git-Arbeitsbaum mit lokalen
Änderungen“). Änderungen immer übers Repo.

## Prüfen

```sh
curl -sS https://buttoc.c3re.de/healthz          # {"ok":true,"detect":true}
ssh <admin>@wau02.c3re.de 'sudo -n bash -s' <<'EOF'
cd /opt/docker/buttoc && docker compose ps && docker compose logs --tail 50 app
EOF
```

Logs enthalten nur Auftragsnummer, Wunschname, dpi, Prüftreffer und Dateinamen (Access-Log ist aus), keine IP-Adressen und nicht den Freigabelink.
Bricht ein Upload ab, nennt die Meldung eine Fehler-Nr.; die Ursache steht im Log: `docker compose logs app | grep -A 30 <Fehler-Nr.>`.

## Admin-Passwort

`ADMIN_PASSWORD=…` und optional `ADMIN_USER=…` in `/opt/docker/buttoc/.env` eintragen, dann `docker compose up -d`
(liest `env_file` neu, erstellt den Container neu). Leeres Passwort = `/admin` ist offen (nur für Tests). Ohne
`ADMIN_USER` ist der Benutzername beim Login egal. Werte stehen nur in der `.env`, nie im Repo.

## Daten sichern / leeren

Alles liegt in `/opt/docker/buttoc/data/`. Nach dem Congress: `docker compose down`, Ordner archivieren
oder löschen. Die Nextcloud-Kopien bleiben davon unberührt.

## Freigabe wechseln

`.env` auf dem Server anpassen (`NC_SHARE_URL=https://cloud.c3re.de/s/<TOKEN>`), dann
`docker compose up -d` im Projektordner. Die Freigabe muss Schreibrecht haben (Upload per
`public.php/webdav`).

## Rückweg / Abbau

```sh
systemctl disable --now buttoc-autodeploy.timer
rm -f /etc/systemd/system/buttoc-autodeploy.{timer,service} /usr/local/sbin/buttoc-autodeploy && systemctl daemon-reload
cd /opt/docker/buttoc && docker compose down && cd .. && rm -rf /opt/docker/buttoc /var/lib/buttoc-autodeploy
```

Danach DNS-Eintrag `buttoc` entfernen. Andere Dienste sind nicht betroffen (keine Änderungen an
Traefik oder anderen Compose-Dateien).

## Bekannte Punkte

- Der Freigabelink ist geheim und liegt nur serverseitig; die Seite gibt ihn nie an Browser heraus.
- Symbol-Erkennung: `models/hate-symbols.onnx` wird ins Image gebaut; neu trainieren mit
  `tools/hate_detector/train.py` (siehe `models/README.md`), Datei committen, ausrollen.
- Keine Telemetrie: onnxruntime 1.32 bringt Microsofts 1DS-Telemetrie mit; `ORT_DISABLE_TELEMETRY=1` (Dockerfile +
  `app/detect.py`) schaltet sie ab. Kontrolle: im Startlog darf keine Zeile mit `telemetry_1ds` stehen.
- Rate-Limit pro IP (40/10 min) ist in-memory und großzügig, weil auf dem Congress viele Leute hinter
  derselben NAT-Adresse sitzen können.

## Änderungsprotokoll

- **2026-12-15, Button-Studio ausgerollt** (Commit fa85fc0, eine sudo-Sitzung): Klon gepullt,
  `docker-compose.yml` aus `deploy/` übernommen (vorher unverändert; Sicherung
  `docker-compose.yml.bak-studio-20261215-*`), `data/` angelegt (10001:10001, 0750), neu gebaut, healthy.
  `ADMIN_PASSWORD` noch **nicht** gesetzt (Testbetrieb, `/admin` offen). Abnahme von außen: Upload,
  Nextcloud-Kopie, Freigabe, PDF, Löschen inkl. Nextcloud ok. Symbol-Modell folgt per Push.
- **2026-12-15, Niedrige Auflösung + Symbol-Modell** (Commit 31e52f6, eine sudo-Sitzung): gepullt, Compose
  unverändert, neu gebaut, healthy, `detect: true`, 87 MiB. Im Startlog fiel `telemetry_1ds` auf: onnxruntime
  hatte Microsofts Telemetrie aktiv (11:53–11:56 UTC, rund 3 Minuten).
- **2026-12-15, Telemetrie aus** (zweite sudo-Sitzung, bewusst wegen „nichts nach außen“): `ORT_DISABLE_TELEMETRY=1`
  im Image und im Code, neu gebaut; Startlog ohne `telemetry_1ds`.
  Abnahme von außen: Upload 635 dpi + 106 dpi (angenommen, Badge „niedrige Auflösung“), Nextcloud-Kopie,
  Freigabe, PDF, Löschen inkl. Nextcloud ok, `detect: true`.
- **2026-12-15, SVG-Zeitgrenze + Modell mit 11 Klassen** (Commit dd7e066, eine sudo-Sitzung): neu gebaut, healthy,
  „Erkennung aktiv: 11 Klassen“, keine Telemetrie-Zeile. Im Container: normales SVG 1,5 s (2400 px), präpariertes
  SVG nach 5,0 s abgelehnt. Abnahme von außen ok (635 dpi, 106 dpi, SVG, PDF, Löschen inkl. Nextcloud).
  wau02 rendert SVGs ~7× langsamer als ein aktueller Mac (4000-px-Arbeitskopie ~2,7 s), deshalb `SVG_TIMEOUT`
  danach von 5 auf 10 s angehoben – kommt mit dem nächtlichen Updater, keine weitere sudo-Sitzung.
- **2026-12-15, Spendenbox, Texte, GitHub-Link, SVG 10 s** (Commit 04e49d9, vierte sudo-Sitzung des Tages, auf
  Wunsch sofort statt nachts): gepullt (dd7e066 → 04e49d9), Compose unverändert, neu gebaut, healthy, 11 Klassen,
  keine Telemetrie-Zeile, `SVG_TIMEOUT` 10.0 im Container. Abnahme von außen: `index.html` und `girocode.svg`
  identisch mit dem Repo, SVG-Upload 4,0 s ok.
- **2026-12-16, 25-mm-Format** (Push auf `main`, kein sudo, kommt mit dem nächtlichen Updater): Größe pro Motiv
  (groß 59 / klein 25) und Formatwahl beim Druckbogen. Neue Spalte `jobs.size` (Standard '59'), wird beim
  Start per `ALTER TABLE` in die bestehende `buttoc.db` eingetragen – kein manueller Schritt, Compose unverändert.
  Nach dem Ausrollen prüfen: `/admin` zeigt den Umschalter „groß · 59 / klein · 25“, PDF in 25 mm hat 12 Plätze.
  Ging nicht nachts, sondern am Abend mit dem folgenden Sofort-Deploy live.
- **2026-12-16 abends, 59-mm-Vorlage 12_2026 + zwei PDF-Knöpfe** (Commits 4872747, 6367954; eine sudo-Sitzung plus
  kurze Nachprüfung, auf Wunsch sofort): Klon 4be933c → 6367954, bringt auch das 25-mm-Format (be5f25e) mit.
  Compose, Dockerfile und `requirements.txt` unverändert, neu gebaut, healthy. Im Container: 59 mm Bild 72 mm,
  Clip Ø 70 (vorher Ø 72 mit Beschnitt), 25 mm Ø 32,91. `jobs.size` per `ALTER TABLE` angelegt (5 Aufträge, alle
  groß). 11 Klassen, keine Telemetrie-Zeile. Von außen: `healthz` ok, `admin.html`, `admin.js`, `style.css`
  byte-gleich mit dem Repo. Bewusst kein PDF auf live erzeugt (würde freigegebene Motive als gedruckt markieren);
  der erste echte Bogen ist zugleich der Probedruck: Kreise müssen auf der Ø-70-Perforation liegen.
- **2026-12-16 abends, Raster nach Badgematic-Originalen** (Commit e948818, eine sudo-Sitzung, auf Wunsch sofort):
  25 mm jetzt y 46/108/170/232 (vorher 107,9/169,73/231,67 aus der Affinity-Zeichnung), 59 mm unverändert
  bestätigt; `admin.html` lädt `style.css`/`admin.js` mit `?v=20261216b` (keine Cache-Header auf `/static`).
  Klon 6367954 → e948818, healthy, 11 Klassen, keine Telemetrie-Zeile; von außen Assets byte-gleich mit dem Repo.
- **2026-12-16 abends, nach dem PDF abwählen** (Commit 0d86b01, eine sudo-Sitzung, auf Wunsch sofort): nach jedem
  Druckbogen verlieren alle Motive der gedruckten Größe ihre Freigabe (Stückzahl 1); kein Schema-Change.
  Klon e948818 → 0d86b01, healthy, 11 Klassen, keine Telemetrie-Zeile, Assets `?v=20261216c` live.
  Die fünf alten Testmotive stehen noch auf „freigegeben, Stückzahl 0“ und werden beim nächsten 59-mm-Bogen mit abgewählt.
- **2026-12-16 abends, Admin-Login + „Auswählen“** (Commits 06886b8, 5fe81d6; zwei sudo-Sitzungen): `ADMIN_PASSWORD`
  und `ADMIN_USER` in `.env` gesetzt (Werte nur dort; Sicherungen `.env.bak-adminpw-20261216-202522` und
  `.env.bak-adminuser-*`, beide 0600 root). Benutzername wird jetzt geprüft, wenn `ADMIN_USER` gesetzt ist.
  „Freigeben“ heißt im Admin „Auswählen“. Klon 0d86b01 → 5fe81d6, healthy, keine Telemetrie-Zeile.
  Von außen: ohne Login 401, falscher Benutzer oder falsches Passwort 401, richtiger Login 200, `protected: true`.
- **2026-12-16 abends, Versatz-Felder raus** (Commit 3fb038d, eine sudo-Sitzung): Admin ohne „Versatz x/y“ (API nimmt
  `dx`/`dy` weiter an). Klon 5fe81d6 → 3fb038d, healthy, keine Telemetrie-Zeile; von außen `admin.js` byte-gleich.
- **2026-12-26, eindeutige Namen, Status, Bibliothek, nur volle Bögen** (Commit 045aa7e, ausgerollt 19:50 mit dem
  ersten Lauf des Auto-Deploys, Compose unverändert). Beim ersten Start wurde `buttoc.db` einmalig umgestellt: neue
  Spalten `public`, `hidden`, `name_key`, neue Tabelle `sheets`. `copies` zählt ab dann die bestellte Gesamtzahl;
  schon Gedrucktes gilt als erledigt, Ausgewähltes wartet weiter. Doppelte Namen von früher bleiben bestehen.
  Die App hat vorher selbst eine Sicherung angelegt (`data/buttoc-vor-sammelboegen.db`). Das alte Image kann die umgestellte
  Datenbank nicht lesen: Für den Rückweg Container stoppen, `buttoc.db-wal`/`-shm` entfernen und die Sicherung als
  `buttoc.db` zurückkopieren. Nach dem Ausrollen prüfen: `/status` und `/bibliothek` laden, `/admin` zeigt je Größe das Bogenraster.
- **2026-12-26 abends, Auto-Deploy eingerichtet** (Commit e9c212b, eine sudo-Sitzung): `buttoc-autodeploy` (Skript,
  Service, Timer) installiert, gemeinsamer Updater unverändert. Erster Lauf: Klon d8bf6cb → e9c212b, Bau und Start
  in 13 s, healthy, 11 Klassen, keine Telemetrie-Zeile; von außen `healthz`, `/status` und `/bibliothek` 200.
- Sicherheits-Schnellprüfung 15.12.: `ADMIN_PASSWORD` ist seit 16.12. gesetzt; offen bleibt die Bestätigung,
  dass Traefik `X-Forwarded-For` von außen verwirft (Rate-Limit/Admin-Sperre hängen daran).

# Server: buttoc.c3re.de auf wau02

Stand: 2026-12-15 (Ersteinrichtung)

| | |
|---|---|
| Host | wau02.c3re.de (116.203.223.175), x86_64 |
| DNS | `buttoc.c3re.de` CNAME/A → wau02 (INWX, vom Nutzer gesetzt) |
| Projektordner | `/opt/docker/buttoc/` (root:root) |
| Compose | `/opt/docker/buttoc/docker-compose.yml` (= `deploy/docker-compose.yml` aus diesem Repo) |
| Quelle | `/opt/docker/buttoc/buttoc/` = Git-Klon von `https://github.com/c3re/buttoc.c3re.de` (Build-Kontext) |
| Geheimnis | `/opt/docker/buttoc/.env` (0600, root): `NC_SHARE_URL` = Nextcloud-Freigabelink. **Nie ins Repo.** |
| Proxy | Traefik v3 (`/opt/docker/traefik`), Netz `traefik_proxy`, Router `buttoc`/`buttoc-secure`, Zertifikat über Resolver `http` (Let's Encrypt HTTP-01) |
| Container | Dienst `app`, Port 8000 intern, `mem_limit: 1536m`, `restart: always`, Healthcheck `/healthz` |
| Ablage | Nextcloud-Freigabe auf cloud.c3re.de (Ordner mit Schreibrecht, kein Passwort) |

## Updates

Der c3re-Updater (`/usr/local/sbin/c3re-docker-update`, nachts 03:30 auf wau02) behandelt das Projekt
automatisch: Der Build-Kontext ist ein Git-Klon, also `git pull --ff-only` und `compose build --pull`,
neues Image nur, wenn sich etwas geändert hat, Rückfall bei kaputtem Healthcheck.
**Ein Push auf `main` geht also in der folgenden Nacht live.** Abhängigkeiten sind in `requirements.txt`
gepinnt; ein nächtlicher Rebuild ändert ohne Push nur das Basis-Image `python:3.13-slim`.

Sofort ausrollen (eine Sitzung, ein sudo):

```sh
ssh kolja@wau02.c3re.de 'sudo -n bash -s' <<'EOF'
cd /opt/docker/buttoc/buttoc && git pull --ff-only && cd .. && docker compose up -d --build && docker compose ps
EOF
```

Achtung: Lokale Änderungen im Klon auf dem Server blockieren den Updater („Git-Arbeitsbaum mit lokalen
Änderungen“). Änderungen immer übers Repo.

## Prüfen

```sh
curl -sS https://buttoc.c3re.de/healthz          # {"ok":true}
ssh kolja@wau02.c3re.de 'sudo -n bash -s' <<'EOF'
cd /opt/docker/buttoc && docker compose ps && docker compose logs --tail 50 app
EOF
```

Logs enthalten nur den gespeicherten Dateinamen und Größen, keine IP-Adressen und nicht den Freigabelink.

## Freigabe wechseln

`.env` auf dem Server anpassen (`NC_SHARE_URL=https://cloud.c3re.de/s/<TOKEN>`), dann
`docker compose up -d` im Projektordner. Die Freigabe muss Schreibrecht haben (Upload per
`public.php/webdav`).

## Rückweg / Abbau

```sh
cd /opt/docker/buttoc && docker compose down && cd .. && rm -rf /opt/docker/buttoc
```

Danach DNS-Eintrag `buttoc` bei INWX entfernen. Andere Dienste sind nicht betroffen (keine Änderungen an
Traefik oder anderen Compose-Dateien).

## Bekannte Punkte

- Die Nextcloud-Freigabe gibt jedem mit dem Link volle Rechte inkl. Löschen. Der Link liegt deshalb nur
  serverseitig; die Seite gibt ihn nie an Browser heraus. Für die Crew an der Maschine ggf. eine
  zweite, eigene Freigabe/Zugang nutzen.
- Rate-Limit pro IP (40/10 min) ist in-memory und großzügig, weil auf dem Congress viele Leute hinter
  derselben NAT-Adresse sitzen können.

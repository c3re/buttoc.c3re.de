# Button-Studio Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Upload-Seite mit Kreis-Editor (Pinch/Drag, Abdeckung Ø 72 mm, dpi-Prüfung) plus `/admin` mit Freigabe, Stückzahlen und A4-PDF im Raster der 59-mm-Vorlage; Hate-Symbol-Erkennung lokal per ONNX.

**Architecture:** Zweistufiger Upload (prepare → submit) gegen FastAPI; Server normalisiert und schneidet aus voller Auflösung zu; Aufträge in SQLite + Dateien unter `/data`; PDF mit reportlab; YOLO-ONNX via onnxruntime, optional.

**Tech Stack:** Python 3.13, FastAPI, Pillow/pillow-heif/cairosvg, reportlab, onnxruntime, numpy; Vanilla-JS (Pointer Events, Canvas); ultralytics nur zum Training auf dem Mac.

**Spec:** `docs/superpowers/specs/2026-12-15-button-studio-design.md`

> **Nachtrag 15.12.2026:** Niedrige Auflösung (< 200 dpi) wird nicht mehr abgelehnt, sondern nur deutlich
> gewarnt („Trotzdem abschicken“). Wo dieser Plan von Ablehnung/422/gesperrtem Absenden unter 200 dpi
> spricht, gilt das nicht mehr; maßgeblich sind Spec, README und `app/crop.py`.

## Global Constraints

- Nichts nach außen: keine externen Dienste/Requests zur Laufzeit außer der eigenen Nextcloud.
- Im PDF keine Linien/Ringe/Marken; Motiv kreisförmig beschnitten auf Ø 72 mm (70 + 2 × 1 mm Beschnitt).
- Plätze (mm, Mittelpunkt, A4 hochkant, Ursprung oben links): (55,55) (155,55) (55,145) (155,145) (55,235) (155,235).
- dpi = Quellpixel über 72 mm ÷ (72/25,4); < 200 abgelehnt, 200–299 Warnung, ≥ 300 gut.
- Ausgabe Ø 72 mm mit min(600 dpi, Quell-dpi), mindestens 300 dpi (→ 851…1701 px Kantenlänge).
- Klasse „Antifa“ wird nie gemeldet; Markier-Schwelle 0,35.
- Admin offen, solange `ADMIN_PASSWORD` leer; sonst HTTP Basic. Admin-POST/DELETE verlangen Header `X-Buttoc-Admin: 1`.
- Wunschname-Bereinigung und Nextcloud-„nie überschreiben“ wie bisher (`names.py`, `nextcloud.py`).

## Review Focus

- Querformat-/Hochformat-Fotos und 90°-Drehung: Ausschnitt muss nach Drehung im Bild liegen → Test `test_crop_rotated_bounds`.
- Transparente PNG/SVG: Hintergrundfarbe wird eingerechnet, keine schwarzen Ränder → Test `test_crop_transparent_bg`.
- Token abgelaufen/unbekannt beim Submit → 410 mit verständlichem Text → Test `test_submit_unknown_token`.
- Zwei Motive mit gleichem Wunschnamen → zwei Aufträge, Nextcloud `-2` → Test `test_submit_same_name_twice`.
- PDF mit 7 Kopien → 2 Seiten, Start-Platz 5 → Seite 1 nur Plätze 5–6 → Test `test_layout_start_slot`.

---

### Task 1: Arbeitskopie, Zuschnitt, dpi (`app/crop.py`)

**Files:** Create `app/crop.py`; Modify `app/convert.py` (Hilfen wiederverwenden); Test `tests/test_crop.py`

**Interfaces – Produces:**
- `BLEED_MM = 72.0`, `MIN_DPI = 200`, `GOOD_DPI = 300`, `MAX_OUT_DPI = 600`
- `load_working(data: bytes) -> PIL.Image` (RGBA, EXIF gedreht, SVG auf 4000 px, max. Kante 6000 px; wirft `ConversionError`)
- `dpi_for(size_px: float) -> float`
- `@dataclass Crop(x: float, y: float, size: float, rot: int)` – Quadrat in Pixeln der **gedrehten** Arbeitskopie, `rot ∈ {0,90,180,270}`
- `validate(img_w, img_h, crop) -> None` (wirft `CropError` mit Nutzertext bei Ausschnitt außerhalb, dpi < 200, rot ungültig)
- `render(img, crop, bg: str) -> PIL.Image` (RGB, quadratisch, Hintergrund `#rrggbb` eingerechnet)
- `circle_png(square: Image) -> bytes` (RGBA, außen transparent, für die Nextcloud)

- [ ] Tests: `test_dpi_for` (851 px → ≈300), `test_validate_outside`, `test_validate_low_dpi` (500 px → CropError), `test_crop_rotated_bounds`, `test_crop_transparent_bg`, `test_render_output_size` (Quelle 3000 px → 1701 px; Quelle 600 px → 851 px), `test_svg_working_sharp` (SVG → längste Kante 4000).
- [ ] Implementieren, Tests grün, Commit.

### Task 2: Auftragsablage (`app/store.py`)

**Files:** Create `app/store.py`; Test `tests/test_store.py`

**Interfaces – Produces:** `Store(root: Path)` mit `put_work(token, img, preview_png) / get_work(token) -> Image | None / drop_work(token) / sweep_work(max_age_s=3600)`, `add_job(name, filename, png: bytes, dpi, flags: list[dict]) -> Job`, `list_jobs() -> list[Job]`, `get_job(id)`, `update_job(id, status=None, copies=None)`, `mark_printed(ids_copies: dict[int,int])`, `delete_job(id)`, `job_png_path(id) -> Path`; `Job` = dataclass(id, name, filename, created, dpi, flags, status, copies, printed, cloud_ok).

- [ ] Tests: anlegen/listen/ändern/löschen, `sweep_work` entfernt alte Tokens, Token-Format nur `[A-Za-z0-9_-]{20,}` (Pfadschutz).
- [ ] Implementieren (sqlite3, eine Datei, Lock), Commit.

### Task 3: Hate-Symbol-Erkennung (`app/detect.py`)

**Files:** Create `app/detect.py`; Test `tests/test_detect.py`; Create `tools/hate_detector/train.py`, `tools/hate_detector/README.md`

**Interfaces – Produces:** `Detector(model_path: Path | None)`, `.enabled: bool`, `.detect(img: PIL.Image) -> list[dict(label:str, score:float)]`; `postprocess(output: np.ndarray, names: list[str], conf=0.35) -> list[dict]` (YOLOv8/11-ONNX-Ausgabe `[1, 4+nc, N]`, NMS je Klasse, `Antifa` gefiltert). Klassennamen stehen in den ONNX-Metadaten (`names`).

- [ ] Tests: ohne Modell `enabled=False`, `detect()==[]`; `postprocess` mit künstlichem Tensor (zwei Boxen gleiche Klasse → eine; Antifa → verworfen; unter Schwelle → leer).
- [ ] Trainingsskript: Datensatz-ZIP entpacken, Klasse Antifa entfernen (Labels umnummerieren), YOLO11n 640, Export ONNX nach `models/hate-symbols.onnx`, Metriken ausgeben.

### Task 4: PDF (`app/pdf.py`)

**Files:** Create `app/pdf.py`; Test `tests/test_pdf.py`

**Interfaces – Produces:** `SLOTS_MM` (Liste wie oben), `layout(items: list[tuple[int,int]], start_slot: int = 1) -> list[list[tuple[int,int]]]` (Seiten → (Slot-Index, Job-ID)), `build_pdf(pages, png_path: Callable[[int], Path], dx_mm=0.0, dy_mm=0.0) -> bytes`.

- [ ] Tests: `test_layout_start_slot`, `test_layout_mixed` (2×A, 5×B → Seite 1: A,A,B,B,B,B; Seite 2: B), `test_pdf_pages_and_size` (pypdf: A4 595.28×841.89 pt, Seitenzahl, `/PrintScaling /None`), `test_pdf_image_position` (Bildmatrix eines Platzes = Mittelpunkt ± 36 mm).
- [ ] Implementieren (reportlab: Kreis-Clip-Pfad, `drawImage` 72×72 mm, y-Achse spiegeln), Commit.

### Task 5: Öffentliche API (`app/main.py`)

**Files:** Modify `app/main.py`; Test `tests/test_api.py` (bestehende `tests/test_app.py` an neue Endpunkte anpassen, `/api/upload` entfällt)

**Interfaces – Consumes:** Tasks 1–3, `nextcloud.ShareClient.upload_unique`. **Produces:** `POST /api/prepare` (multipart `file`) → `{token, preview, width, height, alpha, vector}`; `GET /api/work/{token}/preview`; `POST /api/submit` (JSON `{token, name, crop:{x,y,size}, rot, bg}`) → `{ok, filename, dpi}`; Cloud-Spiegel als Kreis-PNG; Fehler JSON `{ok:false,error}`.

- [ ] Tests: prepare HEIC/SVG/JPEG, submit ok, `test_submit_unknown_token` (410), `test_submit_same_name_twice`, low-dpi 422, Cloud down → Auftrag trotzdem gespeichert (`cloud_ok=False`), Rate-Limit greift auf prepare.
- [ ] Implementieren, Commit.

### Task 6: Admin-API (`app/admin.py`)

**Files:** Create `app/admin.py`; Modify `app/main.py` (Router einbinden); Test `tests/test_admin.py`

**Produces:** `GET /admin` (HTML), `GET /api/admin/jobs`, `GET /api/admin/jobs/{id}.png`, `PATCH /api/admin/jobs/{id}` `{status?, copies?}`, `DELETE /api/admin/jobs/{id}` (lokal + Nextcloud), `POST /api/admin/pdf` `{start_slot, dx, dy}` → `application/pdf` (attachment), danach `mark_printed`; `POST /api/admin/cloud-retry`.

- [ ] Tests: ohne Passwort offen; mit `ADMIN_PASSWORD` 401 ohne/200 mit Basic Auth; POST ohne `X-Buttoc-Admin` → 403; ablehnen löscht Datei; PDF nur aus freigegebenen mit copies > 0, danach copies 0 / printed erhöht; keine Aufträge → 400.
- [ ] `ShareClient.delete(filename)` ergänzen (+ Test). Commit.

### Task 7: Frontend Editor + Admin-Oberfläche

**Files:** Modify `app/static/index.html`, `app/static/app.js`, `app/static/style.css`; Create `app/static/admin.html`, `app/static/admin.js`

- [ ] Editor: Schritte Datei → Platzieren → Name; Canvas-Bühne, Overlay (außen abgedunkelt, Ø 70 Rand, Ø 55 gestrichelt), Pointer-Events Pinch/Drag, Rad, Zoom-Regler, 90°-Drehen, Hintergrundfarben (nur bei Transparenz), dpi-Ampel, Absenden gesperrt bei < 200 dpi; Zoom/Position werden auf Abdeckung von Ø 72 begrenzt.
- [ ] Admin: Tabelle/Karten mobil-tauglich, Status-Filter, Stückzahl ±, Freigeben/Ablehnen, Warnmarke, PDF-Knopf mit Start-Platz und dx/dy, Hinweis „100 % drucken“.
- [ ] Browser-Prüfung 390 px und Desktop (Playwright), Commit.

### Task 8: Betrieb

**Files:** Modify `Dockerfile`, `requirements*.txt`, `deploy/docker-compose.yml` (Volume `./data:/data`), `README.md`, `docs/SERVER.md`, `CLAUDE.md`

- [ ] amd64-Image bauen, alle Tests im Container, Deploy auf wau02 in einer sudo-Sitzung (data-Verzeichnis 10001, Compose kopieren, up), Abnahme von außen, Commit + Push.

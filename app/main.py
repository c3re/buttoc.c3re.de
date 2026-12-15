"""buttoc.c3re.de – Button Operation Center: Motive für die Buttonmaschine hochladen."""

import html
import logging
import os
import threading
import time
from collections import defaultdict, deque
from pathlib import Path

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from .convert import ConversionError, to_png
from .names import InvalidName, sanitize_name
from .nextcloud import ShareClient, UploadError

log = logging.getLogger("buttoc")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

STATIC = Path(__file__).parent / "static"
MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "30"))
MAX_UPLOAD = MAX_UPLOAD_MB * 1024 * 1024
RATE_COUNT = int(os.environ.get("RATE_COUNT", "40"))  # Uploads pro IP ...
RATE_WINDOW = int(os.environ.get("RATE_WINDOW", "600"))  # ... in so vielen Sekunden
PARALLEL = int(os.environ.get("PARALLEL", "2"))  # gleichzeitige Konvertierungen

CSP = (
    "default-src 'self'; img-src 'self' blob: data:; style-src 'self'; script-src 'self'; "
    "font-src 'self'; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
)

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")

_slots = threading.BoundedSemaphore(PARALLEL)
_hits: dict[str, deque] = defaultdict(deque)
_hits_lock = threading.Lock()
_last_sweep = 0.0


def get_share() -> ShareClient:
    share = getattr(app.state, "share", None)
    if share is None:
        share = ShareClient(os.environ["NC_SHARE_URL"], os.environ.get("NC_SHARE_PASSWORD", ""))
        app.state.share = share
    return share


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "?"


def _rate_ok(ip: str) -> bool:
    global _last_sweep
    now = time.monotonic()
    with _hits_lock:
        if now - _last_sweep > 60:  # höchstens minütlich: abgelaufene IPs ganz entfernen
            _last_sweep = now
            for k in [k for k, v in _hits.items() if not v or now - v[-1] > RATE_WINDOW]:
                del _hits[k]
        q = _hits[ip]
        while q and now - q[0] > RATE_WINDOW:
            q.popleft()
        if len(q) >= RATE_COUNT:
            return False
        q.append(now)
        return True


@app.middleware("http")
async def guard(request: Request, call_next):
    if request.method == "POST" and request.url.path == "/api/upload":
        length = request.headers.get("content-length")
        if length is None:
            return _error(request, 411, "Größe der Anfrage fehlt / missing Content-Length")
        if not length.isdigit() or int(length) > MAX_UPLOAD + 64 * 1024:
            return _error(request, 413, f"Datei zu groß (max. {MAX_UPLOAD_MB} MB) / file too large (max {MAX_UPLOAD_MB} MB)")
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = CSP
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    return response


def _wants_json(request: Request) -> bool:
    return "application/json" in request.headers.get("accept", "")


def _page(title: str, body: str, status: int) -> HTMLResponse:
    return HTMLResponse(
        f"""<!doctype html><html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)} · buttoc</title><link rel="stylesheet" href="/static/style.css"></head>
<body><main class="wrap"><section class="box"><h2 class="box-title">{html.escape(title)}</h2>
<div class="box-body">{body}<p><a class="btn" href="/">Zurück / back</a></p></div></section></main></body></html>""",
        status_code=status,
    )


def _error(request: Request, status: int, message: str) -> Response:
    if _wants_json(request):
        return JSONResponse({"ok": False, "error": message}, status_code=status)
    return _page("Fehler / Error", f"<p>{html.escape(message)}</p>", status)


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/healthz", include_in_schema=False)
def healthz():
    return {"ok": True}


@app.post("/api/upload")
def upload(request: Request, name: str = Form(""), file: UploadFile | None = File(None)):
    try:
        stem = sanitize_name(name)
    except InvalidName:
        return _error(request, 400, "Bitte einen Wunschnamen angeben / please enter a name")
    if file is None or not file.filename:
        return _error(request, 400, "Bitte eine Grafik auswählen / please choose an image")
    if not _rate_ok(_client_ip(request)):
        return _error(request, 429, "Zu viele Uploads, bitte kurz warten / too many uploads, please wait a bit")

    data = file.file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        return _error(request, 413, f"Datei zu groß (max. {MAX_UPLOAD_MB} MB) / file too large (max {MAX_UPLOAD_MB} MB)")

    if not _slots.acquire(timeout=90):
        return _error(request, 503, "Gerade viel los, bitte nochmal versuchen / busy, please try again")
    try:
        png = to_png(data)
    except ConversionError as exc:
        log.info("Konvertierung abgelehnt (%s, %d Bytes): %s", file.content_type, len(data), exc)
        return _error(request, 422, str(exc))
    except Exception:
        log.exception("Konvertierung fehlgeschlagen")
        return _error(request, 422, "Bild konnte nicht umgewandelt werden / could not convert image")
    finally:
        _slots.release()

    try:
        stored = get_share().upload_unique(stem, png)
    except UploadError as exc:
        log.error("Upload in die Nextcloud fehlgeschlagen: %s", exc)
        return _error(request, 502, "Ablage gerade nicht erreichbar, bitte später nochmal / storage unavailable, please retry later")

    log.info("gespeichert: %s (%d -> %d Bytes)", stored, len(data), len(png))
    if _wants_json(request):
        return {"ok": True, "filename": stored}
    return _page("Angekommen! / Received!", f"<p>Gespeichert als / saved as <code>{html.escape(stored)}</code></p>", 200)

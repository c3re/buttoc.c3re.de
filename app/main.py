"""buttoc.c3re.de – Button Operation Center: Motive platzieren und drucken; gepresst wird am Stand selbst."""

import errno
import io
import logging
import os
import secrets
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel, Field, ValidationError

from . import crop as C
from .convert import ConversionError
from .detect import Detector
from .names import InvalidName, sanitize_name
from .nextcloud import ShareClient, UploadError
from .store import SIZES, NameTaken, Store

log = logging.getLogger("buttoc")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

STATIC = Path(__file__).parent / "static"
DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "30"))
MAX_UPLOAD = MAX_UPLOAD_MB * 1024 * 1024
MAX_JSON = 16 * 1024
RATE_COUNT = int(os.environ.get("RATE_COUNT", "40"))  # Uploads pro IP ...
RATE_WINDOW = int(os.environ.get("RATE_WINDOW", "600"))  # ... in so vielen Sekunden
PARALLEL = int(os.environ.get("PARALLEL", "2"))  # gleichzeitige Bildverarbeitungen
MAX_COPIES = int(os.environ.get("MAX_COPIES", "12"))  # Stückzahl, die man beim Upload höchstens bestellen kann
WORK_TTL = 3600

CSP = (
    "default-src 'self'; img-src 'self' blob: data:; style-src 'self'; script-src 'self'; "
    "font-src 'self'; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
)


def _sweeper(stop: threading.Event):
    while not stop.wait(300):
        try:
            n = get_store().sweep_work(WORK_TTL)
            if n:
                log.info("%d abgelaufene Arbeitskopien entfernt", n)
        except Exception:
            log.exception("Aufräumen fehlgeschlagen")


@asynccontextmanager
async def lifespan(_app):
    stop = threading.Event()
    try:
        get_store().sweep_work(WORK_TTL)
    except Exception:
        log.exception("Ablage nicht nutzbar")
    threading.Thread(target=_sweeper, args=(stop,), daemon=True).start()
    get_detector()
    yield
    stop.set()


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")

_slots = threading.BoundedSemaphore(PARALLEL)
_hits: dict[str, deque] = defaultdict(deque)
_hits_lock = threading.Lock()
_state_lock = threading.Lock()
_last_sweep = 0.0


def get_share() -> ShareClient | None:
    share = getattr(app.state, "share", None)
    if share is None and os.environ.get("NC_SHARE_URL"):
        share = ShareClient(os.environ["NC_SHARE_URL"], os.environ.get("NC_SHARE_PASSWORD", ""))
        app.state.share = share
    return share


def get_store() -> Store:
    with _state_lock:
        store = getattr(app.state, "store", None)
        if store is None:
            store = app.state.store = Store(DATA_DIR)
        return store


def get_detector() -> Detector:
    with _state_lock:
        det = getattr(app.state, "detector", None)
        if det is None:
            path = os.environ.get("MODEL_PATH")
            det = app.state.detector = Detector(Path(path)) if path else Detector()
        return det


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


def _rate_blocked(key: str) -> bool:
    """Nur prüfen, nichts zählen: ist der Schlüssel schon am Limit?"""
    now = time.monotonic()
    with _hits_lock:
        q = _hits.get(key)
        if not q:
            return False
        while q and now - q[0] > RATE_WINDOW:
            q.popleft()
        return len(q) >= RATE_COUNT


def error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"ok": False, "error": message}, status_code=status)


@app.middleware("http")
async def guard(request: Request, call_next):
    if request.method in ("POST", "PATCH", "PUT"):
        limit = MAX_UPLOAD + 64 * 1024 if request.url.path == "/api/prepare" else MAX_JSON
        length = request.headers.get("content-length")
        if length is None:
            return error(411, "Größe der Anfrage fehlt / missing Content-Length")
        if not length.isdigit() or int(length) > limit:
            return error(413, f"Datei zu groß (max. {MAX_UPLOAD_MB} MB) / file too large (max {MAX_UPLOAD_MB} MB)")
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = CSP
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    return response


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/healthz", include_in_schema=False)
def healthz():
    if not get_store().healthy():
        return error(503, "Ablage nicht beschreibbar")
    return {"ok": True, "detect": get_detector().enabled}


# ---------- Schritt 1: Bild hochladen, Arbeitskopie + Vorschau ----------

@app.post("/api/prepare")
def prepare(request: Request, file: UploadFile | None = File(None)):
    if file is None or not file.filename:
        return error(400, "Bitte eine Grafik auswählen / please choose an image")
    if not _rate_ok(_client_ip(request)):
        return error(429, "Zu viele Uploads, bitte kurz warten / too many uploads, please wait a bit")
    data = file.file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        return error(413, f"Datei zu groß (max. {MAX_UPLOAD_MB} MB) / file too large (max {MAX_UPLOAD_MB} MB)")
    if not _slots.acquire(timeout=90):
        return error(503, "Gerade viel los, bitte nochmal versuchen / busy, please try again")
    try:
        img = C.load_working(data)
        del data
        return start_work(img)
    except ConversionError as exc:
        log.info("Bild abgelehnt (%s): %s", file.content_type, exc)
        return error(422, str(exc))
    except Exception:
        log.exception("Aufbereitung fehlgeschlagen")
        return error(422, "Bild konnte nicht gelesen werden / could not read image")
    finally:
        _slots.release()


def start_work(img: Image.Image, library: bool = False) -> dict:
    """Arbeitskopie + Vorschau anlegen; Antwort ist das, was der Editor zum Start braucht."""
    preview, _ctype = C.preview_bytes(img)
    store = get_store()
    token = store.new_token()
    meta = {"w": img.width, "h": img.height, "alpha": img.mode == "RGBA", "library": library}
    store.put_work(token, img, preview, meta)
    return {"ok": True, "token": token, **meta, "preview": f"/api/work/{token}/preview",
            "min_dpi": C.MIN_DPI, "good_dpi": C.GOOD_DPI, "min_crop_px": C.MIN_CROP_PX, "max_copies": MAX_COPIES}


@app.get("/api/work/{token}/preview")
def work_preview(token: str):
    p = get_store().work_preview(token)
    if p is None:
        return error(404, "Abgelaufen / expired")
    return FileResponse(p, media_type="image/webp", headers={"Cache-Control": "private, max-age=3600"})


# ---------- Schritt 2: Ausschnitt + Name absenden ----------

class CropIn(BaseModel):
    x: float
    y: float
    size: float


class SubmitIn(BaseModel):
    token: str = Field(max_length=64)
    name: str = Field(default="", max_length=200)
    crop: CropIn
    rot: int = 0
    bg: str = Field(default="#ffffff", max_length=7)
    size: str = "59"
    copies: int = 1
    public: bool = False  # Einwilligung für die öffentliche Bibliothek


def _png(img: Image.Image, **kw) -> bytes:
    buf = io.BytesIO()
    img.save(buf, **kw)
    return buf.getvalue()


@app.post("/api/submit")
async def submit(request: Request):
    try:
        body = SubmitIn.model_validate_json(await request.body())
    except ValidationError:
        return error(400, "Ungültige Anfrage / invalid request")
    return _submit(request, body)


def _name_taken(store: Store, stem: str) -> JSONResponse:
    free = store.free_name(stem)
    return error(409, f"Der Name „{stem}“ ist schon vergeben. Frei ist zum Beispiel „{free}“. / "
                      f"This name is already taken, “{free}” is available.")


def _failed(exc: Exception, step: str) -> JSONResponse:
    """Sagt, woran es lag. Einzelheiten (Pfade, Stacktrace) nur ins Log, dort mit derselben Fehler-Nr."""
    ref = secrets.token_hex(3)
    log.error("Upload abgebrochen, Fehler-Nr. %s, Schritt: %s", ref, step, exc_info=exc)
    if getattr(exc, "errno", None) in (errno.ENOSPC, errno.EDQUOT) or "disk is full" in str(exc):
        return error(507, "Der Speicher auf unserem Server ist voll, bitte am Stand Bescheid sagen "
                          f"(Fehler-Nr. {ref}) / our server is out of disk space, please tell the crew")
    if isinstance(exc, MemoryError):
        return error(500, f"Das Bild ist zu groß zum Verarbeiten, bitte kleiner hochladen (Fehler-Nr. {ref}) / "
                          "the image is too large to process, please upload a smaller one")
    de, en = step.split(" / ")
    return error(500, f"Fehler auf unserem Server beim {de} ({type(exc).__name__}). An deinem Ausschnitt liegt es nicht. "
                      f"Bitte das Bild als PNG oder JPG neu speichern und nochmal hochladen. Klappt das nicht, am Stand "
                      f"die Fehler-Nr. {ref} nennen / server error while {en}, not caused by your crop. Please re-save the "
                      f"image as PNG or JPG and upload it again, or tell the crew error no. {ref}")


def _submit(request: Request, body: SubmitIn):
    try:
        stem = sanitize_name(body.name)
    except InvalidName:
        return error(400, "Bitte einen Wunschnamen angeben / please enter a name")
    if body.size not in SIZES:
        return error(400, "Ungültige Größe / invalid size")
    if not 1 <= body.copies <= MAX_COPIES:
        return error(400, f"Bitte 1 bis {MAX_COPIES} Stück wählen / please choose 1 to {MAX_COPIES} pieces")
    if not _rate_ok(_client_ip(request)):
        return error(429, "Zu viele Uploads, bitte kurz warten / too many uploads, please wait a bit")
    store = get_store()
    meta = store.work_meta(body.token)
    if meta is None:
        return error(410, "Sitzung abgelaufen, bitte das Bild nochmal wählen / session expired, please choose the image again")
    if store.name_taken(stem):  # vor der Bildverarbeitung; verbindlich prüft add_job
        return _name_taken(store, stem)
    crop = C.Crop(body.crop.x, body.crop.y, body.crop.size, body.rot)
    try:
        dpi = C.validate(meta["w"], meta["h"], crop, meta["alpha"])
        bg = C.parse_color(body.bg)
    except C.CropError as exc:
        return error(422, str(exc))

    if not _slots.acquire(timeout=90):
        return error(503, "Gerade viel los, bitte nochmal versuchen / busy, please try again")
    step = "Öffnen des Bildes / opening the image"
    try:
        img = store.get_work(body.token)
        if img is None:
            return error(410, "Sitzung abgelaufen, bitte das Bild nochmal wählen / session expired, please choose the image again")
        step = "Zuschneiden / cropping"
        square = C.render(img, crop, bg)
        del img
        step = "Prüfen des Motivs / checking the artwork"
        sharp = C.sharpness(square)
        flags = get_detector().detect(square)
        step = "Umwandeln / converting"
        out_dpi = C.dpi_for(square.width)
        png = _png(square, format="PNG", compress_level=6, dpi=(out_dpi, out_dpi))
        thumb = square.copy()
        thumb.thumbnail((360, 360), Image.Resampling.LANCZOS)
        thumb_bytes = _png(thumb, format="WEBP", quality=85)
        circle = C.circle_png(square)
        del square
        step = "Speichern / saving"
        # Motive aus der Bibliothek stehen dort schon: keine zweite Kopie veröffentlichen
        job = store.add_job(stem, png, thumb_bytes, dpi, sharp, flags, size=body.size, copies=body.copies,
                            public=body.public and not meta.get("library"))
    except NameTaken:
        return _name_taken(store, stem)
    except Exception as exc:
        return _failed(exc, step)
    finally:
        _slots.release()
    store.drop_work(body.token)

    filename = _to_cloud(store, job.id, stem, circle)
    log.info("Auftrag %d: %s (%d × %s mm, %.0f dpi, Schärfe %.0f, Treffer %s, Cloud %s)",
             job.id, stem, job.copies, job.size, dpi, sharp, [f["label"] for f in flags] or "-", filename or "fehlt")
    return {"ok": True, "name": stem, "filename": filename or f"{stem}.png", "dpi": round(dpi)}


def _to_cloud(store: Store, job_id: int, stem: str, circle: bytes) -> str | None:
    share = get_share()
    if share is None:
        return None
    try:
        name = share.upload_unique(stem, circle)
    except UploadError as exc:
        log.error("Nextcloud-Ablage für Auftrag %d fehlgeschlagen: %s", job_id, exc)
        return None
    store.update_job(job_id, cloud=name)
    return name


from . import admin, library, status  # noqa: E402  (Routen registrieren sich an app)

__all__ = ["app", "admin", "library", "status"]

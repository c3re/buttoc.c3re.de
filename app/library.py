"""/bibliothek: öffentliche Motive zum Ansehen und Nachmachen.

Sichtbar ist nur, was mit Einwilligung hochgeladen UND von der Crew ausgewählt wurde (Job.in_library).
Nach außen geht nur der Kreis: was im Originalbild daneben lag, war nicht als Motiv gedacht.
"""

import io
import logging

from fastapi import Request
from fastapi.responses import FileResponse, Response
from PIL import Image

from . import crop as C
from .main import STATIC, _client_ip, _rate_ok, _slots, app, error, get_store, start_work

log = logging.getLogger("buttoc.library")


def _public_job(jid: int):
    job = get_store().get_job(jid)
    return job if job and job.in_library else None


@app.get("/bibliothek", include_in_schema=False)
def library_page():
    return FileResponse(STATIC / "library.html", headers={"Cache-Control": "no-cache"})


@app.get("/api/library")
def library_list():
    return {"ok": True, "items": [{"id": j.id, "name": j.name} for j in get_store().list_library()]}


@app.get("/api/library/{jid}/image")
def library_image(jid: int):
    if _public_job(jid) is None:
        return error(404, "Unbekannt / unknown")
    with Image.open(get_store().thumb_path(jid)) as im:
        circle = C.circle(im)
    buf = io.BytesIO()
    circle.save(buf, format="WEBP", quality=85)
    # kurz, damit ein zurückgezogenes Motiv auch aus den Browsern bald verschwindet
    return Response(buf.getvalue(), media_type="image/webp", headers={"Cache-Control": "public, max-age=300"})


@app.post("/api/library/{jid}/prepare")
def library_prepare(jid: int, request: Request):
    """Wie /api/prepare, nur kommt das Bild aus der Bibliothek statt aus einem Upload."""
    job = _public_job(jid)
    if job is None:
        return error(404, "Dieses Design gibt es nicht mehr / this design is no longer available")
    if not _rate_ok(_client_ip(request)):
        return error(429, "Zu viele Uploads, bitte kurz warten / too many uploads, please wait a bit")
    if not _slots.acquire(timeout=90):
        return error(503, "Gerade viel los, bitte nochmal versuchen / busy, please try again")
    try:
        with Image.open(get_store().png_path(jid)) as im:
            square = im.convert("RGB")
        if job.dpi < C.GOOD_DPI:  # wurde fürs Drucken hochgerechnet: zurück, sonst zeigt der Editor falsche „300 dpi“
            n = max(1, round(job.dpi * C.BLEED_MM / 25.4))
            square = square.resize((n, n), Image.Resampling.LANCZOS)
        return start_work(C.circle(square), library=True)
    except Exception:
        log.exception("Bibliotheks-Motiv %d nicht lesbar", jid)
        return error(500, "Design konnte nicht geladen werden / could not load design")
    finally:
        _slots.release()

"""/admin: Motive prüfen, freigeben, Stückzahl setzen, Druckbogen als PDF.

Ohne ADMIN_PASSWORD ist der Bereich offen (Testbetrieb). Mit Passwort: HTTP Basic Auth;
der Benutzername muss ADMIN_USER sein, wenn gesetzt, sonst ist er beliebig. Ändernde Anfragen verlangen zusätzlich den Header X-Buttoc-Admin: 1,
damit fremde Seiten keine Formulare an /api/admin schicken können.
"""

import base64
import binascii
import logging
import os
import secrets
import time

from fastapi import Depends, HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field, ValidationError

from . import crop as C
from .main import STATIC, _client_ip, _rate_blocked, _rate_ok, _to_cloud, app, error, get_detector, get_share, get_store
from .nextcloud import UploadError
from .pdf import FORMATS, build_pdf, layout

log = logging.getLogger("buttoc.admin")


def require_admin(request: Request) -> None:
    password = os.environ.get("ADMIN_PASSWORD", "")
    user = os.environ.get("ADMIN_USER", "")
    if password:
        # Sperre vor dem Vergleich prüfen: nach RATE_COUNT Fehlversuchen pro IP im Zeitfenster
        # gibt es 429, auch mit richtigem Passwort – sonst ließe sich weiter raten.
        key = "auth:" + _client_ip(request)
        if _rate_blocked(key):
            raise HTTPException(429, "Zu viele Fehlversuche, bitte später nochmal")
        ok = False
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("basic "):
            try:
                given_user, _, given = base64.b64decode(auth[6:]).decode("utf-8").partition(":")
                pw_ok = secrets.compare_digest(given.encode(), password.encode())
                user_ok = secrets.compare_digest(given_user.encode(), user.encode()) if user else True
                ok = pw_ok and user_ok
            except (binascii.Error, UnicodeDecodeError):
                ok = False
        if not ok:
            if auth:
                _rate_ok(key)  # Fehlversuch zählen
            raise HTTPException(401, "Anmeldung nötig", headers={"WWW-Authenticate": 'Basic realm="buttoc admin"'})
    if request.method not in ("GET", "HEAD") and request.headers.get("x-buttoc-admin") != "1":
        raise HTTPException(403, "Fehlender Admin-Header")


admin_only = [Depends(require_admin)]


@app.get("/admin", include_in_schema=False, dependencies=admin_only)
def admin_page():
    return FileResponse(STATIC / "admin.html", headers={"Cache-Control": "no-cache"})


@app.get("/api/admin/jobs", dependencies=admin_only)
def list_jobs():
    det = get_detector()
    return {"ok": True, "detect": det.enabled, "classes": det.names,
            "protected": bool(os.environ.get("ADMIN_PASSWORD")),
            "jobs": [j.as_dict() for j in get_store().list_jobs()]}


def _job_file(jid: int, thumb: bool):
    store = get_store()
    if store.get_job(jid) is None:
        return error(404, "Unbekannt")
    p = store.thumb_path(jid) if thumb else store.png_path(jid)
    return FileResponse(p, media_type="image/webp" if thumb else "image/png",
                        headers={"Cache-Control": "private, max-age=86400"})


@app.get("/api/admin/jobs/{jid}/thumb", dependencies=admin_only)
def job_thumb(jid: int):
    return _job_file(jid, True)


@app.get("/api/admin/jobs/{jid}/png", dependencies=admin_only)
def job_png(jid: int):
    return _job_file(jid, False)


class JobPatch(BaseModel):
    status: str | None = None
    copies: int | None = Field(default=None, ge=0, le=999)
    size: str | None = None


@app.patch("/api/admin/jobs/{jid}", dependencies=admin_only)
async def patch_job(jid: int, request: Request):
    try:
        body = JobPatch.model_validate_json(await request.body())
        job = get_store().update_job(jid, status=body.status, copies=body.copies, size=body.size)
    except (ValidationError, ValueError):
        return error(400, "Ungültige Änderung")
    if job is None:
        return error(404, "Unbekannt")
    return {"ok": True, "job": job.as_dict()}


@app.delete("/api/admin/jobs/{jid}", dependencies=admin_only)
def delete_job(jid: int):
    store = get_store()
    job = store.get_job(jid)
    if job is None:
        return error(404, "Unbekannt")
    cloud_note = None
    if job.cloud and get_share() is not None:
        try:
            get_share().delete(job.cloud)
        except UploadError as exc:
            log.error("Nextcloud-Löschen für Auftrag %d fehlgeschlagen: %s", jid, exc)
            cloud_note = "In der Nextcloud konnte die Datei nicht gelöscht werden – bitte dort von Hand löschen."
    store.delete_job(jid)
    log.info("Auftrag %d (%s) gelöscht", jid, job.name)
    return {"ok": True, "note": cloud_note}


class PdfIn(BaseModel):
    size: str = "59"
    start_slot: int = Field(default=1, ge=1, le=12)  # je Format bis zur Zahl der Plätze, siehe unten
    dx: float = Field(default=0.0, ge=-10, le=10)
    dy: float = Field(default=0.0, ge=-10, le=10)


@app.post("/api/admin/pdf", dependencies=admin_only)
async def make_pdf(request: Request):
    try:
        body = PdfIn.model_validate_json(await request.body() or b"{}")
    except ValidationError:
        return error(400, "Ungültige Angaben")
    fmt = FORMATS.get(body.size)
    if fmt is None or body.start_slot > len(fmt.slots_mm):
        return error(400, "Ungültige Angaben")
    store = get_store()
    # nur die gewählte Größe; mark_printed wählt danach alles dieser Größe ab (Freigabe weg)
    jobs = [j for j in reversed(store.list_jobs()) if j.status == "approved" and j.copies > 0 and j.size == fmt.key]
    if not jobs:
        return error(400, f"Nichts zu drucken in {fmt.key} mm: erst Motive freigeben, Größe und Stückzahl setzen.")
    pages = layout([(j.id, j.copies) for j in jobs], body.start_slot, len(fmt.slots_mm))
    data = build_pdf(pages, store.png_path, body.dx, body.dy, title=f"buttoc Druckbogen {fmt.key} mm", size=fmt.key)
    store.mark_printed({j.id: j.copies for j in jobs}, fmt.key)
    total = sum(j.copies for j in jobs)
    log.info("Druckbogen %s mm: %d Buttons auf %d Seiten", fmt.key, total, len(pages))
    stamp = time.strftime("%Y%m%d-%H%M")
    return Response(data, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="buttoc-{stamp}-{fmt.key}mm-{total}x.pdf"',
        "X-Buttoc-Pages": str(len(pages)), "X-Buttoc-Buttons": str(total), "X-Buttoc-Size": fmt.key})


@app.post("/api/admin/cloud-retry", dependencies=admin_only)
def cloud_retry():
    store = get_store()
    if get_share() is None:
        return error(400, "Keine Nextcloud-Freigabe eingerichtet")
    done = failed = 0
    from PIL import Image

    for job in store.list_jobs():
        if job.cloud:
            continue
        with Image.open(store.png_path(job.id)) as im:
            circle = C.circle_png(im.convert("RGB"))
        if _to_cloud(store, job.id, job.name, circle):
            done += 1
        else:
            failed += 1
    return {"ok": failed == 0, "done": done, "failed": failed}

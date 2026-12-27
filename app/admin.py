"""/admin: Motive prüfen, auswählen, Stückzahl setzen, volle Druckbögen als PDF.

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
from dataclasses import asdict

from fastapi import Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, ValidationError

from . import crop as C
from .main import STATIC, _client_ip, _rate_blocked, _rate_ok, _to_cloud, app, error, get_detector, get_share, get_store
from .nextcloud import UploadError
from .pdf import FORMATS, build_pdf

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
    store = get_store()
    return {"ok": True, "detect": det.enabled, "classes": det.names,
            "protected": bool(os.environ.get("ADMIN_PASSWORD")),
            "jobs": [j.as_dict() for j in store.list_jobs()],
            "queues": {key: {"slots": len(fmt.slots_mm), "jobs": store.queue(key)} for key, fmt in FORMATS.items()},
            "sheets": [asdict(s) for s in store.list_sheets()]}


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
    copies: int | None = None
    size: str | None = None
    hidden: bool | None = None  # aus der Bibliothek nehmen; die Einwilligung (public) kommt nur vom Upload


@app.patch("/api/admin/jobs/{jid}", dependencies=admin_only)
async def patch_job(jid: int, request: Request):
    try:
        body = JobPatch.model_validate_json(await request.body())
        job = get_store().update_job(jid, status=body.status, copies=body.copies, size=body.size,
                                     hidden=body.hidden)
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


class SheetIn(BaseModel):
    size: str
    partial: bool = False  # auch einen nicht vollen Bogen; schickt die Oberfläche nur nach extra Bestätigung


@app.post("/api/admin/sheets", dependencies=admin_only)
async def take_sheet(request: Request):
    """Zieht den nächsten vollen Bogen. Das PDF gibt es danach beliebig oft unter /api/admin/sheets/{id}/pdf."""
    try:
        body = SheetIn.model_validate_json(await request.body())
    except ValidationError:
        return error(400, "Ungültige Angaben")
    size = body.size
    if size not in FORMATS:
        return error(400, "Ungültige Angaben")
    store = get_store()
    sheet = store.take_sheet(size, partial=body.partial)
    if sheet is None:
        return error(409, f"Noch kein voller Bogen: {len(store.queue(size))} von {len(FORMATS[size].slots_mm)} "
                          f"Plätzen in {size} mm belegt.")
    log.info("Bogen %d: %s mm, Aufträge %s", sheet.id, size, sheet.slots)
    return {"ok": True, "sheet": asdict(sheet)}


class SheetPatch(BaseModel):
    ready: bool


@app.patch("/api/admin/sheets/{sid}", dependencies=admin_only)
async def patch_sheet(sid: int, request: Request):
    """Bogen liegt gedruckt am Stand aus (oder doch nicht): davon hängt ab, was /status den Leuten sagt."""
    try:
        ready = SheetPatch.model_validate_json(await request.body()).ready
    except ValidationError:
        return error(400, "Ungültige Änderung")
    sheet = get_store().set_sheet_ready(sid, ready)
    if sheet is None:
        return error(404, "Unbekannt")
    return {"ok": True, "sheet": asdict(sheet)}


@app.delete("/api/admin/sheets/{sid}", dependencies=admin_only)
def discard_sheet(sid: int):
    """Gezogener, aber nicht gedruckter Bogen: verwerfen, seine Buttons warten wieder."""
    try:
        sheet = get_store().discard_sheet(sid)
    except ValueError:
        return error(409, "Der Bogen liegt schon aus. Erst „Liegt aus“ zurücknehmen.")
    if sheet is None:
        return error(404, "Unbekannt")
    log.info("Bogen %d verworfen: %s mm, Aufträge %s", sheet.id, sheet.size, sheet.slots)
    return {"ok": True}


@app.get("/api/admin/sheets/{sid}/pdf", dependencies=admin_only)
def sheet_pdf(sid: int, dx: float = Query(0.0, ge=-10, le=10), dy: float = Query(0.0, ge=-10, le=10)):
    store = get_store()
    sheet = store.get_sheet(sid)
    if sheet is None:
        return error(404, "Unbekannt")
    names = {jid: job.name for jid in set(sheet.slots) if (job := store.get_job(jid))}
    if not names:
        return error(410, "Alle Motive dieses Bogens sind gelöscht.")
    data = build_pdf(sheet.slots, store.png_path, names, dx, dy,
                     title=f"buttoc Bogen {sid} ({sheet.size} mm)", size=sheet.size)
    stamp = time.strftime("%Y%m%d-%H%M", time.localtime(sheet.created))
    return Response(data, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="buttoc-{stamp}-{sheet.size}mm-bogen{sid}.pdf"',
        "Cache-Control": "no-store"})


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

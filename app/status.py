"""/status: Was ist mit meinem Button? Nachgeschaut wird mit dem eindeutigen Namen.

Bewusst ohne Bild: Namen lassen sich raten, und gezeigt werden darf ein Motiv nur mit Einwilligung (Bibliothek).
"""

from fastapi import Query
from fastapi.responses import FileResponse

from .main import STATIC, app, error, get_store
from .names import InvalidName, sanitize_name
from .pdf import FORMATS
from .store import Job, Store


@app.get("/status", include_in_schema=False)
def status_page():
    return FileResponse(STATIC / "status.html", headers={"Cache-Control": "no-cache"})


def job_status(store: Store, job: Job) -> dict:
    printing = store.in_print(job.id)
    ready = max(0, job.printed - printing)
    if ready >= job.copies:
        state = "ready"
    elif ready:
        state = "partly"
    elif printing:
        state = "printing"
    elif job.status == "new":
        state = "checking"
    else:
        state = "waiting"
    missing = None  # so viele Buttons fehlen noch, bis der Bogen mit diesem Motiv voll ist
    if job.open:
        queue, slots = store.queue(job.size), len(FORMATS[job.size].slots_mm)
        if job.id in queue:
            end = (queue.index(job.id) // slots + 1) * slots
            missing = max(0, end - len(queue))
    return {"name": job.name, "size": job.size, "copies": job.copies, "state": state, "ready": ready,
            "printing": printing, "missing": missing}


@app.get("/api/status")
def status(name: str = Query(max_length=200)):
    store = get_store()
    try:
        job = store.find_job(sanitize_name(name))
    except InvalidName:
        job = None
    if job is None:
        return error(404, "Unter diesem Namen haben wir kein Design / we have no design with this name")
    return {"ok": True, **job_status(store, job)}

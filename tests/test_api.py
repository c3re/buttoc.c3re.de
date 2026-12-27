import base64
import errno
import io
import os
import re

import pillow_heif
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from pypdf import PdfReader

from app import main
from app.names import candidates
from app.nextcloud import UploadError
from app.store import Store

ADMIN = {"X-Buttoc-Admin": "1"}


class FakeShare:
    def __init__(self, taken=()):
        self.files = {n: b"" for n in taken}
        self.deleted = []

    def upload_unique(self, stem, data):
        for name in candidates(stem):
            if name not in self.files:
                self.files[name] = data
                return name
        raise UploadError("voll")

    def delete(self, filename):
        self.deleted.append(filename)
        self.files.pop(filename, None)
        return True


class FakeDetector:
    enabled = True
    names = ["swastika"]

    def __init__(self, hits=()):
        self.hits = list(hits)

    def detect(self, square):
        return self.hits


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    monkeypatch.delenv("ADMIN_USER", raising=False)
    main.app.state.share = FakeShare(taken={"belegt.png"})
    main.app.state.store = Store(tmp_path)
    main.app.state.detector = FakeDetector()
    main._hits.clear()
    with TestClient(main.app) as c:
        yield c
    main.app.state.share = main.app.state.store = main.app.state.detector = None


def img_bytes(fmt="PNG", size=(1200, 800), mode="RGB", color=(200, 30, 30)):
    im = Image.new(mode, size, color)
    buf = io.BytesIO()
    im.save(buf, format=fmt)
    return buf.getvalue()


def prepare(client, data=None, name="x.png", ctype="image/png"):
    return client.post("/api/prepare", files={"file": (name, data or img_bytes(), ctype)})


def submit(client, token, name="Katze", crop=(0, 0, 800), rot=0, bg="#ffffff", **extra):
    return client.post("/api/submit", json={"token": token, "name": name, "rot": rot, "bg": bg,
                                            "crop": dict(zip(("x", "y", "size"), crop)), **extra})


# ---------- öffentliche Seite ----------

def test_index(client):
    r = client.get("/")
    assert r.status_code == 200 and "Button" in r.text
    assert "default-src 'self'" in r.headers["content-security-policy"]


def test_healthz(client):
    assert client.get("/healthz").json() == {"ok": True, "detect": True}


def test_healthz_fails_when_storage_readonly(client, tmp_path):
    import os

    os.chmod(tmp_path, 0o500)
    try:
        assert client.get("/healthz").status_code == 503
    finally:
        os.chmod(tmp_path, 0o700)


def test_prepare_jpeg(client):
    r = prepare(client, img_bytes("JPEG"), "x.jpg", "image/jpeg")
    assert r.status_code == 200, r.text
    j = r.json()
    assert (j["w"], j["h"], j["alpha"]) == (1200, 800, False)
    p = client.get(j["preview"])
    assert p.status_code == 200 and p.headers["content-type"] == "image/webp"


def test_prepare_heic(client):
    buf = io.BytesIO()
    pillow_heif.from_pillow(Image.new("RGB", (900, 700), (1, 200, 3))).save(buf, quality=80)
    j = prepare(client, buf.getvalue(), "IMG_1.HEIC", "image/heic").json()
    assert (j["w"], j["h"]) == (900, 700)


def test_prepare_svg_alpha(client):
    svg = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><circle cx="5" cy="5" r="4" fill="red"/></svg>'
    j = prepare(client, svg, "logo.svg", "image/svg+xml").json()
    assert (j["w"], j["h"], j["alpha"]) == (4000, 4000, True)


def test_prepare_errors(client, monkeypatch):
    assert client.post("/api/prepare").status_code == 400
    assert prepare(client, b"hallo", "x.txt", "text/plain").status_code == 422
    monkeypatch.setattr(main, "MAX_UPLOAD", 1000)
    assert prepare(client, b"0" * 5000).status_code == 413


def test_submit_ok_and_cloud_circle(client):
    tok = prepare(client).json()["token"]
    r = submit(client, tok, name="Blåhaj", crop=(200, 0, 800))
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "name": "Blåhaj", "filename": "Blåhaj.png", "dpi": 282}
    im = Image.open(io.BytesIO(main.app.state.share.files["Blåhaj.png"]))
    assert im.mode == "RGBA" and im.size == (850, 850) and im.getpixel((1, 1))[3] == 0
    job = main.app.state.store.list_jobs()[0]
    assert (job.name, job.status, job.copies, job.cloud) == ("Blåhaj", "new", 1, "Blåhaj.png")
    assert main.app.state.store.get_work(tok) is None  # Arbeitskopie weg


def test_submit_name_must_be_unique(client):
    tok = prepare(client).json()["token"]
    assert submit(client, tok, name="Blåhaj").status_code == 200
    tok = prepare(client).json()["token"]
    for same in ("Blåhaj", " blåhaj ", "BLÅHAJ.png"):
        r = submit(client, tok, name=same)
        assert r.status_code == 409 and "vergeben" in r.json()["error"], same
    assert "-2“" in r.json()["error"]  # Vorschlag
    # der Zuschnitt bleibt erhalten: mit anderem Namen geht es ohne neuen Upload weiter
    assert submit(client, tok, name="Blåhaj-2").status_code == 200
    assert [j.name for j in main.app.state.store.list_jobs()] == ["Blåhaj-2", "Blåhaj"]


def test_submit_name_race_is_caught_by_db(client, monkeypatch):
    """Zwei gleichzeitige Uploads: die Vorprüfung sieht den Namen noch frei, die Datenbank entscheidet."""
    make_job(client, "Katze")
    monkeypatch.setattr(main.app.state.store, "name_taken", lambda name: False)
    tok = prepare(client).json()["token"]
    r = submit(client, tok, name="katze")
    assert r.status_code == 409 and len(main.app.state.store.list_jobs()) == 1
    assert "Katze-2.png" not in main.app.state.share.files


def test_submit_cloud_name_taken_elsewhere(client):
    tok = prepare(client).json()["token"]
    r = submit(client, tok, name="belegt")  # liegt schon in der Nextcloud, aber nicht als Auftrag
    assert r.json()["name"] == "belegt" and r.json()["filename"] == "belegt-2.png"


def test_submit_size_copies_public(client):
    tok = prepare(client).json()["token"]
    assert submit(client, tok, name="klein", size="25", copies=5, public=True).status_code == 200
    j = main.app.state.store.list_jobs()[0]
    assert (j.size, j.copies, j.public, j.status) == ("25", 5, True, "new")
    make_job(client, "Standard")  # alte, noch offene Seite schickt die Felder nicht mit
    j = main.app.state.store.list_jobs()[0]
    assert (j.size, j.copies, j.public) == ("59", 1, False)


@pytest.mark.parametrize("extra", [{"size": "38"}, {"copies": 0}, {"copies": 13}, {"copies": "viele"}])
def test_submit_rejects_order(client, extra):
    tok = prepare(client).json()["token"]
    assert submit(client, tok, **extra).status_code == 400
    assert main.app.state.store.list_jobs() == []


def test_submit_unknown_token(client):
    r = submit(client, "x" * 32)
    assert r.status_code == 410 and "abgelaufen" in r.json()["error"]


def test_submit_low_dpi_allowed(client):
    """Niedrige Auflösung wird nicht mehr abgelehnt: der Editor warnt, der Admin sieht die dpi."""
    tok = prepare(client).json()["token"]
    r = submit(client, tok, name="unscharf", crop=(0, 0, 300))
    assert r.status_code == 200, r.text
    assert r.json()["dpi"] == 106
    job = main.app.state.store.list_jobs()[0]
    assert job.dpi == pytest.approx(105.8, abs=0.1)
    assert Image.open(main.app.state.store.png_path(job.id)).size == (850, 850)  # hochskaliert auf 300 dpi


def test_prepare_reports_limits(client):
    j = prepare(client).json()
    assert (j["min_dpi"], j["good_dpi"], j["min_crop_px"], j["max_copies"]) == (200, 300, 64, 12)


@pytest.mark.parametrize("crop,rot,msg", [
    ((0, 0, 40), 0, "Ausschnitt zu klein"),
    ((500, 0, 800), 0, "äußeren Rand"),
    ((0, 0, 800), 45, "Drehung"),
])
def test_submit_rejects_crop(client, crop, rot, msg):
    tok = prepare(client).json()["token"]
    r = submit(client, tok, crop=crop, rot=rot)
    assert r.status_code == 422 and msg in r.json()["error"]


def test_submit_with_huge_colour_profile(client):
    # CMYK- und Druck-Profile sind oft über 1 MB: die Arbeitskopie muss trotzdem wieder lesbar sein
    for mode, fmt in (("CMYK", "JPEG"), ("RGBA", "WEBP")):
        buf = io.BytesIO()
        Image.new(mode, (900, 900), (10, 200, 50, 120)).save(buf, fmt, icc_profile=os.urandom(1_800_000))
        tok = prepare(client, buf.getvalue()).json()["token"]
        r = submit(client, tok, name=f"Profil {mode}", crop=(0, 0, 900))
        assert r.status_code == 200, r.text


@pytest.mark.parametrize("exc,status,msg", [
    (ValueError("/data/geheimer/pfad"), 500, "beim Zuschneiden (ValueError)"),
    (MemoryError(), 500, "zu groß"),
    (OSError(errno.ENOSPC, "No space left on device", "/data/geheimer/pfad"), 507, "Speicher auf unserem Server ist voll"),
])
def test_submit_failure_says_why(client, monkeypatch, caplog, exc, status, msg):
    def broken(*a):
        raise exc
    tok = prepare(client).json()["token"]
    monkeypatch.setattr(main.C, "render", broken)
    r = submit(client, tok)
    text = r.json()["error"]
    assert r.status_code == status and msg in text and "geheim" not in text
    ref = re.search(r"Fehler-Nr\. ([0-9a-f]{6})", text)[1]
    assert ref in caplog.text  # die Crew findet die Ursache im Log
    monkeypatch.undo()
    assert submit(client, tok).status_code == 200  # Name und Arbeitskopie sind noch frei bzw. da


def test_submit_requires_name(client):
    tok = prepare(client).json()["token"]
    assert submit(client, tok, name=" ").status_code == 400


def test_submit_bad_json(client):
    r = client.post("/api/submit", content=b"{kaputt", headers={"content-type": "application/json"})
    assert r.status_code == 400


def test_cloud_down_keeps_job(client):
    class Down:
        def upload_unique(self, stem, data):
            raise UploadError("weg")

    main.app.state.share = Down()
    tok = prepare(client).json()["token"]
    r = submit(client, tok)
    assert r.status_code == 200 and r.json()["filename"] == "Katze.png"
    assert main.app.state.store.list_jobs()[0].cloud is None


def test_rate_limit(client, monkeypatch):
    monkeypatch.setattr(main, "RATE_COUNT", 2)
    assert [prepare(client).status_code for _ in range(3)] == [200, 200, 429]


def test_end_to_end_marker_position(client):
    """Was die Bühne zeigt, landet so im Druck: roter Block oben rechts nach 90°-Drehung."""
    im = Image.new("RGB", (1200, 800), (128, 128, 128))
    ImageDraw.Draw(im).rectangle((0, 0, 199, 199), fill=(255, 0, 0))
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    tok = prepare(client, buf.getvalue()).json()["token"]
    # gedreht 800×1200: rote Ecke liegt jetzt oben rechts (x 600..800, y 0..200)
    assert submit(client, tok, crop=(0, 0, 800), rot=90).status_code == 200
    job = main.app.state.store.list_jobs()[0]
    out = Image.open(main.app.state.store.png_path(job.id))
    n = out.width
    assert out.getpixel((int(n * 0.95), int(n * 0.05))) == (255, 0, 0)
    assert out.getpixel((int(n * 0.05), int(n * 0.05))) == (128, 128, 128)


# ---------- Admin ----------

def make_job(client, name="Katze", flags=(), approve=False, **extra):
    main.app.state.detector.hits = list(flags)
    tok = prepare(client).json()["token"]
    assert submit(client, tok, name=name, **extra).status_code == 200
    job = main.app.state.store.list_jobs()[0]
    if approve:
        patch(client, job, status="approved")
    return job


def patch(client, job, code=200, **body):
    r = client.patch(f"/api/admin/jobs/{job.id}", json=body, headers=ADMIN)
    assert r.status_code == code, r.text
    return r.json()


def take(client, size="59"):
    return client.post("/api/admin/sheets", json={"size": size}, headers=ADMIN)


def pdf_text(client, sid):
    r = client.get(f"/api/admin/sheets/{sid}/pdf")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    pages = PdfReader(io.BytesIO(r.content)).pages
    assert len(pages) == 1
    return [t.strip() for t in pages[0].extract_text().split("\n")], r


def state(client, name):
    return client.get("/api/status", params={"name": name}).json()


def test_admin_open_without_password(client):
    assert client.get("/admin").status_code == 200
    make_job(client, flags=[{"label": "swastika", "score": 0.91}])
    j = client.get("/api/admin/jobs").json()
    assert j["detect"] and not j["protected"]
    assert j["jobs"][0]["flags"] == [{"label": "swastika", "score": 0.91}]


def test_admin_password(client, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "geheim")
    assert client.get("/admin").status_code == 401
    assert client.get("/api/admin/jobs").status_code == 401
    bad = base64.b64encode(b"crew:falsch").decode()
    assert client.get("/admin", headers={"Authorization": f"Basic {bad}"}).status_code == 401
    good = base64.b64encode(b"crew:geheim").decode()
    assert client.get("/admin", headers={"Authorization": f"Basic {good}"}).status_code == 200


def test_admin_user_checked_when_set(client, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "geheim")
    monkeypatch.setenv("ADMIN_USER", "crew")
    auth = lambda up: {"Authorization": "Basic " + base64.b64encode(up).decode()}  # noqa: E731
    assert client.get("/admin", headers=auth(b"crew:geheim")).status_code == 200
    assert client.get("/admin", headers=auth(b"andere:geheim")).status_code == 401
    assert client.get("/admin", headers=auth(b"crew:falsch")).status_code == 401
    assert client.get("/admin", headers=auth(b":geheim")).status_code == 401


def test_admin_bruteforce_slowed(client, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "geheim")
    monkeypatch.setattr(main, "RATE_COUNT", 3)
    bad = {"Authorization": "Basic " + base64.b64encode(b"x:falsch").decode()}
    assert [client.get("/admin", headers=bad).status_code for _ in range(4)] == [401, 401, 401, 429]
    good = {"Authorization": "Basic " + base64.b64encode(b"x:geheim").decode()}
    assert client.get("/admin", headers=good).status_code == 429  # gesperrt heißt gesperrt


def test_admin_good_login_not_counted(client, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "geheim")
    monkeypatch.setattr(main, "RATE_COUNT", 2)
    good = {"Authorization": "Basic " + base64.b64encode(b"x:geheim").decode()}
    assert all(client.get("/admin", headers=good).status_code == 200 for _ in range(5))


def test_admin_mutation_needs_header(client):
    job = make_job(client)
    assert client.patch(f"/api/admin/jobs/{job.id}", json={"status": "approved"}).status_code == 403
    assert client.delete(f"/api/admin/jobs/{job.id}").status_code == 403
    assert client.post("/api/admin/sheets", json={"size": "59"}).status_code == 403
    assert client.patch("/api/admin/sheets/1", json={"ready": True}).status_code == 403


def test_admin_patch_and_reject(client):
    job = make_job(client)
    r = client.patch(f"/api/admin/jobs/{job.id}", json={"status": "approved", "copies": 3}, headers=ADMIN)
    assert r.json()["job"]["status"] == "approved" and r.json()["job"]["copies"] == 3
    for bad in (-2, 0, 1000):
        patch(client, job, 400, copies=bad)
    assert client.patch(f"/api/admin/jobs/{job.id}", json={"status": "x"}, headers=ADMIN).status_code == 400
    assert client.get(f"/api/admin/jobs/{job.id}/thumb").status_code == 200
    assert client.delete(f"/api/admin/jobs/{job.id}", headers=ADMIN).json()["ok"]
    assert main.app.state.share.deleted == ["Katze.png"]
    assert not main.app.state.store.png_path(job.id).exists()
    assert client.get(f"/api/admin/jobs/{job.id}/thumb").status_code == 404


def test_sheet_only_when_full(client):
    a = make_job(client, "A", copies=2, approve=True)
    make_job(client, "ungeprüft", copies=12)
    r = take(client)
    assert r.status_code == 409 and "2 von 6" in r.json()["error"]  # Ungeprüftes zählt nicht mit
    b = make_job(client, "B", copies=5, approve=True)
    q = client.get("/api/admin/jobs").json()["queues"]
    assert q["59"] == {"slots": 6, "jobs": [a.id] * 2 + [b.id] * 5} and q["25"] == {"slots": 12, "jobs": []}
    sheet = take(client).json()["sheet"]
    assert sheet["slots"] == [a.id] * 2 + [b.id] * 4 and sheet["ready"] is None
    # der siebte Button wartet auf den nächsten vollen Bogen
    assert take(client).status_code == 409
    jobs = {j.name: j for j in main.app.state.store.list_jobs()}
    assert (jobs["A"].printed, jobs["A"].open) == (2, 0)
    assert (jobs["B"].printed, jobs["B"].open, jobs["B"].status) == (4, 1, "approved")
    patch(client, b, 400, copies=3)  # nicht unter das Gedruckte
    patch(client, a, copies=7)  # nachdrucken: Stückzahl erhöhen
    assert take(client).json()["sheet"]["slots"] == [a.id] * 5 + [b.id]


def test_partial_sheet_only_on_request(client):
    a = make_job(client, "A", copies=2, approve=True)
    b = make_job(client, "B", approve=True)
    partial = lambda: client.post("/api/admin/sheets", json={"size": "59", "partial": True}, headers=ADMIN)  # noqa: E731
    assert take(client).status_code == 409  # ohne ausdrücklichen Wunsch weiter nur volle Bögen
    sheet = partial().json()["sheet"]
    assert sheet["slots"] == [a.id, a.id, b.id]
    assert pdf_text(client, sheet["id"])[0] == ["A", "A", "B"]
    assert state(client, "B")["state"] == "printing"
    assert partial().status_code == 409  # nichts wartet mehr: kein leerer Bogen
    patch(client, a, copies=10)  # 8 offen: auch mit partial zuerst der volle Bogen, dann der Rest
    assert [len(partial().json()["sheet"]["slots"]) for _ in range(2)] == [6, 2]


def test_discard_sheet(client):
    a = make_job(client, "A", size="25", copies=10, approve=True)
    b = make_job(client, "B", size="25", copies=2, approve=True)
    sid = take(client, "25").json()["sheet"]["id"]
    patch(client, a, 400, copies=3)  # alle zehn auf dem Bogen: weniger geht nicht
    url = f"/api/admin/sheets/{sid}"
    assert client.delete(url).status_code == 403  # nur mit Admin-Header
    client.patch(url, json={"ready": True}, headers=ADMIN)
    assert client.delete(url, headers=ADMIN).status_code == 409  # liegt aus: nicht einfach verwerfen
    client.patch(url, json={"ready": False}, headers=ADMIN)
    client.delete(f"/api/admin/jobs/{b.id}", headers=ADMIN)  # gelöschte Motive stören nicht
    assert client.delete(url, headers=ADMIN).status_code == 200
    assert client.delete(url, headers=ADMIN).status_code == 404  # zählt nicht doppelt zurück
    assert client.get(f"{url}/pdf").status_code == 404
    assert main.app.state.store.queue("25") == [a.id] * 10 and state(client, "A")["state"] == "waiting"
    patch(client, a, copies=3)
    assert main.app.state.store.queue("25") == [a.id] * 3


def test_sheet_pdf_repeatable_with_names(client):
    a = make_job(client, "Katze", copies=5, approve=True)
    make_job(client, "Mona Lisa", approve=True)
    sid = take(client).json()["sheet"]["id"]
    text, r = pdf_text(client, sid)
    assert text == ["Katze"] * 5 + ["Mona Lisa"]
    assert f"59mm-bogen{sid}.pdf" in r.headers["content-disposition"]
    assert pdf_text(client, sid)[0] == text  # nochmal laden zählt nicht doppelt
    assert main.app.state.store.get_job(a.id).printed == 5
    client.delete(f"/api/admin/jobs/{a.id}", headers=ADMIN)
    assert pdf_text(client, sid)[0] == ["Mona Lisa"]  # Gelöschtes wird nie wieder gedruckt
    assert client.get("/api/admin/sheets/99/pdf").status_code == 404


def test_sheet_gone_when_all_deleted(client):
    a = make_job(client, copies=6, approve=True)
    sid = take(client).json()["sheet"]["id"]
    client.delete(f"/api/admin/jobs/{a.id}", headers=ADMIN)
    assert client.get(f"/api/admin/sheets/{sid}/pdf").status_code == 410


def test_sheets_by_size(client):
    big = make_job(client, "Groß", copies=6, approve=True)
    small = make_job(client, "Klein", size="25", copies=12, approve=True)
    assert take(client, "38").status_code == 400
    assert client.post("/api/admin/sheets", json={}, headers=ADMIN).status_code == 400
    sheet = take(client, "25").json()["sheet"]
    assert sheet["slots"] == [small.id] * 12 and "25mm" in pdf_text(client, sheet["id"])[1].headers["content-disposition"]
    assert take(client, "25").status_code == 409
    assert take(client).json()["sheet"]["slots"] == [big.id] * 6


def test_unselect_and_size_change_leave_queue(client):
    a = make_job(client, copies=6, approve=True)
    patch(client, a, status="new")
    assert take(client).status_code == 409
    patch(client, a, status="approved", size="25")
    assert take(client).status_code == 409
    assert main.app.state.store.queue("25") == [a.id] * 6
    patch(client, a, 400, size="38")


def test_small_button_print_dpi(client):
    a = make_job(client)  # 800 px auf 72 mm
    dpi = lambda: client.get("/api/admin/jobs").json()["jobs"][0]["print_dpi"]  # noqa: E731
    assert dpi() == pytest.approx(282.2, abs=0.1)
    patch(client, a, size="25")
    assert dpi() == pytest.approx(282.2 * 70 / 32, abs=0.2)


# ---------- Status ----------

def test_status_steps(client):
    a = make_job(client, "Blåhaj", copies=8)
    assert state(client, "blåhaj ") == {"ok": True, "name": "Blåhaj", "size": "59", "copies": 8, "state": "checking",
                                        "ready": 0, "printing": 0, "missing": None}
    patch(client, a, status="approved")
    s = state(client, "Blåhaj")
    assert (s["state"], s["missing"]) == ("waiting", 0)  # sein Bogen ist voll und als Nächstes dran
    sid = take(client).json()["sheet"]["id"]
    s = state(client, "Blåhaj")
    # PDF gezogen heißt noch nicht, dass etwas am Stand liegt
    assert (s["state"], s["ready"], s["printing"], s["missing"]) == ("printing", 0, 6, 4)
    client.patch(f"/api/admin/sheets/{sid}", json={"ready": True}, headers=ADMIN)
    s = state(client, "Blåhaj")
    assert (s["state"], s["ready"], s["printing"], s["missing"]) == ("partly", 6, 0, 4)
    make_job(client, "Rest", copies=4, approve=True)
    sid = take(client).json()["sheet"]["id"]
    assert state(client, "Blåhaj")["state"] == "partly" and state(client, "Rest")["state"] == "printing"
    client.patch(f"/api/admin/sheets/{sid}", json={"ready": True}, headers=ADMIN)
    assert state(client, "Blåhaj")["state"] == state(client, "Rest")["state"] == "ready"
    client.patch(f"/api/admin/sheets/{sid}", json={"ready": False}, headers=ADMIN)  # verklickt
    assert state(client, "Rest")["state"] == "printing"


def test_status_missing_counts_own_sheet(client):
    make_job(client, "A", copies=5, approve=True)
    make_job(client, "B", copies=3, approve=True)
    assert state(client, "A")["missing"] == 0
    assert state(client, "B")["missing"] == 0  # erster Button von B kommt auf den vollen Bogen
    make_job(client, "C", approve=True)
    assert state(client, "C")["missing"] == 3


def test_status_unknown_and_bad(client):
    for name in ("gibt es nicht", "", "🙂"):
        assert client.get("/api/status", params={"name": name}).status_code == 404, name
    assert client.get("/api/status").status_code == 422
    assert client.patch("/api/admin/sheets/7", json={"ready": True}, headers=ADMIN).status_code == 404
    assert client.patch("/api/admin/sheets/7", json={}, headers=ADMIN).status_code == 400


def test_status_needs_no_login_but_sheets_do(client, monkeypatch):
    make_job(client)
    monkeypatch.setenv("ADMIN_PASSWORD", "geheim")
    assert client.get("/status").status_code == 200
    assert state(client, "Katze")["state"] == "checking"
    assert take(client).status_code == 401
    assert client.get("/api/admin/sheets/1/pdf").status_code == 401


# ---------- Bibliothek ----------

def library(client):
    return [i["name"] for i in client.get("/api/library").json()["items"]]


def test_library_needs_consent_and_check(client):
    a = make_job(client, "geteilt", public=True)
    b = make_job(client, "privat", approve=True)
    assert library(client) == []  # noch nicht angesehen
    for j in (a, b):
        assert client.get(f"/api/library/{j.id}/image").status_code == 404
        assert client.post(f"/api/library/{j.id}/prepare").status_code == 404
    patch(client, a, status="approved")
    assert library(client) == ["geteilt"]
    assert client.get("/bibliothek").status_code == 200 and 'href="/bibliothek"' in client.get("/").text
    patch(client, a, hidden=True)
    assert library(client) == [] and client.get(f"/api/library/{a.id}/image").status_code == 404
    # Einwilligung kann die Crew nicht selbst setzen
    client.patch(f"/api/admin/jobs/{b.id}", json={"public": True, "hidden": False}, headers=ADMIN)
    assert library(client) == []
    patch(client, a, hidden=False)
    assert library(client) == ["geteilt"]


def test_library_shows_only_the_circle(client):
    a = make_job(client, public=True, approve=True)
    r = client.get(f"/api/library/{a.id}/image")
    im = Image.open(io.BytesIO(r.content))
    assert r.headers["content-type"] == "image/webp" and im.mode == "RGBA"
    assert im.getpixel((2, 2)) == (0, 0, 0, 0)  # Ecke leer, auch in den Farbkanälen
    assert im.getpixel((im.width // 2, im.height // 2))[3] == 255


def test_library_design_can_be_reused(client):
    a = make_job(client, "Vorlage", public=True, approve=True)
    j = client.post(f"/api/library/{a.id}/prepare").json()
    assert j["library"] and j["alpha"] and j["w"] == j["h"] == 800  # ursprüngliche Auflösung, nicht hochgerechnet
    work = main.app.state.store.get_work(j["token"])
    assert work.getpixel((3, 3)) == (0, 0, 0, 0) and work.getpixel((400, 400)) == (200, 30, 30, 255)
    assert submit(client, j["token"], name="Vorlage", crop=(0, 0, 800)).status_code == 409
    r = submit(client, j["token"], name="meins", crop=(0, 0, 800), size="25", public=True)
    assert r.status_code == 200 and r.json()["dpi"] == 282
    job = main.app.state.store.list_jobs()[0]
    assert (job.name, job.size, job.public) == ("meins", "25", False)  # steht schon in der Bibliothek
    assert Image.open(main.app.state.store.png_path(job.id)).getpixel((425, 425)) == (200, 30, 30)


def test_admin_cloud_retry(client):
    class Down:
        def upload_unique(self, stem, data):
            raise UploadError("weg")

    share = main.app.state.share
    main.app.state.share = Down()
    make_job(client, "später")
    main.app.state.share = share
    r = client.post("/api/admin/cloud-retry", headers=ADMIN).json()
    assert r == {"ok": True, "done": 1, "failed": 0}
    assert main.app.state.store.list_jobs()[0].cloud == "später.png"

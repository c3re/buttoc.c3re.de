import base64
import io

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


def submit(client, token, name="Katze", crop=(0, 0, 800), rot=0, bg="#ffffff"):
    return client.post("/api/submit", json={"token": token, "name": name, "rot": rot, "bg": bg,
                                            "crop": dict(zip(("x", "y", "size"), crop))})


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


def test_submit_same_name_twice(client):
    for _ in range(2):
        tok = prepare(client).json()["token"]
        assert submit(client, tok, name="belegt").status_code == 200
    assert {"belegt-2.png", "belegt-3.png"} <= set(main.app.state.share.files)
    assert [j.name for j in main.app.state.store.list_jobs()] == ["belegt", "belegt"]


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
    assert (j["min_dpi"], j["good_dpi"], j["min_crop_px"]) == (200, 300, 64)


@pytest.mark.parametrize("crop,rot,msg", [
    ((0, 0, 40), 0, "Ausschnitt zu klein"),
    ((500, 0, 800), 0, "äußeren Rand"),
    ((0, 0, 800), 45, "Drehung"),
])
def test_submit_rejects_crop(client, crop, rot, msg):
    tok = prepare(client).json()["token"]
    r = submit(client, tok, crop=crop, rot=rot)
    assert r.status_code == 422 and msg in r.json()["error"]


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

def make_job(client, name="Katze", flags=()):
    main.app.state.detector.hits = list(flags)
    tok = prepare(client).json()["token"]
    assert submit(client, tok, name=name).status_code == 200
    return main.app.state.store.list_jobs()[0]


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
    assert client.post("/api/admin/pdf", json={}).status_code == 403


def test_admin_patch_and_reject(client):
    job = make_job(client)
    r = client.patch(f"/api/admin/jobs/{job.id}", json={"status": "approved", "copies": 3}, headers=ADMIN)
    assert r.json()["job"]["status"] == "approved" and r.json()["job"]["copies"] == 3
    assert client.patch(f"/api/admin/jobs/{job.id}", json={"copies": -2}, headers=ADMIN).status_code == 400
    assert client.patch(f"/api/admin/jobs/{job.id}", json={"status": "x"}, headers=ADMIN).status_code == 400
    assert client.get(f"/api/admin/jobs/{job.id}/thumb").status_code == 200
    assert client.delete(f"/api/admin/jobs/{job.id}", headers=ADMIN).json()["ok"]
    assert main.app.state.share.deleted == ["Katze.png"]
    assert not main.app.state.store.png_path(job.id).exists()
    assert client.get(f"/api/admin/jobs/{job.id}/thumb").status_code == 404


def test_admin_pdf(client):
    a = make_job(client, "A")
    b = make_job(client, "B")
    make_job(client, "nicht freigegeben")
    rest = make_job(client, "freigegeben, Stückzahl 0")
    client.patch(f"/api/admin/jobs/{a.id}", json={"status": "approved", "copies": 2}, headers=ADMIN)
    client.patch(f"/api/admin/jobs/{b.id}", json={"status": "approved", "copies": 5}, headers=ADMIN)
    client.patch(f"/api/admin/jobs/{rest.id}", json={"status": "approved", "copies": 0}, headers=ADMIN)
    r = client.post("/api/admin/pdf", json={"start_slot": 1, "dx": 0, "dy": 0}, headers=ADMIN)
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.headers["x-buttoc-buttons"] == "7" and "attachment" in r.headers["content-disposition"]
    assert len(PdfReader(io.BytesIO(r.content)).pages) == 2
    jobs = {j.name: j for j in main.app.state.store.list_jobs()}
    assert (jobs["A"].printed, jobs["B"].printed) == (2, 5)
    # nach dem PDF ist in dieser Größe nichts mehr angewählt: neu freigeben, um nachzudrucken
    for name in ("A", "B", "freigegeben, Stückzahl 0"):
        assert (jobs[name].status, jobs[name].copies) == ("new", 1), name
    assert client.post("/api/admin/pdf", json={}, headers=ADMIN).status_code == 400
    client.patch(f"/api/admin/jobs/{a.id}", json={"status": "approved"}, headers=ADMIN)
    r = client.post("/api/admin/pdf", json={}, headers=ADMIN)
    assert r.status_code == 200 and r.headers["x-buttoc-buttons"] == "1"


def test_admin_pdf_by_size(client):
    a = make_job(client, "Groß")
    b = make_job(client, "Klein")
    c = make_job(client, "Groß wartet")
    client.patch(f"/api/admin/jobs/{a.id}", json={"status": "approved", "copies": 2}, headers=ADMIN)
    client.patch(f"/api/admin/jobs/{c.id}", json={"status": "approved", "copies": 0}, headers=ADMIN)
    r = client.patch(f"/api/admin/jobs/{b.id}", json={"status": "approved", "copies": 13, "size": "25"}, headers=ADMIN)
    assert r.json()["job"]["size"] == "25"
    assert client.patch(f"/api/admin/jobs/{b.id}", json={"size": "38"}, headers=ADMIN).status_code == 400
    # 12 Plätze nur bei 25 mm
    assert client.post("/api/admin/pdf", json={"size": "59", "start_slot": 7}, headers=ADMIN).status_code == 400
    assert client.post("/api/admin/pdf", json={"size": "38"}, headers=ADMIN).status_code == 400
    r = client.post("/api/admin/pdf", json={"size": "25", "start_slot": 12}, headers=ADMIN)
    assert r.status_code == 200
    assert r.headers["x-buttoc-buttons"] == "13" and r.headers["x-buttoc-size"] == "25"
    assert "25mm" in r.headers["content-disposition"]
    assert len(PdfReader(io.BytesIO(r.content)).pages) == 2  # 1 auf Platz 12, dann 12
    jobs = {j.name: j for j in main.app.state.store.list_jobs()}
    assert (jobs["Klein"].status, jobs["Klein"].copies, jobs["Klein"].printed) == ("new", 1, 13)
    # andere Größe bleibt angewählt, auch mit Stückzahl 0
    assert (jobs["Groß"].status, jobs["Groß"].copies, jobs["Groß"].printed) == ("approved", 2, 0)
    assert (jobs["Groß wartet"].status, jobs["Groß wartet"].copies) == ("approved", 0)
    assert client.post("/api/admin/pdf", json={"size": "25"}, headers=ADMIN).status_code == 400
    r = client.post("/api/admin/pdf", json={}, headers=ADMIN)  # Standard: 59 mm
    assert r.status_code == 200 and r.headers["x-buttoc-buttons"] == "2" and "59mm" in r.headers["content-disposition"]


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

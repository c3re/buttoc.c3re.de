import base64
import io

import pillow_heif
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import main
from app.convert import ConversionError, to_png
from app.names import InvalidName, candidates, sanitize_name
from app.nextcloud import ShareClient, UploadError, parse_share_url


# ---------- Hilfen ----------

def img_bytes(fmt, size=(40, 20), mode="RGB", color=(200, 30, 30), **kw):
    im = Image.new(mode, size, color)
    buf = io.BytesIO()
    im.save(buf, format=fmt, **kw)
    return buf.getvalue()


def open_png(data):
    im = Image.open(io.BytesIO(data))
    assert im.format == "PNG"
    return im


class FakeShare:
    def __init__(self, taken=()):
        self.files = {n: b"" for n in taken}

    def upload_unique(self, stem, data):
        for name in candidates(stem):
            if name not in self.files:
                self.files[name] = data
                return name
        raise UploadError("voll")


@pytest.fixture
def client():
    main.app.state.share = FakeShare(taken={"belegt.png"})
    main._hits.clear()
    with TestClient(main.app) as c:
        yield c
    main.app.state.share = None


J = {"Accept": "application/json"}


# ---------- Namen ----------

@pytest.mark.parametrize("raw,expected", [
    ("Blahaj", "Blahaj"),
    ("  Mona   Lisa  ", "Mona Lisa"),
    ("Jörg's Büttön", "Jörg_s Büttön"),
    ("../../etc/passwd", "etc_passwd"),
    ("a/b\\c", "a_b_c"),
    (".hidden", "hidden"),
    ("bild.PNG", "bild"),
    ("foto.jpeg", "foto"),
    ("x\x00y\nz", "x_y z"),
    ("a" * 100, "a" * 60),
    ("Ｍｏｎａ", "Ｍｏｎａ"),
])
def test_sanitize(raw, expected):
    assert sanitize_name(raw) == expected


@pytest.mark.parametrize("raw", ["", "   ", "...", "///", "🙂🙂", None, ".png"])
def test_sanitize_rejects(raw):
    with pytest.raises(InvalidName):
        sanitize_name(raw)


def test_candidates():
    c = list(candidates("x", limit=3))
    assert c == ["x.png", "x-2.png", "x-3.png"]


# ---------- Konvertierung ----------

@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP", "GIF", "BMP", "TIFF", "AVIF"])
def test_raster_formats(fmt):
    out = open_png(to_png(img_bytes(fmt)))
    assert out.size == (40, 20)


def test_heic():
    im = Image.new("RGB", (64, 32), (10, 200, 10))
    buf = io.BytesIO()
    im.save(buf, format="HEIF")
    out = open_png(to_png(buf.getvalue()))
    assert out.size == (64, 32)


def test_exif_orientation_applied_and_stripped():
    im = Image.new("RGB", (40, 20), (1, 2, 3))
    exif = Image.Exif()
    exif[0x0112] = 6  # 90° drehen
    exif[0x010F] = "PhoneMaker"
    buf = io.BytesIO()
    im.save(buf, format="JPEG", exif=exif.tobytes())
    out = open_png(to_png(buf.getvalue()))
    assert out.size == (20, 40)
    assert not out.getexif()
    assert "exif" not in out.info


def test_alpha_kept():
    out = open_png(to_png(img_bytes("PNG", mode="RGBA", color=(1, 2, 3, 0))))
    assert out.mode == "RGBA"
    assert out.getpixel((0, 0))[3] == 0


def test_cmyk_jpeg():
    out = open_png(to_png(img_bytes("JPEG", mode="CMYK", color=(0, 100, 100, 0))))
    assert out.mode == "RGB"


def test_palette_with_transparency():
    im = Image.new("P", (10, 10), 0)
    buf = io.BytesIO()
    im.save(buf, format="GIF", transparency=0)
    assert open_png(to_png(buf.getvalue())).mode == "RGBA"


def test_large_image_downscaled():
    out = open_png(to_png(img_bytes("PNG", size=(6000, 1500))))
    assert out.size == (4000, 1000)


def test_svg_rendered_large():
    svg = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50" width="100" height="50"><rect width="100" height="50" fill="#75b54b"/></svg>'
    out = open_png(to_png(svg))
    assert out.size == (2400, 1200)
    assert out.convert("RGB").getpixel((10, 10)) == (117, 181, 75)


def test_svg_with_xml_prolog():
    svg = b'<?xml version="1.0"?>\n<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><circle r="5" cx="5" cy="5"/></svg>'
    assert open_png(to_png(svg)).size == (2400, 2400)


@pytest.mark.parametrize("attrs,size", [
    ('width="200000" height="100000"', (2400, 1200)),          # SVG-Bombe: deklarierte Größe egal
    ('width="1e9" height="1e9"', (2400, 2400)),
    ('width="100%" height="100%" viewBox="0 0 30 10"', (2400, 800)),
    ('viewBox="0 0 10 40"', (600, 2400)),
    ('width="10mm" height="20mm"', (1200, 2400)),
    ('', (2400, 2400)),
])
def test_svg_declared_size_never_used_for_canvas(attrs, size):
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" {attrs}><rect width="100%" height="100%" fill="#eb5d9d"/></svg>'.encode()
    assert open_png(to_png(svg)).size == size


def test_rate_limit_sweep_frees_old_ips(monkeypatch):
    main._hits.clear()
    monkeypatch.setattr(main, "_last_sweep", 0.0)
    t = [1000.0]
    monkeypatch.setattr(main.time, "monotonic", lambda: t[0])
    for i in range(50):
        main._rate_ok(f"10.0.0.{i}")
    t[0] += main.RATE_WINDOW + 61
    main._rate_ok("10.9.9.9")
    assert list(main._hits) == ["10.9.9.9"]


def test_svg_data_uri_image_allowed():
    png = base64.b64encode(img_bytes("PNG", size=(4, 4), color=(0, 0, 255))).decode()
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="4" height="4">'
           f'<image width="4" height="4" xlink:href="data:image/png;base64,{png}"/></svg>').encode()
    out = open_png(to_png(svg)).convert("RGB")
    assert out.getpixel((1200, 1200)) == (0, 0, 255)


@pytest.mark.parametrize("href", ["file:///etc/passwd", "http://169.254.169.254/latest/meta-data/", "/etc/hosts", "other.svg"])
def test_svg_external_refs_blocked(href, monkeypatch):
    import cairosvg.url
    calls = []
    real_fetch = cairosvg.url.fetch
    monkeypatch.setattr(cairosvg.url, "fetch", lambda url, rt: calls.append(url) or real_fetch(url, rt))
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="4" height="4">'
           f'<image width="4" height="4" xlink:href="{href}"/></svg>').encode()
    try:
        to_png(svg)
    except ConversionError:
        pass
    assert calls == []


def test_svg_xxe_not_resolved():
    svg = b'''<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY x SYSTEM "file:///etc/passwd">]>
<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><text>&x;</text></svg>'''
    try:
        to_png(svg)
    except ConversionError:
        pass  # Ablehnen ist ok, Hauptsache keine Datei gelesen


@pytest.mark.parametrize("data", [b"", b"hallo welt", b"\x89PNG\r\n\x1a\n" + b"\x00" * 20, b"<svg"])
def test_garbage(data):
    with pytest.raises(ConversionError):
        to_png(data)


def test_decompression_bomb(monkeypatch):
    import app.convert as conv
    monkeypatch.setattr(conv, "MAX_PIXELS", 100)
    with pytest.raises(ConversionError):
        conv.to_png(img_bytes("PNG", size=(20, 20)))


# ---------- Nextcloud ----------

def test_parse_share_url():
    assert parse_share_url("https://cloud.c3re.de/s/AbC123xyz") == ("https://cloud.c3re.de", "AbC123xyz")
    assert parse_share_url("https://x.org/nc/index.php/s/abc/") == ("https://x.org/nc", "abc")
    with pytest.raises(ValueError):
        parse_share_url("http://cloud.c3re.de/s/abc")


def test_share_client_collision_and_quoting():
    import httpx
    seen = []

    def handler(request):
        seen.append((request.method, str(request.url), request.headers.get("If-None-Match")))
        if len(seen) < 3:
            return httpx.Response(412)
        return httpx.Response(201)

    sc = ShareClient("https://cloud.example.org/s/TOK", client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert sc.upload_unique("Mona Lisa", b"png") == "Mona Lisa-3.png"
    assert seen[0] == ("PUT", "https://cloud.example.org/public.php/webdav/Mona%20Lisa.png", "*")
    assert seen[2][1].endswith("/Mona%20Lisa-3.png")


def test_share_client_error():
    import httpx
    sc = ShareClient("https://cloud.example.org/s/TOK",
                     client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500))))
    with pytest.raises(UploadError):
        sc.upload_unique("x", b"png")


# ---------- HTTP ----------

def test_index(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "Button" in r.text
    assert "default-src 'self'" in r.headers["content-security-policy"]


def test_healthz(client):
    assert client.get("/healthz").json() == {"ok": True}


def test_upload_ok(client):
    r = client.post("/api/upload", data={"name": "Blåhaj"}, files={"file": ("x.jpg", img_bytes("JPEG"), "image/jpeg")}, headers=J)
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "filename": "Blåhaj.png"}
    open_png(main.app.state.share.files["Blåhaj.png"])


def test_upload_collision(client):
    r = client.post("/api/upload", data={"name": "belegt"}, files={"file": ("x.png", img_bytes("PNG"), "image/png")}, headers=J)
    assert r.json()["filename"] == "belegt-2.png"


def test_upload_missing_name(client):
    r = client.post("/api/upload", data={"name": "  "}, files={"file": ("x.png", img_bytes("PNG"), "image/png")}, headers=J)
    assert r.status_code == 400
    assert "Wunschnamen" in r.json()["error"]


def test_upload_missing_file(client):
    r = client.post("/api/upload", data={"name": "x"}, headers=J)
    assert r.status_code == 400


def test_upload_not_image(client):
    r = client.post("/api/upload", data={"name": "x"}, files={"file": ("x.txt", b"hallo", "text/plain")}, headers=J)
    assert r.status_code == 422


def test_upload_too_large(client, monkeypatch):
    monkeypatch.setattr(main, "MAX_UPLOAD", 1000)
    r = client.post("/api/upload", data={"name": "x"}, files={"file": ("x.png", b"0" * 5000, "image/png")}, headers=J)
    assert r.status_code == 413


def test_upload_html_fallback(client):
    r = client.post("/api/upload", data={"name": "ohne js"}, files={"file": ("x.png", img_bytes("PNG"), "image/png")})
    assert r.status_code == 200
    assert "ohne js.png" in r.text


def test_rate_limit(client, monkeypatch):
    monkeypatch.setattr(main, "RATE_COUNT", 2)
    codes = [client.post("/api/upload", data={"name": f"r{i}"}, files={"file": ("x.png", img_bytes("PNG"), "image/png")}, headers=J).status_code for i in range(3)]
    assert codes == [200, 200, 429]


def test_storage_down(client):
    class Down:
        def upload_unique(self, stem, data):
            raise UploadError("weg")
    main.app.state.share = Down()
    r = client.post("/api/upload", data={"name": "x"}, files={"file": ("x.png", img_bytes("PNG"), "image/png")}, headers=J)
    assert r.status_code == 502
    assert "TOK" not in r.text

"""Beliebige Grafik -> PNG (ohne Metadaten, EXIF-Drehung angewendet)."""

import io
import os
import re
import subprocess
import sys
from pathlib import Path

import cairosvg.parser
import pillow_heif
from PIL import Image, ImageOps, UnidentifiedImageError

from . import svgrender

pillow_heif.register_heif_opener()

MAX_PIXELS = 110_000_000  # reicht für 108-MP-Handyfotos
MAX_EDGE = 4000  # längste Kante im Ergebnis; für einen Button mehr als genug
SVG_TARGET_EDGE = 2400
MAX_SVG_BYTES = 5 * 1024 * 1024
# Harte Zeitgrenze fürs SVG-Rendern (eigener Prozess): verschachtelte <use> machen aus wenigen KB
# Hunderttausende Zeichenbefehle und blockierten sonst einen Verarbeitungsplatz (Mac 16 s, wau02 ~7× langsamer;
# Prüfung 15.12.2026). Ein einfaches SVG braucht auf wau02 bei 4000 px schon ~2,7 s – daher 10 s, nicht weniger.
SVG_TIMEOUT = float(os.environ.get("SVG_TIMEOUT", "10"))
_ROOT = Path(__file__).resolve().parent.parent
_CHILD = "import sys; sys.path.insert(0, sys.argv[1]); from app.svgrender import main; main()"
# Nur was der Kindprozess zum Rendern braucht – keine Geheimnisse (NC_SHARE_URL, ADMIN_PASSWORD) weitergeben.
_CHILD_ENV = ("PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "XDG_CACHE_HOME", "FONTCONFIG_PATH",
              "LD_LIBRARY_PATH", "DYLD_FALLBACK_LIBRARY_PATH")

Image.MAX_IMAGE_PIXELS = MAX_PIXELS


class ConversionError(Exception):
    """Fehlertext ist für Nutzer gedacht (zweisprachig)."""


def looks_like_svg(data: bytes) -> bool:
    head = data[:4096].lstrip(b"\xef\xbb\xbf").lstrip().lower()
    if head.startswith(b"<svg"):
        return True
    if head.startswith((b"<?xml", b"<!--", b"<!doctype")):
        return b"<svg" in data[:16384].lower()
    return False


_UNITS = {"": 1.0, "px": 1.0, "pt": 4 / 3, "pc": 16.0, "mm": 96 / 25.4, "cm": 96 / 2.54,
          "in": 96.0, "q": 96 / 101.6, "em": 16.0, "ex": 8.0}
_LEN = re.compile(r"^\s*([0-9]*\.?[0-9]+(?:e[-+]?[0-9]+)?)\s*([a-z]*)\s*$", re.IGNORECASE)


def _svg_len(value) -> float | None:
    """Länge in px, None bei fehlend, Prozent oder Unsinn."""
    m = _LEN.match(value or "")
    if not m or m.group(2).lower() not in _UNITS:
        return None
    v = float(m.group(1)) * _UNITS[m.group(2).lower()]
    return v if v > 0 else None


def _svg_aspect(tree) -> float:
    """Seitenverhältnis (Breite/Höhe) aus width/height, sonst viewBox, sonst 1."""
    w, h = _svg_len(tree.get("width")), _svg_len(tree.get("height"))
    if w and h:
        return w / h
    vb = re.split(r"[\s,]+", (tree.get("viewBox") or "").strip())
    if len(vb) == 4:
        try:
            vw, vh = float(vb[2]), float(vb[3])
            if vw > 0 and vh > 0:
                return vw / vh
        except ValueError:
            pass
    return 1.0


_render_svg = svgrender.render  # läuft im Kindprozess; Tests prüfen sie direkt


def _child_env() -> dict[str, str]:
    return {k: os.environ[k] for k in _CHILD_ENV if k in os.environ}


def _svg_to_png(data: bytes, edge: int = SVG_TARGET_EDGE) -> bytes:
    # Es wird immer direkt in fester Zielgröße gerendert: die deklarierte Größe im SVG
    # (width="100000") bestimmt nie die Größe der Zeichenfläche.
    if len(data) > MAX_SVG_BYTES:
        raise ConversionError("SVG ist zu groß (max. 5 MB) / SVG too large (max 5 MB)")
    try:
        tree = cairosvg.parser.Tree(bytestring=data, unsafe=False)
    except Exception as exc:  # cairosvg wirft sehr unterschiedliche Fehler
        raise ConversionError("SVG konnte nicht gelesen werden / could not read SVG") from exc
    aspect = min(max(_svg_aspect(tree), 1 / 50), 50.0)
    if aspect >= 1:
        ow, oh = edge, max(1, round(edge / aspect))
    else:
        ow, oh = max(1, round(edge * aspect)), edge
    # Eigener Prozess statt Thread: nur so lässt sich das Rendern nach SVG_TIMEOUT hart abbrechen.
    # subprocess.run beendet den Kindprozess bei Zeitüberschreitung selbst.
    try:
        r = subprocess.run([sys.executable, "-I", "-c", _CHILD, str(_ROOT), str(ow), str(oh)], input=data,
                           capture_output=True, timeout=SVG_TIMEOUT, env=_child_env(), check=False)
    except subprocess.TimeoutExpired:
        raise ConversionError("SVG ist zu aufwendig, bitte als PNG hochladen / SVG too complex, "
                              "please upload a PNG") from None
    if r.returncode != 0 or not r.stdout:
        raise ConversionError("SVG konnte nicht gelesen werden / could not read SVG")
    return r.stdout


def _normalize_mode(img: Image.Image) -> Image.Image:
    if img.mode in ("RGBA", "LA", "RGB", "L"):
        return img
    if img.mode == "P":
        return img.convert("RGBA" if "transparency" in img.info else "RGB")
    if img.mode == "PA":
        return img.convert("RGBA")
    if img.mode == "1":
        return img.convert("L")
    if img.mode.startswith("I;16") or img.mode in ("I", "F"):
        return img.convert("I").point(lambda v: v / 256).convert("L")
    return img.convert("RGB")  # CMYK, YCbCr, LAB, HSV ...


def load_image(data: bytes, max_edge: int = MAX_EDGE, svg_edge: int = SVG_TARGET_EDGE) -> Image.Image:
    """Beliebige Grafik -> RGB/RGBA, EXIF-Drehung angewendet, längste Kante <= max_edge."""
    if not data:
        raise ConversionError("Leere Datei / empty file")
    if looks_like_svg(data):
        data = _svg_to_png(data, svg_edge)

    try:
        img = Image.open(io.BytesIO(data))
        # Ausdrücklich vor dem Dekodieren prüfen (kein globaler Warnfilter, der wäre nicht thread-sicher)
        if img.width * img.height > MAX_PIXELS:
            raise Image.DecompressionBombError(f"{img.width}x{img.height}")
        if img.format == "JPEG":
            img.draft("RGB", (max_edge, max_edge))  # spart RAM bei Riesenfotos
        img.seek(0)  # GIF/WebP/APNG: erstes Bild
        img.load()
    except Image.DecompressionBombError as exc:
        raise ConversionError("Bild hat zu viele Pixel / image has too many pixels") from exc
    except UnidentifiedImageError as exc:
        raise ConversionError("Kein unterstütztes Bildformat / unsupported image format") from exc
    except OSError as exc:
        raise ConversionError("Bild ist beschädigt oder unvollständig / image is damaged or incomplete") from exc

    icc = img.info.get("icc_profile")
    img = ImageOps.exif_transpose(img)
    img = _normalize_mode(img)
    if max(img.size) > max_edge:
        img.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
    img.info = {"icc_profile": icc} if icc and img.mode in ("RGB", "RGBA") else {}
    return img


def to_png(data: bytes) -> bytes:
    img = load_image(data)
    out = io.BytesIO()
    params = {"compress_level": 6}
    if img.info.get("icc_profile"):
        params["icc_profile"] = img.info["icc_profile"]
    img.save(out, format="PNG", **params)
    return out.getvalue()

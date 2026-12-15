"""Beliebige Grafik -> PNG (ohne Metadaten, EXIF-Drehung angewendet)."""

import io
import warnings

import cairosvg
import pillow_heif
from PIL import Image, ImageOps, UnidentifiedImageError

pillow_heif.register_heif_opener()

MAX_PIXELS = 110_000_000  # reicht für 108-MP-Handyfotos
MAX_EDGE = 4000  # längste Kante im Ergebnis; für einen Button mehr als genug
SVG_TARGET_EDGE = 2400
MAX_SVG_BYTES = 5 * 1024 * 1024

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


def _svg_to_png(data: bytes) -> bytes:
    # unsafe=False: keine XML-Entities, und cairosvg (>= 2.8) lädt externe Verweise nicht,
    # sondern nur data:-URLs (cairosvg.url.safe_fetch). Version ist gepinnt, Test prüft es.
    if len(data) > MAX_SVG_BYTES:
        raise ConversionError("SVG ist zu groß (max. 5 MB) / SVG too large (max 5 MB)")
    try:
        first = cairosvg.svg2png(bytestring=data, unsafe=False)
        with Image.open(io.BytesIO(first)) as im:
            w, h = im.size
        edge = max(w, h) or 1
        scale = min(SVG_TARGET_EDGE / edge, 1000.0)
        if abs(scale - 1.0) > 0.01:
            return cairosvg.svg2png(bytestring=data, unsafe=False, scale=scale)
        return first
    except Exception as exc:  # cairosvg wirft sehr unterschiedliche Fehler
        raise ConversionError("SVG konnte nicht gelesen werden / could not read SVG") from exc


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


def to_png(data: bytes) -> bytes:
    if not data:
        raise ConversionError("Leere Datei / empty file")
    if looks_like_svg(data):
        data = _svg_to_png(data)

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            img = Image.open(io.BytesIO(data))
            if img.format == "JPEG":
                img.draft("RGB", (MAX_EDGE, MAX_EDGE))  # spart RAM bei Riesenfotos
            img.seek(0)  # GIF/WebP/APNG: erstes Bild
            img.load()
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ConversionError("Bild hat zu viele Pixel / image has too many pixels") from exc
    except UnidentifiedImageError as exc:
        raise ConversionError("Kein unterstütztes Bildformat / unsupported image format") from exc
    except OSError as exc:
        raise ConversionError("Bild ist beschädigt oder unvollständig / image is damaged or incomplete") from exc

    icc = img.info.get("icc_profile")
    img = ImageOps.exif_transpose(img)
    img = _normalize_mode(img)
    if max(img.size) > MAX_EDGE:
        img.thumbnail((MAX_EDGE, MAX_EDGE), Image.Resampling.LANCZOS)

    out = io.BytesIO()
    params = {"compress_level": 6}
    if icc and img.mode in ("RGB", "RGBA"):
        params["icc_profile"] = icc
    img.save(out, format="PNG", **params)
    return out.getvalue()

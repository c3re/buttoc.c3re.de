"""Arbeitskopie, Zuschnitt auf den Button-Kreis und Schärfe-Prüfung.

Koordinatenvertrag mit dem Browser (app.js):
- Der Server liefert Breite/Höhe der Arbeitskopie (ungedreht) und eine verkleinerte Vorschau.
- `rot` ist die Drehung im Uhrzeigersinn in Grad (0, 90, 180, 270), wie auf dem Bildschirm.
- `x`, `y`, `size` beschreiben das Quadrat um den Ø-72-mm-Kreis (70 mm Perforation + 1 mm
  Beschnitt ringsum) in Pixeln der **gedrehten** Arbeitskopie, Ursprung oben links.
"""

import io
import math
from dataclasses import dataclass

import numpy as np
from PIL import Image

from .convert import ConversionError, load_image

CUT_MM = 70.0  # Perforation: wird beim Pressen umgeklappt
BLEED_MM = 72.0  # gedruckter Kreis (1 mm Beschnitt ringsum)
VISIBLE_MM = 55.0  # sichtbare Vorderseite
MIN_DPI = 200  # darunter: deutliche Warnung („niedrige Auflösung“), abschicken bleibt erlaubt
GOOD_DPI = 300  # ab hier „scharf“
MIN_CROP_PX = 64  # technische Untergrenze des Ausschnitts (≈ 23 dpi), nur gegen Unsinn; kleinere Bilder ganz erlaubt
MAX_OUT_DPI = 600
WORK_EDGE = 4000  # längste Kante der Arbeitskopie
PREVIEW_EDGE = 1600
MIN_FILL = 0.25  # Motive dürfen bis auf diesen Anteil verkleinert werden

_TRANSPOSE = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_90}


class CropError(Exception):
    """Fehlertext ist für Nutzer gedacht (zweisprachig)."""


@dataclass
class Crop:
    x: float
    y: float
    size: float
    rot: int = 0


def dpi_for(size_px: float) -> float:
    """Auflösung, wenn size_px Pixel auf 72 mm gedruckt werden."""
    return size_px / (BLEED_MM / 25.4)


def min_size_px() -> float:
    """Ausschnittgröße für MIN_DPI (Schwelle der Warnung, keine Sperre)."""
    return MIN_DPI * BLEED_MM / 25.4


def load_working(data: bytes) -> Image.Image:
    img = load_image(data, max_edge=WORK_EDGE, svg_edge=WORK_EDGE)
    if img.mode == "L":
        img = img.convert("RGB")
    elif img.mode == "LA":
        img = img.convert("RGBA")
    if img.mode == "RGBA" and img.getchannel("A").getextrema()[0] == 255:
        img = img.convert("RGB")  # Alphakanal ohne Transparenz: sparen
    return img


def preview_bytes(img: Image.Image) -> tuple[bytes, str]:
    p = img.copy()
    p.thumbnail((PREVIEW_EDGE, PREVIEW_EDGE), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    p.save(buf, format="WEBP", quality=82, method=4)
    return buf.getvalue(), "image/webp"


def rotated_size(w: int, h: int, rot: int) -> tuple[int, int]:
    return (h, w) if rot in (90, 270) else (w, h)


def validate(w: int, h: int, crop: Crop, has_alpha: bool) -> float:
    """Prüft den Ausschnitt gegen die (ungedrehte) Arbeitskopie w×h. Gibt die dpi zurück."""
    if crop.rot not in (0, 90, 180, 270):
        raise CropError("Ungültige Drehung / invalid rotation")
    vals = (crop.x, crop.y, crop.size)
    if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in vals) or crop.size <= 0:
        raise CropError("Ungültiger Ausschnitt / invalid crop")
    rw, rh = rotated_size(w, h, crop.rot)
    tol = 0.5 + 0.002 * max(rw, rh)
    if has_alpha or crop.size > min(rw, rh) + tol:
        # Transparent oder kleiner als der Kreis: Hintergrundfarbe füllt den Rest, das Motiv muss aber im Kreis liegen
        if crop.size > max(rw, rh) / MIN_FILL + tol:
            raise CropError("Dein Motiv ist zu klein im Kreis, bitte größer ziehen / your artwork is too small in the circle, please zoom in")
        cx, cy = crop.x + crop.size / 2, crop.y + crop.size / 2
        if not (-tol <= cx <= rw + tol and -tol <= cy <= rh + tol):
            raise CropError("Dein Motiv liegt außerhalb der Kreismitte, bitte in den Kreis schieben / "
                            "your artwork is off-centre, please move it into the circle")
    else:
        if crop.x < -tol or crop.y < -tol or crop.x + crop.size > rw + tol or crop.y + crop.size > rh + tol:
            raise CropError("Dein Bild füllt den Kreis nicht bis zum äußeren Rand aus. Bitte größer ziehen oder „Füllen“ antippen / "
                            "your image does not fill the circle up to the outer edge, please zoom in or tap “Füllen”")
    # Niedrige Auflösung wird nicht abgelehnt (Editor warnt deutlich, Admin markiert sie).
    # Nur gegen entartete Ausschnitte: mindestens MIN_CROP_PX, bei kleineren Bildern die kurze Seite.
    if crop.size < min(MIN_CROP_PX, rw, rh) - tol:
        raise CropError("Ausschnitt zu klein, bitte weniger hineinzoomen / crop too small, please zoom out")
    return dpi_for(crop.size)


def parse_color(value: str) -> tuple[int, int, int]:
    v = (value or "#ffffff").strip()
    if len(v) != 7 or v[0] != "#":
        raise CropError("Ungültige Farbe / invalid colour")
    try:
        return tuple(int(v[i:i + 2], 16) for i in (1, 3, 5))  # type: ignore[return-value]
    except ValueError:
        raise CropError("Ungültige Farbe / invalid colour") from None


def output_px(dpi: float) -> int:
    out_dpi = min(MAX_OUT_DPI, max(GOOD_DPI, dpi))
    return round(BLEED_MM / 25.4 * out_dpi)


def render(img: Image.Image, crop: Crop, bg: tuple[int, int, int]) -> Image.Image:
    """Quadrat um den Ø-72-Kreis als RGB, Hintergrundfarbe eingerechnet."""
    if crop.rot:
        img = img.transpose(_TRANSPOSE[crop.rot])
    out = output_px(dpi_for(crop.size))
    k = out / crop.size
    canvas = Image.new("RGB", (out, out), bg)
    # Schnitt Ausschnitt ∩ Bild (füllt das Bild den Kreis, ist das der ganze Ausschnitt)
    x0, y0 = max(0.0, crop.x), max(0.0, crop.y)
    x1, y1 = min(float(img.width), crop.x + crop.size), min(float(img.height), crop.y + crop.size)
    if x1 - x0 < 1 - 1e-6 or y1 - y0 < 1 - 1e-6:  # Toleranz: Editor sendet z. B. y = 1e-16
        return canvas
    tx0, ty0 = round((x0 - crop.x) * k), round((y0 - crop.y) * k)
    tx1, ty1 = round((x1 - crop.x) * k), round((y1 - crop.y) * k)
    if tx1 - tx0 < 1 or ty1 - ty0 < 1:
        return canvas
    part = img.resize((tx1 - tx0, ty1 - ty0), Image.Resampling.LANCZOS, box=(x0, y0, x1, y1))
    if part.mode == "RGBA":
        canvas.paste(part, (tx0, ty0), part)
    else:
        canvas.paste(part.convert("RGB"), (tx0, ty0))
    return canvas


def circle(square: Image.Image) -> Image.Image:
    """Nur der Kreis, außen transparent (RGBA) – die Ecken gehören nicht zum Motiv."""
    scale = 4
    n = square.width
    mask = Image.new("L", (n * scale, n * scale), 0)
    from PIL import ImageDraw

    ImageDraw.Draw(mask).ellipse((0, 0, n * scale - 1, n * scale - 1), fill=255)
    mask = mask.resize((n, n), Image.Resampling.LANCZOS)
    # Ecken auch in den Farbkanälen leeren: Alpha 0 allein ließe die Bildpunkte in der Datei stehen
    out = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    out.paste(square.convert("RGB"), (0, 0), mask.point(lambda v: 255 if v else 0))
    out.putalpha(mask)
    return out


def circle_png(square: Image.Image) -> bytes:
    """Kreis (außen transparent) als PNG, für die Nextcloud."""
    buf = io.BytesIO()
    circle(square).save(buf, format="PNG", compress_level=6)
    return buf.getvalue()


def sharpness(square: Image.Image) -> float:
    """Varianz des Laplace-Filters auf 512 px (grob: < 15 wirkt verwaschen)."""
    g = np.asarray(square.convert("L").resize((512, 512), Image.Resampling.BILINEAR), dtype=np.float32)
    lap = -4 * g[1:-1, 1:-1] + g[:-2, 1:-1] + g[2:, 1:-1] + g[1:-1, :-2] + g[1:-1, 2:]
    return float(lap.var())


__all__ = ["Crop", "CropError", "ConversionError", "load_working", "preview_bytes", "validate", "render",
           "circle", "circle_png", "sharpness", "dpi_for", "output_px", "parse_color", "rotated_size"]

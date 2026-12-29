import io

import pytest
from PIL import Image, ImageDraw

from app import crop as C


def png(im):
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def marker_image(w=1200, h=800):
    """Grau mit rotem Quadrat oben links und blauem Quadrat unten rechts (asymmetrisch)."""
    im = Image.new("RGB", (w, h), (128, 128, 128))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, 199, 199), fill=(255, 0, 0))
    d.rectangle((w - 200, h - 200, w - 1, h - 1), fill=(0, 0, 255))
    return im


def test_dpi_for():
    assert C.dpi_for(851) == pytest.approx(300, abs=0.5)
    assert C.dpi_for(1701) == pytest.approx(600, abs=0.5)
    assert C.min_size_px() == pytest.approx(567, abs=1)


def test_validate_ok_returns_dpi():
    assert C.validate(1200, 800, C.Crop(0, 0, 800), False) == pytest.approx(282.2, abs=0.5)


@pytest.mark.parametrize("crop", [C.Crop(-20, 0, 700), C.Crop(500, 100, 750)])
def test_validate_outside(crop):
    with pytest.raises(C.CropError, match="äußeren Rand"):
        C.validate(1200, 800, crop, False)


def test_validate_low_dpi_is_allowed():
    # Unter MIN_DPI nur Warnung im Editor, keine Ablehnung
    assert C.validate(1200, 800, C.Crop(0, 0, 500), False) == pytest.approx(176.4, abs=0.5)
    assert C.validate(1200, 800, C.Crop(0, 0, 64), False) == pytest.approx(22.6, abs=0.5)


def test_validate_degenerate_crop():
    with pytest.raises(C.CropError, match="Ausschnitt zu klein"):
        C.validate(1200, 800, C.Crop(0, 0, 40), False)
    with pytest.raises(C.CropError, match="Ausschnitt zu klein"):
        C.validate(1000, 1000, C.Crop(500, 500, 10), True)


@pytest.mark.parametrize("w,h,alpha", [(40, 40, False), (30, 50, False), (1000, 50, True)])
def test_tiny_images_allowed_at_full_size(w, h, alpha):
    # Bilder kleiner als MIN_CROP_PX: der Ausschnitt in Bildgröße (kurze Seite) bleibt erlaubt
    side = min(w, h)
    C.validate(w, h, C.Crop(0, 0, side), alpha)
    with pytest.raises(C.CropError, match="Ausschnitt zu klein"):
        C.validate(w, h, C.Crop(0, 0, side * 0.5), alpha)


@pytest.mark.parametrize("crop", [C.Crop(0, 0, 700, 45), C.Crop(float("nan"), 0, 700), C.Crop(0, 0, -1)])
def test_validate_invalid(crop):
    with pytest.raises(C.CropError):
        C.validate(1200, 800, crop, False)


def test_crop_rotated_bounds():
    # 1200x800, um 90° gedreht -> 800x1200: y bis 1200 erlaubt, x nur bis 800
    C.validate(1200, 800, C.Crop(0, 400, 800, 90), False)
    with pytest.raises(C.CropError):
        C.validate(1200, 800, C.Crop(300, 0, 800, 90), False)


def test_opaque_may_be_smaller_but_centered():
    C.validate(1200, 800, C.Crop(0, -200, 1200), False)  # ganzes Querformat im Kreis
    C.validate(1200, 800, C.Crop(-200, 0, 1200, 90), False)
    with pytest.raises(C.CropError, match="zu klein"):
        C.validate(1200, 800, C.Crop(-2000, -2200, 5200), False)
    with pytest.raises(C.CropError, match="Kreismitte"):
        C.validate(1200, 800, C.Crop(900, 0, 1200), False)


def test_opaque_smaller_is_filled_with_background():
    out = C.render(marker_image(), C.Crop(-600, -800, 2400), (1, 2, 3))
    n = out.width
    assert out.getpixel((n // 2, 10)) == (1, 2, 3)
    assert out.getpixel((10, n // 2)) == (1, 2, 3)
    assert out.getpixel((n // 2, n // 2)) == pytest.approx((128, 128, 128), abs=2)


def test_alpha_may_be_smaller_but_centered():
    C.validate(1000, 1000, C.Crop(-1000, -1000, 3000), True)  # Motiv auf 1/3 verkleinert
    with pytest.raises(C.CropError, match="zu klein"):
        C.validate(1000, 1000, C.Crop(-3000, -3000, 7000), True)
    with pytest.raises(C.CropError, match="außerhalb"):
        C.validate(1000, 1000, C.Crop(1200, 0, 1000), True)


@pytest.mark.parametrize("src,expected", [(3000, 1701), (900, 900), (600, 850)])
def test_render_output_size(src, expected):
    im = Image.new("RGB", (src, src), (10, 20, 30))
    out = C.render(im, C.Crop(0, 0, src), (255, 255, 255))
    assert out.size == (expected, expected) and out.mode == "RGB"


@pytest.mark.parametrize("rot,red,blue", [
    # Ausschnitt jeweils das ganze Bild (kurze Seite 800) an der Ecke mit dem roten Quadrat
    (0, "tl", None),
    (90, "tr", None),     # im Uhrzeigersinn: oben links wandert nach oben rechts
    (180, None, "tl"),    # unten rechts (blau) wandert nach oben links
    (270, "bl", None),
])
def test_render_marker_follows_screen_rotation(rot, red, blue):
    im = marker_image()
    rw, rh = C.rotated_size(1200, 800, rot)
    # Ausschnitt so legen, dass er die Ecke enthält, in der der Marker nach Drehung liegt
    corner = red or blue
    x = 0 if corner[1] == "l" else rw - 800
    y = 0 if corner[0] == "t" else rh - 800
    out = C.render(im, C.Crop(x, y, 800, rot), (255, 255, 255))
    n = out.width
    probe = {"tl": (n * 0.05, n * 0.05), "tr": (n * 0.95, n * 0.05), "bl": (n * 0.05, n * 0.95)}[corner]
    px = out.getpixel((int(probe[0]), int(probe[1])))
    assert px == ((255, 0, 0) if red else (0, 0, 255))
    # Gegenprobe: die diagonal gegenüberliegende Ecke ist grau
    opp = {"tl": (n * 0.95, n * 0.95), "tr": (n * 0.05, n * 0.95), "bl": (n * 0.95, n * 0.05)}[corner]
    assert out.getpixel((int(opp[0]), int(opp[1]))) == (128, 128, 128)


def test_render_subregion_position():
    # Ausschnitt mittig: Pixel bei 25 % der Ausgabe stammt von x+0.25*size im Original
    im = Image.new("RGB", (1000, 1000), (0, 0, 0))
    ImageDraw.Draw(im).rectangle((300, 300, 349, 349), fill=(0, 255, 0))
    out = C.render(im, C.Crop(200, 200, 600), (255, 255, 255))  # (300..349) -> 1/6..1/4
    n = out.width
    assert out.getpixel((int(n * (125 / 600)), int(n * (125 / 600)))) == (0, 255, 0)
    assert out.getpixel((int(n * 0.5), int(n * 0.5))) == (0, 0, 0)


def test_crop_transparent_bg():
    im = Image.new("RGBA", (1000, 1000), (0, 0, 0, 0))
    ImageDraw.Draw(im).ellipse((400, 400, 600, 600), fill=(255, 0, 0, 255))
    out = C.render(im, C.Crop(-500, -500, 2000), C.parse_color("#13aea3"))
    n = out.width
    assert out.getpixel((5, 5)) == (0x13, 0xAE, 0xA3)  # außerhalb des Bildes: Hintergrund
    assert out.getpixel((n // 4, n // 4)) == (0x13, 0xAE, 0xA3)  # transparenter Bildteil: Hintergrund
    assert out.getpixel((n // 2, n // 2)) == (255, 0, 0)


@pytest.mark.parametrize("bad", ["red", "#12345", "#gggggg", ""])
def test_parse_color_rejects(bad):
    if bad == "":
        assert C.parse_color(bad) == (255, 255, 255)
    else:
        with pytest.raises(C.CropError):
            C.parse_color(bad)


def test_load_working_modes():
    assert C.load_working(png(Image.new("L", (50, 40), 9))).mode == "RGB"
    assert C.load_working(png(Image.new("RGBA", (50, 40), (1, 2, 3, 255)))).mode == "RGB"
    assert C.load_working(png(Image.new("LA", (50, 40), (1, 100)))).mode == "RGBA"


def test_svg_working_sharp():
    svg = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 5"><rect width="10" height="5" fill="red"/></svg>'
    im = C.load_working(svg)
    assert im.size == (4000, 2000)


def test_large_working_downscaled():
    im = C.load_working(png(Image.new("RGB", (8000, 1000), (1, 2, 3))))
    assert im.size == (4000, 500)


def test_preview_is_small_webp():
    data, ctype = C.preview_bytes(Image.new("RGBA", (4000, 2000), (1, 2, 3, 100)))
    im = Image.open(io.BytesIO(data))
    assert ctype == "image/webp" and im.format == "WEBP" and im.size == (1600, 800) and im.mode == "RGBA"


def test_circle_png_transparent_corners():
    sq = Image.new("RGB", (400, 400), (200, 10, 10))
    im = Image.open(io.BytesIO(C.circle_png(sq)))
    assert im.mode == "RGBA" and im.getpixel((2, 2))[3] == 0 and im.getpixel((200, 200)) == (200, 10, 10, 255)


def test_sharpness_detects_blur():
    from PIL import ImageFilter

    sharp = Image.new("L", (512, 512), 0)
    d = ImageDraw.Draw(sharp)
    for i in range(0, 512, 16):
        d.line((i, 0, i, 511), fill=255, width=3)
    blurred = sharp.filter(ImageFilter.GaussianBlur(12))
    assert C.sharpness(sharp) > 100 > C.sharpness(blurred)

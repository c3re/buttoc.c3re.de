import io

import pytest
from PIL import Image
from pypdf import PdfReader

from app.pdf import FORMATS, build_pdf, layout

MM = 72 / 25.4


def test_layout_start_slot():
    pages = layout([(7, 7)], start_slot=5)
    assert [len(p) for p in pages] == [2, 5]
    assert [s for s, _ in pages[0]] == [4, 5]
    assert [s for s, _ in pages[1]] == [0, 1, 2, 3, 4]


def test_layout_mixed():
    pages = layout([(1, 2), (2, 5)])
    assert pages == [[(0, 1), (1, 1), (2, 2), (3, 2), (4, 2), (5, 2)], [(0, 2)]]


def test_layout_skips_zero_and_rejects_bad_slot():
    assert layout([(1, 0)]) == []
    with pytest.raises(ValueError):
        layout([(1, 1)], start_slot=7)


@pytest.fixture
def pngs(tmp_path):
    for jid, col in ((1, (255, 0, 0)), (2, (0, 0, 255))):
        Image.new("RGB", (851, 851), col).save(tmp_path / f"{jid}.png")
    return lambda jid: tmp_path / f"{jid}.png"


def test_pdf_pages_and_size(pngs):
    data = build_pdf(layout([(1, 2), (2, 5)]), pngs)
    r = PdfReader(io.BytesIO(data))
    assert len(r.pages) == 2
    box = r.pages[0].mediabox
    assert float(box.width) == pytest.approx(595.28, abs=0.01)
    assert float(box.height) == pytest.approx(841.89, abs=0.01)
    assert r.trailer["/Root"]["/ViewerPreferences"]["/PrintScaling"] == "/None"
    # gleiche Datei nur einmal eingebettet
    assert len(r.pages[0].images) == 2


def test_formats_match_templates():
    # 59 mm: „mehrfachnutzen button 59 mm 12_2026.pdf“; 25 mm: „VORLAGE 1–3 mehrfachnutzen button 25mm 12_2026.pdf“
    small = FORMATS["59"]
    assert small.slots_mm == ((55, 55), (155, 55), (55, 145), (155, 145), (55, 235), (155, 235))
    # Kreis Ø 70 wie in der Vorlage, kein Beschnitt; Motiv bleibt im Editor-Maß (PNG = Quadrat um Ø 72)
    assert small.clip_mm == 70 and small.print_mm == 72
    big = FORMATS["25"]
    assert len(big.slots_mm) == 12
    assert big.slots_mm[0] == (46, 46) and big.slots_mm[2] == (170, 46) and big.slots_mm[11] == (170, 231.67)
    # Motiv maßstäblich: 70-mm-Schnittkreis des Editors → 32-mm-Stanzkreis
    assert big.print_mm == pytest.approx(72 * 32 / 70) and big.clip_mm == big.print_mm


def test_layout_twelve_slots():
    pages = layout([(1, 13)], start_slot=12, slots=12)
    assert [len(p) for p in pages] == [1, 12]
    assert pages[0] == [(11, 1)]
    with pytest.raises(ValueError):
        layout([(1, 1)], start_slot=13, slots=12)


@pytest.mark.parametrize("size,slot", [("59", s) for s in range(6)] + [("25", s) for s in range(12)])
def test_pdf_image_position(pngs, size, slot, tmp_path):
    fmt = FORMATS[size]
    data = build_pdf([[(slot, 1)]], pngs, dx_mm=0.5, dy_mm=-1.0, size=size)
    content = PdfReader(io.BytesIO(data)).pages[0].get_contents().get_data().decode("latin-1")
    # Bild wird mit "w 0 0 h x y cm" platziert; Ursprung unten links
    import re

    m = re.search(r"([\d.]+) 0 0 ([\d.]+) ([\d.-]+) ([\d.-]+) cm\s*/\S+ Do", content)
    assert m, content
    w, h, x, y = map(float, m.groups())
    cx, cy = fmt.slots_mm[slot]
    d = fmt.print_mm
    assert w == pytest.approx(d * MM, abs=0.05) and h == pytest.approx(d * MM, abs=0.05)
    assert x == pytest.approx((cx - d / 2 + 0.5) * MM, abs=0.05)
    assert y == pytest.approx((297 - cy - d / 2 + 1.0) * MM, abs=0.05)
    assert " re " not in content and " S\n" not in content  # keine Linien/Rahmen
    # Clip-Kreis („n … m … c … W* n“): Ausdehnung = clip_mm, Mitte = Platz
    clip = re.search(r"\bn ([^W]+?) W\*? n", content)
    assert clip, content
    nums = [float(v) for v in re.findall(r"-?[\d.]+", clip.group(1))]
    xs, ys = nums[0::2], nums[1::2]
    assert max(xs) - min(xs) == pytest.approx(fmt.clip_mm * MM, abs=0.05)
    assert max(ys) - min(ys) == pytest.approx(fmt.clip_mm * MM, abs=0.05)
    assert (max(xs) + min(xs)) / 2 == pytest.approx((cx + 0.5) * MM, abs=0.05)
    assert (max(ys) + min(ys)) / 2 == pytest.approx((297 - cy + 1.0) * MM, abs=0.05)

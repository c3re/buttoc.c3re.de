import io

import pytest
from PIL import Image
from pypdf import PdfReader

from app.pdf import SLOTS_MM, build_pdf, layout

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


@pytest.mark.parametrize("slot", range(6))
def test_pdf_image_position(pngs, slot, tmp_path):
    data = build_pdf([[(slot, 1)]], pngs, dx_mm=0.5, dy_mm=-1.0)
    content = PdfReader(io.BytesIO(data)).pages[0].get_contents().get_data().decode("latin-1")
    # Bild wird mit "w 0 0 h x y cm" platziert; Ursprung unten links
    import re

    m = re.search(r"([\d.]+) 0 0 ([\d.]+) ([\d.-]+) ([\d.-]+) cm\s*/\S+ Do", content)
    assert m, content
    w, h, x, y = map(float, m.groups())
    cx, cy = SLOTS_MM[slot]
    assert w == pytest.approx(72 * MM, abs=0.05) and h == pytest.approx(72 * MM, abs=0.05)
    assert x == pytest.approx((cx - 36 + 0.5) * MM, abs=0.05)
    assert y == pytest.approx((297 - cy - 36 + 1.0) * MM, abs=0.05)
    assert " re " not in content and " S\n" not in content  # keine Linien/Rahmen

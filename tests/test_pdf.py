import io
import re

import pytest
from PIL import Image
from pypdf import PdfReader
from reportlab.pdfbase import pdfmetrics

from app.pdf import FORMATS, build_pdf, label_lines, printable

MM = 72 / 25.4


@pytest.fixture
def pngs(tmp_path):
    for jid, col in ((1, (255, 0, 0)), (2, (0, 0, 255))):
        Image.new("RGB", (851, 851), col).save(tmp_path / f"{jid}.png")
    return lambda jid: tmp_path / f"{jid}.png"


def test_pdf_page_and_size(pngs):
    data = build_pdf([1, 1, 2, 2, 2, 2], pngs, {1: "A", 2: "B"})
    r = PdfReader(io.BytesIO(data))
    assert len(r.pages) == 1
    box = r.pages[0].mediabox
    assert float(box.width) == pytest.approx(595.28, abs=0.01)
    assert float(box.height) == pytest.approx(841.89, abs=0.01)
    assert r.trailer["/Root"]["/ViewerPreferences"]["/PrintScaling"] == "/None"
    # gleiche Datei nur einmal eingebettet
    assert len(r.pages[0].images) == 2


def test_formats_match_templates():
    # Badgematic „Bedruck mich“-Vorlagen: 59 mm Rand 20, Abstände 30/20; 25 mm Rand und Abstände 30
    f59 = FORMATS["59"]
    assert f59.slots_mm == ((55, 55), (155, 55), (55, 145), (155, 145), (55, 235), (155, 235))
    # Kreis Ø 70 wie in der Vorlage, kein Beschnitt; Motiv bleibt im Editor-Maß (PNG = Quadrat um Ø 72)
    assert f59.clip_mm == 70 and f59.print_mm == 72
    f25 = FORMATS["25"]
    assert f25.slots_mm == tuple((x, y) for y in (46, 108, 170, 232) for x in (46, 108, 170))
    # Motiv maßstäblich: 70-mm-Schnittkreis des Editors → 32-mm-Stanzkreis
    assert f25.print_mm == pytest.approx(72 * 32 / 70) and f25.clip_mm == f25.print_mm


@pytest.mark.parametrize("size,slot", [("59", s) for s in range(6)] + [("25", s) for s in range(12)])
def test_pdf_image_position(pngs, size, slot, tmp_path):
    fmt = FORMATS[size]
    slots = [2] * len(fmt.slots_mm)
    slots[slot] = 1  # die 2 steht nicht in names (gelöscht): Plätze bleiben leer
    data = build_pdf(slots, pngs, {1: "Name"}, dx_mm=0.5, dy_mm=-1.0, size=size)
    content = PdfReader(io.BytesIO(data)).pages[0].get_contents().get_data().decode("latin-1")
    # Bild wird mit "w 0 0 h x y cm" platziert; Ursprung unten links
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


@pytest.mark.parametrize("size,cut,free", [("59", 70, 20), ("25", 32, 30)])
def test_name_below_cut_circle(pngs, size, cut, free):
    """Der Name steht mittig unter dem Stanzkreis und bleibt vor dem nächsten Kreis bzw. dem Blattrand."""
    fmt = FORMATS[size]
    assert fmt.cut_mm == pytest.approx(cut)
    longest = "W" * 60
    page = PdfReader(io.BytesIO(build_pdf([1] * len(fmt.slots_mm), pngs, {1: longest}, size=size))).pages[0]
    found = []

    def visit(text, _cm, tm, _font, font_size):
        if text.strip():
            found.append((text.strip(), tm[4] / MM, 297 - tm[5] / MM, font_size))

    page.extract_text(visitor_text=visit)
    lines = label_lines(longest, fmt)
    assert "".join(lines) == longest and len(found) == len(lines) * len(fmt.slots_mm)
    for i, (text, x, baseline, font_size) in enumerate(found):
        cx, cy = fmt.slots_mm[i // len(lines)]
        width = pdfmetrics.stringWidth(text, "Hack-Bold", font_size) / MM
        assert x + width / 2 == pytest.approx(cx, abs=0.1)
        assert width <= fmt.label_mm and x > 5 and x + width < 205
        top = baseline - 0.73 * font_size / MM
        assert top >= cy + cut / 2 + 2.9  # unter dem Kreis, mit Luft für Druckversatz
        assert baseline + 0.25 * font_size / MM < cy + cut / 2 + free - 2


def test_name_text(pngs):
    assert printable("Jörg_s Büttön", 7) == "Jörg_s Büttön"
    assert printable("猫 Mona", 7) == "? Mona #7"  # Schrift ohne dieses Zeichen: Auftragsnummer hilft
    page = PdfReader(io.BytesIO(build_pdf([1, 2], pngs, {1: "Blåhaj", 2: "Žižek"}))).pages[0]
    assert page.extract_text().split() == ["Blåhaj", "Žižek"]

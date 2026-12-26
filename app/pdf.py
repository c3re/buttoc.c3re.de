"""Druckbogen: A4 hochkant, zwei Formate nach den Vorlagen der Buttonmaschinen.

Maßgeblich sind die Badgematic-Originale für das vorgestanzte „Bedruck mich“-Papier
(Bedruck_mich_Papier_Vorlage_{59,25}_mm_Button.studio3, Silhouette Studio) mit ihren Maßangaben.

- 59 mm: 6 Plätze (2 × 3), Stanzkreis Ø 70, Rand links/oben 20 mm, Abstand 30 mm waagerecht und 20 mm
  senkrecht (Badgematic; „mehrfachnutzen button 59 mm 12_2026.pdf“ zeigt dasselbe). Gedruckt wird genau dieser Kreis, ohne Beschnitt: das PNG
  (Quadrat um Ø 72) wird in Originalgröße gezeichnet und auf Ø 70 beschnitten, damit Editor-Rand (Ø 70) und
  sichtbarer Bereich (Ø 55) maßstabsgetreu bleiben.
- 25 mm: 12 Plätze (3 × 4), Stanzkreis Ø 32 (Vorderseite Ø 25), Rand und Abstände überall 30 mm
  (Badgematic). Dasselbe Motiv wird maßstäblich verkleinert: der
  70-mm-Schnittkreis des Editors wird zum 32-mm-Stanzkreis, der sichtbare Ø-55-Bereich landet
  auf der Ø-25-Vorderseite (55/70 ≈ 25/32). Gedruckt Ø 72 · 32/70 ≈ 32,9 mm.

Gedruckt werden die Motive und unter jedem Stanzkreis der eindeutige Name (damit die Buttons am Stand
zugeordnet werden können), keine Linien, Ringe oder Marken.
"""

import io
import textwrap
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from .crop import BLEED_MM, CUT_MM

PAGE_H_MM = 297.0

# Name unter dem Stanzkreis. Hack-Bold.ttf ist dieselbe Datei wie Hack-Bold.woff2, nur entpackt (reportlab liest kein woff2)
FONT = "Hack-Bold"
pdfmetrics.registerFont(TTFont(FONT, str(Path(__file__).parent / "static/fonts/Hack-Bold.ttf")))
LABEL_GAP_MM = 3.0  # Abstand Stanzkreis – Oberkante der Schrift, mehr als der übliche Druckversatz
CAP_HEIGHT = 0.73  # Versalhöhe von Hack in em


@dataclass(frozen=True)
class Format:
    key: str
    slots_mm: tuple[tuple[float, float], ...]  # Mittelpunkte in mm, Ursprung oben links, zeilenweise
    print_mm: float  # Kantenlänge, mit der das PNG (Quadrat um Ø 72 im Editor-Maß) gezeichnet wird
    clip_mm: float  # Durchmesser des gedruckten Kreises (Clip)
    label_pt: float  # Schriftgröße des Namens unter dem Stanzkreis
    label_mm: float  # höchstens so breit, damit sich Namen benachbarter Plätze nicht berühren

    @property
    def scale(self) -> float:
        """Verkleinerung gegenüber dem 59-mm-Editor-Maß."""
        return self.print_mm / BLEED_MM

    @property
    def cut_mm(self) -> float:
        """Stanzkreis auf dem Papier (Ø 70 bzw. Ø 32)."""
        return CUT_MM * self.scale


FORMATS: dict[str, Format] = {
    # lo, ro, lm, rm, lu, ru
    # Vorlage gemessen: x 55,07/155,07, y 54,96/144,96/234,96 auf einer 210,14 × 297,01 mm großen Affinity-Seite,
    # symmetrisch zu deren Mitte; auf echtem A4 also 55/155 (Abweichung ≤ 0,07 mm)
    "59": Format("59", ((55, 55), (155, 55), (55, 145), (155, 145), (55, 235), (155, 235)), BLEED_MM, CUT_MM,
                 label_pt=11, label_mm=90),
    # Badgematic: 30 + 16 = 46, dann je 32 + 30 = 62 mm weiter. „VORLAGE 1–3 … 25mm 12_2026.pdf“ hat y
    # 107,9/169,73/231,67 gezeichnet (≤ 0,33 mm daneben), ihre eigene Beschriftung sagt ebenfalls 30 mm.
    "25": Format("25", tuple((x, y) for y in (46, 108, 170, 232) for x in (46, 108, 170)),
                 BLEED_MM * 32 / CUT_MM, BLEED_MM * 32 / CUT_MM, label_pt=9, label_mm=56),
}


def printable(name: str, jid: int) -> str:
    """Zeichen, die Hack nicht hat (z. B. Chinesisch, Arabisch), werden „?“ – dann hilft die Auftragsnummer,
    die auch im Admin steht."""
    glyphs = pdfmetrics.getFont(FONT).face.charToGlyph
    text = "".join(ch if ord(ch) in glyphs else "?" for ch in name)
    return name if text == name else f"{text} #{jid}"


def label_lines(text: str, fmt: Format) -> list[str]:
    """Umbruch auf die Platzbreite; Hack ist dicktengleich, also reicht Zeichen zählen."""
    return textwrap.wrap(text, int(fmt.label_mm * mm / pdfmetrics.stringWidth("0", FONT, fmt.label_pt)))


def build_pdf(slots: list[int], png_path: Callable[[int], Path], names: dict[int, str],
              dx_mm: float = 0.0, dy_mm: float = 0.0, title: str = "buttoc Druckbogen", size: str = "59") -> bytes:
    """Ein Bogen: Auftragsnummern in Platz-Reihenfolge. Aufträge ohne Eintrag in `names` (inzwischen gelöscht)
    lassen ihren Platz leer. dx/dy verschieben alles (positiv = nach rechts/unten), zum Justieren am Drucker."""
    fmt = FORMATS[size]
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4, pageCompression=1)
    c.setTitle(title)
    c.setCreator("buttoc.c3re.de")
    c.setViewerPreference("PrintScaling", "None")  # Viewer soll nicht „an Seite anpassen“
    readers: dict[int, ImageReader] = {}
    d = fmt.print_mm
    for (slot_x, slot_y), jid in zip(fmt.slots_mm, slots, strict=False):
        if jid not in names:
            continue
        cx, cy = slot_x + dx_mm, slot_y + dy_mm
        if jid not in readers:
            readers[jid] = ImageReader(str(png_path(jid)))
        c.saveState()
        p = c.beginPath()
        p.circle(cx * mm, (PAGE_H_MM - cy) * mm, fmt.clip_mm / 2 * mm)
        c.clipPath(p, stroke=0, fill=0)
        c.drawImage(readers[jid], (cx - d / 2) * mm, (PAGE_H_MM - cy - d / 2) * mm, width=d * mm, height=d * mm)
        c.restoreState()
        c.setFont(FONT, fmt.label_pt)
        baseline = (PAGE_H_MM - cy - fmt.cut_mm / 2 - LABEL_GAP_MM) * mm - CAP_HEIGHT * fmt.label_pt
        for i, line in enumerate(label_lines(printable(names[jid], jid), fmt)):
            c.drawCentredString(cx * mm, baseline - i * 1.2 * fmt.label_pt, line)
    c.showPage()
    c.save()
    return buf.getvalue()

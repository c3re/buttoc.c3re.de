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

Gedruckt werden nur die Motive, keine Linien, Ringe oder Marken.
"""

import io
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from .crop import BLEED_MM, CUT_MM

PAGE_H_MM = 297.0


@dataclass(frozen=True)
class Format:
    key: str
    slots_mm: tuple[tuple[float, float], ...]  # Mittelpunkte in mm, Ursprung oben links, zeilenweise
    print_mm: float  # Kantenlänge, mit der das PNG (Quadrat um Ø 72 im Editor-Maß) gezeichnet wird
    clip_mm: float  # Durchmesser des gedruckten Kreises (Clip)


FORMATS: dict[str, Format] = {
    # lo, ro, lm, rm, lu, ru
    # Vorlage gemessen: x 55,07/155,07, y 54,96/144,96/234,96 auf einer 210,14 × 297,01 mm großen Affinity-Seite,
    # symmetrisch zu deren Mitte; auf echtem A4 also 55/155 (Abweichung ≤ 0,07 mm)
    "59": Format("59", ((55, 55), (155, 55), (55, 145), (155, 145), (55, 235), (155, 235)), BLEED_MM, CUT_MM),
    # Badgematic: 30 + 16 = 46, dann je 32 + 30 = 62 mm weiter. „VORLAGE 1–3 … 25mm 12_2026.pdf“ hat y
    # 107,9/169,73/231,67 gezeichnet (≤ 0,33 mm daneben), ihre eigene Beschriftung sagt ebenfalls 30 mm.
    "25": Format("25", tuple((x, y) for y in (46, 108, 170, 232) for x in (46, 108, 170)),
                 BLEED_MM * 32 / CUT_MM, BLEED_MM * 32 / CUT_MM),
}


def layout(items: list[tuple[int, int]], start_slot: int = 1, slots: int = 6) -> list[list[tuple[int, int]]]:
    """[(job_id, Anzahl)] -> Seiten mit [(Platz-Index 0..slots-1, job_id)]. Erste Seite ab start_slot (1..slots)."""
    if not 1 <= start_slot <= slots:
        raise ValueError("start_slot")
    seq = [jid for jid, n in items for _ in range(max(0, int(n)))]
    pages: list[list[tuple[int, int]]] = []
    slot = start_slot - 1
    page: list[tuple[int, int]] = []
    for jid in seq:
        page.append((slot, jid))
        slot += 1
        if slot == slots:
            pages.append(page)
            page, slot = [], 0
    if page:
        pages.append(page)
    return pages


def build_pdf(pages: list[list[tuple[int, int]]], png_path: Callable[[int], Path],
              dx_mm: float = 0.0, dy_mm: float = 0.0, title: str = "buttoc Druckbogen", size: str = "59") -> bytes:
    """dx/dy verschieben alles (positiv = nach rechts/unten), zum Justieren am Drucker."""
    fmt = FORMATS[size]
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4, pageCompression=1)
    c.setTitle(title)
    c.setCreator("buttoc.c3re.de")
    c.setViewerPreference("PrintScaling", "None")  # Viewer soll nicht „an Seite anpassen“
    readers: dict[int, ImageReader] = {}
    d = fmt.print_mm
    r = d / 2
    rc = fmt.clip_mm / 2
    for page in pages:
        for slot, jid in page:
            cx, cy = fmt.slots_mm[slot]
            x = (cx - r + dx_mm) * mm
            y = (PAGE_H_MM - cy - r - dy_mm) * mm
            if jid not in readers:
                readers[jid] = ImageReader(str(png_path(jid)))
            c.saveState()
            p = c.beginPath()
            p.circle((cx + dx_mm) * mm, (PAGE_H_MM - cy - dy_mm) * mm, rc * mm)
            c.clipPath(p, stroke=0, fill=0)
            c.drawImage(readers[jid], x, y, width=d * mm, height=d * mm)
            c.restoreState()
        c.showPage()
    c.save()
    return buf.getvalue()

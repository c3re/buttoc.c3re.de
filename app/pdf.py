"""Druckbogen: A4 hochkant, 6 Plätze wie in der c3RE-Vorlage „Buttons 59mm template.svg“.

Das Papier ist vorperforiert: gedruckt werden nur die Motive (Kreis Ø 72 mm = 70 mm Perforation
+ 1 mm Beschnitt ringsum), keine Linien, Ringe oder Marken.
"""

import io
from collections.abc import Callable
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from .crop import BLEED_MM

# Mittelpunkte in mm, Ursprung oben links (wie im SVG): lo, ro, lm, rm, lu, ru
SLOTS_MM = [(55, 55), (155, 55), (55, 145), (155, 145), (55, 235), (155, 235)]
PAGE_H_MM = 297.0


def layout(items: list[tuple[int, int]], start_slot: int = 1) -> list[list[tuple[int, int]]]:
    """[(job_id, Anzahl)] -> Seiten mit [(Platz-Index 0..5, job_id)]. Erste Seite ab start_slot (1..6)."""
    if not 1 <= start_slot <= len(SLOTS_MM):
        raise ValueError("start_slot")
    seq = [jid for jid, n in items for _ in range(max(0, int(n)))]
    pages: list[list[tuple[int, int]]] = []
    slot = start_slot - 1
    page: list[tuple[int, int]] = []
    for jid in seq:
        page.append((slot, jid))
        slot += 1
        if slot == len(SLOTS_MM):
            pages.append(page)
            page, slot = [], 0
    if page:
        pages.append(page)
    return pages


def build_pdf(pages: list[list[tuple[int, int]]], png_path: Callable[[int], Path],
              dx_mm: float = 0.0, dy_mm: float = 0.0, title: str = "buttoc Druckbogen") -> bytes:
    """dx/dy verschieben alles (positiv = nach rechts/unten), zum Justieren am Drucker."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4, pageCompression=1)
    c.setTitle(title)
    c.setCreator("buttoc.c3re.de")
    c.setViewerPreference("PrintScaling", "None")  # Viewer soll nicht „an Seite anpassen“
    readers: dict[int, ImageReader] = {}
    r = BLEED_MM / 2
    for page in pages:
        for slot, jid in page:
            cx, cy = SLOTS_MM[slot]
            x = (cx - r + dx_mm) * mm
            y = (PAGE_H_MM - cy - r - dy_mm) * mm
            if jid not in readers:
                readers[jid] = ImageReader(str(png_path(jid)))
            c.saveState()
            p = c.beginPath()
            p.circle((cx + dx_mm) * mm, (PAGE_H_MM - cy - dy_mm) * mm, r * mm)
            c.clipPath(p, stroke=0, fill=0)
            c.drawImage(readers[jid], x, y, width=BLEED_MM * mm, height=BLEED_MM * mm)
            c.restoreState()
        c.showPage()
    c.save()
    return buf.getvalue()

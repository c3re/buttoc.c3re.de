"""Erzeugt den GiroCode (EPC-QR, SEPA-Überweisung) für die Spendenbox auf der Fertig-Seite.

Die Bankdaten stehen hier und in app/static/index.html; tests/test_donate.py prüft, dass beide gleich sind
und dass app/static/img/girocode.svg zum Stand hier passt. Nach einer Änderung:

    .venv/bin/python tools/girocode.py          # schreibt app/static/img/girocode.svg neu

Der Code wird einmal hier erzeugt und als feste Grafik ausgeliefert – kein QR-Dienst, nichts nach außen.
Ohne Betrag: Die Spende ist freiwillig, den Betrag trägt man in der Banking-App selbst ein.
"""

import io
from pathlib import Path

NAME = "c3RE e.V."
IBAN = "DE66428613870260296100"
BIC = "GENODEM1BOB"
BANK = "Volksbank Westmünsterland eG"
PURPOSE = "Spende Buttons 40C3"

OUT = Path(__file__).resolve().parent.parent / "app" / "static" / "img" / "girocode.svg"


def iban_ok(iban: str) -> bool:
    s = iban[4:] + iban[:4]
    return int("".join(str(int(c, 36)) for c in s)) % 97 == 1


def payload() -> str:
    """EPC069-12 Version 002, UTF-8, SCT. Betrag (Feld 8) bleibt leer – das erlaubt der Standard."""
    assert iban_ok(IBAN), "IBAN-Prüfsumme falsch"
    return "\n".join(["BCD", "002", "1", "SCT", BIC, NAME, IBAN, "", "", "", PURPOSE])


def svg() -> str:
    import segno  # nur Entwicklungsabhängigkeit (requirements-dev.txt), nicht im Container

    # Der Standard schreibt Fehlerkorrektur M vor; boost_error=False, damit segno sie nicht anhebt.
    qr = segno.make_qr(payload(), error="m", boost_error=False, encoding="utf-8")
    buf = io.BytesIO()
    qr.save(buf, kind="svg", border=4, dark="#031202", light="#ffffff", omitsize=True,
            xmldecl=False, title="GiroCode: Spende an c3RE e.V.")
    return buf.getvalue().decode("utf-8") + "\n"


if __name__ == "__main__":
    OUT.write_text(svg(), encoding="utf-8")
    print(f"geschrieben: {OUT.relative_to(OUT.parents[3])}")

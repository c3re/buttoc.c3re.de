"""Wunschname -> sicherer Dateiname (ohne Endung)."""

import re
import unicodedata

MAX_LEN = 60
_EXTRA = set(" -_.()+!&,")
_EXT = re.compile(r"\.(png|jpe?g|gif|webp|heic|heif|avif|svg|bmp|tiff?)$", re.IGNORECASE)


class InvalidName(ValueError):
    pass


def sanitize_name(raw: str | None) -> str:
    """Erlaubt Buchstaben/Ziffern (auch Umlaute), Leerzeichen und wenige Satzzeichen.

    Pfadtrenner, Steuerzeichen, führende Punkte usw. werden ersetzt oder entfernt,
    damit der Name gefahrlos als WebDAV-Pfadsegment dient.
    """
    s = unicodedata.normalize("NFC", raw or "").strip()
    s = _EXT.sub("", s)
    out = []
    for ch in s:
        if ch.isalnum() or ch in _EXTRA:
            out.append(ch)
        elif ch.isspace():
            out.append(" ")
        else:
            out.append("_")
    s = "".join(out)
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"_+", "_", s)
    s = re.sub(r"\.{2,}", ".", s)
    s = s.strip(" ._-")
    s = s[:MAX_LEN].rstrip(" ._-")
    if not s or not any(c.isalnum() for c in s):
        raise InvalidName("empty")
    return s


def name_key(name: str) -> str:
    """Vergleichsschlüssel für „schon vergeben“: Groß-/Kleinschreibung und Schreibvarianten zählen nicht."""
    return unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", name).casefold())


def candidates(stem: str, limit: int = 99):
    """name.png, name-2.png, name-3.png, ..."""
    yield f"{stem}.png"
    for i in range(2, limit + 1):
        yield f"{stem}-{i}.png"

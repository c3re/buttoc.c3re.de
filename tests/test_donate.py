"""Spendenbox auf der Fertig-Seite: Bankdaten in HTML, Kopierknöpfen und GiroCode müssen übereinstimmen."""

import importlib.util
import re
from pathlib import Path

import pytest

from tests.test_api import client  # noqa: F401  (Fixture)

ROOT = Path(__file__).resolve().parent.parent
HTML = (ROOT / "app" / "static" / "index.html").read_text(encoding="utf-8")

_spec = importlib.util.spec_from_file_location("girocode", ROOT / "tools" / "girocode.py")
girocode = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(girocode)


def _grouped(iban: str) -> str:
    return " ".join(iban[i:i + 4] for i in range(0, len(iban), 4))


def test_iban_checksum():
    assert girocode.iban_ok(girocode.IBAN)
    assert not girocode.iban_ok(girocode.IBAN[:-1] + "1")


def test_epc_payload_without_amount():
    lines = girocode.payload().split("\n")
    assert lines[:4] == ["BCD", "002", "1", "SCT"]
    assert lines[4:7] == [girocode.BIC, girocode.NAME, girocode.IBAN]
    assert lines[7] == ""  # Betrag offen: Spende ist freiwillig
    assert lines[10] == girocode.PURPOSE
    assert len(girocode.payload().encode()) <= 331  # EPC-Höchstlänge


def test_page_shows_same_bank_details():
    assert _grouped(girocode.IBAN) in HTML
    assert f'data-copy="{girocode.IBAN}"' in HTML
    assert f'data-copy="{girocode.PURPOSE}"' in HTML
    assert f"<code>{girocode.PURPOSE}</code>" in HTML
    assert girocode.BIC in HTML and girocode.BANK in HTML and girocode.NAME in HTML
    # keine zweite, abweichende IBAN irgendwo auf der Seite
    assert set(re.findall(r"DE\d{2}(?: ?\d{4}){4} ?\d{2}", HTML)) <= {girocode.IBAN, _grouped(girocode.IBAN)}
    assert "Spendendose" in HTML and "freiwillig" in HTML


def test_girocode_svg_matches_generator():
    pytest.importorskip("segno")
    assert girocode.OUT.read_text(encoding="utf-8") == girocode.svg(), \
        "app/static/img/girocode.svg veraltet: .venv/bin/python tools/girocode.py ausführen"


def test_girocode_is_served(client):
    r = client.get("/static/img/girocode.svg")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("image/svg+xml")

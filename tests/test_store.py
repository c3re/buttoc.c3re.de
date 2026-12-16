import os
import time

import pytest
from PIL import Image

from app.store import Store


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path)


def test_job_lifecycle(store):
    j = store.add_job("Katze", b"png", b"thumb", 312.4, 88.0, [{"label": "swastika", "score": 0.8}])
    assert j.id == 1 and j.status == "new" and j.copies == 1 and j.flags[0]["label"] == "swastika"
    assert store.png_path(j.id).read_bytes() == b"png"
    store.add_job("Hund", b"p2", b"t2", 400, 50, [])
    assert [x.name for x in store.list_jobs()] == ["Hund", "Katze"]
    j = store.update_job(j.id, status="approved", copies=5, cloud="Katze.png")
    assert (j.status, j.copies, j.cloud) == ("approved", 5, "Katze.png")
    store.mark_printed({j.id: 5}, "59")
    j = store.get_job(j.id)
    # nach dem Druck abgewählt: Freigabe weg, Stückzahl wie bei neuen Motiven
    assert (j.status, j.copies, j.printed) == ("new", 1, 5)
    assert store.delete_job(j.id).name == "Katze"
    assert store.get_job(j.id) is None and not store.png_path(j.id).exists()


def test_size_default_and_update(store):
    j = store.add_job("klein", b"", b"", 300, 1, [])
    assert j.size == "59"
    assert store.update_job(j.id, size="25").size == "25"


def test_old_db_gets_size_column(tmp_path):
    import sqlite3

    db = sqlite3.connect(tmp_path / "buttoc.db")
    db.execute("""CREATE TABLE jobs (
        id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, created REAL NOT NULL,
        dpi REAL NOT NULL, sharp REAL NOT NULL, flags TEXT NOT NULL DEFAULT '[]',
        status TEXT NOT NULL DEFAULT 'new', copies INTEGER NOT NULL DEFAULT 1,
        printed INTEGER NOT NULL DEFAULT 0, cloud TEXT)""")
    db.execute("INSERT INTO jobs (name, created, dpi, sharp) VALUES ('alt', 1, 300, 1)")
    db.commit()
    db.close()
    s = Store(tmp_path)
    assert s.get_job(1).size == "59"
    assert s.update_job(1, size="25").size == "25"
    assert Store(tmp_path).get_job(1).size == "25"  # zweites Öffnen: Spalte nicht doppelt anlegen


@pytest.mark.parametrize("kw", [{"status": "kaputt"}, {"copies": -1}, {"copies": 1000}, {"size": "38"}])
def test_update_rejects(store, kw):
    j = store.add_job("x", b"", b"", 300, 1, [])
    with pytest.raises(ValueError):
        store.update_job(j.id, **kw)


def test_work_roundtrip_and_sweep(store):
    t = store.new_token()
    store.put_work(t, Image.new("RGB", (30, 20), (1, 2, 3)), b"prev", {"w": 30, "h": 20})
    assert store.work_meta(t) == {"w": 30, "h": 20}
    assert store.get_work(t).size == (30, 20)
    assert store.work_preview(t).read_bytes() == b"prev"
    old = time.time() - 7200
    os.utime(store.work / t, (old, old))
    assert store.sweep_work(3600) == 1
    assert store.get_work(t) is None and store.work_meta(t) is None


@pytest.mark.parametrize("token", ["../../etc", "a" * 10, "abc/def" + "x" * 20, "", "x" * 20 + "\x00"])
def test_token_path_safety(store, token):
    assert store.get_work(token) is None
    assert store.work_meta(token) is None
    assert store.work_preview(token) is None
    store.drop_work(token)  # darf nichts tun


def test_healthy(store, tmp_path):
    assert store.healthy()
    os.chmod(tmp_path, 0o500)
    try:
        assert not store.healthy()
    finally:
        os.chmod(tmp_path, 0o700)


def test_concurrent_reads_and_writes(tmp_path):
    """Die Admin-Seite lädt viele Vorschaubilder parallel (Threadpool): gemeinsame SQLite-Verbindung
    darf dabei nicht mit „bad parameter or other API misuse“ abbrechen."""
    import threading

    s = Store(tmp_path)
    ids = [s.add_job(f"j{i}", b"png", b"thumb", 300, 100, []).id for i in range(20)]
    errors = []

    def reader():
        try:
            for _ in range(60):
                for jid in ids:
                    s.get_job(jid)
                s.list_jobs()
        except Exception as exc:  # noqa: BLE001 - genau das soll nicht passieren
            errors.append(exc)

    def writer():
        try:
            for n in range(200):
                s.update_job(ids[n % len(ids)], copies=n % 5)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=reader) for _ in range(8)] + [threading.Thread(target=writer) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []

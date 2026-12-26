import os
import sqlite3
import time

import pytest
from PIL import Image

from app.store import NameTaken, Store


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
    assert store.delete_job(j.id).name == "Katze"
    assert store.get_job(j.id) is None and not store.png_path(j.id).exists()


def test_size_default_and_update(store):
    j = store.add_job("klein", b"", b"", 300, 1, [])
    assert j.size == "59"
    assert store.update_job(j.id, size="25").size == "25"


def test_name_unique(store):
    store.add_job("Straße", b"", b"", 300, 1, [])
    for same in ("Straße", "STRASSE", "Ｓtraße"):
        with pytest.raises(NameTaken):
            store.add_job(same, b"", b"", 300, 1, [])
    assert store.free_name("Straße") == "Straße-2"
    store.add_job("straße-2", b"", b"", 300, 1, [])
    assert store.free_name("Straße") == "Straße-3"
    assert len(store.free_name("x" * 60)) <= 60
    store.delete_job(1)
    store.add_job("Straße", b"", b"", 300, 1, [])  # nach dem Löschen wieder frei


def test_failed_write_frees_name(store, monkeypatch):
    monkeypatch.setattr(store, "png_path", lambda jid: store.jobs / "fehlt" / "x.png")
    with pytest.raises(OSError):
        store.add_job("Katze", b"", b"", 300, 1, [])
    assert not store.name_taken("Katze") and store.list_jobs() == []


def test_concurrent_names_and_sheets(tmp_path):
    """Viele gleichzeitig: ein Name geht genau einmal weg, kein Button landet auf zwei Bögen."""
    from concurrent.futures import ThreadPoolExecutor

    s = Store(tmp_path)

    def add(i):
        try:
            return s.add_job(f"Name{i % 5}", b"", b"", 300, 1, [], copies=7).id
        except NameTaken:
            return None

    with ThreadPoolExecutor(8) as ex:
        ids = [i for i in ex.map(add, range(40)) if i]
        assert len(ids) == 5
        for i in ids:
            s.update_job(i, status="approved")
        sheets = [x for x in ex.map(lambda _: s.take_sheet("59"), range(20)) if x]
    assert len(sheets) == 5  # 35 Buttons: 5 volle Bögen, 5 warten
    assert sum(j.printed for j in s.list_jobs()) == 30 and len(s.queue("59")) == 5


# Tabelle, wie sie seit 2026-12-16 live ist
LIVE_TABLE = """CREATE TABLE jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, created REAL NOT NULL,
    dpi REAL NOT NULL, sharp REAL NOT NULL, flags TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'new', copies INTEGER NOT NULL DEFAULT 1,
    printed INTEGER NOT NULL DEFAULT 0, cloud TEXT, size TEXT NOT NULL DEFAULT '59')"""


@pytest.mark.parametrize("table", [LIVE_TABLE, LIVE_TABLE.replace(", size TEXT NOT NULL DEFAULT '59'", "")])
def test_old_db_migration(tmp_path, table):
    import sqlite3

    db = sqlite3.connect(tmp_path / "buttoc.db")
    db.execute(table)
    rows = [("neu", "new", 1, 0), ("gedruckt", "new", 1, 5), ("Doppelt", "approved", 2, 0),
            ("doppelt", "approved", 3, 4), ("Stückzahl 0", "approved", 0, 0)]
    db.executemany("INSERT INTO jobs (name, created, dpi, sharp, status, copies, printed) VALUES (?, 1, 300, 1, ?, ?, ?)", rows)
    db.commit()
    db.close()
    for _ in range(2):  # zweites Öffnen darf nichts mehr verändern
        s = Store(tmp_path)
        jobs = {j.name: (j.status, j.copies, j.printed, j.open) for j in s.list_jobs()}
        assert jobs == {"neu": ("new", 1, 0, 0), "gedruckt": ("approved", 5, 5, 0), "Doppelt": ("approved", 2, 0, 2),
                        "doppelt": ("approved", 7, 4, 3), "Stückzahl 0": ("new", 1, 0, 0)}
        assert all(j.size == "59" and not j.public and not j.in_library for j in s.list_jobs())
        assert s.name_taken("DOPPELT") and s.find_job("doppelt").id == 3
        assert s.list_library() == [] and s.list_sheets() == []
    with pytest.raises(NameTaken):
        s.add_job("Gedruckt", b"", b"", 300, 1, [])
    old = sqlite3.connect(tmp_path / "buttoc-vor-sammelboegen.db")  # Stand von vorher, unverändert
    assert old.execute("SELECT name, status, copies, printed FROM jobs ORDER BY id").fetchall() == rows
    old.close()


def test_new_db_needs_no_backup(tmp_path):
    Store(tmp_path)
    Store(tmp_path)
    assert not list(tmp_path.glob("*vor*"))


@pytest.mark.parametrize("kw", [{"status": "kaputt"}, {"copies": -1}, {"copies": 0}, {"copies": 1000}, {"size": "38"}])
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
                s.update_job(ids[n % len(ids)], copies=n % 5 + 1)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=reader) for _ in range(8)] + [threading.Thread(target=writer) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []


def test_failed_commit_does_not_block_later_writes(tmp_path):
    store = Store(tmp_path)

    class FailingCommit:
        def __init__(self, db):
            self.db, self.fail = db, True

        def execute(self, sql, *args):
            if sql == "COMMIT" and self.fail:
                self.fail = False
                raise sqlite3.OperationalError("disk I/O error")
            return self.db.execute(sql, *args)

        def __getattr__(self, name):
            return getattr(self.db, name)

    store._db = FailingCommit(store._db)
    with pytest.raises(sqlite3.OperationalError, match="I/O"):
        store.add_job("Katze", b"p", b"t", 300, 50, [])
    assert not store.name_taken("Katze")
    assert store.add_job("Katze", b"p", b"t", 300, 50, []).name == "Katze"

"""Ablage unter /data: Arbeitskopien (kurzlebig) und Aufträge (SQLite + PNG)."""

import itertools
import json
import re
import secrets
import shutil
import sqlite3
import threading
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from PIL import Image

from .names import MAX_LEN, name_key
from .pdf import FORMATS

TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{20,64}$")
STATUSES = ("new", "approved")
SIZES = tuple(FORMATS)  # Button-Ø in mm

# Seit der ersten Fassung dazugekommene Spalten; ältere Datenbanken bekommen sie per ALTER TABLE
NEW_COLUMNS = {
    "size": "TEXT NOT NULL DEFAULT '59'",
    "public": "INTEGER NOT NULL DEFAULT 0",  # Einwilligung aus dem Upload: darf in die Bibliothek
    "hidden": "INTEGER NOT NULL DEFAULT 0",  # von der Crew aus der Bibliothek genommen
    "name_key": "TEXT",  # siehe names.name_key; eindeutig, NULL nur bei doppelten Namen von vor der Pflicht
}


class NameTaken(ValueError):
    pass


@dataclass
class Job:
    id: int
    name: str
    created: float
    dpi: float
    sharp: float
    flags: list = field(default_factory=list)
    status: str = "new"
    copies: int = 1  # bestellte Stückzahl insgesamt
    printed: int = 0  # davon schon auf gezogenen Bögen (ausgelegt sind sie erst mit Sheet.ready)
    cloud: str | None = None
    size: str = "59"
    public: bool = False
    hidden: bool = False

    @property
    def open(self) -> int:
        """Buttons, die noch auf einen vollen Bogen warten (nur ausgewählte Motive)."""
        return max(0, self.copies - self.printed) if self.status == "approved" else 0

    @property
    def in_library(self) -> bool:
        """Öffentlich nur mit Einwilligung UND nachdem die Crew das Motiv angesehen und ausgewählt hat."""
        return self.public and not self.hidden and self.status == "approved"

    def as_dict(self) -> dict:
        # print_dpi: dpi gilt für 59 mm; 25 mm druckt dieselben Pixel kleiner, also schärfer
        return asdict(self) | {"open": self.open, "print_dpi": round(self.dpi / FORMATS[self.size].scale, 1)}


@dataclass
class Sheet:
    """Ein voller Bogen, dessen PDF die Crew gezogen hat: Aufträge in Platz-Reihenfolge."""
    id: int
    size: str
    created: float
    slots: list[int]
    ready: float | None = None  # ab wann er gedruckt am Stand ausliegt (bestätigt die Crew)


_JOB_FIELDS = tuple(f.name for f in fields(Job))


class Store:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.work = self.root / "work"
        self.jobs = self.root / "jobs"
        self.work.mkdir(parents=True, exist_ok=True)
        self.jobs.mkdir(parents=True, exist_ok=True)
        # Eine Verbindung für alle Threads (Threadpool von FastAPI): JEDER Zugriff, auch lesend, unter der Sperre –
        # sonst bricht sqlite3 bei parallelen Anfragen mit „bad parameter or other API misuse“ ab.
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self.root / "buttoc.db", check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("""CREATE TABLE IF NOT EXISTS jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, created REAL NOT NULL,
            dpi REAL NOT NULL, sharp REAL NOT NULL, flags TEXT NOT NULL DEFAULT '[]',
            status TEXT NOT NULL DEFAULT 'new', copies INTEGER NOT NULL DEFAULT 1,
            printed INTEGER NOT NULL DEFAULT 0, cloud TEXT)""")
        self._backup_old_db()
        with self._tx():
            self._migrate()

    def _columns(self) -> set[str]:
        return {r["name"] for r in self._db.execute("PRAGMA table_info(jobs)")}

    def _backup_old_db(self) -> None:
        """Vor der einmaligen Umstellung in _migrate: der Updater rollt nachts aus, von Hand sichert da niemand."""
        backup = self.root / "buttoc-vor-sammelboegen.db"
        empty = self._db.execute("SELECT 1 FROM jobs LIMIT 1").fetchone() is None
        if empty or backup.exists() or "name_key" in self._columns():
            return
        self._db.execute("VACUUM INTO ?", (str(backup),))

    @contextmanager
    def _tx(self):
        """Mehrere Änderungen ganz oder gar nicht, unter der Sperre."""
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield
                self._db.execute("COMMIT")
            except BaseException:
                # Auch nach gescheitertem COMMIT aufräumen, sonst schlägt jedes weitere BEGIN fehl.
                # Bei voller Platte rollt SQLite schon selbst zurück.
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                raise

    def _migrate(self) -> None:
        cols = self._columns()
        for col, decl in NEW_COLUMNS.items():
            if col not in cols:
                self._db.execute(f"ALTER TABLE jobs ADD COLUMN {col} {decl}")
        self._db.execute("CREATE UNIQUE INDEX IF NOT EXISTS jobs_name_key ON jobs (name_key)")
        self._db.execute("""CREATE TABLE IF NOT EXISTS sheets (
            id INTEGER PRIMARY KEY AUTOINCREMENT, size TEXT NOT NULL, created REAL NOT NULL, slots TEXT NOT NULL,
            ready REAL)""")
        if "name_key" in cols:
            return
        # Einmalig für Datenbanken von vor den Sammelbögen (Stand 2026-12-16):
        # Der erste Auftrag behält den Namen für sich, spätere gleichnamige bleiben ohne Schlüssel bestehen.
        for r in self._db.execute("SELECT id, name FROM jobs ORDER BY id").fetchall():
            self._db.execute("UPDATE OR IGNORE jobs SET name_key = ? WHERE id = ?", (name_key(r["name"]), r["id"]))
        # `copies` war „nächster Bogen“ und wurde nach dem Druck auf 1/abgewählt gesetzt, jetzt ist es die
        # Gesamtzahl: Gedrucktes gilt als erledigt, dafür Ausgewähltes kommt obendrauf.
        self._db.execute("UPDATE jobs SET status = 'new', copies = 1 "
                         "WHERE status = 'approved' AND copies = 0 AND printed = 0")
        self._db.execute("UPDATE jobs SET copies = printed + CASE status WHEN 'approved' THEN copies ELSE 0 END, "
                         "status = 'approved' WHERE printed > 0")

    # ---------- Arbeitskopien ----------

    def new_token(self) -> str:
        return secrets.token_urlsafe(24)

    def _work_dir(self, token: str) -> Path:
        if not TOKEN_RE.match(token or ""):
            raise KeyError(token)
        return self.work / token

    def put_work(self, token: str, img: Image.Image, preview: bytes, meta: dict) -> None:
        d = self._work_dir(token)
        d.mkdir()
        # Ohne Farbprofil: der Druck nutzt es nicht, und eins über 1 MB (üblich bei CMYK) könnte Pillow nicht mehr öffnen
        img.save(d / "work.png", format="PNG", compress_level=1, icc_profile=None)
        (d / "preview").write_bytes(preview)
        (d / "meta.json").write_text(json.dumps(meta))

    def work_meta(self, token: str) -> dict | None:
        try:
            return json.loads((self._work_dir(token) / "meta.json").read_text())
        except (KeyError, OSError, ValueError):
            return None

    def work_preview(self, token: str) -> Path | None:
        try:
            p = self._work_dir(token) / "preview"
        except KeyError:
            return None
        return p if p.is_file() else None

    def get_work(self, token: str) -> Image.Image | None:
        try:
            p = self._work_dir(token) / "work.png"
        except KeyError:
            return None
        if not p.is_file():
            return None
        img = Image.open(p)
        img.load()
        return img

    def drop_work(self, token: str) -> None:
        try:
            shutil.rmtree(self._work_dir(token), ignore_errors=True)
        except KeyError:
            pass

    def sweep_work(self, max_age_s: float = 3600) -> int:
        now = time.time()
        n = 0
        for d in self.work.iterdir():
            try:
                if now - d.stat().st_mtime > max_age_s:
                    shutil.rmtree(d, ignore_errors=True)
                    n += 1
            except OSError:
                pass
        return n

    # ---------- Aufträge ----------

    def _row(self, r: sqlite3.Row) -> Job:
        d = {k: r[k] for k in _JOB_FIELDS}
        d.update(flags=json.loads(d["flags"]), public=bool(d["public"]), hidden=bool(d["hidden"]))
        return Job(**d)

    def name_taken(self, name: str) -> bool:
        return self.find_job(name) is not None

    def find_job(self, name: str) -> Job | None:
        with self._lock:
            r = self._db.execute("SELECT * FROM jobs WHERE name_key = ?", (name_key(name),)).fetchone()
        return self._row(r) if r else None

    def free_name(self, name: str) -> str:
        """Vorschlag, wenn der Wunschname vergeben ist: Name-2, Name-3 …"""
        for i in itertools.count(2):
            cand = f"{name[:MAX_LEN - 5].rstrip(' ._-')}-{i}"
            if not self.name_taken(cand):
                return cand

    def add_job(self, name: str, png: bytes, thumb: bytes, dpi: float, sharp: float, flags: list,
                size: str = "59", copies: int = 1, public: bool = False) -> Job:
        """Legt den Auftrag an; NameTaken, wenn der Name schon vergeben ist."""
        if size not in SIZES:
            raise ValueError("size")
        with self._tx():
            try:
                jid = self._db.execute(
                    "INSERT INTO jobs (name, name_key, created, dpi, sharp, flags, size, copies, public) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (name, name_key(name), time.time(), round(dpi, 1), round(sharp, 1), json.dumps(flags),
                     size, copies, int(public))).lastrowid
            except sqlite3.IntegrityError:
                raise NameTaken(name) from None
            # Dateien vor dem COMMIT: schlägt das Schreiben fehl, bleibt auch der Name frei
            self.png_path(jid).write_bytes(png)
            self.thumb_path(jid).write_bytes(thumb)
        return self.get_job(jid)

    def png_path(self, jid: int) -> Path:
        return self.jobs / f"{int(jid)}.png"

    def thumb_path(self, jid: int) -> Path:
        return self.jobs / f"{int(jid)}.thumb.webp"

    def get_job(self, jid: int) -> Job | None:
        with self._lock:
            r = self._db.execute("SELECT * FROM jobs WHERE id = ?", (int(jid),)).fetchone()
        return self._row(r) if r else None

    def list_jobs(self) -> list[Job]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM jobs ORDER BY id DESC").fetchall()
        return [self._row(r) for r in rows]

    def list_library(self) -> list[Job]:
        return [j for j in self.list_jobs() if j.in_library]

    def update_job(self, jid: int, status: str | None = None, copies: int | None = None,
                   cloud: str | None = None, size: str | None = None, hidden: bool | None = None) -> Job | None:
        if status is not None and status not in STATUSES:
            raise ValueError("status")
        if size is not None and size not in SIZES:
            raise ValueError("size")
        with self._tx():
            job = self.get_job(jid)
            if job is None:
                return None
            # nie unter das schon Gedruckte: sonst bliebe ein späteres „+1“ wirkungslos
            if copies is not None and not max(1, job.printed) <= copies <= max(999, job.printed):
                raise ValueError("copies")
            for col, val in (("status", status), ("copies", copies), ("cloud", cloud), ("size", size),
                             ("hidden", None if hidden is None else int(hidden))):
                if val is not None:
                    self._db.execute(f"UPDATE jobs SET {col} = ? WHERE id = ?", (val, int(jid)))
        return self.get_job(jid)

    # ---------- Sammelbögen: gedruckt wird, wenn alle Plätze belegt sind (oder die Crew es ausdrücklich will) ----------

    def queue(self, size: str) -> list[int]:
        """Wartende Buttons dieser Größe, ein Eintrag (Auftragsnummer) je Button, ältester Auftrag zuerst."""
        with self._lock:  # Bedingung wie Job.open
            rows = self._db.execute("SELECT id, copies - printed AS open FROM jobs WHERE status = 'approved' "
                                    "AND size = ? AND copies > printed ORDER BY id", (size,)).fetchall()
        return [r["id"] for r in rows for _ in range(r["open"])]

    def take_sheet(self, size: str, partial: bool = False) -> Sheet | None:
        """Nimmt den nächsten vollen Bogen aus der Warteschlange und zählt ihn als gedruckt.
        None, solange nicht alle Plätze belegt sind; mit `partial` reicht ein belegter Platz."""
        n = len(FORMATS[size].slots_mm)
        with self._tx():
            slots = self.queue(size)[:n]
            if len(slots) < (1 if partial else n):
                return None
            for jid in slots:
                self._db.execute("UPDATE jobs SET printed = printed + 1 WHERE id = ?", (jid,))
            sid = self._db.execute("INSERT INTO sheets (size, created, slots) VALUES (?, ?, ?)",
                                   (size, time.time(), json.dumps(slots))).lastrowid
        return self.get_sheet(sid)

    def _sheet(self, r: sqlite3.Row) -> Sheet:
        return Sheet(r["id"], r["size"], r["created"], json.loads(r["slots"]), r["ready"])

    def get_sheet(self, sid: int) -> Sheet | None:
        with self._lock:
            r = self._db.execute("SELECT * FROM sheets WHERE id = ?", (int(sid),)).fetchone()
        return self._sheet(r) if r else None

    def list_sheets(self) -> list[Sheet]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM sheets ORDER BY id DESC").fetchall()
        return [self._sheet(r) for r in rows]

    def set_sheet_ready(self, sid: int, ready: bool) -> Sheet | None:
        with self._lock:
            self._db.execute("UPDATE sheets SET ready = ? WHERE id = ?", (time.time() if ready else None, int(sid)))
        return self.get_sheet(sid)

    def discard_sheet(self, sid: int) -> Sheet | None:
        """Macht take_sheet rückgängig (PDF gezogen, aber nicht gedruckt): Die Buttons warten wieder.
        ValueError, wenn der Bogen schon ausliegt."""
        with self._tx():
            sheet = self.get_sheet(sid)
            if sheet is None:
                return None
            if sheet.ready:
                raise ValueError("ready")
            for jid in sheet.slots:
                self._db.execute("UPDATE jobs SET printed = MAX(0, printed - 1) WHERE id = ?", (jid,))
            self._db.execute("DELETE FROM sheets WHERE id = ?", (sheet.id,))
        return sheet

    def in_print(self, jid: int) -> int:
        """Buttons auf Bögen, deren PDF gezogen, die aber noch nicht als ausgelegt bestätigt sind."""
        with self._lock:
            rows = self._db.execute("SELECT slots FROM sheets WHERE ready IS NULL").fetchall()
        return sum(json.loads(r["slots"]).count(jid) for r in rows)

    def delete_job(self, jid: int) -> Job | None:
        job = self.get_job(jid)
        if job:
            with self._lock:
                self._db.execute("DELETE FROM jobs WHERE id = ?", (int(jid),))
            self.png_path(jid).unlink(missing_ok=True)
            self.thumb_path(jid).unlink(missing_ok=True)
        return job

    def healthy(self) -> bool:
        try:
            probe = self.root / ".probe"
            probe.write_bytes(b"1")
            probe.unlink()
            with self._lock:
                self._db.execute("SELECT 1").fetchone()
            return True
        except (OSError, sqlite3.Error):
            return False

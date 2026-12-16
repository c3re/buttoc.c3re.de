"""Ablage unter /data: Arbeitskopien (kurzlebig) und Aufträge (SQLite + PNG)."""

import json
import re
import secrets
import shutil
import sqlite3
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from PIL import Image

TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{20,64}$")
STATUSES = ("new", "approved")
SIZES = ("59", "25")  # Button-Ø in mm, siehe app/pdf.py FORMATS


@dataclass
class Job:
    id: int
    name: str
    created: float
    dpi: float
    sharp: float
    flags: list = field(default_factory=list)
    status: str = "new"
    copies: int = 1
    printed: int = 0
    cloud: str | None = None
    size: str = "59"

    def as_dict(self) -> dict:
        return asdict(self)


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
            printed INTEGER NOT NULL DEFAULT 0, cloud TEXT, size TEXT NOT NULL DEFAULT '59')""")
        # Datenbanken von vor dem 25-mm-Format (Stand 2026-12-15) bekommen die Spalte nachträglich
        cols = {r["name"] for r in self._db.execute("PRAGMA table_info(jobs)")}
        if "size" not in cols:
            self._db.execute("ALTER TABLE jobs ADD COLUMN size TEXT NOT NULL DEFAULT '59'")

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
        img.save(d / "work.png", format="PNG", compress_level=1)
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
        d = dict(r)
        d["flags"] = json.loads(d["flags"])
        return Job(**d)

    def add_job(self, name: str, png: bytes, thumb: bytes, dpi: float, sharp: float, flags: list) -> Job:
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO jobs (name, created, dpi, sharp, flags) VALUES (?, ?, ?, ?, ?)",
                (name, time.time(), round(dpi, 1), round(sharp, 1), json.dumps(flags)))
            jid = cur.lastrowid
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

    def update_job(self, jid: int, status: str | None = None, copies: int | None = None,
                   cloud: str | None = None, size: str | None = None) -> Job | None:
        if status is not None and status not in STATUSES:
            raise ValueError("status")
        if size is not None and size not in SIZES:
            raise ValueError("size")
        if copies is not None and not 0 <= copies <= 999:
            raise ValueError("copies")
        with self._lock:
            if status is not None:
                self._db.execute("UPDATE jobs SET status = ? WHERE id = ?", (status, int(jid)))
            if copies is not None:
                self._db.execute("UPDATE jobs SET copies = ? WHERE id = ?", (copies, int(jid)))
            if cloud is not None:
                self._db.execute("UPDATE jobs SET cloud = ? WHERE id = ?", (cloud, int(jid)))
            if size is not None:
                self._db.execute("UPDATE jobs SET size = ? WHERE id = ?", (size, int(jid)))
        return self.get_job(jid)

    def mark_printed(self, counts: dict[int, int], size: str) -> None:
        """Nach dem Druckbogen: Zähler erhöhen und alles dieser Größe abwählen (Freigabe weg, Stückzahl 1 wie
        bei neuen Motiven), damit für den nächsten Bogen bewusst neu freigegeben wird. Gedruckte und in dieser
        Größe freigegebene mit Stückzahl 0; andere Größe bleibt unberührt."""
        with self._lock:
            for jid, n in counts.items():
                self._db.execute("UPDATE jobs SET printed = printed + ?, status = 'new', copies = 1 WHERE id = ?",
                                 (n, int(jid)))
            self._db.execute("UPDATE jobs SET status = 'new', copies = 1 "
                             "WHERE status = 'approved' AND size = ? AND copies = 0", (size,))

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

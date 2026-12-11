"""The library's index: every SNO of a copy in one SQLite file, and reading them back.

    LIBRARY/index.sqlite   copy (platform, archives), snos (group, id, name, archive, size)
                           and, once library.py refs has run, refs (from, to, field)

Nothing of the game is copied into the index but names and numbers; files are read from the
player's archives when asked for.
"""
import json
import sqlite3
import time
from pathlib import Path

import game_copy

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS archives (num INTEGER PRIMARY KEY, label TEXT, path TEXT, kind TEXT, locale TEXT);
CREATE TABLE IF NOT EXISTS snos (
    sno INTEGER, grp INTEGER, group_name TEXT, name TEXT, listed TEXT,
    archive INTEGER, entry INTEGER, size INTEGER, localized INTEGER,
    PRIMARY KEY (grp, sno));
CREATE INDEX IF NOT EXISTS snos_by_sno ON snos (sno);
CREATE INDEX IF NOT EXISTS snos_by_name ON snos (name COLLATE NOCASE);
CREATE TABLE IF NOT EXISTS refs (src INTEGER, dst INTEGER, dst_group INTEGER, field TEXT);
CREATE INDEX IF NOT EXISTS refs_by_src ON refs (src);
CREATE INDEX IF NOT EXISTS refs_by_dst ON refs (dst);
"""


def outside_git(path):
    """Refuse a folder inside a Git checkout: nothing the studio writes belongs in Git."""
    p = Path(path).resolve()
    for parent in [p, *p.parents]:
        if (parent / ".git").exists():
            raise ValueError(f"{path} is inside a Git checkout ({parent}); "
                             "write the library somewhere else")
    return p


def build(copy_path, out, platform=None, locale="enUS", progress=print):
    out = outside_git(out)
    out.mkdir(parents=True, exist_ok=True)
    started = time.time()
    copy = game_copy.open_copy(copy_path, platform, locale)
    try:
        entries = game_copy.build_entries(copy, progress)
        db_path = out / "index.sqlite"
        tmp = out / "index.sqlite.new"
        if tmp.exists():
            tmp.unlink()
        db = sqlite3.connect(tmp)
        db.executescript(SCHEMA)
        meta = {"platform": copy.platform, "copy": str(Path(copy_path).resolve()),
                "locale": locale, "built": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "folders": json.dumps([str(f) for f in copy.folders])}
        db.executemany("INSERT INTO meta VALUES (?, ?)", meta.items())
        db.executemany("INSERT INTO archives VALUES (?, ?, ?, ?, ?)",
                       [(n, a.label, a.path, a.kind, a.locale) for n, a in enumerate(copy.archives)])
        db.executemany(
            "INSERT INTO snos VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(e["sno"], e["group"], game_copy.GROUPS[e["group"]][0], e["name"], e["listed"],
              e.get("archive"), e.get("index"), e.get("size"), int(e.get("localized", False)))
             for e in entries.values()])
        db.commit()
        db.close()
        tmp.replace(db_path)
    finally:
        copy.close()
    found = sum(1 for e in entries.values() if "archive" in e)
    progress(f"{len(entries)} SNOs listed, {found} found in the archives, "
             f"{time.time() - started:.1f} s: {db_path}")
    return db_path


class Library:
    """An index and the copy it describes."""

    def __init__(self, folder):
        self.folder = Path(folder)
        path = self.folder / "index.sqlite"
        if not path.is_file():
            raise ValueError(f"no index in {folder}: run library.py index first")
        self.db = sqlite3.connect(path)
        self.meta = dict(self.db.execute("SELECT key, value FROM meta"))
        self.platform = self.meta["platform"]
        self.archives = [game_copy.Archive(p, k, l) for _, _, p, k, l in
                         self.db.execute("SELECT * FROM archives ORDER BY num")]

    def program(self):
        """A Switch copy's program (exefs/main beside its romfs), for its Vorbis setups."""
        for folder in json.loads(self.meta.get("folders", "[]")):
            exe = Path(folder).parent / "exefs" / "main"
            if exe.is_file():
                return str(exe)
        return None

    def close(self):
        for a in self.archives:
            a.close()
        self.db.close()

    COLUMNS = "sno, grp, group_name, name, listed, archive, entry, size, localized"

    def _row(self, row):
        return dict(zip([c.strip() for c in self.COLUMNS.split(",")], row)) if row else None

    def find(self, key, group=None):
        """An SNO by id or name (a name may be Group/Name)."""
        if isinstance(key, int) or str(key).lstrip("-").isdigit():
            rows = self.db.execute(f"SELECT {self.COLUMNS} FROM snos WHERE sno = ?", (int(key),)).fetchall()
        else:
            key = str(key)
            if "/" in key and group is None:
                group, key = key.split("/", 1)
            rows = self.db.execute(f"SELECT {self.COLUMNS} FROM snos WHERE name = ? COLLATE NOCASE",
                                   (key,)).fetchall()
        rows = [self._row(r) for r in rows]
        if group is not None:
            g = group if isinstance(group, int) else game_copy.GROUP_BY_NAME.get(str(group).lower())
            rows = [r for r in rows if r["grp"] == g]
        if not rows:
            raise KeyError(f"no SNO {key}" + (f" in {group}" if group else ""))
        if len(rows) > 1:
            choices = ", ".join(f"{r['group_name']}/{r['name']}" for r in rows)
            raise KeyError(f"{key} is more than one SNO ({choices}); give the group")
        return rows[0]

    def group(self, group):
        g = group if isinstance(group, int) else game_copy.GROUP_BY_NAME.get(str(group).lower())
        if g is None:
            raise KeyError(f"no group {group}")
        return [self._row(r) for r in self.db.execute(
            f"SELECT {self.COLUMNS} FROM snos WHERE grp = ? ORDER BY sno", (g,))]

    def groups(self):
        return list(self.db.execute(
            "SELECT grp, group_name, count(*), count(archive) FROM snos GROUP BY grp ORDER BY grp"))

    def search(self, text, limit=50):
        return [self._row(r) for r in self.db.execute(
            f"SELECT {self.COLUMNS} FROM snos WHERE name LIKE ? ORDER BY name LIMIT ?",
            (f"%{text}%", limit))]

    def name_of(self, sno):
        row = self.db.execute("SELECT group_name, name FROM snos WHERE sno = ?", (sno,)).fetchone()
        return f"{row[0]}/{row[1]}" if row else None

    def read(self, entry):
        if entry["archive"] is None:
            raise KeyError(f"{entry['group_name']}/{entry['name']} is listed but in no archive")
        return self.archives[entry["archive"]].read(entry["entry"])

    def read_path(self, path):
        """Any file of the archives by its path (SoundBank\\x\\0001.fsb), the newest copy."""
        for a in reversed(self.archives):
            data = a.cpk.find(path)
            if data is None and a.locale:
                data = a.cpk.find(f"{path}|{a.locale}")
            if data is not None:
                return data
        return None

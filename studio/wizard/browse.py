"""The library browser's questions, for the Blender add-on and the command line alike.

entries() lists a shelf's stock files, details() one file with what it uses and what uses it
(the index's reference graph, from `library.py refs`; empty until that has been run).
"""
from . import shelves


def entries(lib, shelf_key=None, text="", limit=200):
    """[{sno, group_name, name}] of a shelf's groups (every group without one), by name. With
    the reference graph, a shelf's `only` rules leave out files it cannot use (an actor that
    is not a monster, on the Monster shelf)."""
    sh = shelves.shelf(shelf_key) if shelf_key else None
    groups = sh.groups if sh else None
    like = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    query = "SELECT sno, group_name, name FROM snos WHERE name LIKE ? ESCAPE '\\'"
    args = [f"%{like}%"]
    if groups:
        query += f" AND group_name IN ({', '.join('?' * len(groups))})"
        args += list(groups)
    if sh and sh.only and has_graph(lib):
        for group, other in sh.only:
            query += (" AND (group_name != ? OR EXISTS (SELECT 1 FROM refs r JOIN snos o ON "
                      "o.sno = r.dst WHERE r.src = snos.sno AND o.group_name = ?))")
            args += [group, other]
    # Names that are the search, then names that start with it, then the rest.
    query += (" ORDER BY name = ? COLLATE NOCASE DESC, name LIKE ? ESCAPE '\\' DESC, "
              "name COLLATE NOCASE LIMIT ?")
    args += [text, f"{like}%", limit]
    return [{"sno": s, "group_name": g, "name": n} for s, g, n in lib.db.execute(query, args)]


def related(lib, sno, group):
    """The SNO of a `group` file that `sno` uses, or that uses it (a Monster's actor), or None."""
    row = lib.db.execute("SELECT group_name FROM snos WHERE sno = ?", (sno,)).fetchone()
    if row is not None and row[0] == group:
        return sno
    for query in ("SELECT r.dst FROM refs r JOIN snos s ON s.sno = r.dst WHERE r.src = ? AND s.group_name = ?",
                  "SELECT r.src FROM refs r JOIN snos s ON s.sno = r.src WHERE r.dst = ? AND s.group_name = ?"):
        hit = lib.db.execute(query + " ORDER BY s.name LIMIT 1", (sno, group)).fetchone()
        if hit:
            return hit[0]
    return None


def has_graph(lib):
    return lib.db.execute("SELECT count(*) FROM refs").fetchone()[0] > 0


def details(lib, sno, limit=60):
    """A file, the files it uses and the files that use it, each [(group, name, sno, field)]."""
    row = lib.db.execute("SELECT sno, group_name, name, size FROM snos WHERE sno = ?", (sno,)).fetchone()
    if row is None:
        raise KeyError(f"no SNO {sno}")
    uses = lib.db.execute(
        "SELECT s.group_name, s.name, r.dst, r.field FROM refs r JOIN snos s ON s.sno = r.dst "
        "WHERE r.src = ? ORDER BY s.group_name, s.name LIMIT ?", (sno, limit)).fetchall()
    used_by = lib.db.execute(
        "SELECT s.group_name, s.name, r.src, r.field FROM refs r JOIN snos s ON s.sno = r.src "
        "WHERE r.dst = ? ORDER BY s.group_name, s.name LIMIT ?", (sno, limit)).fetchall()
    return {"sno": row[0], "group": row[1], "name": row[2], "size": row[3],
            "shelf": shelves.shelf_of_group(row[1]), "uses": uses, "used_by": used_by,
            "graph": has_graph(lib)}

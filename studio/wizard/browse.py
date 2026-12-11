"""The library browser's questions, for the Blender add-on and the command line alike.

entries() lists a shelf's stock files, details() one file with what it uses and what uses it
(the index's reference graph, from `library.py refs`; empty until that has been run).
"""
from . import shelves


def entries(lib, shelf_key=None, text="", limit=200):
    """[{sno, group_name, name}] of a shelf's groups (every group without one), by name."""
    groups = shelves.shelf(shelf_key).groups if shelf_key else None
    query = "SELECT sno, group_name, name FROM snos WHERE name LIKE ?"
    args = [f"%{text}%"]
    if groups:
        query += f" AND group_name IN ({', '.join('?' * len(groups))})"
        args += list(groups)
    query += " ORDER BY name COLLATE NOCASE LIMIT ?"
    args.append(limit)
    return [{"sno": s, "group_name": g, "name": n} for s, g, n in lib.db.execute(query, args)]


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

"""Stock files from the user's library, and new files written through the type tables.

Every writer reads its starting files here and writes its new ones with sno_json, then reads
each one back and compares, so a file that would not load the way it was meant is refused
before it reaches an overlay.

A PS4 library's data files have the Switch's definitions with another header, so they serve
both builds; its models are converted to the Switch's layout with NSD3Recomp's ps4pack, as the
PS4 pack is. A Switch library's files are used as they are.
"""
import base64
import copy
import json
import struct

import game_copy
import platform_layout
import sno_json

HEADER = 16
# Rows of the GameBalance tables a wizard picks from, as if each were a group of files: a
# reference is {"group": "GameBalance/Items", "sno": <the GameBalance file>, "name": <row>}.
ROWS = {"GameBalance/Items": ("tItemTable", "ptItems"),
        "GameBalance/ItemTypes": ("tItemTypeTable", "ptItems"),
        "GameBalance/Affixes": ("tAffixTable", "ptAffixes")}
GROUP_NUMBER = {name: g for g, (name, _) in game_copy.GROUPS.items()}


def extension(group):
    return game_copy.GROUPS[GROUP_NUMBER[group]][1].lstrip(".")


class GameData:
    """A library (library_index.Library) and its type tables (sno_types.Types)."""

    def __init__(self, library, types):
        self.lib, self.types = library, types
        self._ps4_types = None
        self._rows = None

    @property
    def platform(self):
        return self.lib.platform

    # Finding files.
    def entry(self, group, key):
        return self.lib.find(key, group)

    def ref(self, group, key):
        if group in ROWS:
            return self.row_ref(group, key)
        e = self.entry(group, key)
        return {"group": e["group_name"], "sno": e["sno"], "name": e["name"]}

    def choices(self, group):
        """[(name, sno)] a wizard's field of `group` can pick from, by name."""
        if group in ROWS:
            return sorted(((r["name"], r["sno"]) for r in self.rows(group)), key=lambda x: x[0].lower())
        return sorted(((r["name"], r["sno"]) for r in self.lib.group(group)), key=lambda x: x[0].lower())

    # GameBalance rows.
    def rows(self, table):
        """[{"name", "sno", "file"}] of every row of a ROWS table in the library's GameBalance
        files. Made once (about two seconds) and kept beside the library's index."""
        if self._rows is None:
            from pathlib import Path
            cache = Path(self.lib.folder) / "gamebalance_rows.json"
            stamp = self.lib.meta.get("built", "")
            try:
                doc = json.loads(cache.read_text())
                if doc.get("built") != stamp or set(doc.get("tables", {})) != set(ROWS):
                    raise ValueError
                self._rows = doc["tables"]
            except (OSError, ValueError, KeyError):
                self._rows = self._index_rows()
                try:
                    import library_index
                    library_index.outside_git(cache.parent)
                    cache.write_text(json.dumps({"built": stamp, "tables": self._rows}))
                except (OSError, ValueError):
                    pass
        return self._rows[table]

    def _index_rows(self):
        out = {t: [] for t in ROWS}
        for f in self.lib.group("GameBalance"):
            data = self.doc("GameBalance", f["sno"])["data"]
            for table, (field, column) in ROWS.items():
                for r in (data.get(field) or {}).get(column) or []:
                    out[table].append({"name": row_name(r), "sno": f["sno"], "file": f["name"]})
        return out

    def row_ref(self, table, key):
        """A reference to a row by its name (or "file/name")."""
        name = str(key)
        hits = [r for r in self.rows(table) if r["name"].lower() == name.lower()]
        if len(hits) > 1:
            hits = [r for r in hits if r["name"] == name] or hits
        if not hits:
            raise KeyError(f"no {table.split('/')[1][:-1].lower()} named {name}")
        return {"group": table, "sno": hits[0]["sno"], "name": hits[0]["name"]}

    def row(self, ref):
        """(the GameBalance file's tree, a copy of the row) for a row reference."""
        field, column = ROWS[ref["group"]]
        doc = self.doc("GameBalance", ref["sno"])
        for r in doc["data"][field][column]:
            if row_name(r) == ref["name"]:
                return doc, copy.deepcopy(r)
        raise KeyError(f"no row {ref['name']} in GameBalance {ref['sno']}")

    def has_id(self, group, sno):
        if group in ROWS:
            group = "GameBalance"
        return self.lib.db.execute("SELECT 1 FROM snos WHERE grp = ? AND sno = ?",
                                   (GROUP_NUMBER[group], sno)).fetchone() is not None

    def has_any_id(self, sno):
        return self.lib.db.execute("SELECT 1 FROM snos WHERE sno = ?", (sno,)).fetchone() is not None

    def has_name(self, group, name):
        return self.lib.db.execute("SELECT 1 FROM snos WHERE grp = ? AND name = ? COLLATE NOCASE",
                                   (GROUP_NUMBER[group], name)).fetchone() is not None

    def stock_exists(self, group, sno):
        return self.has_id(group, sno)

    def search(self, text, groups=None, limit=200):
        rows = self.lib.search(text, limit * 4 if groups else limit)
        if groups:
            rows = [r for r in rows if r["group_name"] in groups]
        return rows[:limit]

    # Reading.
    def read(self, group, key):
        """A stock file's bytes, in the type tables' (the Switch's) layout."""
        e = self.entry(group, key)
        data = self.lib.read(e)
        if group == "Appearance" and self.platform == "ps4":
            data = self._ps4pack().convert_model(data, self._ps4_tables(), data[:HEADER])
        elif group != "Appearance":
            data, _ = platform_layout.to_common(group, data, str(self.types.path))
        return data

    def doc(self, group, key):
        """A stock file as sno_json's tree."""
        return sno_json.read(self.types, self.read(group, key), self.types.root(group))

    def _ps4pack(self):
        import recomp_tools
        recomp_tools.use("ps4")
        import ps4pack
        return ps4pack

    def _ps4_tables(self):
        if self._ps4_types is None:
            self._ps4_types = self._ps4pack().load_types(str(self.types.path))
        return self._ps4_types

    # Writing.
    def write(self, group, doc, sno):
        """A new file from a tree, numbered `sno`, checked by reading it back."""
        return write_checked(self.types, group, doc, sno)


def row_name(row):
    """A GameBalance row's name (tHeader_szName, a fixed character field)."""
    raw = row["tHeader_szName"]
    data = base64.b64decode(raw["b64"]) if isinstance(raw, dict) else str(raw).encode()
    return data.split(b"\0")[0].decode("utf-8", "replace")


def name_field(name, size=256):
    """tHeader_szName for a new row (the field holds `size` bytes)."""
    data = name.encode("utf-8")
    if len(data) >= size:
        raise ValueError(f"{name}: a row name has at most {size - 1} bytes")
    return {"b64": base64.b64encode(data + b"\0").decode()}


def gbid(name):
    """A GameBalance row's ID: the game's string hash of its lower-cased name (StringToGBID)."""
    h = 0
    for c in name.lower().encode("utf-8"):
        h = (h * 33 + (c - 256 if c > 127 else c)) & 0xFFFFFFFF
    return h - (1 << 32) if h >= 1 << 31 else h


def set_id(data, sno):
    """A definition's own number sits first in it, right after the 16-byte header."""
    out = bytearray(data)
    struct.pack_into("<I", out, HEADER, sno)
    return bytes(out)


def write_checked(types, group, doc, sno):
    data = set_id(sno_json.write(types, doc), sno)
    back = sno_json.read(types, data, types.root(group))
    again = set_id(sno_json.write(types, back), sno)
    if again != data or not same(_without_id(back), _without_id(doc)):
        raise ValueError(f"the new {group} file does not read back as written")
    return data


def _f32(v):
    return struct.unpack("<f", struct.pack("<f", v))[0]


def same(a, b):
    """Equal as the file stores them: numbers compared at 32-bit float precision."""
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    if isinstance(a, float) or isinstance(b, float):
        if isinstance(a, bool) or isinstance(b, bool) or not isinstance(a, (int, float)) \
                or not isinstance(b, (int, float)):
            return False
        return a == b or _f32(a) == _f32(b)
    return a == b


def _without_id(doc):
    """A tree with its definition number left out, for comparing a copy with its source."""
    d = dict(doc["data"])
    # The number is the first four bytes, which the tree keeps as padding; a run of them starts
    # past a zero byte (900096 is 00 bc 0d 00: a run at 0x1).
    pad = {k: v for k, v in (d.get("_pad") or {}).items() if int(k, 16) >= 4}
    d["_pad"] = pad
    if not pad:
        d.pop("_pad")
    return {"root": doc["root"], "data": d}

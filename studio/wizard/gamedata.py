"""Stock files from the user's library, and new files written through the type tables.

Every writer reads its starting files here and writes its new ones with sno_json, then reads
each one back and compares, so a file that would not load the way it was meant is refused
before it reaches an overlay.

A PS4 library's data files have the Switch's definitions with another header, so they serve
both builds; its models are converted to the Switch's layout with NSD3Recomp's ps4pack, as the
PS4 pack is. A Switch library's files are used as they are.
"""
import struct

import game_copy
import platform_layout
import sno_json

HEADER = 16
GROUP_NUMBER = {name: g for g, (name, _) in game_copy.GROUPS.items()}


def extension(group):
    return game_copy.GROUPS[GROUP_NUMBER[group]][1].lstrip(".")


class GameData:
    """A library (library_index.Library) and its type tables (sno_types.Types)."""

    def __init__(self, library, types):
        self.lib, self.types = library, types
        self._ps4_types = None

    @property
    def platform(self):
        return self.lib.platform

    # Finding files.
    def entry(self, group, key):
        return self.lib.find(key, group)

    def ref(self, group, key):
        e = self.entry(group, key)
        return {"group": e["group_name"], "sno": e["sno"], "name": e["name"]}

    def has_id(self, group, sno):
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
    pad = dict(d.get("_pad", {}))
    pad.pop("0x0", None)
    d["_pad"] = pad
    if not pad:
        d.pop("_pad")
    return {"root": doc["root"], "data": d}

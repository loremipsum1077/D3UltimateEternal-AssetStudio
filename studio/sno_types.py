"""The game's own type tables, with field names from the decomp.

Every data file the game loads is a 16-byte header and then one structure, laid out the way
the game's type descriptors say (each SNO group has a root type: Actor, Appearance, Power...).
The descriptors are not in this repository: a Loose Files build of NSD3Recomp writes them from
the running game (D3_DUMP_TYPES=types277.json), so they always match the player's game.

The release binary keeps no field names. When NSDiablo3Decomp is checked out next to this
repository (or D3_DECOMP_DIR names it), each field gets the member name the decomp gives it
(offsetof(ActorDefinition, snoAppearance) -> "snoAppearance"); without it fields are named by
their offset ("_0x14").
"""
import json
import os
import re
from pathlib import Path

# Basic types: struct format and size.
BASIC = {
    "DT_INT": ("<i", 4), "DT_UINT": ("<I", 4), "DT_FLOAT": ("<f", 4), "DT_SNO": ("<i", 4),
    "DT_GBID": ("<i", 4), "DT_SNO_GROUP": ("<i", 4), "DT_SNONAME_HANDLE": ("<i", 4),
    "DT_WORD": ("<H", 2), "DT_BYTE": ("<B", 1), "DT_INT64": ("<q", 8), "DT_ENUM": ("<i", 4),
    "DT_FLAG": ("<i", 4), "DT_TIME": ("<i", 4), "DT_ANGLE": ("<f", 4), "DT_PERCENT": ("<f", 4),
    # A float, whatever the name says (TypeExtensions.cpp reads and writes it as one).
    "DT_HIGHPRECISIONPERCENT": ("<f", 4), "DT_DATAID": ("<i", 4), "DT_STARTLOC_NAME": ("<i", 4),
    "DT_ACTOR_GROUP": ("<i", 4), "DT_ACTOR_ATTRIBUTE": ("<i", 4), "DT_ANIM_TAG": ("<i", 4),
    "DT_VELOCITY": ("<f", 4), "DT_ACCEL": ("<f", 4), "DT_ANGULARVELOCITY": ("<f", 4),
    "DT_ANGULARACCEL": ("<f", 4), "DT_MASS": ("<f", 4), "DT_IMPULSE": ("<f", 4),
    "DT_TRANSLATEABLE": ("<i", 4), "DT_ATTRIBUTEPARAM": ("<i", 4),
    "DT_VECTOR3D": ("<3f", 12), "DT_VECTOR2D": ("<2f", 8), "DT_IVECTOR2D": ("<2i", 8),
    "DT_VECTOR4D": ("<4f", 16), "DT_RGBACOLOR": ("<4B", 4), "DT_RGBACOLORVALUE": ("<4f", 16),
}
# Fields that hold an SNO id (a reference to another file).
SNO_TYPES = {"DT_SNO", "DT_SNONAME_HANDLE"}
# Fields kept as a pointer slot in the structure and their bytes later in the file.
POINTER_TYPES = {"DT_VARIABLEARRAY", "DT_TAGMAP", "DT_CSTRING", "DT_FORMULA"}

# Field flag bits (TypeDescriptorField.h).
TDF_XPTR64 = 1 << 5
TDF_XPTR128 = 1 << 15
TDF_DISABLE_DATA_MERGE = 1 << 18


def default_types_path():
    """D3_TYPES, if set."""
    path = os.environ.get("D3_TYPES")
    return Path(path) if path else None


class Types:
    """The type tables, each type keyed by its descriptor ("Actor@0x10399a388"): a few names
    are used by two types (QuestRange is the group's file and also one range in it), so fields
    point at their type and element type by descriptor, as the game's do.

    types[key] = {"name", "version", "size", "fields": [...]}; fields keep the dump's keys
    (type, offset, flags, aux, ser, count), gain "name" and, for structures, "ref" and
    "aux_ref" (the keys of their type and element type)."""

    def __init__(self, path, decomp=None):
        raw = json.loads(Path(path).read_text())
        self.path = Path(path)
        self.types = {}
        self.by_name = {}
        address = {}
        for key, value in raw.items():
            fields = value["fields"]
            entry = {"key": key, "name": value["name"], "version": value["version"],
                     "size": fields[-1]["offset"],
                     "fields": [dict(f) for f in fields if f["type"] != "DT_NULL"]}
            self.types[key] = entry
            self.by_name.setdefault(value["name"], []).append(entry)
            if "@" in key:
                address[int(key.rsplit("@", 1)[1], 16)] = key
        for entry in self.types.values():
            for f in entry["fields"]:
                r = f.get("raw") or []
                if len(r) > 15:
                    f["ref"] = address.get(r[2] | (r[3] << 32))
                    f["aux_ref"] = address.get(r[14] | (r[15] << 32))
                f.pop("raw", None)
        # SerializeData fields no pointer field uses describe a block of their own (a model's
        # vertex data, a shader's console program): kept whole.
        for entry in self.types.values():
            used = {f["offset"] + f["ser"] for f in entry["fields"] if f["type"] in POINTER_TYPES}
            for f in entry["fields"]:
                if f["type"] == "SerializeData":
                    f["blob"] = f["offset"] not in used
        # A name alone (tests, hand-written tables) means the only type of that name.
        for name, entries in self.by_name.items():
            self.types.setdefault(name, entries[0])
        names = decomp_field_names(decomp) if decomp is not False else {}
        self.named = bool(names)
        for name, entries in self.by_name.items():
            for entry in entries:
                members = None
                for candidate in names.get(name, ()):
                    if len(candidate) == len(entry["fields"]):
                        members = candidate
                        break
                used = set()
                for i, field in enumerate(entry["fields"]):
                    label = members[i] if members else ""
                    label = re.sub(r"[^A-Za-z0-9_]+", "_", label).strip("_")
                    if not label or label in used:
                        label = f"{label}_0x{field['offset']:x}" if label else f"_0x{field['offset']:x}"
                    used.add(label)
                    field["name"] = label

    def get(self, key):
        if key not in self.types:
            raise KeyError(f"type {key} is not in the type tables")
        return self.types[key]

    def size(self, key):
        if key in BASIC:
            return BASIC[key][1]
        return self.get(key)["size"]

    @staticmethod
    def field_type(f):
        """The key of a field's own type (a structure's descriptor, or a DT_ name)."""
        return f.get("ref") or f["type"]

    @staticmethod
    def element_type(f):
        """The key of an array field's element type."""
        return f.get("aux_ref") or f["aux"]

    def root(self, group_name):
        """The key of an SNO group's file type: the group's descriptor. Where two types share
        the name, the file's is the larger (Material and its colour block, QuestRange and one
        range, Monster and its spawn entry)."""
        entries = self.by_name.get(group_name)
        if not entries:
            raise KeyError(f"no root type for {group_name}")
        return max(entries, key=lambda e: e["size"])["key"]


DECOMP_NEEDED = ("the wizards need the field names from NSDiablo3Decomp: clone "
                 "https://github.com/loremipsum1077/NSDiablo3Decomp next to NSD3Recomp, or set "
                 "D3_DECOMP_DIR to its folder")


def find_decomp():
    """The NSDiablo3Decomp folder: D3_DECOMP_DIR, else a folder of that name beside this
    repository or beside NSD3Recomp (D3_RECOMP_DIR), else None."""
    here = Path(__file__).resolve().parents[1]
    recomp = os.environ.get("D3_RECOMP_DIR")
    for candidate in (os.environ.get("D3_DECOMP_DIR"), here.parent / "NSDiablo3Decomp",
                      Path(recomp).resolve().parent / "NSDiablo3Decomp" if recomp else None):
        if candidate and (Path(candidate) / "src" / "X").is_dir():
            return Path(candidate)
    return None


# A field array ends at its "};", on a line of its own or (GameBalance's) on the last line of fields.
_FIELDS_ARRAY = re.compile(r"TypeDescriptorField\s+(\w+)\s*\[\s*\d*\s*\]\s*=\s*\{(.*?)\}\s*;", re.S)
_DESCRIPTOR = re.compile(r"ComplexTypeDescriptor\s+\w+\(\s*\"([^\"]+)\"\s*,\s*[^,]+,\s*(\w+)\s*,")
_ENTRY = re.compile(r"\b\w*TypeDescriptorField\s*\(")
_OFFSETOF = re.compile(r"offsetof\(\s*[\w:<>]+\s*,\s*([^)]+?)\s*\)")


def parse_field_names(text):
    """{descriptor name: [[member names], ...]} from one decomp source file's text."""
    arrays = {}
    for m in _FIELDS_ARRAY.finditer(text):
        body = m.group(2)
        starts = [e.start() for e in _ENTRY.finditer(body)]
        members = []
        for a, b in zip(starts, starts[1:] + [len(body)]):
            entry = body[a:b]
            if re.match(r"TypeDescriptorField\s*\(\s*NULL\s*,\s*DT_NULL", entry):
                break
            off = _OFFSETOF.search(entry)
            members.append(off.group(1).replace(" ", "") if off else "")
        arrays[m.group(1)] = members
    out = {}
    for m in _DESCRIPTOR.finditer(text):
        if m.group(2) in arrays:
            out.setdefault(m.group(1), []).append(arrays[m.group(2)])
    return out


_NAME_CACHE = {}


def decomp_field_names(decomp=None):
    """{descriptor name: [[member names], ...]} from every source file of the decomp."""
    root = Path(decomp) if decomp else find_decomp()
    if root is None:
        return {}
    if root in _NAME_CACHE:
        return _NAME_CACHE[root]
    out = {}
    for path in sorted((root / "src").rglob("*.cpp")):
        try:
            text = path.read_text(errors="replace")
        except OSError:
            continue
        if "ComplexTypeDescriptor" not in text:
            continue
        for name, lists in parse_field_names(text).items():
            out.setdefault(name, []).extend(lists)
    _NAME_CACHE[root] = out
    return out

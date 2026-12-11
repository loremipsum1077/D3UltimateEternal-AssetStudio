"""Checks every shelf shares: names, ID blocks, collisions, sizes and field values.

Field values are checked against the game's own type tables (sno_types.Types): a field the
tables call DT_INT must fit 32 bits, DT_FLOAT must be finite, DT_SNO is -1 or a file number,
and an enum the decompilation lists (MF_ monster families, MT_ monster types) must be one of
its values. With the decompilation checked out beside NSD3Recomp, the lists are its own.
"""
import math
import re
from pathlib import Path

from .model import Issue

# New asset IDs: a block above every stock file's (the game's highest is under 500000).
ID_MIN, ID_MAX = 900000, 999999
MAX_BONES = 34            # one Appearance's authored skeleton (actor_rig.Rig)
TEXTURE_SIZES = (32, 64, 128, 256, 512)
NAME_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,31}")

# Enum values the decompilation names, for when it is not checked out.
BUILTIN_ENUMS = {
    "MF_": {"MF_NONE": 0, "MF_FALLEN": 1, "MF_GOATMEN": 2, "MF_ROGUE": 3, "MF_SKELETON": 4,
            "MF_ZOMBIE": 5, "MF_SPIDER": 6, "MF_TRIUNE": 7, "MF_WOODWRAITH": 8, "MF_HUMAN": 9,
            "MF_ANIMAL": 10, "MF_TREASURE_GOBLIN": 11, "MF_CRAZED_ANGEL": 12},
    "MT_": {"MT_UNDEAD": 0, "MT_DEMON": 1, "MT_BEAST": 2, "MT_HUMAN": 3, "MT_BREAKABLE": 4,
            "MT_SCENERY": 5, "MT_ALLY": 6, "MT_TEAM": 7, "MT_HELPER": 8, "MT_CORRUPTED_ANGEL": 9,
            "MT_PANDEMONIUM": 10, "MT_ADRIA": 11, "MT_BLOOD_GOLEM": 12},
}
_ENUM_LINE = re.compile(r'\{\s*1\s*,\s*\(char \*\)"([A-Z][A-Z0-9_]*)"\s*,\s*(-?\d+)\s*,')
_ENUMS = {}


def decomp_enum(prefix, decomp=None):
    """{name: value} of the enum whose names start with `prefix`, skipping INVALID ones."""
    key = (prefix, str(decomp))
    if key not in _ENUMS:
        import sno_types
        root = Path(decomp) if decomp else sno_types.find_decomp()
        found = {}
        table = root / "src/X/Common/generated-game-data/lua_tables.inc" if root else None
        if table and table.is_file():
            for m in _ENUM_LINE.finditer(table.read_text(errors="replace")):
                if m.group(1).startswith(prefix) and not m.group(1).endswith("_INVALID"):
                    found[m.group(1)] = int(m.group(2))
        _ENUMS[key] = found or dict(BUILTIN_ENUMS.get(prefix, {}))
    return _ENUMS[key]


def enum_choices(prefix):
    """(value, label) pairs for a choice field: MF_SKELETON -> ("4", "Skeleton")."""
    return tuple((str(v), k[len(prefix):].replace("_", " ").title())
                 for k, v in sorted(decomp_enum(prefix).items(), key=lambda kv: kv[1]))


def asset_name(value):
    if not isinstance(value, str) or not NAME_RE.fullmatch(value):
        return "use 1 to 32 letters, digits or underscores, starting with a letter"
    return None


def display_name(value):
    if not isinstance(value, str) or not value.strip():
        return "give it a name players will see"
    if len(value) > 64 or any(ord(c) < 32 for c in value):
        return "at most 64 characters, on one line"
    return None


def id_block(first, count):
    if type(first) is not int or not ID_MIN <= first <= ID_MAX - count + 1:
        return f"use {ID_MIN} to {ID_MAX - count + 1}: this asset takes {count} IDs from it"
    return None


def collisions(entries, known):
    """Issues for each new (group name, sno, name) that a stock or staged file already has.
    `known` answers has_id(group, sno) and has_name(group, name)."""
    issues = []
    for group, sno, name in entries:
        if known.has_id(group, sno):
            issues.append(Issue(f"{group} {sno} is already a file of the game or the pack"))
        if name and known.has_name(group, name):
            issues.append(Issue(f"{group} {name} is already a file of the game or the pack"))
    return issues


def bone_count(n, limit=MAX_BONES):
    if not 1 <= n <= limit:
        return f"the rig has {n} bones; the studio writes 1 to {limit}"
    return None


def texture_size(width, height, square=True, smallest=None, largest=None):
    """Why a picture cannot be a texture, or None. square: the monster atlas's sizes; else any
    power of two from `smallest` to `largest` on each side (texture_writer's)."""
    if square:
        if width != height or width not in TEXTURE_SIZES:
            return "use a square image of " + ", ".join(map(str, TEXTURE_SIZES)) + " pixels"
        return None
    for side in (width, height):
        if side < smallest or side > largest or side & (side - 1):
            return f"use {smallest} to {largest} pixels a side, each a power of two (not {width}x{height})"
    return None


def clip(frames, fps, contact=None):
    if not 2 <= frames < 256:
        return f"a clip has 2 to 255 frames, not {frames}"
    if not 1 <= fps <= 60:
        return "use a whole frame rate of 1 to 60"
    if contact is not None and not 1 < contact < frames:
        return f"the contact frame must fall inside the clip (2 to {frames - 1})"
    return None


# Limits of the type tables' basic types.
_INT = (-2**31, 2**31 - 1)
_RANGES = {"DT_INT": _INT, "DT_ENUM": _INT, "DT_FLAG": _INT, "DT_GBID": _INT, "DT_TIME": _INT,
           "DT_UINT": (0, 2**32 - 1), "DT_WORD": (0, 2**16 - 1), "DT_BYTE": (0, 255),
           "DT_SNO": (-1, 2**31 - 1), "DT_SNONAME_HANDLE": (-1, 2**31 - 1)}
_FLOATS = {"DT_FLOAT", "DT_PERCENT", "DT_ANGLE", "DT_VELOCITY", "DT_ACCEL", "DT_MASS",
           "DT_IMPULSE", "DT_HIGHPRECISIONPERCENT"}


def field_type(types, root, name):
    """The type-table type of `root`'s field `name` (a decomp member name)."""
    for f in types.get(types.root(root) if "@" not in root else root)["fields"]:
        if f["name"] == name:
            return f["type"]
    raise KeyError(f"{root} has no field {name}")


def field_value(types, root, name, value, enum=None):
    """An issue message if `value` cannot go into `root`.`name`, else None."""
    kind = field_type(types, root, name)
    values = value if isinstance(value, list) else [value]
    for v in values:
        if kind in _FLOATS:
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                return f"{name} is a {kind[3:].lower()}: a finite number"
            if kind == "DT_FLOAT" and abs(v) > 3.4e38:
                return f"{name} does not fit a 32-bit float"
        elif kind in _RANGES:
            lo, hi = _RANGES[kind]
            if type(v) is not int or not lo <= v <= hi:
                return f"{name} is a {kind[3:].lower()}: a whole number from {lo} to {hi}"
            if enum and v not in decomp_enum(enum).values():
                return f"{name}: {v} is not one of the game's {enum} values"
    return None


def translations(value):
    """Why a "frFR=Nom; deDE=Name" list of a name's other languages is wrong, or None."""
    import names
    try:
        names.parse_translations(value)
    except ValueError as err:
        return str(err)
    return None


def other_languages(key="other_languages", of="display_name"):
    """The optional field every shelf with a new name shares: the name in other languages.
    A language left out shows the name as typed."""
    from .model import Field
    return Field(key, "In other languages", "text", default="", required=False,
                 check=lambda v, vals, ctx: translations(v),
                 help="Optional, like frFR=Nom; deDE=Name. Every other language shows the "
                      "name as typed")


def first_id(count, default=910400, key="first_id", label="First asset ID"):
    """The field every shelf that adds files shares: the first of the `count` IDs its project
    takes. Its default is the ID registry's next free block, and it is checked against every
    other project the registry knows."""
    from .model import Field

    def check(value, values, ctx):
        return id_block(value, count) or (ctx.id_issue(value, count) if ctx is not None and
                                          hasattr(ctx, "id_issue") else None)

    return Field(key, label, "int",
                 default=lambda ctx, v: ctx.next_id(count, default) if ctx is not None and
                 hasattr(ctx, "next_id") else default,
                 minimum=ID_MIN, maximum=ID_MAX - count + 1, check=check,
                 help=f"This asset takes {count} IDs from here; the default is the next block "
                      f"no other project of yours has")

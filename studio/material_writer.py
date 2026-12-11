"""Material templates: a stock look's materials, kept, with some of their maps swapped.

The shared writer for any shelf that gives a stock body new textures (a reskin, an item's
ground model). Nothing about the shader changes: the stock material is the template, and only
its texture slots point at new Textures files.

An Appearance holds, for each of its meshes' materials (by hash), one entry per look (0xF8
bytes): an UberMaterial whose MaterialTextureEntry list (slot, ..., texture SNO at 0x18) binds
textures, and a master Material (SNO at 0x80, or -1). A look with a master takes its maps from
the master's own list, except a few slots the look keeps (materials.MASTER_LOCAL_SLOTS). So
a map is swapped where the look takes it from:

    the look's own list       the Appearance copy's entry changes
    the master Material       the master is copied under a new ID with the entry changed, and
                              the look points at the copy (the stock master is untouched)

Slots (ShaderTex in the decompilation): diffuse 1, bump (normal) 3, gloss 5, glow 6.
"""
import struct

import animation as ani
from materials import MASTER_LOCAL_SLOTS, array

HEADER = 0x10
SLOTS = {"diffuse": 1, "bump": 3, "gloss": 5, "glow": 6}
LOOKS = HEADER + 0x168          # AppearanceDefinition: look count, then the material list
MATERIALS = HEADER + 0x170
LOOK_SIZE = 0xF8
MATERIAL_ENTRY = 0x18
UBER_TEXTURES = 0x18 + 0x4C     # a look's UberMaterial.serMatTexList, from the look
MASTER = 0x80
MASTER_TEXTURES = HEADER + 0x20 + 0x4C   # MaterialDefinition.tUberMaterial.serMatTexList
TEXTURE_ENTRY = 0x20


class MaterialError(ValueError):
    pass


def _entries(data, at):
    """Where each MaterialTextureEntry of the list whose SerializeData is at `at` lies."""
    return list(array(data, at, TEXTURE_ENTRY))


def look_count(app):
    return struct.unpack_from("<I", app, LOOKS)[0]


def looks(app):
    """[{material, look, master, slots: {slot: sno}, own: {slot: sno}}] of an Appearance:
    every material's every look, its master and the maps it uses (own: in its own list)."""
    count, materials = struct.unpack_from("<2I", app, LOOKS)
    out = []
    for m in array(app, MATERIALS, MATERIAL_ENTRY):
        material = ani.uint(app, m)
        for i, p in enumerate(array(app, m + 8, LOOK_SIZE)):
            own = {ani.uint(app, e): struct.unpack_from("<i", app, e + 0x18)[0]
                   for e in _entries(app, p + UBER_TEXTURES)}
            master = struct.unpack_from("<i", app, p + MASTER)[0]
            out.append({"material": material, "look": i, "master": master, "at": p,
                        "own": {k: v for k, v in own.items() if v >= 0}})
    if out and max(o["look"] for o in out) + 1 != count:
        raise MaterialError("the Appearance's looks do not match its look count")
    return out


def master_slots(material):
    """{slot: sno} of a Material file's own list."""
    return {ani.uint(material, e): struct.unpack_from("<i", material, e + 0x18)[0]
            for e in _entries(material, MASTER_TEXTURES)}


def resolved(app, entry, read_master):
    """{slot: sno} a look entry draws with: its master's maps, then the slots it keeps."""
    if entry["master"] < 0:
        return dict(entry["own"])
    out = {k: v for k, v in master_slots(read_master(entry["master"])).items() if v >= 0}
    out.update({k: v for k, v in entry["own"].items() if k in MASTER_LOCAL_SLOTS})
    return out


def _replace(data, at, textures, slots=None):
    """Points every entry of the list at `at` that binds one of `textures` ({stock SNO: new
    SNO}) at the new one (only entries of `slots`, when given); returns how many changed."""
    n = 0
    for e in _entries(data, at):
        slot, sno = ani.uint(data, e), struct.unpack_from("<i", data, e + 0x18)[0]
        if sno in textures and (slots is None or slot in slots):
            struct.pack_into("<i", data, e + 0x18, textures[sno])
            n += 1
    return n


def textures_of(app, look, read_master):
    """{stock texture SNO: [slots]} that look `look` draws with, every material."""
    out = {}
    for entry in looks(app):
        if entry["look"] == look:
            for slot, sno in resolved(app, entry, read_master).items():
                out.setdefault(sno, set()).add(slot)
    return {k: sorted(v) for k, v in out.items()}


def replace(app, textures, read_master, new_master_id, look=None):
    """Returns (Appearance bytes, {new master id: Material bytes}) with every map of look
    `look` (every look when None) that is one of `textures` ({stock texture SNO: new SNO})
    pointing at the new texture instead: a reskin keeps each stock map's place and swaps the
    picture. Where the map comes from a master Material, the master is copied under the ID
    new_master_id(stock master) gives (once per master) and the look points at the copy.
    read_master(sno) gives a stock Material's bytes."""
    out = bytearray(app)
    masters, copies, swapped = {}, {}, 0
    for entry in looks(app):
        if look is not None and entry["look"] != look:
            continue
        p = entry["at"]
        if entry["master"] < 0:
            swapped += _replace(out, p + UBER_TEXTURES, textures)
            continue
        swapped += _replace(out, p + UBER_TEXTURES, textures, MASTER_LOCAL_SLOTS)
        stock = entry["master"]
        if stock not in masters:
            data = bytearray(read_master(stock))
            if ani.uint(data, 0) != 0xDEADBEEF or ani.uint(data, HEADER) != stock:
                raise MaterialError(f"Material {stock} has the wrong header")
            masters[stock] = None
            if any(sno in textures for sno in master_slots(data).values()):
                mid = new_master_id(stock)
                struct.pack_into("<I", data, HEADER, mid)
                _replace(data, MASTER_TEXTURES, textures)
                masters[stock], copies[mid] = mid, bytes(data)
        if masters[stock] is not None:
            struct.pack_into("<i", out, p + MASTER, masters[stock])
            swapped += 1
    if not swapped:
        raise MaterialError("the look draws with none of those textures")
    return bytes(out), copies


def set_id(app, sno):
    out = bytearray(app)
    struct.pack_into("<I", out, HEADER, sno)
    return bytes(out)

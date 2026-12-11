"""Files whose layout on one platform differs from the 2.7.7 type tables.

The type tables come from the Switch build. The PS4's Particle files (version 192) lack the
16-byte quad block the Switch's (213) carry at 0x290; NSD3Recomp's ps4pack inserts it, and
moves every later offset, to give the Switch's layout. The studio reads such a file in the
Switch's layout and, when writing it back, takes the 16 bytes out again.
"""
import struct

import recomp_tools

PARTICLE_PS4 = 192
_TYPES = {}


def _ps4pack():
    recomp_tools.use("ps4")
    import ps4pack
    return ps4pack


def _types(path):
    if path not in _TYPES:
        _TYPES[path] = _ps4pack().load_types(path)
    return _TYPES[path]


def to_common(group, data, types_path):
    """(data in the type tables' layout, the conversion to undo or None)."""
    if group == "Particle" and struct.unpack_from("<I", data, 4)[0] == PARTICLE_PS4:
        p = _ps4pack()
        return p.convert_particle(data, _types(types_path), data[:16]), "ps4-particle"
    return data, None


def from_common(data, conversion, types_path):
    """Undo to_common's conversion."""
    if conversion is None:
        return data
    if conversion != "ps4-particle":
        raise ValueError(f"unknown layout conversion {conversion}")
    p = _ps4pack()
    at = 16 + p.PARTICLE_QUADS
    if any(data[at:at + 16]):
        raise ValueError("the PS4's Particle layout has no room for quads; clear them first")
    d = bytearray(data)
    start = p.PARTICLE_PS4_SIZE + 16
    # The same arrays ps4pack.shift_offsets moved, found before any is changed.
    for pos in _array_offsets(data, _types(types_path), "Particle", 0, set()):
        off = struct.unpack_from("<I", d, pos)[0]
        if off >= start:
            struct.pack_into("<I", d, pos, off - 16)
    del d[at:at + 16]
    return bytes(d)


def _array_offsets(d, types, tname, at, done):
    """Where each variable array's offset sits in the tname struct at d[16 + at], and in
    everything it holds; the walk of ps4pack.shift_offsets."""
    t = types.get(tname)
    if not t or (tname, at) in done:
        return
    done.add((tname, at))
    for f in t["fields"]:
        o = at + f["offset"]
        if f["type"] == "DT_VARIABLEARRAY":
            off, size = struct.unpack_from("<II", d, 16 + o + f["ser"])
            yield 16 + o + f["ser"]
            e = types[f["aux"]]["size"] if f["aux"] in types else 0
            for i in range(size // e if e else 0):
                yield from _array_offsets(d, types, f["aux"], off + i * e, done)
        elif f["type"] == "DT_FIXEDARRAY" and f["aux"] in types:
            for i in range(f["count"]):
                yield from _array_offsets(d, types, f["aux"], o + i * types[f["aux"]]["size"], done)
        elif f["type"] in types:
            yield from _array_offsets(d, types, f["type"], o, done)

"""Any SNO file to JSON and back, through the game's type tables (sno_types.Types).

A file is a 16-byte header, the group's root structure, and then the data its variable
arrays, tag maps, strings and formulas point to. read() turns the file into a JSON tree:

    {"header": "<hex>", "root": "Actor", "data": {...fields...}}

Field values: numbers and lists for basic types, objects for structures, lists for arrays,
strings for character arrays, {"b64": ...} for byte arrays, and tag maps as a list of
{"type", "tag", "value"} entries. Bytes no field describes are kept so nothing is lost:
"_pad" in a structure (its unexplained non-zero bytes, by offset), "_gaps" and "_tail" at the
top for the data area.

write() lays the data area out again the way the game's serializer does
(ComplexTypeDescriptor::ComputeOffsets, FileSerialize): every pointed-to block in field order,
depth first, each aligned to 4, 8 or 16 bytes by its field's flags, and on console data a block
identical to one already written is shared rather than written twice. An unchanged file
written back from its JSON is the same file byte for byte; library.py roundtrip checks that.
"""
import base64
import math
import struct

from sno_types import BASIC, TDF_DISABLE_DATA_MERGE, TDF_XPTR64, TDF_XPTR128

HEADER = 16
BASE = 0x10  # data offsets count from the root structure


class FormatError(ValueError):
    pass


def _alignment(flags):
    return 16 if flags & TDF_XPTR128 else 8 if flags & TDF_XPTR64 else 4


def _float_value(v, fmt):
    if math.isfinite(v):
        return v
    return {"bits": struct.pack(fmt, v).hex()}


def _basic(fmt, data, at):
    v = struct.unpack_from(fmt, data, at)
    if fmt[-1] in "fd":
        v = tuple(_float_value(x, "<" + fmt[-1]) for x in v)
    return v[0] if len(v) == 1 else list(v)


def _pack_basic(fmt, value):
    values = value if isinstance(value, list) else [value]
    out = b""
    one = "<" + fmt[-1]
    for v in values:
        if isinstance(v, dict):
            out += bytes.fromhex(v["bits"])
        else:
            out += struct.pack(one, v)
    return out


class Reader:
    def __init__(self, types, data):
        self.t = types
        self.d = data
        self.covered = bytearray(len(data))
        self.layout = []

    def cover(self, a, n):
        if a < 0 or a + n > len(self.d):
            raise FormatError(f"{n} bytes at {a:#x} run past the end of the file ({len(self.d):#x})")
        self.covered[a:a + n] = b"\1" * n

    def ser(self, at):
        self.cover(at, 8)
        return struct.unpack_from("<2I", self.d, at)

    def block(self, field, slot):
        """The (file position, size) of a pointed-to block, and covers its pointer slot."""
        off, size = struct.unpack_from("<2I", self.d, slot + field["ser"])
        if self.d[slot:slot + 8] == b"\0" * 8:
            self.cover(slot, 8)
        if size and BASE + off + size > len(self.d):
            raise FormatError(f"{field['name']}: {size} bytes at {off:#x} are outside the file")
        if size:
            self.layout.append([off, size])
        return BASE + off, size

    def struct(self, tname, at):
        t = self.t.get(tname)
        out = {}
        for f in t["fields"]:
            v = self.field(f, at + f["offset"])
            if v is not _SKIP:
                out[f["name"]] = v
        pad = {}
        size = t["size"]
        i = 0
        while i < size:
            if not self.covered[at + i] and self.d[at + i]:
                j = i
                while j < size and not self.covered[at + j]:
                    j += 1
                pad[f"{i:#x}"] = self.d[at + i:at + j].rstrip(b"\0").hex()
                i = j
            else:
                i += 1
        if pad:
            out["_pad"] = pad
        self.cover(at, size)
        return out

    def value(self, tname, at):
        if tname in BASIC:
            fmt, size = BASIC[tname]
            self.cover(at, size)
            return _basic(fmt, self.d, at)
        return self.struct(tname, at)

    def array(self, aux, at, size, field):
        if aux in ("DT_NULL", ""):
            self.cover(at, size)
            return {"b64": base64.b64encode(self.d[at:at + size]).decode()}
        es = self.t.size(aux)
        if not es or size % es:
            raise FormatError(f"{field['name']}: {size} bytes is not a whole number of {aux} ({es})")
        if aux == "DT_BYTE":
            self.cover(at, size)
            return {"b64": base64.b64encode(self.d[at:at + size]).decode()}
        if aux in BASIC:
            fmt = BASIC[aux][0]
            n = size // es
            self.cover(at, size)
            per = len(struct.unpack_from(fmt, b"\0" * es))
            flat = struct.unpack_from("<%d%s" % (n * per, fmt[-1]), self.d, at)
            if fmt[-1] in "fd":
                flat = [_float_value(x, "<" + fmt[-1]) for x in flat]
            return list(flat) if per == 1 else [list(flat[i:i + per]) for i in range(0, len(flat), per)]
        return [self.struct(aux, at + i * es) for i in range(size // es)]

    def field(self, f, at):
        t = f["type"]
        if t in BASIC:
            return self.value(t, at)
        if t == "SerializeData":
            off, size = struct.unpack_from("<2I", self.d, at)
            if not size and off:
                return None if f.get("blob") else _SKIP  # an empty block's offset: kept in _pad
            self.cover(at, 8)
            if not f.get("blob"):
                return _SKIP
            if not size:
                return None
            if BASE + off + size > len(self.d):
                raise FormatError(f"{f['name']}: {size} bytes at {off:#x} are outside the file")
            self.layout.append([off, size])
            self.cover(BASE + off, size)
            return {"b64": base64.b64encode(self.d[BASE + off:BASE + off + size]).decode()}
        if t == "DT_CHARARRAY":
            n = f["count"]
            self.cover(at, n)
            raw = self.d[at:at + n]
            text, _, rest = raw.partition(b"\0")
            if rest.strip(b"\0"):
                return {"hex": raw.hex()}
            return text.decode("latin1")
        if t == "DT_FIXEDARRAY":
            aux = self.t.element_type(f)
            es = self.t.size(aux)
            return [self.value(aux, at + i * es) for i in range(f["count"])]
        if t == "DT_VARIABLEARRAY":
            pos, size = self.block(f, at)
            return self.array(self.t.element_type(f), pos, size, f) if size else []
        if t == "DT_CSTRING":
            pos, size = self.block(f, at)
            if not size:
                return None
            self.cover(pos, size)
            raw = self.d[pos:pos + size]
            if raw.endswith(b"\0") and b"\0" not in raw[:-1]:
                return raw[:-1].decode("latin1")
            return {"hex": raw.hex()}
        if t == "DT_FORMULA":
            pos, size = self.block(f, at)
            if not size:     # an empty formula's offset can be anything (a copied row's old one)
                return {"hex": ""}
            self.cover(pos, size)
            return {"hex": self.d[pos:pos + size].hex()}
        if t == "DT_TAGMAP":
            pos, size = self.block(f, at)
            return self.tagmap(pos, size) if size else None
        if t.startswith("DT_"):
            return _SKIP  # kept in _pad (DT_OPTIONAL and the rest of the network-only types)
        return self.struct(self.t.field_type(f), at)

    def tagmap(self, pos, size):
        self.cover(pos, size)
        d = self.d
        end = pos + size
        count = struct.unpack_from("<i", d, pos)[0]
        p = pos + 4
        entries = []
        for _ in range(count):
            kind, tag = struct.unpack_from("<iI", d, p)
            p += 8
            if kind == 4:  # a formula: four zeros, its string's and its code's (offset, size)
                head = struct.unpack_from("<8I", d, p)
                p += 32
                ssize, fsize = head[5], head[7]
                spad = -ssize % 4
                fpad = -fsize % 4
                text = d[p:p + ssize]
                p += ssize + spad
                code = d[p:p + fsize]
                p += fsize + fpad
                entries.append({"type": kind, "tag": tag, "head": list(head),
                                "text": text.hex(), "code": code.hex()})
            else:
                raw = d[p:p + 4]
                p += 4
                value = struct.unpack("<f", raw)[0] if kind == 1 else struct.unpack("<i", raw)[0]
                if kind == 1 and not math.isfinite(value):
                    value = {"bits": raw.hex()}
                entries.append({"type": kind, "tag": tag, "value": value})
        if p != end:
            raise FormatError(f"tag map of {size} bytes ends at {p - pos}")
        return entries


_SKIP = object()


def read(types, data, root):
    """The JSON tree of one SNO file of root type `root`."""
    if len(data) < HEADER + types.size(root):
        raise FormatError(f"{len(data)} bytes is too short for {root}")
    r = Reader(types, data)
    r.cover(0, HEADER)
    tree = r.struct(root, BASE)
    gaps = {}
    end = HEADER + types.size(root)
    last = max(r.covered.rfind(b"\1"), end - 1) + 1
    i = end
    while i < last:
        if not r.covered[i] and data[i]:
            j = i
            while j < last and not r.covered[j]:
                j += 1
            gaps[f"{i - BASE:#x}"] = data[i:j].rstrip(b"\0").hex()
            i = j
        else:
            i += 1
    doc = {"header": data[:HEADER].hex(), "root": types.get(root)["name"], "data": tree,
           "_layout": r.layout}
    if gaps:
        doc["_gaps"] = gaps
    if last < len(data):
        doc["_tail"] = data[last:].hex()
    return doc


class _LayoutChanged(Exception):
    pass


class Writer:
    def __init__(self, types, merge=True, layout=None):
        self.t = types
        self.merge = merge
        self.buf = bytearray()
        self.cur = 0
        self.shared = {}
        self.layout = layout
        self.placed = 0

    def alloc(self, size, align):
        off = self.cur if align == 1 else (self.cur + align - 1) // align * align
        self.cur = off + size
        need = BASE + self.cur
        if len(self.buf) < need:
            self.buf.extend(b"\0" * (need - len(self.buf)))
        return off

    def put(self, at, raw):
        self.buf[at:at + len(raw)] = raw

    def struct(self, tname, at, value):
        t = self.t.get(tname)
        for f in t["fields"]:
            if f["name"] in value or f["type"] == "SerializeData":
                self.field(f, at + f["offset"], value.get(f["name"]))
        for off, raw in value.get("_pad", {}).items():
            self.put(at + int(off, 16), bytes.fromhex(raw))

    def value(self, tname, at, value):
        if tname in BASIC:
            self.put(at, _pack_basic(BASIC[tname][0], value))
        else:
            self.struct(tname, at, value)

    def place(self, f, at, size, key, fill, align=None):
        """Give a pointed-to block of `size` bytes its place, share it if an identical block
        is already placed, and write its (offset, size) into the field's SerializeData."""
        if not size:
            self.put(at + f["ser"], struct.pack("<2I", 0, 0))
            return
        if self.layout is not None:
            # The file's own layout, while every block is the size it was.
            if self.placed >= len(self.layout) or self.layout[self.placed][1] != size:
                raise _LayoutChanged()
            off = self.layout[self.placed][0]
            self.placed += 1
            self.cur = max(self.cur, off + size)
            if len(self.buf) < BASE + self.cur:
                self.buf.extend(b"\0" * (BASE + self.cur - len(self.buf)))
            fill(BASE + off)
            self.put(at + f["ser"], struct.pack("<2I", off, size))
            return
        mergeable = self.merge and not (f["flags"] & TDF_DISABLE_DATA_MERGE)
        if mergeable and key in self.shared:
            off = self.shared[key]
        else:
            off = self.alloc(size, align or _alignment(f["flags"]))
            if mergeable:
                self.shared[key] = off
            fill(BASE + off)
        self.put(at + f["ser"], struct.pack("<2I", off, size))

    def field(self, f, at, v):
        t = f["type"]
        if t in BASIC:
            self.value(t, at, v)
        elif t == "SerializeData":
            if f.get("blob"):
                raw = base64.b64decode(v["b64"]) if v else b""
                self.place(f, at - f["ser"], len(raw), ("blob", raw), lambda p: self.put(p, raw), 16)
            return
        elif t == "DT_CHARARRAY":
            raw = bytes.fromhex(v["hex"]) if isinstance(v, dict) else v.encode("latin1")
            self.put(at, raw.ljust(f["count"], b"\0")[:f["count"]])
        elif t == "DT_FIXEDARRAY":
            aux = self.t.element_type(f)
            es = self.t.size(aux)
            for i, item in enumerate(v):
                self.value(aux, at + i * es, item)
        elif t == "DT_VARIABLEARRAY":
            self.array(f, at, v)
        elif t in ("DT_CSTRING", "DT_FORMULA"):
            if v is None:
                raw = b""
            elif isinstance(v, dict):
                raw = bytes.fromhex(v["hex"])
            else:
                raw = v.encode("latin1") + b"\0"
            self.place(f, at, len(raw), (t, raw), lambda p: self.put(p, raw),
                       4 if t == "DT_FORMULA" else None)
        elif t == "DT_TAGMAP":
            raw = tagmap_bytes(v) if v is not None else b""
            self.place(f, at, len(raw), (t, raw), lambda p: self.put(p, raw), 4)
        elif t.startswith("DT_"):
            return
        else:
            self.struct(self.t.field_type(f), at, v)

    def array(self, f, at, v):
        aux = self.t.element_type(f)
        if isinstance(v, dict):
            raw = base64.b64decode(v["b64"])
            self.place(f, at, len(raw), (aux, raw), lambda p: self.put(p, raw))
            return
        if not v:
            self.place(f, at, 0, None, None)
            return
        es = self.t.size(aux)
        if aux in BASIC:
            raw = b"".join(_pack_basic(BASIC[aux][0], item) for item in v)
            self.place(f, at, len(raw), (aux, raw), lambda p: self.put(p, raw))
            return

        def fill(p):
            for i, item in enumerate(v):
                self.struct(aux, p + i * es, item)
        self.place(f, at, es * len(v), (aux, _freeze(v)), fill)


def _freeze(v):
    if isinstance(v, dict):
        return tuple(sorted((k, _freeze(x)) for k, x in v.items()))
    if isinstance(v, list):
        return tuple(_freeze(x) for x in v)
    return v


def tagmap_bytes(entries):
    out = bytearray(struct.pack("<i", len(entries)))
    for e in entries:
        out += struct.pack("<iI", e["type"], e["tag"])
        if e["type"] == 4:
            out += struct.pack("<8I", *e["head"])
            text, code = bytes.fromhex(e["text"]), bytes.fromhex(e["code"])
            out += text + b"\0" * (-len(text) % 4) + code + b"\0" * (-len(code) % 4)
        elif isinstance(e["value"], dict):
            out += bytes.fromhex(e["value"]["bits"])
        elif e["type"] == 1:
            out += struct.pack("<f", e["value"])
        else:
            out += struct.pack("<i", e["value"])
    return bytes(out)


def write(types, doc, merge=True, keep_layout=True):
    """The SNO file of a JSON tree from read(). While every pointed-to block is the size it was
    read at, the file's own layout (_layout) is kept; otherwise, or with keep_layout=False,
    blocks are laid out again by the serializer's rule."""
    layout = doc.get("_layout") if keep_layout else None
    if layout is not None:
        try:
            out = _write(types, doc, merge, layout)
        except _LayoutChanged:
            pass
        else:
            return out
    return _write(types, doc, merge, None)


def _write(types, doc, merge, layout):
    root = types.root(doc["root"])
    w = Writer(types, merge, layout)
    w.cur = types.size(root)
    w.buf = bytearray(HEADER + w.cur)
    w.put(0, bytes.fromhex(doc["header"]))
    w.struct(root, BASE, doc["data"])
    for off, raw in doc.get("_gaps", {}).items():
        at = BASE + int(off, 16)
        raw = bytes.fromhex(raw)
        if len(w.buf) < at + len(raw):
            w.buf.extend(b"\0" * (at + len(raw) - len(w.buf)))
        w.put(at, raw)
    if layout is not None and w.placed != len(layout):
        raise _LayoutChanged()
    if "_tail" in doc:
        w.buf += bytes.fromhex(doc["_tail"])
    return bytes(w.buf)


class _RefReader(Reader):
    """A Reader that also notes every SNO a file names: its DT_SNO and DT_SNONAME_HANDLE
    fields and the SNO entries of its tag maps, with the field's name."""

    def __init__(self, types, data):
        super().__init__(types, data)
        self.refs = []

    def field(self, f, at):
        v = super().field(f, at)
        if f["type"] in ("DT_SNO", "DT_SNONAME_HANDLE") and isinstance(v, int) and v > 0:
            self.refs.append((v, f["name"]))
        elif f["type"] == "DT_TAGMAP" and v:
            for e in v:
                if e["type"] == 2 and isinstance(e["value"], int) and e["value"] > 0:
                    self.refs.append((e["value"], f"{f['name']}[{e['tag']}]"))
        return v


def references(types, data, root):
    """[(sno, field name)] of every SNO the file refers to."""
    r = _RefReader(types, data)
    r.cover(0, HEADER)
    r.struct(root, BASE)
    return r.refs

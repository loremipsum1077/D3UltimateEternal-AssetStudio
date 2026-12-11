"""Textures to PNG, from a PS4 or a Switch copy, without FFmpeg.

A texture file (Textures group) is the TextureDefinition (format, width, height, faces,
depth, mip levels) and one image block:

  Switch  an NVN texture package (DFvN): its levels in the GPU's block-linear layout, the
          inverse of NSD3Recomp's tools/port10/texture.py swizzle
  PS4     the bare mip chain, each level in 8x8-element tiles with Morton order inside, as
          NSD3Recomp's tools/ps4/ps4pack.py reads it (ps4_levels, ps4_cube, untile_thick)

The largest level the file holds is decoded to RGBA (BC1, BC2 and BC3 blocks, 8-bit RGBA,
5-5-5-1 and one-channel formats) and written as PNG. A cube map gives its six faces side by
side; a colour lookup volume gives its slices as 8x8 tiles.
"""
import struct
import zlib

import numpy as np

import recomp_tools

recomp_tools.use("ps4")
import ps4pack  # noqa: E402

B = 0x10
# format -> (block size in pixels, bytes per block, name)
FORMATS = {9: (4, 8, "BC1"), 10: (4, 8, "BC1"), 11: (4, 16, "BC2"), 12: (4, 16, "BC3"),
           43: (4, 16, "BC3"), 0: (1, 4, "RGBA8"), 4: (1, 2, "RGB5A1"), 7: (1, 1, "R8"),
           23: (1, 1, "R8")}


class TextureError(ValueError):
    pass


def definition(data):
    fmt, w, h, faces, depth, _, lo, hi = struct.unpack_from("<8I", data, B + 0x10)
    off, size = struct.unpack_from("<2I", data, B + 0x30)
    return {"format": fmt, "width": w, "height": h, "faces": faces, "depth": depth,
            "mip_min": lo, "mip_max": hi, "offset": B + off, "size": size}


# --- block decoding ---------------------------------------------------------------------

def _565(c):
    r = ((c >> 11) & 31) * 255 // 31
    g = ((c >> 5) & 63) * 255 // 63
    b = (c & 31) * 255 // 31
    return np.stack([r, g, b], -1)


def _colour_blocks(a, opaque_four):
    """BC1 colour halves (n, 8 bytes) -> (n, 16, 4) RGBA. opaque_four: always four colours
    (the colour part of BC2 and BC3)."""
    a = a.astype(np.uint32)
    c0 = a[:, 0] | (a[:, 1] << 8)
    c1 = a[:, 2] | (a[:, 3] << 8)
    sel = a[:, 4] | (a[:, 5] << 8) | (a[:, 6] << 16) | (a[:, 7] << 24)
    p0, p1 = _565(c0).astype(np.int32), _565(c1).astype(np.int32)
    four = (c0 > c1) | opaque_four
    p2 = np.where(four[:, None], (2 * p0 + p1) // 3, (p0 + p1) // 2)
    p3 = np.where(four[:, None], (p0 + 2 * p1) // 3, 0)
    pal = np.stack([p0, p1, p2, p3], 1)                       # (n, 4, 3)
    alpha = np.full((len(a), 4), 255, np.int32)
    alpha[:, 3] = np.where(four, 255, 0)
    idx = (sel[:, None] >> (2 * np.arange(16, dtype=np.uint32))) & 3   # (n, 16)
    rgb = np.take_along_axis(pal, idx[..., None].astype(np.int64).repeat(3, -1), 1)
    al = np.take_along_axis(alpha, idx.astype(np.int64), 1)
    return np.concatenate([rgb, al[..., None]], -1).astype(np.uint8)


def _bc3_alpha(a):
    a = a.astype(np.uint64)
    a0, a1 = a[:, 0].astype(np.int32), a[:, 1].astype(np.int32)
    bits = np.zeros(len(a), np.uint64)
    for i in range(6):
        bits |= a[:, 2 + i] << np.uint64(8 * i)
    idx = ((bits[:, None] >> (np.uint64(3) * np.arange(16, dtype=np.uint64))) & np.uint64(7)).astype(np.int64)
    eight = a0 > a1
    pal = np.zeros((len(a), 8), np.int32)
    pal[:, 0], pal[:, 1] = a0, a1
    for i in range(1, 7):
        pal[:, 1 + i] = np.where(eight, ((7 - i) * a0 + i * a1) // 7, 0)
    for i in range(1, 5):
        pal[:, 1 + i] = np.where(eight, pal[:, 1 + i], ((5 - i) * a0 + i * a1) // 5)
    pal[:, 6] = np.where(eight, pal[:, 6], 0)
    pal[:, 7] = np.where(eight, pal[:, 7], 255)
    return np.take_along_axis(pal, idx, 1).astype(np.uint8)


def decode(fmt, plain, width, height):
    """One level's plain blocks or pixels (row order) -> (height, width, 4) RGBA."""
    dim, bb, kind = FORMATS[fmt]
    if dim == 4:
        bw, bh = (width + 3) // 4, (height + 3) // 4
        a = np.frombuffer(plain, np.uint8)[:bw * bh * bb]
        if len(a) < bw * bh * bb:
            raise TextureError("level is shorter than its size")
        a = a.reshape(bw * bh, bb)
        if kind == "BC1":
            px = _colour_blocks(a, np.zeros(len(a), bool))
        else:
            px = _colour_blocks(a[:, 8:], np.ones(len(a), bool))
            if kind == "BC2":
                al = a[:, :8]
                nib = np.stack([al & 15, al >> 4], -1).reshape(len(a), 16)
                px[..., 3] = nib * 17
            else:
                px[..., 3] = _bc3_alpha(a[:, :8])
        img = px.reshape(bh, bw, 4, 4, 4).transpose(0, 2, 1, 3, 4).reshape(bh * 4, bw * 4, 4)
        return img[:height, :width]
    n = width * height
    a = np.frombuffer(plain, np.uint8)
    if kind == "RGBA8":
        return a[:n * 4].reshape(height, width, 4)
    if kind == "R8":
        v = a[:n].reshape(height, width)
        return np.stack([v, v, v, np.full_like(v, 255)], -1)
    v = np.frombuffer(plain, np.uint16)[:n].reshape(height, width).astype(np.uint32)
    return np.stack([(v & 31) * 255 // 31, (v >> 5 & 31) * 255 // 31, (v >> 10 & 31) * 255 // 31,
                     (v >> 15) * 255], -1).astype(np.uint8)


# --- Switch block-linear ----------------------------------------------------------------

def _align(v, a):
    return (v + a - 1) // a * a


def deswizzle(data, row_bytes, rows, block_height):
    """One block-linear level (Switch GPU) -> plain rows."""
    ta = _align(row_bytes, 64) // 64
    bk = 512 * block_height
    size = _align(row_bytes, 64) * _align(rows, 8 * block_height)
    if len(data) < size:
        raise TextureError("level is shorter than its tiled size")
    ys, xs = np.meshgrid(np.arange(rows), np.arange(0, _align(row_bytes, 16), 16), indexing="ij")
    tr = ys // 8
    at = ((tr // block_height) * ta * bk + (tr % block_height) * 512 + (xs // 64) * bk
          + ((xs % 64) // 32) * 256 + ((ys % 8) // 2) * 64 + ((xs % 32) // 16) * 32 + (ys % 2) * 16)
    src = np.frombuffer(data, np.uint8)
    out = src[(at[..., None] + np.arange(16)).reshape(rows, -1)]
    return out[:, :row_bytes].tobytes()


def switch_package(data, d):
    """The Switch NVN package's levels: (width, height, depth, kind, [(w, h, plain)])."""
    pkg = data[d["offset"]:d["offset"] + d["size"]]
    if pkg[:4] != b"DFvN":
        raise TextureError("not an NVN texture package")
    hdr = 0x34
    _, _, w, h, depth, kind, _, levels, stride = struct.unpack_from("<QIIIIIIII", pkg, hdr)
    offsets = struct.unpack_from("<17I", pkg, hdr + 0x28)[:levels]
    layout = struct.unpack_from("<I", pkg, hdr + 0x6C)[0]
    block = hdr + 0x78
    magic, _, size, rel = struct.unpack_from("<4sIQQ", pkg, block)
    if magic != b"HBvN":
        raise TextureError("texture package has no data block")
    start = block + rel
    dim, bb, _ = FORMATS[d["format"]]
    out = []
    for i in range(levels if kind == 1 else 1):
        lw, lh = max(w >> i, 1), max(h >> i, 1)
        rows = (lh + dim - 1) // dim
        bh = 1 << (layout & 15) if i == 0 else _gob_height(rows)
        out.append((lw, lh, deswizzle(pkg[start + offsets[i]:start + size], (lw + dim - 1) // dim * bb, rows, bh)))
    return w, h, depth, kind, out, (pkg, start, size, layout, stride, offsets)


def _gob_height(rows):
    bh = 16
    while bh > 1 and _align(rows, 8) <= 8 * bh // 2:
        bh //= 2
    return bh


def _volume_switch(meta, d, width, height, depth):
    pkg, start, size, layout, _, offsets = meta
    _, bb, _ = FORMATS[d["format"]]
    bd = 1 << ((layout >> 4) & 15)
    row_bytes = width * bb
    ta = _align(row_bytes, 64) // 64
    down = (height + 7) // 8
    blk = 512 * bd
    src = pkg[start + offsets[0]:start + size]
    out = bytearray(row_bytes * height * depth)
    for z in range(depth):
        zb = (z // bd) * ta * down * blk + (z % bd) * 512
        for y in range(height):
            rb = zb + (y // 8) * ta * blk
            line = (z * height + y) * row_bytes
            for x in range(0, row_bytes, 16):
                o = rb + (x // 64) * blk + ((x % 64) // 32) * 256 + ((y % 8) // 2) * 64 + ((x % 32) // 16) * 32 + (y % 2) * 16
                out[line + x:line + x + 16] = src[o:o + 16]
    return bytes(out)


# --- the picture --------------------------------------------------------------------------

def _tiles(slices, across):
    """[(h, w, 4)] -> one image, `across` slices to a row."""
    h, w = slices[0].shape[:2]
    rows = (len(slices) + across - 1) // across
    img = np.zeros((rows * h, across * w, 4), np.uint8)
    for i, s in enumerate(slices):
        img[(i // across) * h:(i // across + 1) * h, (i % across) * w:(i % across + 1) * w] = s
    return img


def image(data, platform):
    """A texture file -> ((height, width, 4) RGBA of its largest level, description)."""
    d = definition(data)
    fmt = d["format"]
    if fmt not in FORMATS:
        raise TextureError(f"format {fmt} is not decoded yet")
    if d["offset"] + d["size"] > len(data) or not d["size"]:
        raise TextureError("no image in the file")
    dim = FORMATS[fmt][0]
    if platform == "switch":
        w, h, depth, kind, levels, meta = switch_package(data, d)
        if kind == 8:     # a cube map: each face's levels follow the last's
            stride = meta[4]
            faces = []
            for f in range(6):
                rows = (h + dim - 1) // dim
                pkg, start, size, layout = meta[:4]
                plain = deswizzle(pkg[start + f * stride:start + size], (w + dim - 1) // dim * FORMATS[fmt][1],
                                  rows, 1 << (layout & 15))
                faces.append(decode(fmt, plain, w, h))
            return _tiles(faces, 6), f"cube {w}x{h}"
        if kind == 2:     # a volume
            plain = _volume_switch(meta, d, w, h, depth)
            n = w * h * FORMATS[fmt][1]
            return _tiles([decode(fmt, plain[i * n:(i + 1) * n], w, h) for i in range(depth)], 8), \
                f"volume {w}x{h}x{depth}"
        lw, lh, plain = levels[0]
        return decode(fmt, plain, lw, lh), f"{FORMATS[fmt][2]} {lw}x{lh}"
    # PS4
    w, h = d["width"], d["height"]
    if d["faces"] == 6:
        cube = ps4pack.ps4_cube(data)
        if cube is None:
            raise TextureError("cube map not as expected")
        return _tiles([decode(fmt, face[0][2], face[0][0], face[0][1]) for face in cube], 6), f"cube {w}x{h}"
    if d["depth"] > 1:
        _, bb, _ = FORMATS[fmt]
        plain = ps4pack.untile_thick(data[d["offset"]:d["offset"] + d["size"]], w, h, d["depth"], bb)
        if fmt == 0:
            plain = np.frombuffer(plain, np.uint8).reshape(-1, 4)[:, [2, 1, 0, 3]].tobytes()
        n = w * h * bb
        return _tiles([decode(fmt, plain[i * n:(i + 1) * n], w, h) for i in range(d["depth"])], 8), \
            f"volume {w}x{h}x{d['depth']}"
    levels = ps4pack.ps4_levels(data)
    if not levels:
        raise TextureError("image size not as expected")
    lw, lh, plain = levels[0]
    return decode(fmt, plain, lw, lh), f"{FORMATS[fmt][2]} {lw}x{lh}"


def png(img):
    """(height, width, 4) uint8 -> PNG bytes."""
    h, w = img.shape[:2]

    def chunk(name, body):
        return struct.pack(">I", len(body)) + name + body + struct.pack(">I", zlib.crc32(name + body))

    rows = np.concatenate([np.zeros((h, 1), np.uint8), np.ascontiguousarray(img).reshape(h, w * 4)], 1)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows.tobytes(), 6)) + chunk(b"IEND", b""))


def to_png(data, platform):
    img, what = image(data, platform)
    return png(img), what

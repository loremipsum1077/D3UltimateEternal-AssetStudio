"""PNG in, a game texture file out: the shared texture writer every shelf uses.

    python3 texture_writer.py art.png --sno 910600 --layout switch --out 910600.tex

A texture file is the 16-byte SNO header, the TextureDefinition (0x278 bytes), its frames
(TexFrame, 0x14 each: an image handle and a UV rectangle, for pictures the UI looks up such
as item icons) and the image: every mip level, largest first. The image is laid out the way
the build reads it:

    switch   an NVN texture package (DFvN), each level block-linear: what a Switch-data build
             reads, and what the PS4 pack holds (NSD3Recomp's ps4pack converts the PS4's files
             to it), so a PS4-data build reads it too
    ps4      the PS4's own layout: each level in 8x8 tiles, Morton order inside, B and R
             swapped (the inverse of ps4pack.ps4_levels), for a PS4 copy's archives

Images are 8-bit RGBA (format 0) with a full mip chain made by halving (a box filter), any
power-of-two size from 4 to 2048 on a side. Every file is decoded back (texture_png) and
compared with the source before it is returned, so a texture that would not show what was
painted is refused.
"""
import argparse
import struct
import zlib
from pathlib import Path

import numpy as np

import recomp_tools

HEADER = 0x10
DEFINITION = 0x278
FRAME = 0x14
RGBA8 = 0
SIZES = tuple(1 << n for n in range(2, 12))        # 4 .. 2048
LAYOUTS = ("switch", "ps4")
# The SNO header of a texture file: magic, the group's version (Switch 66; the PS4 pack keeps
# the Switch's), then the asset version and XML hash, which the game does not check.
SWITCH_VERSION = 66


class TextureError(ValueError):
    pass


# --- PNG ---------------------------------------------------------------------------------

def read_png(data):
    """PNG bytes -> (height, width, 4) uint8 RGBA. Reads 8-bit grey, grey+alpha, RGB, RGBA and
    palette images, not interlaced: what paint programs and Blender save."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise TextureError("not a PNG file")
    at, chunks, idat = 8, {}, []
    while at + 8 <= len(data):
        n, kind = struct.unpack_from(">I4s", data, at)
        body = data[at + 8:at + 8 + n]
        if kind == b"IDAT":
            idat.append(body)
        else:
            chunks.setdefault(kind, body)
        at += 12 + n
        if kind == b"IEND":
            break
    w, h, depth, colour, _, _, interlace = struct.unpack(">2I5B", chunks[b"IHDR"])
    if depth != 8 or interlace:
        raise TextureError("use an 8-bit PNG without interlacing")
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(colour)
    if channels is None:
        raise TextureError("unknown PNG colour type")
    raw = np.frombuffer(zlib.decompress(b"".join(idat)), np.uint8)
    stride = w * channels
    rows = raw.reshape(h, stride + 1)
    out = np.zeros((h, stride), np.int32)
    prev = np.zeros(stride, np.int32)
    for y in range(h):
        kind, line = rows[y, 0], rows[y, 1:].astype(np.int32)
        if kind == 0:
            cur = line
        elif kind == 1:      # Sub: a running sum along each channel
            cur = np.cumsum(line.reshape(w, channels), 0).reshape(-1) & 255
        elif kind == 2:
            cur = (line + prev) & 255
        elif kind in (3, 4):  # Average and Paeth depend on the pixel to the left: one at a time
            cur = np.zeros(stride, np.int32)
            ln, up = line.reshape(w, channels), prev.reshape(w, channels)
            cv = cur.reshape(w, channels)
            zero = np.zeros(channels, np.int32)
            for x in range(w):
                a = cv[x - 1] if x else zero
                b = up[x]
                if kind == 3:
                    pr = (a + b) >> 1
                else:
                    c = up[x - 1] if x else zero
                    pa, pb, pc = np.abs(b - c), np.abs(a - c), np.abs(a + b - 2 * c)
                    pr = np.where((pa <= pb) & (pa <= pc), a, np.where(pb <= pc, b, c))
                cv[x] = (ln[x] + pr) & 255
        else:
            raise TextureError("bad PNG filter")
        out[y] = cur
        prev = cur
    px = out.astype(np.uint8).reshape(h, w, channels)
    if colour == 3:
        pal = np.frombuffer(chunks[b"PLTE"], np.uint8).reshape(-1, 3)
        alpha = np.full(len(pal), 255, np.uint8)
        trns = chunks.get(b"tRNS", b"")
        alpha[:len(trns)] = np.frombuffer(trns, np.uint8)
        return np.concatenate([pal[px[..., 0]], alpha[px[..., 0]][..., None]], -1)
    if channels == 1:
        return np.concatenate([px.repeat(3, -1), np.full((h, w, 1), 255, np.uint8)], -1)
    if channels == 2:
        return np.concatenate([px[..., :1].repeat(3, -1), px[..., 1:]], -1)
    if channels == 3:
        return np.concatenate([px, np.full((h, w, 1), 255, np.uint8)], -1)
    return px.copy()


def write_png(img):
    """(height, width, 4) uint8 -> PNG bytes."""
    import texture_png
    return texture_png.png(np.ascontiguousarray(img, np.uint8))


# --- the image -----------------------------------------------------------------------------

def check_size(img):
    h, w = img.shape[:2]
    if w not in SIZES or h not in SIZES:
        raise TextureError(f"the picture is {w}x{h}: use a power of two from 4 to 2048 on each side")


def mips(img):
    """The mip chain, largest first, each half the last (a 2x2 box filter), down to 1x1."""
    img = np.asarray(img, np.uint8)
    out = [img]
    while out[-1].shape[0] > 1 or out[-1].shape[1] > 1:
        a = out[-1].astype(np.uint32)
        h, w = a.shape[:2]
        if h > 1:
            a = a[0::2] + a[1::2]
        else:
            a = a * 2
        if w > 1:
            a = a[:, 0::2] + a[:, 1::2]
        else:
            a = a * 2
        out.append(((a + 2) // 4).astype(np.uint8))
    return out


def resize(img, width, height):
    """A picture scaled to width x height (nearest pixel up, box average down)."""
    img = np.asarray(img, np.uint8)
    h, w = img.shape[:2]
    ys = (np.arange(height) * h // height)
    xs = (np.arange(width) * w // width)
    if height <= h and width <= w and h % height == 0 and w % width == 0:
        fy, fx = h // height, w // width
        return img.reshape(height, fy, width, fx, 4).mean((1, 3)).round().astype(np.uint8)
    return img[ys][:, xs]


# --- the file ------------------------------------------------------------------------------

def _definition(sno, width, height, levels, version):
    d = bytearray(HEADER + DEFINITION)
    struct.pack_into("<4I", d, 0, 0xDEADBEEF, version, 0, 0)
    struct.pack_into("<I", d, HEADER, sno)
    struct.pack_into("<8I", d, HEADER + 0x10, RGBA8, width, height, 1, 1, 0, 0, levels - 1)
    struct.pack_into("<f", d, HEADER + 0x268, 1.0)
    return d


def _append(d, payload, align=16):
    d.extend(bytes(-len(d) % align))
    at = len(d) - HEADER
    d.extend(payload)
    return at, len(payload)


def frames_block(frames):
    """[(image handle, u0, v0, u1, v1)] -> the TexFrame array."""
    return b"".join(struct.pack("<I4f", h & 0xFFFFFFFF, *uv) for h, *uv in frames)


def switch_levels(levels):
    """Plain RGBA levels -> the NVN package (ps4pack.package, format 0)."""
    recomp_tools.use("ps4")
    import ps4pack
    h, w = levels[0].shape[:2]
    return ps4pack.package(RGBA8, w, h, [np.ascontiguousarray(lv).tobytes() for lv in levels])


def ps4_levels(levels):
    """Plain RGBA levels -> the PS4's tiled mip chain (the inverse of ps4pack.ps4_levels)."""
    recomp_tools.use("ps4")
    import ps4pack
    out = bytearray()
    for lv in levels:
        h, w = lv.shape[:2]
        tw, th = (w + 7) // 8, (h + 7) // 8
        bgra = np.zeros((th * 8, tw * 8, 4), np.uint8)
        bgra[:h, :w] = lv[..., [2, 1, 0, 3]]
        tiles = np.empty((th, tw, 64, 4), np.uint8)
        for i, (x, y) in enumerate(ps4pack.MORTON):
            tiles[:, :, i] = bgra[y::8, x::8]
        data = tiles.tobytes()
        out += data + bytes(-len(data) % ps4pack.LEVEL_ALIGN)
    return bytes(out)


def make(sno, img, layout="switch", frames=(), version=SWITCH_VERSION, header=None):
    """A texture file numbered `sno` from an RGBA picture, in `layout`, checked by decoding.

    `frames`: [(image handle, u0, v0, u1, v1)] for pictures the UI finds by handle (an item
    icon is one frame over the whole picture). `header`: a stock texture's first 16 bytes, to
    take its version from (the PS4 pack's files keep the Switch's)."""
    if layout not in LAYOUTS:
        raise TextureError(f"layout is one of {', '.join(LAYOUTS)}")
    img = np.asarray(img, np.uint8)
    if img.ndim != 3 or img.shape[2] != 4:
        raise TextureError("the picture is RGBA")
    check_size(img)
    h, w = img.shape[:2]
    levels = mips(img)
    if header is not None:
        version = struct.unpack_from("<I", header, 4)[0]
    d = _definition(sno, w, h, len(levels), version)
    if frames:
        at, size = _append(d, frames_block(frames))
        struct.pack_into("<I2I", d, HEADER + 0x210, len(frames), at, size)
    payload = switch_levels(levels) if layout == "switch" else ps4_levels(levels)
    at, size = _append(d, payload)
    struct.pack_into("<2I", d, HEADER + 0x30, at, size)
    data = bytes(d)
    back = decode(data, layout)
    if back.shape != img.shape or not np.array_equal(back, img):
        raise TextureError("the texture does not decode back to the picture")
    return data


def decode(data, layout):
    """The largest level of a texture file as (height, width, 4) RGBA."""
    import texture_png
    img, _ = texture_png.image(data, layout)
    return img


def frames_of(data):
    """A texture file's frames: [(image handle, u0, v0, u1, v1)]."""
    count, at, size = struct.unpack_from("<I2I", data, HEADER + 0x210)
    return [struct.unpack_from("<I4f", data, HEADER + at + i * FRAME) for i in range(count)][:size // FRAME]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("png", type=Path)
    p.add_argument("--sno", type=int, required=True)
    p.add_argument("--layout", choices=LAYOUTS, default="switch")
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    import library_index
    library_index.outside_git(a.out.parent)
    data = make(a.sno, read_png(a.png.read_bytes()), a.layout)
    with a.out.open("xb") as f:
        f.write(data)
    print(f"{a.out}: {len(data)} bytes")


if __name__ == "__main__":
    main()

"""Read level-zero images from the local desktop pack, without loading the game."""
from pathlib import Path
import struct
import subprocess
import tempfile
import zlib

import animation as ani

# TextureDefinition and the converted GPU payload formats in tools/ps4/ps4pack.py.
FORMATS = {0: (1, 4, 0x25), 7: (1, 1, 1), 23: (1, 1, 1), 4: (1, 2, 0x3B),
           9: (4, 8, 0x42), 10: (4, 8, 0x42), 11: (4, 16, 0x43),
           12: (4, 16, 0x44), 43: (4, 16, 0x44)}
FOURCC = {9: b"DXT1", 10: b"DXT1", 11: b"DXT3", 12: b"DXT5", 43: b"DXT5"}


def package_level(data, absolute, limit, row_bytes, rows, height):
    tile_rows = 8 * height
    tiles = ani.align(row_bytes, 64) // 64
    size = tiles * 64 * ani.align(rows, tile_rows)
    ani.checked_range(data, absolute, size, limit)
    plain = bytearray(row_bytes * rows)
    for y in range(rows):
        row = y // 8
        base = ((row // height) * tiles * height + row % height) * 512
        for x in range(0, row_bytes, 16):
            i = absolute + base + x//64*512*height + x%64//32*256
            i += y%8//2*64 + x%32//16*32 + y%2*16
            n = min(16, row_bytes - x)
            plain[y*row_bytes+x:y*row_bytes+x+n] = data[i:i+n]
    return bytes(plain)


def level(data, sno):
    if len(data) < 72 or len(data) > ani.MAX_ASSET:
        raise ValueError("unexpected packed texture size")
    if struct.unpack_from("<I", data, 0)[0] != 0xDEADBEEF or ani.uint(data, 16) != sno:
        raise ValueError("wrong texture header or SNO")
    fmt, w, h, faces, depth = struct.unpack_from("<5I", data, 0x20)
    if fmt not in FORMATS or faces != 1 or depth != 1 or not (1 <= w <= 4096 and 1 <= h <= 4096):
        raise ValueError("only supported 2D textures up to 4096 pixels can be exported")
    p, size = ani.block(data, 0x40)
    end = p + size
    if size < 0xCC or data[p:p+4] != b"DFvN":
        raise ValueError("expected a desktop texture package")
    dim, bb, nvn = FORMATS[fmt]
    hw = p + 0x34
    pw, ph, pd, kind, pfmt, levels = struct.unpack_from("<6I", data, hw+12)
    layout = ani.uint(data, hw+0x6C, end)
    if (w, h, 1, 1, nvn) != (pw, ph, pd, kind, pfmt) or not 1 <= levels <= 17 or layout > 4:
        raise ValueError("unexpected 2D package layout")
    block = hw + 0x78
    magic, header_size, data_size, payload = struct.unpack_from("<4sIQQ", data, block)
    if magic != b"HBvN" or header_size != 0x24 or payload < 0x24:
        raise ValueError("invalid texture payload block")
    start = ani.checked_range(data, block+payload, data_size, end)
    mip = ani.uint(data, hw+0x28, end)
    return fmt, w, h, package_level(data, start+mip, start+data_size,
                                     ((w+dim-1)//dim)*bb, (h+dim-1)//dim, 1<<layout)


def png(w, h, rgba):
    def chunk(name, body):
        return struct.pack(">I", len(body)) + name + body + struct.pack(">I", zlib.crc32(name+body))

    if len(rgba) != w*h*4:
        raise ValueError("invalid PNG pixel size")
    row = w*4
    scans = b"".join(b"\x00"+rgba[i:i+row] for i in range(0, len(rgba), row))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B", w,h,8,6,0,0,0))
            + chunk(b"IDAT", zlib.compress(scans)) + chunk(b"IEND", b""))


def dds(w, h, plain, fourcc):
    return (b"DDS " + struct.pack("<7I",124,0x81007,h,w,len(plain),0,1)
            + bytes(44) + struct.pack("<2I4s5I",32,4,fourcc,0,0,0,0,0)
            + struct.pack("<5I",0x1000,0,0,0,0) + plain)


def to_png(data, sno, ffmpeg="ffmpeg"):
    fmt, w, h, pixels = level(data, sno)
    if fmt in FOURCC:
        try:
            with tempfile.TemporaryDirectory(prefix="d3-texture-") as tmp:
                source = Path(tmp) / "color.dds"
                source.write_bytes(dds(w, h, pixels, FOURCC[fmt]))
                r = subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-i", str(source),
                                    "-frames:v", "1", "-c:v", "png", "-f", "image2pipe", "pipe:1"],
                                   capture_output=True, timeout=45)
        except (OSError, subprocess.TimeoutExpired) as err:
            raise ValueError("FFmpeg with DDS support is required for block textures") from err
        if r.returncode or not r.stdout.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError(f"DDS decode failed for texture {sno}: {r.stderr.decode(errors='replace').strip()}")
        return r.stdout
    if fmt in (7, 23):
        pixels = bytes(x for v in pixels for x in (v,v,v,255))
    elif fmt == 4:
        pixels = bytes(x for (v,) in struct.iter_unpack("<H", pixels) for x in
                       ((v&31)*255//31,(v>>5&31)*255//31,(v>>10&31)*255//31,(v>>15)*255))
    return png(w, h, pixels)


def read_local(path: Path):
    if path.stat().st_size > ani.MAX_ASSET:
        raise ValueError(f"asset is too large: {path.name}")
    return path.read_bytes()

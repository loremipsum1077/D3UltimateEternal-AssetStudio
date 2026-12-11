#!/usr/bin/env python3
"""Refuse anything that looks like game data before it reaches Git.

This repository must never hold Diablo III files, assets or keys: the studio reads
the user's own copy and everything it makes stays on their computer. The guard
checks file names, sizes and the first bytes of every file it is given.

  python3 tools/leak_guard.py --staged     files staged for the next commit (pre-commit hook)
  python3 tools/leak_guard.py --all        every tracked file (CI)
  python3 tools/leak_guard.py PATH...      the files named

Exits 1 and lists each refused file and why.
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

# Game file extensions (SNO groups and archives) and everything the tools write.
GAME_EXT = {
    "acr", "aib", "ais", "ani", "an2", "ans", "ant", "app", "cnv", "efg", "fnt", "gam",
    "lvl", "mat", "mrk", "mon", "msc", "obs", "par", "phm", "pow", "prt", "qst", "rcp",
    "rvb", "scn", "scg", "sbk", "shd", "smp", "snd", "sno", "tex", "trl", "ui", "wrl",
    "cpk", "zar", "pkg", "pfs", "mpq", "casc", "d3pack", "dat", "idx", "toc", "sfo", "nsp",
    "nca", "xci", "pck", "bnk", "at9", "fsb", "dds", "ktx", "astc",
}
OUTPUT_EXT = {"glb", "gltf", "blend", "blend1", "fbx", "obj", "wav", "ogg", "png", "jpg",
              "jpeg", "tga", "bmp", "exr", "zip", "7z", "rar", "bin", "elf", "nso", "nro",
              "self", "prx", "exe", "dll", "so", "dylib"}
# Bytes a file starts with: the game's SNO header, archives, and generated outputs.
MAGIC = [
    (b"\xef\xbe\xad\xde", "a game SNO file (DEADBEEF header)"),
    (b"\xd4\xc3\xb2\xa1", "a game CPK archive"),
    (b"glTF", "an exported glTF model"),
    (b"BLENDER", "a Blender file"),
    (b"DDS ", "a DDS texture"),
    (b"OggS", "an Ogg sound"),
    (b"RIFF", "a WAV or other RIFF file"),
    (b"\x7fELF", "a program"),
    (b"NSO0", "a Switch program"),
    (b"PFS0", "a Switch package"),
    (b"\x7fCNT", "a PS4 package"),
    (b"\x89PNG", "a PNG image"),
    (b"\xff\xd8\xff", "a JPEG image"),
    (b"PK\x03\x04", "a zip archive"),
]
MAX_BYTES = 512 * 1024
# Long hex constants that look like keys (64-bit and longer).
KEY_RE = re.compile(rb"0x[0-9a-fA-F]{16,}|\b[0-9a-fA-F]{32,}\b")
# Images the docs may show must be listed here, one path per line, after review.
ALLOW_FILE = Path(__file__).with_name("leak_guard_allow.txt")


def allowed():
    if not ALLOW_FILE.is_file():
        return set()
    return {l.strip() for l in ALLOW_FILE.read_text().splitlines()
            if l.strip() and not l.startswith("#")}


def problems(path, data, allow):
    name = path.name.lower()
    ext = name.rsplit(".", 1)[-1] if "." in name else ""
    if str(path) in allow:
        return []
    found = []
    if ext in GAME_EXT:
        found.append(f"*.{ext} is a game file type")
    if ext in OUTPUT_EXT:
        found.append(f"*.{ext} is an export or binary; keep it out of Git")
    for magic, what in MAGIC:
        if data.startswith(magic):
            found.append(f"starts like {what}")
    if len(data) > MAX_BYTES:
        found.append(f"{len(data)} bytes is over the {MAX_BYTES} byte limit")
    if b"\0" in data[:8192] and not found:
        found.append("binary content")
    if path.suffix in (".py", ".md", ".txt", ".json", ".toml", ".yml", ".yaml", ".cfg", ".c", ".cpp", ".h", ".inc", ".sh"):
        for m in KEY_RE.finditer(data):
            found.append(f"long hex constant {m.group().decode()[:12]}... looks like a key")
            break
    return found


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--staged", action="store_true")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("paths", nargs="*", type=Path)
    a = ap.parse_args()
    allow = allowed()
    items = []
    if a.staged:
        for p in git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z").split(b"\0"):
            if p:
                items.append((Path(p.decode()), git("show", ":" + p.decode())))
    if a.all:
        for p in git("ls-files", "-z").split(b"\0"):
            if p:
                items.append((Path(p.decode()), Path(p.decode()).read_bytes()))
    for p in a.paths:
        items.append((p, p.read_bytes()))
    bad = 0
    for path, data in items:
        if path.name == "leak_guard.py":
            continue
        for why in problems(path, data, allow):
            print(f"refused: {path}: {why}")
            bad += 1
    if bad:
        print("\nThis repository holds no game files, exports or keys (README, 'Your own copy').")
        print("If a file is really your own work, ask for it to be added to tools/leak_guard_allow.txt.")
        return 1
    print(f"leak guard: {len(items)} file(s) checked, nothing refused")
    return 0


if __name__ == "__main__":
    sys.exit(main())

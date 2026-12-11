"""A private overlay: the folder a test build reads with D3_SNO_DIR.

NSD3Recomp's Loose Files mod reads a file from the folder by its group and number
(Actor/910400.acr), a language's copy first (StringList/enUS/52021.stl), and adds the new
numbers index.txt names ("<group number> <sno> <name>") to the game's file list.

Two kinds of build:

    Target("switch")              the game's own files are in its archives; the overlay holds
                                  only the new and changed files and index.txt
    Target("ps4", pack=FOLDER)    the PS4 build reads its converted files from the PS4 pack,
                                  which D3_SNO_DIR names too; the overlay links every pack file
                                  (nothing is copied) beside the new ones, and its index.txt is
                                  the pack's with the new lines after it

The overlay is written outside any Git checkout, into a new folder, and never writes through
a link into the pack.
"""
import json
import shutil
from dataclasses import dataclass
from pathlib import Path

import library_index

from .gamedata import GROUP_NUMBER, extension
from .model import Issue
from . import validate

MANIFEST = "studio_overlay.json"
OWN_TOP = ("index.txt", "data.d3pack", MANIFEST, "asset_studio_encounter.txt")


@dataclass(frozen=True)
class Target:
    kind: str                  # "ps4" or "switch": the build's data
    pack: Path = None          # the PS4 pack folder (with index.txt), for "ps4"

    def __post_init__(self):
        if self.kind not in ("ps4", "switch"):
            raise ValueError("the build is a PS4-data or a Switch-data build")
        if self.kind == "ps4":
            if self.pack is None or not (Path(self.pack) / "index.txt").is_file():
                raise ValueError("a PS4-data build needs its PS4 pack folder (with index.txt)")

    def pack_index(self):
        if self.kind != "ps4":
            return ""
        return (Path(self.pack) / "index.txt").read_text()


class Known:
    """IDs and names already taken: the library's, and the PS4 pack's."""

    def __init__(self, gamedata, target):
        self.gamedata, self.target = gamedata, target
        self.ids, self.names = set(), set()
        for line in target.pack_index().splitlines():
            p = line.split(None, 2)
            if len(p) == 3 and not line.startswith("#") and p[0].isdigit() and p[1].isdigit():
                self.ids.add((int(p[0]), int(p[1])))
                self.names.add((int(p[0]), p[2].lower()))

    def has_id(self, group, sno):
        if (GROUP_NUMBER[group], sno) in self.ids:
            return True
        if self.target.kind == "ps4":
            path = Path(self.target.pack) / group / f"{sno}.{extension(group)}"
            if path.exists() or path.is_symlink():
                return True
        return self.gamedata is not None and self.gamedata.has_id(group, sno)

    def has_name(self, group, name):
        if (GROUP_NUMBER[group], name.lower()) in self.names:
            return True
        return self.gamedata is not None and self.gamedata.has_name(group, name)


class Overlay:
    """Files for one overlay, gathered first and written together by write()."""

    def __init__(self, target, gamedata=None):
        self.target, self.gamedata = target, gamedata
        self.files = {}        # relative path -> bytes
        self.entries = []      # (group, sno, name) new to the game
        self.top = {}          # name -> text, at the top of the folder

    def add(self, group, sno, data, name):
        """A new file, named in index.txt."""
        if any(e[0] == group and e[1] == sno for e in self.entries):
            raise ValueError(f"{group} {sno} is added twice")
        self.files[f"{group}/{sno}.{extension(group)}"] = bytes(data)
        self.entries.append((group, sno, name))

    def replace(self, group, sno, data, locale=None):
        """The overlay's copy of a stock file (a string list with new lines, say)."""
        folder = f"{group}/{locale}" if locale else group
        self.files[f"{folder}/{sno}.{extension(group)}"] = bytes(data)

    def text(self, name, text):
        self.top[name] = text

    def issues(self):
        return validate.collisions(self.entries, Known(self.gamedata, self.target))

    def write(self, out, manifest=None):
        out = Path(out)
        library_index.outside_git(out)
        if out.exists() or out.is_symlink():
            raise ValueError(f"{out} exists: choose a new overlay folder")
        problems = self.issues()
        if problems:
            raise ValueError("; ".join(map(str, problems)))
        pack = Path(self.target.pack).resolve() if self.target.kind == "ps4" else None
        if pack is not None and (out.resolve() == pack or pack in out.resolve().parents):
            raise ValueError("put the overlay outside the PS4 pack")
        out.mkdir(parents=True)
        try:
            ours = {Path(rel).parts[0] for rel in self.files}
            if pack is not None:
                # Link each member only in folders that receive files; others share the
                # whole folder. A file of ours is never written through a link.
                for src in sorted(pack.iterdir()):
                    if src.name in OWN_TOP:
                        continue
                    dst = out / src.name
                    if src.name in ours and src.is_dir():
                        self._link_tree(src, dst, {Path(r) for r in self.files})
                    else:
                        dst.symlink_to(src.resolve())
                if (pack / "data.d3pack").is_file():
                    (out / "data.d3pack").symlink_to((pack / "data.d3pack").resolve())
            for rel, data in sorted(self.files.items()):
                path = out / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                if path.is_symlink():
                    path.unlink()
                with path.open("xb") as stream:
                    stream.write(data)
            index = self.target.pack_index().rstrip()
            lines = [index] if index else ["# D3 Studio overlay: files new to the game"]
            lines += [f"{GROUP_NUMBER[g]} {sno} {name}" for g, sno, name in self.entries]
            with (out / "index.txt").open("x") as stream:
                stream.write("\n".join(lines) + "\n")
            for name, text in self.top.items():
                with (out / name).open("x", encoding="utf-8") as stream:
                    stream.write(text)
            record = {"format": "d3-studio-overlay", "version": 1, "build": self.target.kind,
                      "files": [{"group": g, "sno": s, "name": n} for g, s, n in self.entries],
                      "replaced": sorted(r for r in self.files
                                         if not any(r.startswith(f"{g}/{s}.") for g, s, _ in self.entries))}
            if manifest:
                record.update(manifest)
            with (out / MANIFEST).open("x", encoding="utf-8") as stream:
                json.dump(record, stream, indent=1)
                stream.write("\n")
        except (OSError, ValueError):
            # Only the folder this call made; the walk does not follow links into the pack.
            shutil.rmtree(out)
            raise
        return out

    @staticmethod
    def _link_tree(src, dst, ours, root=None):
        root = root or src.parent
        dst.mkdir()
        for item in src.iterdir():
            rel = item.relative_to(root)
            if item.is_dir() and any(rel in p.parents for p in ours):
                Overlay._link_tree(item, dst / item.name, ours, root)
            elif rel not in ours:
                (dst / item.name).symlink_to(item.resolve())


def read_manifest(folder):
    path = Path(folder) / MANIFEST
    return json.loads(path.read_text()) if path.is_file() else None


def overlay_issue(out):
    """Why a folder cannot take a new overlay, or None."""
    try:
        library_index.outside_git(out)
    except ValueError as err:
        return str(err)
    if Path(out).exists():
        return "the folder exists: choose a new one"
    return None


__all__ = ["Target", "Overlay", "Known", "Issue", "read_manifest", "overlay_issue"]

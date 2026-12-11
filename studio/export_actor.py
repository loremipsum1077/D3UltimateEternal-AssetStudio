#!/usr/bin/env python3
"""Export an actor's skinned high-detail subobjects and AnimSet clips.

Two sources: staged PS4 CPKs with a desktop pack (--cpk, --pack), or a library made by
library.py index from a PS4 or Switch copy (--library). From a library the PS4's
Appearance is laid out as the Switch's (NSD3Recomp ps4pack), and textures are decoded
by texture_png, without FFmpeg."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import struct

import animation as ani
from actor_clips import CPK, catalog, catalog_from
from export_glb import export, appearance, append_clip, Glb
from textures import read_local


def save_maps(raw, folder):
    """Also expose every decoded image as a named local PNG for material editing."""
    size = struct.unpack_from("<I",raw,12)[0]
    manifest = json.loads(raw[20:20+size])
    maps = []
    for record in manifest.get("images",[]):
        sno = int(record["name"].removeprefix("Texture "))
        entry = manifest["bufferViews"][record["bufferView"]]
        offset = 28+size+entry["byteOffset"]
        payload = raw[offset:offset+entry["byteLength"]]
        folder.mkdir(exist_ok=True)
        file = folder/f"{sno}.png"
        if not file.exists():
            with file.open("xb") as stream:
                stream.write(payload)
        elif file.read_bytes() != payload:
            raise ValueError(f"texture {sno} decoded inconsistently")
        maps.append(sno)
    variants = manifest.get("extensions", {}).get("KHR_materials_variants", {}).get("variants", [])
    unavailable = [m["extras"] for m in manifest.get("materials",[])
                   if "diabloUnconvertedTextures" in m.get("extras", {})]
    return maps, len(variants), unavailable


class LibrarySource:
    """Actor, AnimSet, Anim, Appearance, Material and Textures read from a library."""

    def __init__(self, library, types=None):
        import game_copy
        self.lib, self.types = library, types
        self.groups = {g: game_copy.GROUPS[g] for g in (1, 6, 8)}

    def catalog(self, actor):
        rows = [(r["grp"], r["sno"], r["name"]) for g in self.groups for r in self.lib.group(g)]

        def load(path):
            folder, _, name = path.partition("\\")
            entry = self.lib.find(name.rsplit(".", 1)[0], folder)
            if entry["size"] > ani.MAX_ASSET:
                raise ValueError(f"archive member too large: {path}")
            return self.lib.platform, self.lib.read(entry)
        try:
            return catalog_from(load, rows, actor)
        except KeyError as err:
            raise ValueError(str(err)) from err

    def _read(self, sno, group):
        return self.lib.read(self.lib.find(sno, group))

    def appearance(self, sno):
        data = self._read(sno, "Appearance")
        if self.lib.platform == "ps4":
            import recomp_tools
            recomp_tools.use("ps4")
            import ps4pack
            if self.types is None:
                raise ValueError("a PS4 Appearance needs the type tables (--types or the index's)")
            if not isinstance(self.types, dict):
                self.types = ps4pack.load_types(self.types)
            data = ps4pack.convert_model(data, self.types, data[:16])
        return data

    def material(self, sno):
        return self._read(sno, "Material")

    def texture_png(self, sno, ffmpeg=None):
        import texture_png
        try:
            return texture_png.to_png(self._read(sno, "Textures"), self.lib.platform)[0]
        except texture_png.TextureError as err:
            raise ValueError(str(err)) from err


def bundle(actor, archives, pack, out, look, ffmpeg, all_looks=False):
    """archives: [(name, CPK)] with pack a desktop pack folder, or a LibrarySource as both."""
    report, clips = archives.catalog(actor) if hasattr(archives, "catalog") else catalog(archives, actor)
    sno = report["appearance"]
    app = pack.appearance(sno) if hasattr(pack, "appearance") else read_local(pack/"Appearance"/f"{sno}.app")
    if ani.uint(app,16) != sno:
        raise ValueError("Appearance file does not match the actor's SNO")
    count = ani.uint(app,16+0x60)
    if not 1 <= count <= 128:
        raise ValueError("unexpected subobject count")
    # The selected appearance shares one bone hierarchy across its subobjects.
    supported, bad = [], {}
    for i in range(count):
        try:
            rig = appearance(app,i)
        except (ValueError, struct.error) as err:
            bad[i] = str(err)
        else:
            supported.append(i)
    if not supported:
        raise ValueError(f"no packed skinned subobjects: {bad}")
    hashes, _, local, _, _ = rig
    exported = []
    for record in report["clips"]:
        raw = clips.get(record["sno"])
        if raw is None:
            continue
        record["exportedPermutations"], record["skippedPermutations"] = [], {}
        for i in range(record["permutations"]):
            label = record["name"] + (f" [{i+1}]" if record["permutations"] > 1 else "")
            try:
                append_clip(Glb(),raw,i,hashes,local,label)
            except (ValueError, struct.error) as err:
                record["skippedPermutations"][i] = str(err)
            else:
                exported.append((label,raw,i))
                record["exportedPermutations"].append(i)
    if not exported or len(exported) > 128:
        raise ValueError("no supported animations or more than 128 supported permutations")
    exported.sort(key=lambda x: ("idle" not in x[0].lower(), x[0].lower()))
    label, primary, perm = exported[0]
    out.mkdir()
    report["exportedSubobjects"] = []
    for sub in supported:
        try:
            result = export(app,primary,perm,sub,pack=pack,look=look,ffmpeg=ffmpeg,
                            extra_clips=iter(exported[1:]),clip_name=label,all_looks=all_looks)
        except (OSError, ValueError, struct.error) as err:
            bad[sub] = str(err)
            continue
        filename = f"Appearance_{sno}_Mesh_{sub}.glb"
        (out/filename).write_bytes(result)
        maps, variants, unavailable = save_maps(result,out/"Maps")
        report["exportedSubobjects"].append({"subobject":sub,"file":filename,"maps":maps,
                                             "lookCount":variants or 1,
                                             "missingMaterialMaps":unavailable})
    report.update(exportedAnimationCount=len(exported), skippedSubobjects=bad,
                  look=look, defaultAnimation=label)
    (out/"export-report.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    if not report["exportedSubobjects"]:
        raise ValueError("no output models; see export-report.json")
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("actor")
    p.add_argument("--cpk", action="append", type=Path, help="staged PS4 CPK, with --pack")
    p.add_argument("--pack", type=Path, help="desktop pack folder (Appearance, Material, Textures)")
    p.add_argument("--library", type=Path, help="a library folder (library.py index), PS4 or Switch")
    p.add_argument("--types", help="types277.json for a PS4 library (default: the index's)")
    p.add_argument("--out-dir", required=True, type=Path)
    p.add_argument("--look", default=0, type=int)
    p.add_argument("--all-looks", action="store_true")
    p.add_argument("--ffmpeg", default="ffmpeg")
    args = p.parse_args()
    if bool(args.library) == bool(args.cpk or args.pack) or (args.cpk and not args.pack):
        p.error("give --library, or --cpk with --pack")
    try:
        if args.library:
            import library_index
            library_index.outside_git(args.out_dir)
            lib = library_index.Library(args.library)
            try:
                source = LibrarySource(lib, args.types or lib.meta.get("types"))
                result = bundle(args.actor, source, source, args.out_dir, args.look, None, args.all_looks)
            finally:
                lib.close()
            print(f"{len(result['exportedSubobjects'])} mesh entries, "
                  f"{result['exportedAnimationCount']} animations each")
            return
        with ExitStack() as scopes:
            archives = []
            for path in args.cpk:
                archive = CPK(path)
                scopes.callback(archive.f.close)
                archives.append((path.name,archive))
            result = bundle(args.actor,archives,args.pack,args.out_dir,args.look,args.ffmpeg,args.all_looks)
        print(f"{len(result['exportedSubobjects'])} mesh entries, "
              f"{result['exportedAnimationCount']} animations each")
    except (OSError, ValueError, KeyError, struct.error, AssertionError) as err:
        p.exit(1,f"actor export: {err}\n")


if __name__ == "__main__":
    main()

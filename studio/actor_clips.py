#!/usr/bin/env python3
"""Catalog the PS4 animation references of one actor from staged CPKs."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import struct
import sys

import animation as ani

import recomp_tools
recomp_tools.use("port10")
from cpk import CPK, read_toc

GROUPS = {1: ("Actor", "acr"), 6: ("Anim", "ani"), 8: ("AnimSet", "ans")}


def typed_id(data, minimum, expected=None):
    if len(data) < 16+minimum or ani.uint(data,0) != 0xDEADBEEF:
        raise ValueError("unexpected definition header")
    found = ani.uint(data,16)
    if expected is not None and found != expected:
        raise ValueError("archive definition does not match its TOC entry")
    return found


def animset(data, expected):
    typed_id(data,0x1E0,expected)
    parent = struct.unpack_from("<i", data, 0x1C)[0]
    refs = {}
    for weapon in range(-1,28):
        pos = 0x20 if weapon < 0 else 0x30+weapon*16
        start, size = ani.block(data,pos,0x1E0)
        if not size:
            continue
        count = ani.uint(data,start,start+size)
        if size != 4+count*12:
            raise ValueError("unsupported AnimSet tag layout")
        for i in range(count):
            typ, tag, clip = struct.unpack_from("<IIi", data,start+4+i*12)
            if typ != 2:
                raise ValueError("unsupported AnimSet tag type")
            if clip >= 0:
                refs.setdefault(clip, []).append({"weapon": weapon, "tag": tag})
    return parent, refs


def catalog(archives, actor):
    # First archive listed wins on path collisions. Keep language archives out.
    members = {}
    for file, archive in archives:
        for i, name in enumerate(archive.names):
            group = name.partition("\\")[0].lower()
            if group in {"actor","animset","anim","coretoc.dat"}:
                members.setdefault(name.lower(),(file,archive,i))

    def load(name):
        item = members.get(name.lower())
        if item is None:
            raise ValueError(f"missing archive member: {name}")
        file, archive, i = item
        if archive.info(i)[1] > ani.MAX_ASSET:
            raise ValueError(f"archive member too large: {name}")
        return file, archive.get(i)

    return catalog_from(load, read_toc(load("CoreTOC.dat")[1]), actor)


def catalog_from(load, toc, actor):
    """load(path) -> (source label, bytes); toc: (group, sno, name) rows."""
    ids = {(g, i): name for g,i,name in toc if g in GROUPS}
    names = {name.lower(): i for (g,i),name in ids.items() if g==1}
    if actor.lower() not in names:
        raise ValueError("actor name is not indexed")
    aid = names[actor.lower()]

    def member(group, sno):
        name = ids.get((group,sno))
        if name is None:
            raise ValueError("SNO is missing from CoreTOC")
        folder, suffix = GROUPS[group]
        return name, f"{folder}\\{name}.{suffix}"

    name, path = member(1,aid)
    _, payload = load(path)
    typed_id(payload,0x6C,aid)
    app, aset = (struct.unpack_from("<i", payload,16+o)[0] for o in (0x14,0x68))
    refs, parents = {}, []
    while aset >= 0:
        if aset in parents or len(parents) >= 32:
            raise ValueError("invalid AnimSet parent chain")
        parents.append(aset)
        _, path = member(8,aset)
        parent, clip_refs = animset(load(path)[1],aset)
        for clip, why in clip_refs.items():
            refs.setdefault(clip,[]).extend(dict(animset=aset, **ref) for ref in why)
        aset = parent

    entries, payloads = [], {}
    for clip, refs_to in sorted(refs.items()):
        entry = {"sno":clip,"references":refs_to}
        try:
            title, path = member(6,clip)
            entry["name"] = title
            file, raw = load(path)
            typed_id(raw,0x38,clip)
            count = ani.uint(raw,16+0x20)
            if not 1 <= count <= 128:
                raise ValueError("unsupported permutation count")
            entry.update(archive=file, permutations=count)
            payloads[clip] = raw
        except (ValueError, struct.error) as err:
            entry["error"] = str(err)
        entries.append(entry)
    return {"actor":name,"actor_sno":aid,"appearance":app,"animsets":parents,"clips":entries}, payloads


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("actor")
    p.add_argument("--cpk", required=True, type=Path, action="append",
                   help="staged CPK path; repeat in priority order, CoreTOC required")
    p.add_argument("--extract-to", type=Path, help="new local directory for numbered native clips")
    args = p.parse_args()
    try:
        with ExitStack() as scopes:
            archives = []
            for path in args.cpk:
                archive = CPK(path)
                scopes.callback(archive.f.close)
                archives.append((path.name,archive))
            report, clips = catalog(archives,args.actor)
        if args.extract_to:
            args.extract_to.mkdir()
            for sno, data in clips.items():
                with (args.extract_to/f"{sno}.ani").open("xb") as f:
                    f.write(data)
        print(json.dumps(report,indent=2))
    except (OSError, ValueError, struct.error, AssertionError) as err:
        p.exit(1, f"actor clips: {err}\n")


if __name__ == "__main__":
    main()

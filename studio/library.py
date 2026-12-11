#!/usr/bin/env python3
"""The library: index a PS4 or Switch copy, export its files to open formats, check them.

    library.py index --copy PATH --out LIB [--platform ps4|switch] [--locale enUS]
    library.py groups LIB
    library.py search LIB TEXT
    library.py export LIB --id SNO|NAME [--group G] --format json --out DIR
    library.py export LIB --group G --all --format json --out DIR
    library.py roundtrip LIB [--group G ...] [--report FILE]
    library.py textures LIB [--id ...|--group Textures --all] --out DIR
    library.py sounds LIB [--id ...|--all] --out DIR
    library.py refs LIB                     build the "used by" graph
    library.py uses LIB SNO|NAME            what a file refers to
    library.py used-by LIB SNO|NAME         what refers to a file

The type tables (types277.json, written by an NSD3Recomp Loose Files build with
D3_DUMP_TYPES) come from --types or D3_TYPES; index remembers them. Everything is written
outside Git checkouts.
"""
import argparse
import json
import os
import struct
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import game_copy  # noqa: E402
import library_index  # noqa: E402
import platform_layout  # noqa: E402
import sno_json  # noqa: E402
import sno_types  # noqa: E402


def say(*a):
    print(*a, flush=True)


def load_types(lib, args):
    path = getattr(args, "types", None) or lib.meta.get("types") or sno_types.default_types_path()
    if not path:
        raise SystemExit("no type tables: pass --types types277.json or set D3_TYPES "
                         "(an NSD3Recomp Loose Files build writes them with D3_DUMP_TYPES)")
    return sno_types.Types(path)


def selected(lib, args):
    if getattr(args, "id", None):
        return [lib.find(args.id, args.group)]
    if getattr(args, "group", None) and getattr(args, "all", False):
        return lib.group(args.group)
    raise SystemExit("give --id, or --group with --all")


def safe_name(name):
    return "".join(c if c.isalnum() or c in "._- " else "_" for c in name)


def to_json(types, lib, entry):
    group = entry["group_name"]
    data, conversion = platform_layout.to_common(group, lib.read(entry), str(types.path))
    doc = sno_json.read(types, data, types.root(group))
    doc = {"group": group, "sno": entry["sno"], "name": entry["name"],
           "platform": lib.platform, **doc}
    if conversion:
        doc["layout_conversion"] = conversion
    return doc


def from_json(types, doc, keep_layout=True):
    """A document from to_json -> the file's bytes, in its platform's layout."""
    back = sno_json.write(types, doc, keep_layout=keep_layout)
    return platform_layout.from_common(back, doc.get("layout_conversion"), str(types.path))


def cmd_index(args):
    out = library_index.build(args.copy, args.out, args.platform, args.locale, say)
    if args.types:
        import sqlite3
        db = sqlite3.connect(out)
        db.execute("INSERT OR REPLACE INTO meta VALUES ('types', ?)", (str(Path(args.types).resolve()),))
        db.commit()
        db.close()


def cmd_groups(args):
    lib = library_index.Library(args.library)
    say(f"{'group':<4} {'name':<18} {'SNOs':>7} {'in archives':>11}")
    for g, name, total, found in lib.groups():
        say(f"{g:<4} {name:<18} {total:>7} {found:>11}")


def cmd_search(args):
    lib = library_index.Library(args.library)
    for r in lib.search(args.text, args.limit):
        say(f"{r['sno']:>7} {r['group_name']}/{r['name']}")


def cmd_export(args):
    lib = library_index.Library(args.library)
    out = library_index.outside_git(args.out)
    entries = selected(lib, args)
    if args.format != "json":
        raise SystemExit("export --format json (use textures, sounds or export_actor.py for models)")
    types = load_types(lib, args)
    ok = bad = 0
    for e in entries:
        folder = out / e["group_name"]
        folder.mkdir(parents=True, exist_ok=True)
        try:
            doc = to_json(types, lib, e)
        except (KeyError, ValueError, IndexError) as err:
            bad += 1
            say(f"  {e['group_name']}/{e['name']}: {err}")
            continue
        (folder / f"{safe_name(e['name'])}.json").write_text(json.dumps(doc, indent=1) + "\n")
        ok += 1
    say(f"{ok} exported, {bad} failed: {out}")
    return 1 if bad and not ok else 0


# Round trip: read, write back, compare. Runs in worker processes, one group slice each.
_W = {}


def _worker_init(library, types_path):
    _W["lib"] = library_index.Library(library)
    _W["types"] = sno_types.Types(types_path)


def _roundtrip_one(entry):
    lib, types = _W["lib"], _W["types"]
    try:
        data = lib.read(entry)
    except Exception as err:  # noqa: BLE001 - reported per file
        return ("unreadable", f"{type(err).__name__}: {err}", False)
    try:
        common, conversion = platform_layout.to_common(entry["group_name"], data, str(types.path))
        doc = sno_json.read(types, common, types.root(entry["group_name"]))
        if conversion:
            doc["layout_conversion"] = conversion
        text = json.dumps(doc)
        back = from_json(types, json.loads(text))
    except Exception as err:  # noqa: BLE001
        return ("export", f"{type(err).__name__}: {err}", False)
    if back == data:
        try:
            rule = from_json(types, json.loads(text), keep_layout=False) == data
        except Exception:  # noqa: BLE001
            rule = False
        return ("ok", None, rule)
    if len(back) != len(data):
        return ("differs", f"size {len(back)} != {len(data)}", False)
    first = next(i for i in range(len(data)) if back[i] != data[i])
    return ("differs", f"first difference at {first:#x}", False)


def _roundtrip_batch(entries):
    return [(e["sno"], e["name"]) + _roundtrip_one(e) for e in entries]


def cmd_roundtrip(args):
    lib = library_index.Library(args.library)
    types = load_types(lib, args)
    groups = args.group or [name for _, name, _, _ in lib.groups()]
    report = {"platform": lib.platform, "types": str(types.path), "groups": {}}
    started = time.time()
    with ProcessPoolExecutor(args.jobs, initializer=_worker_init,
                             initargs=(str(lib.folder), str(types.path))) as pool:
        for group in groups:
            entries = [e for e in lib.group(group) if e["archive"] is not None]
            if args.limit:
                entries = entries[:args.limit]
            missing = len(lib.group(group)) - len(entries) if not args.limit else 0
            batches = [entries[i:i + 64] for i in range(0, len(entries), 64)]
            counts = {"snos": len(entries), "ok": 0, "export": 0, "differs": 0, "unreadable": 0,
                      "layout_rule": 0, "not_in_archives": missing}
            failures = []
            for results in pool.map(_roundtrip_batch, batches):
                for sno, name, status, why, rule in results:
                    counts[status] += 1
                    counts["layout_rule"] += rule
                    if why and len(failures) < 200:
                        failures.append({"sno": sno, "name": name, "status": status, "why": why})
            counts["exported"] = counts["ok"] + counts["differs"]
            report["groups"][group] = {**counts, "failures": failures}
            say(f"{group:<18} {counts['snos']:>7} SNOs  exported {counts['exported']:>7}  "
                f"round trip {counts['ok']:>7}  failed {counts['snos'] - counts['ok']:>5}  "
                f"(rule alone {counts['layout_rule']:>7})"
                + (f"  e.g. {failures[0]['name']}: {failures[0]['why']}" if failures else ""))
    total = {k: sum(g[k] for g in report["groups"].values())
             for k in ("snos", "ok", "exported", "export", "differs", "unreadable", "layout_rule")}
    report["total"] = total
    report["seconds"] = round(time.time() - started, 1)
    say(f"total: {total['snos']} SNOs, {total['exported']} exported, {total['ok']} byte for byte "
        f"({total['layout_rule']} with the layout rule alone, {report['seconds']} s)")
    if args.report:
        Path(args.report).write_text(json.dumps(report, indent=1) + "\n")
    return 0 if total["ok"] == total["snos"] else 1


# Textures and sounds: decoded in worker processes, a batch of files each.
def _media_init(library, exe=None):
    _W["lib"] = library_index.Library(library)
    _W["exe"] = exe
    _W["sound"] = None


def _texture_batch(job):
    import texture_png
    entries, out, write = job
    lib = _W["lib"]
    results = []
    for e in entries:
        try:
            data = lib.read(e)
            fmt = texture_png.definition(data)["format"]
            png, what = texture_png.to_png(data, lib.platform)
            if write:
                (Path(out) / f"{safe_name(e['name'])}.png").write_bytes(png)
            results.append((e["name"], fmt, "ok", what))
        except Exception as err:  # noqa: BLE001 - reported per file
            results.append((e["name"], None, "failed", f"{type(err).__name__}: {err}"))
    return results


def _sound_batch(job):
    import sound_wav
    paths, out, write = job
    lib = _W["lib"]
    if _W["sound"] is None:
        _W["sound"] = sound_wav.Decoder(lib.platform, exe=_W["exe"])
    results = []
    for path in paths:
        try:
            data = lib.read_path(path)
            kind = "ogg" if path.lower().endswith(".ogg") else f"fsb codec {struct.unpack_from('<I', data, 24)[0]}"
            sounds = _W["sound"].file(path, data)
            if write:
                bank, file = path.split("\\")[1:3]
                folder = Path(out) / safe_name(bank)
                folder.mkdir(parents=True, exist_ok=True)
                stem = file.rsplit(".", 1)[0]
                for i, (name, wav) in enumerate(sounds):
                    label = stem if len(sounds) == 1 else f"{stem}_{i:02d}"
                    (folder / f"{label}.wav").write_bytes(wav)
            results.append((path, kind, "ok", len(sounds)))
        except Exception as err:  # noqa: BLE001
            results.append((path, None, "failed", f"{type(err).__name__}: {err}"))
    return results


def _run_media(lib, batch_fn, jobs, njobs, report_path, label, extra=()):
    counts, failures, kinds = {"files": 0, "ok": 0, "failed": 0}, [], {}
    started = time.time()
    with ProcessPoolExecutor(njobs, initializer=_media_init, initargs=(str(lib.folder), *extra)) as pool:
        for results in pool.map(batch_fn, jobs):
            for name, kind, status, what in results:
                counts["files"] += 1
                counts[status] += 1
                k = kinds.setdefault(str(kind), {"ok": 0, "failed": 0})
                k[status] += 1
                if status == "failed":
                    kk = kinds.setdefault("failed: " + what.split(":")[0], {"ok": 0, "failed": 0})
                    kk["failed"] += 1
                    if len(failures) < 300:
                        failures.append({"file": name, "why": what})
    counts["seconds"] = round(time.time() - started, 1)
    say(f"{label}: {counts['files']} files, {counts['ok']} decoded, {counts['failed']} failed "
        f"({counts['seconds']} s)")
    for k, v in sorted(kinds.items()):
        say(f"  {k:<40} ok {v['ok']:>7}  failed {v['failed']:>6}")
    for f in failures[:10]:
        say(f"  failed: {f['file']}: {f['why']}")
    if report_path:
        Path(report_path).write_text(json.dumps({"platform": lib.platform, **counts, "kinds": kinds,
                                                  "failures": failures}, indent=1) + "\n")
    return 0 if not counts["failed"] else 1


def cmd_textures(args):
    lib = library_index.Library(args.library)
    if not (args.out or args.check):
        raise SystemExit("give --out DIR, or --check to decode without writing")
    out = library_index.outside_git(args.out) / "Textures" if args.out else None
    if args.id:
        entries = [lib.find(args.id, "Textures")]
    else:
        entries = lib.group("Textures")
    if args.limit:
        entries = entries[:args.limit]
    if out and not args.check:
        out.mkdir(parents=True, exist_ok=True)
    jobs = [(entries[i:i + 32], str(out), not args.check) for i in range(0, len(entries), 32)]
    return _run_media(lib, _texture_batch, jobs, args.jobs, args.report, "textures")


def sound_files(lib, bank=None):
    """Every sound file of the archives (SoundBank\\<bank>\\0000.fsb or .ogg), newest copy."""
    paths = set()
    for a in lib.archives:
        for n in a.names():
            p = n.split("|")[0]
            if p.startswith("SoundBank\\") and p.count("\\") == 2 and p.lower().endswith((".fsb", ".ogg")):
                if bank is None or p.split("\\")[1].lower() == bank.lower():
                    paths.add(p)
    return sorted(paths)


def cmd_sounds(args):
    lib = library_index.Library(args.library)
    if not (args.out or args.check):
        raise SystemExit("give --out DIR, or --check to decode without writing")
    out = library_index.outside_git(args.out) / "Sounds" if args.out else None
    paths = sound_files(lib, args.bank)
    if args.limit:
        paths = paths[::max(1, len(paths) // args.limit)][:args.limit]
    if not paths:
        raise SystemExit("no sound files" + (f" in bank {args.bank}" if args.bank else ""))
    exe = args.exe or lib.program()
    jobs = [(paths[i:i + 16], str(out), not args.check) for i in range(0, len(paths), 16)]
    return _run_media(lib, _sound_batch, jobs, args.jobs, args.report, "sounds", (exe,))


# The "used by" graph: every file's SNO references, kept in the index.
def _refs_batch(entries):
    lib, types = _W["lib"], _W["types"]
    out, bad = [], []
    for e in entries:
        try:
            data, _ = platform_layout.to_common(e["group_name"], lib.read(e), str(types.path))
            refs = sno_json.references(types, data, types.root(e["group_name"]))
        except Exception as err:  # noqa: BLE001
            bad.append((e["sno"], f"{type(err).__name__}: {err}"))
            continue
        seen = {}
        for sno, field in refs:
            if sno != e["sno"]:
                seen.setdefault(sno, field)
        out.extend((e["sno"], dst, field) for dst, field in seen.items())
    return out, bad


def cmd_refs(args):
    lib = library_index.Library(args.library)
    types = load_types(lib, args)
    entries = [r for r in lib.db.execute(f"SELECT {lib.COLUMNS} FROM snos WHERE archive IS NOT NULL")]
    entries = [lib._row(r) for r in entries]
    groups = {sno: grp for sno, grp in lib.db.execute("SELECT sno, grp FROM snos")}
    batches = [entries[i:i + 128] for i in range(0, len(entries), 128)]
    started = time.time()
    rows, failed = [], []
    with ProcessPoolExecutor(args.jobs, initializer=_worker_init,
                             initargs=(str(lib.folder), str(types.path))) as pool:
        for out, bad in pool.map(_refs_batch, batches):
            rows.extend((s, d, groups[d], f) for s, d, f in out if d in groups)
            failed.extend(bad)
    lib.db.execute("DELETE FROM refs")
    lib.db.executemany("INSERT INTO refs VALUES (?, ?, ?, ?)", rows)
    lib.db.commit()
    say(f"{len(rows)} references between {len(entries)} files, {len(failed)} files unread "
        f"({time.time() - started:.0f} s)")
    return 0


def _show(lib, root, depth, direction):
    """Print the files root uses (or is used by) to depth levels, each file expanded once,
    where it is nearest to root. Returns every file reached."""
    if direction == "uses":
        q = "SELECT r.dst, s.group_name, s.name, r.field FROM refs r JOIN snos s ON s.sno = r.dst WHERE r.src = ?"
    else:
        q = "SELECT r.src, s.group_name, s.name, r.field FROM refs r JOIN snos s ON s.sno = r.src WHERE r.dst = ?"
    children, nearest, level = {}, {root: 0}, [root]
    for d in range(1, depth + 1):
        following = []
        for sno in level:
            children[sno] = sorted(lib.db.execute(q, (sno,)), key=lambda r: (r[1], r[2].lower()))
            for other, *_ in children[sno]:
                if other not in nearest:
                    nearest[other] = d
                    following.append(other)
        level = following
    expanded = {root}

    def walk(sno, d, indent):
        for other, group, name, field in children.get(sno, []):
            here = nearest[other] == d + 1 and other not in expanded and other in children
            more = other in children and children[other] and not here
            say(f"{indent}{group}/{name} ({other})  via {field}" + ("  ..." if more else ""))
            if here:
                expanded.add(other)
                walk(other, d + 1, indent + "  ")
    walk(root, 0, "  ")
    return set(nearest)


def _graph_cmd(direction):
    def run(args):
        lib = library_index.Library(args.library)
        if not lib.db.execute("SELECT count(*) FROM refs").fetchone()[0]:
            raise SystemExit("no reference graph yet: run library.py refs first")
        e = lib.find(args.target, args.group)
        say(f"{e['group_name']}/{e['name']} ({e['sno']}) {'uses' if direction == 'uses' else 'is used by'}:")
        reached = _show(lib, e["sno"], args.depth, direction) - {e["sno"]}
        if args.summary:
            counts = {}
            for sno in reached:
                group = lib.find(sno)["group_name"]
                counts[group] = counts.get(group, 0) + 1
            say("  " + ", ".join(f"{g} {n}" for g, n in sorted(counts.items())))
    return run


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("index", help="index a copy")
    s.add_argument("--copy", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--platform", choices=("ps4", "switch"))
    s.add_argument("--locale", default="enUS")
    s.add_argument("--types", help="types277.json to use with this library")
    s.set_defaults(func=cmd_index)

    s = sub.add_parser("groups", help="SNO counts per group")
    s.add_argument("library")
    s.set_defaults(func=cmd_groups)

    s = sub.add_parser("search", help="find SNOs by name")
    s.add_argument("library")
    s.add_argument("text")
    s.add_argument("--limit", type=int, default=50)
    s.set_defaults(func=cmd_search)

    s = sub.add_parser("export", help="export SNOs to JSON")
    s.add_argument("library")
    s.add_argument("--id")
    s.add_argument("--group")
    s.add_argument("--all", action="store_true")
    s.add_argument("--format", default="json")
    s.add_argument("--out", required=True)
    s.add_argument("--types")
    s.set_defaults(func=cmd_export)

    s = sub.add_parser("roundtrip", help="read and write back every file, compare byte for byte")
    s.add_argument("library")
    s.add_argument("--group", action="append")
    s.add_argument("--limit", type=int, default=0, help="files per group (0: all)")
    s.add_argument("--jobs", type=int, default=os.cpu_count())
    s.add_argument("--report")
    s.add_argument("--types")
    s.set_defaults(func=cmd_roundtrip)

    s = sub.add_parser("textures", help="textures to PNG")
    s.add_argument("library")
    s.add_argument("--id")
    s.add_argument("--all", action="store_true")
    s.add_argument("--out")
    s.add_argument("--check", action="store_true", help="decode only, write nothing")
    s.add_argument("--limit", type=int, default=0)
    s.add_argument("--jobs", type=int, default=os.cpu_count())
    s.add_argument("--report")
    s.set_defaults(func=cmd_textures)

    s = sub.add_parser("sounds", help="sound banks and music to WAV")
    s.add_argument("library")
    s.add_argument("--bank", help="one bank (the folder name under SoundBank)")
    s.add_argument("--all", action="store_true")
    s.add_argument("--out", required=True)
    s.add_argument("--exe", help="Switch: the game's exefs/main (found beside the romfs)")
    s.add_argument("--check", action="store_true", help="decode only, write nothing")
    s.add_argument("--limit", type=int, default=0)
    s.add_argument("--jobs", type=int, default=os.cpu_count())
    s.add_argument("--report")
    s.set_defaults(func=cmd_sounds)

    s = sub.add_parser("refs", help="build the reference (\"used by\") graph")
    s.add_argument("library")
    s.add_argument("--jobs", type=int, default=os.cpu_count())
    s.add_argument("--types")
    s.set_defaults(func=cmd_refs)

    for direction in ("uses", "used-by"):
        s = sub.add_parser(direction, help=f"what a file {'refers to' if direction == 'uses' else 'is referred to by'}")
        s.add_argument("library")
        s.add_argument("target", help="SNO id or name (Group/Name when the name is in several groups)")
        s.add_argument("--group")
        s.add_argument("--depth", type=int, default=1, help="follow references this many steps")
        s.add_argument("--summary", action="store_true", help="also count every file listed, by group")
        s.set_defaults(func=_graph_cmd(direction))

    for extra in _EXTRA:
        extra(sub)
    args = p.parse_args(argv)
    try:
        return args.func(args) or 0
    except (KeyError, ValueError) as err:
        p.exit(1, f"library: {err}\n")


_EXTRA = []

if __name__ == "__main__":
    sys.exit(main())

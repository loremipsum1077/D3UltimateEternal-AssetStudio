#!/usr/bin/env python3
"""The studio's wizards from the command line (the Blender add-on runs the same ones).

    studio.py shelves                                    every shelf and whether it has a wizard
    studio.py steps monster                              a wizard's steps and fields
    studio.py new monster PROJECT [--set key=value ...]  a new project file, defaults filled in
    studio.py set PROJECT key=value ...                  change a project's inputs
    studio.py validate PROJECT --library LIB --build ps4|switch [--pack DIR] [--body DIR]
    studio.py stage PROJECT --library LIB --build ... --body DIR --out OVERLAY
    studio.py launch OVERLAY --game BUILD/d3 [--save DIR] [--log FILE]
    studio.py recipe pack|check|show|build ...           share projects as a recipe (recipe.py)

--body is a body exported from Blender (mesh.json, rig.json, atlas.rgba), as the add-on's
Stage and the sample scripts write. A stock reference is given as Group/Name or a number:
--set start_from=Actor/Skeleton_A. Everything written goes outside Git checkouts.
"""
import argparse
import importlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from wizard.context import Context  # noqa: E402
from wizard.gamedata import GameData  # noqa: E402
from wizard.overlay import Target  # noqa: E402
from wizard.project import Project  # noqa: E402
from wizard import shelves  # noqa: E402


def say(*a):
    print(*a, flush=True)


def open_data(args):
    if not getattr(args, "library", None):
        return None
    import library_index
    import sno_types
    lib = library_index.Library(args.library)
    types = args.types or lib.meta.get("types") or sno_types.default_types_path()
    if not types:
        raise SystemExit("no type tables: pass --types or index the library with --types")
    named = sno_types.Types(types)
    if not named.named:
        raise ValueError(sno_types.DECOMP_NEEDED)
    return GameData(lib, named)


def context(args, wizard):
    gd = open_data(args)
    target = Target(args.build, Path(args.pack) if args.pack else None) if getattr(args, "build", None) else None
    body = None
    if getattr(args, "body", None):
        body = importlib.import_module(f"wizard.{wizard.shelf}").load_body(args.body)
    from wizard.registry import Registry, project_key
    project = getattr(args, "project", None)
    folder = getattr(args, "work", None) or (Path(project).expanduser().resolve().parent if project else None)
    registry = Registry(folder) if folder else None
    key = project_key(project) if project else None
    return Context(gd, target, body=body, wizard=wizard, registry=registry, project_key=key)


def assign(project, wizard, pairs, ctx):
    for pair in pairs or []:
        key, _, value = pair.partition("=")
        f = wizard.field(key)
        if f.kind == "stock":
            if ctx is None or ctx.gamedata is None:
                raise SystemExit(f"{key}: give --library to pick a stock {f.group}")
            name = value.split("/", 1)[-1]
            try:
                value = ctx.gamedata.ref(f.group, int(name) if name.isdigit() else name)
            except KeyError:
                raise SystemExit(f"{key}: no {f.group} file named {name!r} in the library "
                                 f"(library.py search finds names)") from None
            project.stock[key] = value
        elif f.kind in ("int", "frame"):
            project.inputs[key] = int(value)
        elif f.kind == "float":
            project.inputs[key] = float(value)
        elif f.kind == "bool":
            project.inputs[key] = value.lower() in ("1", "true", "yes", "on")
        else:
            project.inputs[key] = value


def fill(project, wizard, ctx):
    values = wizard.defaults(ctx, {**project.inputs, **project.stock})
    for f in wizard.fields:
        if f.key in values and project.get(f.key) is None:
            if f.kind == "stock":
                project.stock[f.key] = values[f.key]
            else:
                project.inputs[f.key] = values[f.key]


def report(issues):
    for i in issues:
        say(f"  {i.level}: {i}")
    errors = [i for i in issues if i.level == "error"]
    say("ok" if not errors else f"{len(errors)} problem(s)")
    return 1 if errors else 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["recipe"]:
        import recipe
        return recipe.main(argv[1:])
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("shelves")
    s = sub.add_parser("steps")
    s.add_argument("shelf")

    def data_args(s):
        s.add_argument("--library")
        s.add_argument("--types")
        s.add_argument("--build", choices=("ps4", "switch"))
        s.add_argument("--pack", help="the PS4 pack folder, for --build ps4")
        s.add_argument("--body", help="a body exported from Blender")
        s.add_argument("--work", help="your work folder, where the ID registry (id_registry.json) "
                       "keeps every project's IDs (default: the project file's folder)")

    s = sub.add_parser("new")
    s.add_argument("shelf")
    s.add_argument("project")
    s.add_argument("--set", action="append")
    data_args(s)
    s = sub.add_parser("set")
    s.add_argument("project")
    s.add_argument("pairs", nargs="+")
    data_args(s)
    for name in ("validate", "stage"):
        s = sub.add_parser(name)
        s.add_argument("project")
        data_args(s)
        if name == "stage":
            s.add_argument("--out", required=True)
    s = sub.add_parser("launch")
    s.add_argument("overlay")
    s.add_argument("--game", required=True)
    s.add_argument("--save")
    s.add_argument("--log")
    s.add_argument("--world", help="where the hero starts (default: the plan's, a monster's zone)")
    s.add_argument("--hero", default="monk")
    args = p.parse_args(argv)

    if args.cmd == "shelves":
        for sh in shelves.shelves():
            state = "wizard" if sh.ready else f"browse only (wizard in phase {sh.phase})"
            say(f"{sh.key:<10} {sh.title:<10} {state:<34} {', '.join(sh.groups)}")
        return 0
    if args.cmd == "steps":
        wizard = shelves.shelf(args.shelf).wizard
        if wizard is None:
            raise SystemExit(f"the {args.shelf} shelf's wizard is coming later")
        for i, step in enumerate(wizard.steps, 1):
            say(f"{i}. {step.title}" + (f"  ({step.help})" if step.help else ""))
            for f in step.fields:
                extra = f" [{f.group}]" if f.group else ""
                say(f"     {f.key:<16} {f.kind:<7}{extra} {f.label}" + ("" if f.required else " (optional)"))
        return 0
    if args.cmd == "launch":
        from wizard.launch import launch
        proc, save = launch(args.game, args.overlay, args.save, args.world, args.hero, log=args.log)
        say(f"started {args.game} (pid {proc.pid}) with save {save}")
        # The plan's commands go in once a hero is in the game; this waits for the game to end.
        return proc.wait()

    if args.cmd == "new":
        project = Project(args.shelf)
    else:
        project = Project.load(args.project)
    wizard = shelves.shelf(project.shelf).wizard
    if wizard is None:
        raise SystemExit(f"the {project.shelf} shelf's wizard is coming later")
    ctx = context(args, wizard)
    if args.cmd in ("new", "set"):
        assign(project, wizard, args.set if args.cmd == "new" else args.pairs, ctx)
        fill(project, wizard, ctx)
        project.save(args.project)
        say(f"wrote {args.project}")
        return 0
    issues = wizard.validate({**project.inputs, **project.stock}, ctx)
    if args.cmd == "validate" or any(i.level == "error" for i in issues):
        return report(issues)
    writer = wizard.writer(project, ctx.gamedata, ctx.target, ctx.body)
    out = writer.stage(args.out, ctx.registry, ctx.project_key, getattr(args, "body", None))
    say(f"staged {len(writer.planned())} new files in {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

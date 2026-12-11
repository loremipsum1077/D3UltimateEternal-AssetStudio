#!/usr/bin/env python3
"""Recipes: one shareable file per project or bundle, rebuilt from the recipient's own copy.

A recipe holds only what its maker made and chose: each project's answers (project.py: their
inputs and the IDs and names of the stock files they picked), the files they brought from
Blender (their meshes, rigs, clips, pictures and layouts) and their sound files. It never holds
a game file or anything made from one: the overlay a project staged is not in it, and whoever
builds the recipe stages every project again from their own copy, PS4 or Switch.

    recipe.py pack OVERLAY [OVERLAY ...] --out NAME.d3recipe [--name TEXT] [--zip]
    recipe.py check RECIPE [--library LIB]
    recipe.py build RECIPE --library LIB --build ps4|switch [--pack DIR] --work DIR

`pack` starts from the overlays the projects staged (each keeps its project and its inputs in
studio_inputs/) and follows the overlays a project uses (a Place's monsters, a Monster's
effect), so a bundle is packed from its last project. `check` runs the repository's leak guard
on every file of the recipe and the recipe's own checks. `build` stages each project in turn,
each on the overlays of those it needs, and prints the last one's folder for `studio.py launch`.

A recipe is a folder (or the same folder zipped) of text only:

    recipe.json              format, version, name, the copy it was made on, the studio's
                             version, and the projects in the order they build: each one's
                             shelf, the projects it needs, and its inputs with their SHA-256
    projects/<id>.json       a project file; a folder or file a field names is written as
                             "@project:<id>" (that project's overlay) or "@input:<path>"
    inputs/<id>/<path>.b64   an input file, zlib-compressed and in base64, in parts of
                             at most 384 KiB (<path>.b64, <path>.2.b64, ...)
"""
import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import zlib
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

FORMAT = "d3-studio-recipe"
VERSION = 1
PART = 384 * 1024
INPUTS = "studio_inputs"
REF_PROJECT, REF_INPUT = "@project:", "@input:"
# What an input may be, by its name: what the studio's exports write, and sound files.
INPUT_KINDS = {".json": "json", ".png": "png", ".rgba": "rgba", ".ogg": "ogg", ".wav": "wav",
               ".flac": "flac", ".mp3": "mp3", ".txt": "text"}
MAX_INPUT = 64 * 1024 * 1024
# Bytes that start a game file, an archive or a program: never an input of a user's own.
GAME_MAGIC = (b"\xef\xbe\xad\xde", b"\xd4\xc3\xb2\xa1", b"PK\x03\x04", b"\x7fELF", b"NSO0",
              b"PFS0", b"\x7fCNT", b"DDS ", b"FSB5", b"glTF", b"BLENDER")


class RecipeError(ValueError):
    pass


def studio_version():
    from version import VERSION as v
    return v


# Private details a recipe must not carry: paths of a computer, its name, its user's name.
def private_patterns():
    import getpass
    import socket
    pats = [r"/Users/[^/\s\"']+", r"/home/[^/\s\"']+", r"[A-Za-z]:\\\\", r"\\\\Users\\\\",
            r"(^|[\s\"'])~/", r"/Volumes/", r"/private/", r"/tmp/", r"/var/folders/"]
    words = set()
    try:
        words.add(getpass.getuser())
    except Exception:  # noqa: BLE001
        pass
    for name in (socket.gethostname(), socket.gethostname().split(".")[0]):
        if name:
            words.add(name)
    for w in words:
        if len(w) >= 4 and w.lower() not in ("root", "user", "admin", "localhost", "runner"):
            pats.append(re.escape(w))
    return [re.compile(p, re.IGNORECASE) for p in pats]


def private_hits(text, patterns=None):
    patterns = patterns or private_patterns()
    return sorted({m.group(0).strip() for p in patterns for m in p.finditer(text)})


# Packing.
def _manifest(folder):
    from wizard.overlay import read_manifest
    m = read_manifest(folder)
    if m is None or "project" not in m:
        raise RecipeError(f"{folder}: not an overlay a studio project staged")
    if "inputs" not in m:
        raise RecipeError(f"{folder}: staged by an older studio, which did not keep its inputs; "
                          "stage the project again")
    return m


def _ident(manifest, taken):
    inputs = manifest["project"].get("inputs", {})
    base = re.sub(r"[^a-z0-9]+", "-", str(inputs.get("asset_name") or manifest["shelf"]).lower()).strip("-")
    base = base or manifest["shelf"]
    name, n = base, 2
    while name in taken:
        name, n = f"{base}-{n}", n + 1
    return name


def digest(data):
    """An input's SHA-256, in base64 (a long hex number would look like a key to the leak guard)."""
    return "sha256-" + base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")


def _encode(data):
    text = base64.b64encode(zlib.compress(data, 9)).decode()
    return [text[i:i + PART] for i in range(0, len(text), PART)] or [""]


def _part_name(rel, n):
    return f"{rel}.b64" if n == 0 else f"{rel}.{n + 1}.b64"


def collect(overlays):
    """The projects behind the overlays and every overlay they use, dependencies first:
    [{"id", "folder", "manifest", "needs"}]."""
    from wizard import shelves
    order, by_folder = [], {}

    def visit(folder, trail):
        folder = Path(folder).expanduser().resolve()
        if folder in by_folder:
            return by_folder[folder]["id"]
        if folder in trail:
            raise RecipeError(f"{folder}: the projects use each other in a circle")
        manifest = _manifest(folder)
        wizard = shelves.shelf(manifest["shelf"]).wizard
        values = {**manifest["project"].get("inputs", {}), **manifest["project"].get("stock", {})}
        needs = []
        for f in wizard.fields:
            if f.kind == "folder" and values.get(f.key) and f.shown(values):
                needs.append((f.key, visit(values[f.key], trail | {folder})))
        entry = {"id": _ident(manifest, {e["id"] for e in order}), "folder": folder,
                 "manifest": manifest, "needs": needs}
        by_folder[folder] = entry
        order.append(entry)
        return entry["id"]

    for o in overlays:
        visit(o, frozenset())
    return order


def pack(overlays, out, name=None, zip_too=False):
    """Writes a recipe folder `out` (new) from staged overlays; returns its path."""
    from wizard import shelves
    from wizard.project import Project
    out = Path(out)
    if out.exists():
        raise RecipeError(f"{out} exists: choose a new name")
    entries = collect(overlays)
    made_on = {e["manifest"].get("build") for e in entries}
    if len(made_on) != 1:
        raise RecipeError("the overlays were staged for different builds: stage them for one")
    tmp = Path(tempfile.mkdtemp(prefix="d3-recipe-"))
    try:
        (tmp / "projects").mkdir()
        listed = []
        for e in entries:
            project = Project.from_json(e["manifest"]["project"])
            wizard = shelves.shelf(project.shelf).wizard
            values = {**project.inputs, **project.stock}
            needs = dict(e["needs"])
            for f in wizard.fields:
                v = project.inputs.get(f.key)
                if f.kind == "folder" and v:
                    project.inputs[f.key] = REF_PROJECT + needs[f.key] if f.shown(values) else None
                elif f.kind == "file" and v:
                    rel = f"files/{f.key}/{Path(v).name}"
                    if f.shown(values) and (e["folder"] / INPUTS / rel).is_file():
                        project.inputs[f.key] = REF_INPUT + rel
                    elif f.shown(values):
                        raise RecipeError(f"{e['id']}: {f.key} names a file the overlay did not keep; "
                                          "stage the project again")
                    else:
                        project.inputs[f.key] = None
            project.inputs = {k: v for k, v in project.inputs.items() if v is not None}
            (tmp / "projects" / f"{e['id']}.json").write_text(
                json.dumps(project.to_json(), indent=1) + "\n", encoding="utf-8")
            inputs = {}
            for rel in e["manifest"].get("inputs", []):
                src = e["folder"] / INPUTS / rel
                data = src.read_bytes()
                inputs[rel] = digest(data)
                for n, text in enumerate(_encode(data)):
                    dst = tmp / "inputs" / e["id"] / _part_name(rel, n)
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_text(text + "\n", encoding="ascii")
            listed.append({"id": e["id"], "shelf": project.shelf, "project": f"projects/{e['id']}.json",
                           "needs": sorted({v for _, v in e["needs"]}), "inputs": inputs})
        doc = {"format": FORMAT, "version": VERSION,
               "name": name or listed[-1]["id"], "made_on": made_on.pop(),
               "studio": studio_version(), "projects": listed, "root": listed[-1]["id"]}
        (tmp / "recipe.json").write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
        problems = check(tmp)
        if problems:
            raise RecipeError("the recipe would not pass its check:\n  " + "\n  ".join(problems))
        import library_index
        library_index.outside_git(out.parent)
        shutil.copytree(tmp, out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if zip_too:
        make_zip(out)
    return out


def make_zip(folder):
    import zipfile
    folder = Path(folder)
    path = folder.with_name(folder.name + ".zip")
    with zipfile.ZipFile(path, "x", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(folder.rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(folder).as_posix())
    return path


# Opening.
class Opened:
    """A recipe folder, or a zip unpacked into a temporary folder (removed by close())."""

    def __init__(self, path):
        path = Path(path).expanduser()
        self.tmp = None
        if path.is_file():
            import zipfile
            self.tmp = Path(tempfile.mkdtemp(prefix="d3-recipe-"))
            with zipfile.ZipFile(path) as z:
                for info in z.infolist():
                    name = info.filename
                    if name.startswith("/") or ".." in Path(name).parts or "\\" in name:
                        raise RecipeError(f"{path.name}: a file outside the recipe ({name})")
                    if info.file_size > MAX_INPUT:
                        raise RecipeError(f"{path.name}: {name} is too big for a recipe")
                z.extractall(self.tmp)
            self.folder = self.tmp
        elif path.is_dir():
            self.folder = path
        else:
            raise RecipeError(f"no recipe at {path}")
        try:
            self.doc = json.loads((self.folder / "recipe.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as err:
            self.close()
            raise RecipeError(f"{path}: no readable recipe.json ({err})") from None

    def close(self):
        if self.tmp is not None:
            shutil.rmtree(self.tmp, ignore_errors=True)
            self.tmp = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def project(self, entry):
        from wizard.project import Project
        return Project.load(self.folder / entry["project"])

    def input(self, entry, rel):
        parts, n = [], 0
        while True:
            p = self.folder / "inputs" / entry["id"] / _part_name(rel, n)
            if not p.is_file():
                break
            parts.append(p.read_text(encoding="ascii").strip())
            n += 1
        if not parts:
            raise RecipeError(f"{entry['id']}: the input {rel} is missing")
        try:
            data = zlib.decompress(base64.b64decode("".join(parts), validate=True))
        except (ValueError, zlib.error) as err:
            raise RecipeError(f"{entry['id']}: the input {rel} does not decode ({err})") from None
        if digest(data) != entry["inputs"][rel]:
            raise RecipeError(f"{entry['id']}: the input {rel} is not what was packed")
        return data


# Checking.
def _input_problem(rel, data):
    """Why an input cannot be one of the user's own, or None."""
    kind = INPUT_KINDS.get(Path(rel).suffix.lower())
    if kind is None:
        return f"{rel}: not a kind of file the studio's exports write"
    if len(data) > MAX_INPUT:
        return f"{rel}: over {MAX_INPUT // (1024 * 1024)} MiB"
    for magic in GAME_MAGIC:
        if data.startswith(magic):
            return f"{rel}: starts like a game file, an archive or a program"
    if kind == "json":
        try:
            doc = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return f"{rel}: not JSON"
        return _json_problem(rel, doc)
    if kind == "png" and not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return f"{rel}: not a PNG picture"
    if kind == "ogg" and not data.startswith(b"OggS"):
        return f"{rel}: not an Ogg sound"
    if kind == "wav" and not (data.startswith(b"RIFF") and data[8:12] == b"WAVE"):
        return f"{rel}: not a WAV sound"
    if kind == "flac" and not data.startswith(b"fLaC"):
        return f"{rel}: not a FLAC sound"
    if kind == "rgba":
        import math
        side = math.isqrt(len(data) // 4)
        if side * side * 4 != len(data) or side > 2048:
            return f"{rel}: not a square RGBA picture"
    if kind == "text":
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            return f"{rel}: not text"
        if "\0" in text:
            return f"{rel}: not text"
    return None


def _json_problem(rel, doc):
    """The studio's JSON exports have known shapes; anything else is refused."""
    name = Path(rel).name
    if not isinstance(doc, dict):
        return f"{rel}: not one of the studio's exports"
    if "vertices" in doc and "triangles" in doc:
        return None                                     # a mesh (blender_export_mesh)
    if "joints" in doc:
        return None                                     # a rig and its clips (blender_body)
    if "scenes" in doc and "placed" in doc:
        return None                                     # a place's layout
    if "frames" in doc and "rest" in doc:
        return None                                     # an action sampled from Blender
    if name == "meshes.json" and all(k.isdigit() for k in doc):
        return None                                     # a Look's reshaped meshes (refused later)
    return f"{rel}: not one of the studio's exports"


def check(path, gamedata=None):
    """Problems with a recipe, as text: an empty list means it may be shared."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    import leak_guard
    from wizard import shelves
    from wizard.project import Project, ProjectError
    problems = []
    try:
        opened = Opened(path)
    except RecipeError as err:
        return [str(err)]
    with opened:
        root, doc = opened.folder, opened.doc
        patterns = private_patterns()
        # 1. The leak guard, on every file as it would be committed, and only known files.
        for f in sorted(root.rglob("*")):
            if f.is_dir():
                continue
            rel = f.relative_to(root).as_posix()
            data = f.read_bytes()
            for why in leak_guard.problems(Path(rel), data, set()):
                problems.append(f"leak guard: {rel}: {why}")
            if not (rel == "recipe.json" or re.fullmatch(r"projects/[a-z0-9-]+\.json", rel)
                    or re.fullmatch(r"inputs/[a-z0-9-]+/.+\.b64", rel)):
                problems.append(f"{rel}: not a part of a recipe")
            if f.suffix == ".json":
                for hit in private_hits(data.decode("utf-8", "replace"), patterns):
                    problems.append(f"{rel}: holds a private detail ({hit})")
        # 2. The recipe's own record.
        if doc.get("format") != FORMAT:
            return problems + ["recipe.json: not a D3 Studio recipe"]
        if type(doc.get("version")) is not int or doc["version"] > VERSION:
            return problems + [f"recipe.json: version {doc.get('version')}; this studio reads up to {VERSION}"]
        if doc.get("made_on") not in ("ps4", "switch"):
            problems.append("recipe.json: made_on is ps4 or switch")
        ids = [e.get("id") for e in doc.get("projects", [])]
        if not ids or len(set(ids)) != len(ids) or doc.get("root") not in ids:
            return problems + ["recipe.json: the projects are not listed right"]
        seen = set()
        for e in doc["projects"]:
            for need in e.get("needs", []):
                if need not in seen:
                    problems.append(f"{e['id']}: needs {need}, which does not build before it")
            seen.add(e["id"])
            # 3. Each project: answers and stock references only, paths only as references.
            try:
                project = opened.project(e)
            except (OSError, ProjectError, ValueError) as err:
                problems.append(f"{e['id']}: {err}")
                continue
            if project.shelf != e.get("shelf"):
                problems.append(f"{e['id']}: the project is a {project.shelf}, the recipe says {e.get('shelf')}")
            try:
                wizard = shelves.shelf(project.shelf).wizard
            except KeyError:
                problems.append(f"{e['id']}: no {project.shelf} shelf in this studio")
                continue
            for f in wizard.fields:
                v = project.inputs.get(f.key)
                if f.kind in ("folder", "file") and v:
                    if f.kind == "folder" and not (isinstance(v, str) and v.startswith(REF_PROJECT)
                                                   and v[len(REF_PROJECT):] in e.get("needs", [])):
                        problems.append(f"{e['id']}: {f.key} is not one of the recipe's projects")
                    if f.kind == "file" and not (isinstance(v, str) and v.startswith(REF_INPUT)
                                                 and v[len(REF_INPUT):] in e.get("inputs", {})):
                        problems.append(f"{e['id']}: {f.key} is not one of the recipe's inputs")
            # 4. Each input: one of the studio's exports or a sound, not a game file.
            for rel in e.get("inputs", {}):
                if not re.fullmatch(r"(body|files)/[A-Za-z0-9_./ -]+", rel) or ".." in rel.split("/"):
                    problems.append(f"{e['id']}: input {rel}: not a place inputs go")
                    continue
                try:
                    data = opened.input(e, rel)
                except RecipeError as err:
                    problems.append(str(err))
                    continue
                why = _input_problem(rel, data)
                if why:
                    problems.append(f"{e['id']}: {why}")
                elif rel.endswith(".json"):
                    for hit in private_hits(data.decode("utf-8", "replace"), patterns):
                        problems.append(f"{e['id']}: {rel} holds a private detail ({hit})")
            problems += [f"{e['id']}: {m}" for m in derived(project, e, opened, gamedata)]
    return problems


def derived(project, entry, opened, gamedata=None):
    """What in a project's inputs is the game's own work rather than the user's: those inputs
    a shelf makes by changing a stock file in Blender. Checked against the maker's library
    when there is one (pictures painted over a stock map)."""
    out = []
    inputs = entry.get("inputs", {})
    if project.shelf == "look" and "body/meshes.json" in inputs:
        out.append("a reshaped stock mesh is the game's mesh with your changes: a recipe cannot "
                   "carry it (leave Map and mesh changes to pictures of your own, or share the project file)")
    if project.shelf == "animation" and any(r.startswith("body/") and r.endswith(".json") for r in inputs):
        out.append("an edited stock clip is the game's animation with your changes: a recipe "
                   "cannot carry it (a clip copied as it is needs no Blender action)")
    if gamedata is not None and project.shelf == "look":
        for rel in inputs:
            if rel.startswith("body/map") and rel.endswith(".png"):
                key = Path(rel).stem
                stock = project.stock.get(f"{key}_from")
                if stock and _similar_to_stock(opened.input(entry, rel), gamedata, stock):
                    out.append(f"{rel}: the picture is the stock map {stock['name']} painted over; "
                               "a recipe can carry only pictures of your own")
    return out


def _similar_to_stock(png, gamedata, ref):
    """Whether a picture is mostly a stock texture (compared small, in grey)."""
    try:
        import numpy as np
        import texture_png
        import texture_writer
        mine = texture_writer.read_png(png)
        theirs, _ = texture_png.image(gamedata.lib.read(gamedata.entry("Textures", ref["sno"])), gamedata.platform)
    except Exception:  # noqa: BLE001 - a picture the check cannot compare is let through
        return False

    def small(a):
        a = np.asarray(a, dtype=np.float32)[..., :3].mean(axis=2)
        h, w = a.shape
        ys = (np.arange(32) * h // 32)
        xs = (np.arange(32) * w // 32)
        a = a[ys][:, xs]
        return (a - a.mean()) / (a.std() + 1e-6)
    return float((small(mine) * small(theirs)).mean()) > .85


# Building.
def build(path, gamedata, target, work, progress=print):
    """Stages every project of a recipe from the recipient's own copy; returns the last overlay."""
    import importlib
    from wizard import shelves
    from wizard.registry import Registry, project_key
    import library_index
    work = library_index.outside_git(Path(work).expanduser())
    problems = check(path)
    if problems:
        raise RecipeError("the recipe does not pass its check:\n  " + "\n  ".join(problems))
    with Opened(path) as opened:
        doc = opened.doc
        base = work / f"{re.sub(r'[^A-Za-z0-9_-]+', '-', doc['name'])}-{target.kind}"
        n = 2
        while base.exists():
            base = base.with_name(f"{base.name.rsplit('~', 1)[0]}~{n}")
            n += 1
        base.mkdir(parents=True)
        registry = Registry(work)
        overlays = {}
        for e in doc["projects"]:
            project = opened.project(e)
            here = base / e["id"]
            here.mkdir()
            for rel in e["inputs"]:
                dst = here / "inputs" / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(opened.input(e, rel))
            wizard = shelves.shelf(project.shelf).wizard
            for f in wizard.fields:
                v = project.inputs.get(f.key)
                if isinstance(v, str) and v.startswith(REF_PROJECT):
                    project.inputs[f.key] = str(overlays[v[len(REF_PROJECT):]])
                elif isinstance(v, str) and v.startswith(REF_INPUT):
                    project.inputs[f.key] = str(here / "inputs" / v[len(REF_INPUT):])
            # Stock files by name in this copy: the same names on PS4 and Switch.
            for key, ref in list(project.stock.items()):
                try:
                    project.stock[key] = gamedata.ref(ref["group"], ref["name"] or ref["sno"])
                except KeyError:
                    try:
                        project.stock[key] = gamedata.ref(ref["group"], ref["sno"])
                    except KeyError:
                        raise RecipeError(f"{e['id']}: this copy has no {ref['group']} {ref['name']}") from None
            key = project_key(here / f"{e['id']}.d3studio.json")
            block = getattr(wizard.writer, "block", None)
            first = project.inputs.get("first_id")
            if block and first is not None and registry.issue(int(first), block, key):
                project.inputs["first_id"] = registry.next_free(block, key)
                progress(f"{e['id']}: IDs moved to {project.inputs['first_id']} (the first were taken here)")
            project.save(here / f"{e['id']}.d3studio.json")
            body, body_folder = None, None
            if (here / "inputs" / "body").is_dir():
                body_folder = here / "inputs" / "body"
                module = importlib.import_module(f"wizard.{project.shelf}")
                body = module.load_body(body_folder)
            from wizard.context import Context
            ctx = Context(gamedata, target, body=body, wizard=wizard, registry=registry, project_key=key)
            issues = [i for i in wizard.validate({**project.inputs, **project.stock}, ctx) if i.level == "error"]
            if issues:
                raise RecipeError(f"{e['id']}: " + "; ".join(map(str, issues)))
            writer = wizard.writer(project, gamedata, target, body)
            found = [i for i in writer.issues() if i.level == "error"]
            if found:
                raise RecipeError(f"{e['id']}: " + "; ".join(map(str, found)))
            out = writer.stage(here / "overlay", registry, key, body_folder)
            overlays[e["id"]] = out
            progress(f"{e['id']}: staged {len(writer.planned())} new files ({project.shelf})")
        return overlays[doc["root"]]


def describe(path):
    with Opened(path) as opened:
        d = opened.doc
        lines = [f"{d.get('name')}: made on {d.get('made_on')} data with studio {d.get('studio')}"]
        for e in d.get("projects", []):
            needs = f", needs {', '.join(e['needs'])}" if e.get("needs") else ""
            lines.append(f"  {e['id']} ({e['shelf']}): {len(e.get('inputs', {}))} input file(s){needs}")
        return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("pack")
    s.add_argument("overlays", nargs="+")
    s.add_argument("--out", required=True)
    s.add_argument("--name")
    s.add_argument("--zip", action="store_true", help="also write OUT.zip")
    s = sub.add_parser("check")
    s.add_argument("recipe")
    s.add_argument("--library", help="also compare its pictures with the stock maps they replace")
    s.add_argument("--types")
    s = sub.add_parser("show")
    s.add_argument("recipe")
    s = sub.add_parser("build")
    s.add_argument("recipe")
    s.add_argument("--library", required=True)
    s.add_argument("--types")
    s.add_argument("--build", required=True, choices=("ps4", "switch"))
    s.add_argument("--pack", help="the PS4 pack folder, for --build ps4")
    s.add_argument("--work", required=True, help="a folder outside Git for the staged overlays")
    a = p.parse_args(argv)
    try:
        if a.cmd == "pack":
            out = pack(a.overlays, a.out, a.name, a.zip)
            print(describe(out))
            print(f"wrote {out}" + (f" and {out}.zip" if a.zip else ""))
            return 0
        if a.cmd == "show":
            print(describe(a.recipe))
            return 0
        import studio
        gd = studio.open_data(a) if getattr(a, "library", None) else None
        if a.cmd == "check":
            problems = check(a.recipe, gd)
            for m in problems:
                print("  " + m)
            print("ok: nothing in it is the game's" if not problems else f"{len(problems)} problem(s)")
            return 1 if problems else 0
        from wizard.overlay import Target
        target = Target(a.build, Path(a.pack) if a.pack else None)
        out = build(a.recipe, gd, target, a.work)
        print(f"built {out}\nnext: python3 studio.py launch {out} --game /path/to/build/d3")
        return 0
    except RecipeError as err:
        print(err)
        return 1


if __name__ == "__main__":
    sys.exit(main())

"""D3 Studio: the Asset Studio's library browser and wizards, in Blender's sidebar.

A thin layer: everything it shows and does comes from the studio checkout's own modules
(studio/wizard), which it imports from the checkout named in its settings. A wizard is drawn
from its declaration (wizard/model.py), so every shelf's wizard runs here without code of its
own: each field kind maps to one Blender property, and the runner's Back, Next, Validate and
Stage are the same for all.

    Settings      studio checkout, NSD3Recomp checkout, library, game build, PS4 pack, work folder
    Library       shelf filter and search, a file's details (what it uses, what uses it),
                  Export to Blender (an actor as glTF, with its clips), Make one like this
    Wizard        the current project's steps; Stage writes the overlay, Test also starts the
                  build on it with a new throwaway save and brings the new asset to the hero

Everything written goes to the work folder, which must be outside any Git checkout.
"""
bl_info = {
    "name": "D3 Studio",
    "author": "D3 Ultimate Eternal Asset Studio contributors",
    "version": (0, 2, 0),
    "blender": (4, 4, 0),
    "location": "3D View > Sidebar > D3 Studio",
    "description": "Browse your own game library and make new assets with step-by-step wizards",
    "category": "Import-Export",
}

import json
import re
import sys
import time
from pathlib import Path

import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty,
                       IntProperty, PointerProperty, StringProperty)

ADDON = __name__


# The studio checkout's modules, imported once its folder is known.
class Studio:
    folder = None
    gamedata = None
    library_folder = None
    runners = {}            # scene name -> wizard Runner
    fields_class = None
    last_test = None        # (process, save folder)

    @classmethod
    def load(cls, prefs):
        folder = Path(bpy.path.abspath(prefs.studio)).resolve() / "studio"
        if not (folder / "wizard" / "model.py").is_file():
            raise ValueError("Settings: choose the D3 Ultimate Eternal Asset Studio checkout")
        if cls.folder != folder:
            if cls.folder is not None:
                raise ValueError("Restart Blender to switch studio checkouts")
            sys.path.insert(0, str(folder))
            cls.folder = folder
        if prefs.recomp:
            import os
            os.environ.setdefault("D3_RECOMP_DIR", str(Path(bpy.path.abspath(prefs.recomp)).resolve()))
        return folder

    @classmethod
    def data(cls, prefs):
        cls.load(prefs)
        library = Path(bpy.path.abspath(prefs.library)).resolve() if prefs.library else None
        if library is None:
            raise ValueError("Settings: choose your library folder (library.py index)")
        if cls.gamedata is None or cls.library_folder != library:
            import library_index
            import sno_types
            from wizard.gamedata import GameData
            lib = library_index.Library(library)
            types = prefs.types and bpy.path.abspath(prefs.types) or lib.meta.get("types") \
                or sno_types.default_types_path()
            if not types:
                raise ValueError("Settings: the library has no type tables; choose types277.json")
            cls.gamedata, cls.library_folder = GameData(lib, sno_types.Types(types)), library
        return cls.gamedata


def prefs_of(context):
    return context.preferences.addons[ADDON].preferences


def work(prefs, *parts):
    """A new folder in the work folder (outside Git), named by its parts and the time."""
    import library_index
    base = Path(bpy.path.abspath(prefs.work)).resolve() if prefs.work else None
    if base is None:
        raise ValueError("Settings: choose a work folder (outside any Git checkout)")
    library_index.outside_git(base)
    path = base.joinpath(*parts[:-1], f"{parts[-1]}-{time.strftime('%Y%m%d-%H%M%S')}")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def target(prefs):
    from wizard.overlay import Target
    pack = Path(bpy.path.abspath(prefs.pack)) if prefs.build_kind == "ps4" and prefs.pack else None
    return Target(prefs.build_kind, pack)


class D3StudioPreferences(bpy.types.AddonPreferences):
    bl_idname = ADDON
    studio: StringProperty(name="Studio checkout", subtype="DIR_PATH",
                           description="Your D3 Ultimate Eternal Asset Studio checkout")
    recomp: StringProperty(name="NSD3Recomp checkout", subtype="DIR_PATH",
                           description="Read for its PS4 tools (ps4pack) and its type tables")
    library: StringProperty(name="Library", subtype="DIR_PATH",
                            description="A library made by `library.py index` from your own copy")
    types: StringProperty(name="Type tables", subtype="FILE_PATH",
                          description="types277.json, if the library does not name one")
    game: StringProperty(name="Game build", subtype="FILE_PATH",
                         description="The NSD3Recomp build to test in (its d3 program), with the "
                                     "Cheats and Loose Files mods")
    build_kind: EnumProperty(name="Build data", items=(
        ("switch", "Switch", "A build that reads the Switch's archives"),
        ("ps4", "PS4", "A desktop build that reads the PS4 pack")), default="switch")
    pack: StringProperty(name="PS4 pack", subtype="DIR_PATH",
                         description="The PS4 pack folder the PS4-data build reads (with index.txt)")
    work: StringProperty(name="Work folder", subtype="DIR_PATH",
                         description="Where exports, overlays and test saves go: outside any Git checkout")

    def draw(self, context):
        for name in ("studio", "recomp", "library", "types", "game", "build_kind", "pack", "work"):
            if name != "pack" or self.build_kind == "ps4":
                self.layout.prop(self, name)


# The wizard's fields, as one Blender property each (built from the declarations).
def prop_name(shelf, key):
    return f"{shelf}__{key}"


def make_fields_class():
    from wizard import shelves
    annotations = {}
    for sh in shelves.shelves():
        if sh.wizard is None:
            continue
        for f in sh.wizard.fields:
            name, label = prop_name(sh.key, f.key), f.label
            extra = {}
            if f.kind in ("int", "frame", "float"):
                if f.minimum is not None:
                    extra["min"] = f.minimum
                if f.maximum is not None:
                    extra["max"] = f.maximum
            if f.kind in ("int", "frame"):
                annotations[name] = IntProperty(name=label, description=f.help, **extra)
            elif f.kind == "float":
                annotations[name] = FloatProperty(name=label, description=f.help, **extra)
            elif f.kind == "bool":
                annotations[name] = BoolProperty(name=label, description=f.help)
            elif f.kind == "choice":
                annotations[name] = EnumProperty(name=label, description=f.help,
                                                 items=[(str(v), str(t), "") for v, t in f.choices])
            else:   # text, stock ("Name (sno)"), object, action, image (by name)
                annotations[name] = StringProperty(name=label, description=f.help)
    return type("D3StudioFields", (bpy.types.PropertyGroup,), {"__annotations__": annotations})


def ensure_fields(prefs):
    if Studio.fields_class is None:
        Studio.load(prefs)
        Studio.fields_class = make_fields_class()
        bpy.utils.register_class(Studio.fields_class)
        bpy.types.Scene.d3_studio_fields = PointerProperty(type=Studio.fields_class)
    return Studio.fields_class


STOCK = re.compile(r"^(?P<name>.*) \((?P<sno>-?\d+)\)$")


def stock_text(ref):
    return f"{ref['name']} ({ref['sno']})" if ref else ""


def read_fields(scene, wizard):
    """The properties' values, as the wizard's project holds them (unset ones left out)."""
    pg = scene.d3_studio_fields
    values = {}
    for f in wizard.fields:
        v = getattr(pg, prop_name(wizard.shelf, f.key))
        if f.kind == "stock":
            m = STOCK.match(v.strip())
            if m:
                values[f.key] = {"group": f.group, "sno": int(m["sno"]), "name": m["name"]}
        elif f.kind in ("text", "object", "action", "image"):
            if v:
                values[f.key] = v
        elif f.kind == "float":
            values[f.key] = float(f"{v:.6g}")     # Blender keeps 32-bit floats
        else:
            values[f.key] = v
    return values


def write_fields(scene, wizard, values):
    pg = scene.d3_studio_fields
    for f in wizard.fields:
        if f.key not in values or values[f.key] is None:
            continue
        v = values[f.key]
        try:
            setattr(pg, prop_name(wizard.shelf, f.key), stock_text(v) if f.kind == "stock" else
                    str(v) if f.kind == "choice" else v)
        except (TypeError, ValueError):
            pass


def context_for(context, wizard):
    from wizard.context import Context
    import blender_body
    prefs = prefs_of(context)
    try:
        gd = Studio.data(prefs)
    except ValueError:
        gd = None
    try:
        tgt = target(prefs)
    except ValueError:
        tgt = None
    return Context(gd, tgt, scene=blender_body.SceneAdapter(context.scene), wizard=wizard,
                   fps=context.scene.render.fps)


def runner_for(context, create_shelf=None):
    """The scene's wizard runner, kept in step with the sidebar's properties."""
    from wizard import shelves
    from wizard.model import Runner
    from wizard.project import Project
    state = context.scene.d3_studio
    shelf = create_shelf or state.project_shelf
    if not shelf:
        return None
    wizard = shelves.shelf(shelf).wizard
    key = context.scene.name
    runner = Studio.runners.get(key)
    if create_shelf or runner is None or runner.wizard is not wizard:
        project = Project(shelf)
        if state.project_file and not create_shelf and Path(state.project_file).is_file():
            project = Project.load(state.project_file)
        runner = Runner(wizard, project, context_for(context, wizard))
        runner.index = min(state.step, len(wizard.steps) - 1) if not create_shelf else 0
        Studio.runners[key] = runner
        state.project_shelf = shelf
        if create_shelf:
            state.project_file = ""
        runner.fill_defaults()
        write_fields(context.scene, wizard, runner.values)
    else:
        runner.ctx = context_for(context, wizard)
        pull(context, runner)
    return runner


def pull(context, runner):
    """The sidebar's values into the project."""
    values = read_fields(context.scene, runner.wizard)
    for f in runner.wizard.fields:
        if f.key in values:
            try:
                runner.set(f.key, values[f.key])
            except (TypeError, ValueError):
                pass
        elif f.kind in ("stock", "text", "object", "action", "image"):
            (runner.project.stock if f.kind == "stock" else runner.project.inputs).pop(f.key, None)


def show_issues(context, issues):
    state = context.scene.d3_studio
    state.issues.clear()
    for i in issues:
        item = state.issues.add()
        item.text = str(i)
        item.level = i.level


# The sidebar's own state.
class D3StudioRow(bpy.types.PropertyGroup):
    sno: IntProperty()
    group: StringProperty()
    label: StringProperty()


class D3StudioIssue(bpy.types.PropertyGroup):
    text: StringProperty()
    level: StringProperty()


def shelf_items(self, context):
    items = [("", "All shelves", "")]
    try:
        Studio.load(prefs_of(context))
        from wizard import shelves
        items += [(s.key, s.title + ("" if s.ready else " (browse)"), s.summary) for s in shelves.shelves()]
    except Exception:  # noqa: BLE001 - settings not chosen yet
        pass
    return items


class D3StudioState(bpy.types.PropertyGroup):
    tab: EnumProperty(items=(("library", "Library", ""), ("wizard", "Wizard", "")))
    shelf: EnumProperty(name="Shelf", items=shelf_items)
    search: StringProperty(name="Search", description="A part of a file's name")
    results: CollectionProperty(type=D3StudioRow)
    result: IntProperty()
    uses: CollectionProperty(type=D3StudioRow)
    used_by: CollectionProperty(type=D3StudioRow)
    project_shelf: StringProperty()
    project_file: StringProperty(name="Project file", subtype="FILE_PATH")
    step: IntProperty()
    issues: CollectionProperty(type=D3StudioIssue)
    status: StringProperty()
    last_overlay: StringProperty()


class D3STUDIO_UL_rows(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index=0):
        layout.label(text=item.label)


def fail(op, err):
    op.report({"ERROR"}, str(err))
    return {"CANCELLED"}


# Library.
class D3STUDIO_OT_search(bpy.types.Operator):
    bl_idname = "d3studio.search"
    bl_label = "Search"
    bl_description = "List the shelf's stock files whose names hold the search text"

    def execute(self, context):
        try:
            gd = Studio.data(prefs_of(context))
            from wizard import browse
            state = context.scene.d3_studio
            rows = browse.entries(gd.lib, state.shelf or None, state.search, limit=300)
        except (ValueError, KeyError) as err:
            return fail(self, err)
        state.results.clear()
        for r in rows:
            item = state.results.add()
            item.sno, item.group = r["sno"], r["group_name"]
            item.label = f"{r['group_name']}/{r['name']}  ({r['sno']})"
        state.result = 0
        load_details(context)
        state.status = f"{len(rows)} files" + (" (first 300)" if len(rows) == 300 else "")
        return {"FINISHED"}


def selected(context):
    state = context.scene.d3_studio
    if 0 <= state.result < len(state.results):
        return state.results[state.result]
    return None


def load_details(context):
    state = context.scene.d3_studio
    state.uses.clear()
    state.used_by.clear()
    row = selected(context)
    if row is None or Studio.gamedata is None:
        return None
    from wizard import browse
    d = browse.details(Studio.gamedata.lib, row.sno)
    for coll, rows in ((state.uses, d["uses"]), (state.used_by, d["used_by"])):
        for group, name, sno, field in rows:
            item = coll.add()
            item.sno, item.group, item.label = sno, group, f"{group}/{name}  via {field}"
    return d


class D3STUDIO_OT_details(bpy.types.Operator):
    bl_idname = "d3studio.details"
    bl_label = "Details"
    bl_description = "Show what the selected file uses and what uses it"

    def execute(self, context):
        d = load_details(context)
        if d and not d["graph"]:
            self.report({"INFO"}, "No reference graph yet: run `library.py refs` on the library")
        return {"FINISHED"}


class D3STUDIO_OT_export(bpy.types.Operator):
    bl_idname = "d3studio.export_to_blender"
    bl_label = "Export to Blender"
    bl_description = "Bring the selected actor into this scene: its meshes, rig and clips (glTF)"

    def execute(self, context):
        row = selected(context)
        if row is None or row.group != "Actor":
            return fail(self, "Select an Actor in the list")
        prefs = prefs_of(context)
        try:
            gd = Studio.data(prefs)
            from export_actor import LibrarySource, bundle
            out = work(prefs, "exports", f"{row.sno}")
            source = LibrarySource(gd.lib, str(gd.types.path))
            report = bundle(str(row.sno), source, source, out, 0, None)
        except (ValueError, KeyError, OSError) as err:
            return fail(self, err)
        for sub in report["exportedSubobjects"]:
            bpy.ops.import_scene.gltf(filepath=str(out / sub["file"]))
        context.scene.d3_studio.status = (f"imported {len(report['exportedSubobjects'])} meshes with "
                                          f"{report['exportedAnimationCount']} clips from {out}")
        return {"FINISHED"}


class D3STUDIO_OT_new(bpy.types.Operator):
    bl_idname = "d3studio.new_project"
    bl_label = "New"
    bl_description = "Start a new project on this shelf's wizard"
    shelf: StringProperty()
    like_selected: BoolProperty(default=False)

    def execute(self, context):
        from wizard import shelves
        prefs = prefs_of(context)
        try:
            ensure_fields(prefs)
            sh = shelves.shelf(self.shelf or context.scene.d3_studio.shelf or "monster")
        except (ValueError, KeyError) as err:
            return fail(self, err)
        if not sh.ready:
            return fail(self, f"The {sh.title} wizard is coming later (roadmap phase {sh.phase})")
        state = context.scene.d3_studio
        state.step = 0
        runner = runner_for(context, sh.key)
        row = selected(context)
        if self.like_selected and row is not None:
            start = next((f for f in sh.wizard.steps[0].fields if f.kind == "stock" and f.group == row.group), None)
            if start is not None:
                runner.set(start.key, Studio.gamedata.ref(row.group, row.sno))
                runner.fill_defaults()
                write_fields(context.scene, sh.wizard, runner.values)
        state.tab = "wizard"
        show_issues(context, [])
        return {"FINISHED"}


# Wizard.
class D3STUDIO_OT_pick_stock(bpy.types.Operator):
    bl_idname = "d3studio.pick_stock"
    bl_label = "Pick from the library"
    bl_property = "choice"
    key: StringProperty()
    _items = []

    def items(self, context):
        return D3STUDIO_OT_pick_stock._items

    choice: EnumProperty(items=items)

    def invoke(self, context, event):
        runner = runner_for(context)
        f = runner.wizard.field(self.key)
        try:
            rows = Studio.data(prefs_of(context)).lib.group(f.group)
        except (ValueError, KeyError) as err:
            return fail(self, err)
        rows.sort(key=lambda r: r["name"].lower())
        D3STUDIO_OT_pick_stock._items = [(f"{r['name']} ({r['sno']})", f"{r['name']} ({r['sno']})", "")
                                         for r in rows[:6000]]
        context.window_manager.invoke_search_popup(self)
        return {"FINISHED"}

    def execute(self, context):
        runner = runner_for(context)
        setattr(context.scene.d3_studio_fields, prop_name(runner.wizard.shelf, self.key), self.choice)
        return {"FINISHED"}


class D3STUDIO_OT_step(bpy.types.Operator):
    bl_idname = "d3studio.step"
    bl_label = "Step"
    direction: EnumProperty(items=(("next", "Next", "Check this step and go on"),
                                   ("back", "Back", "Go back a step"),
                                   ("check", "Validate", "Check this step"),
                                   ("all", "Validate all", "Check every step")))

    @classmethod
    def description(cls, context, props):
        return {"next": "Check this step and go on", "back": "Go back a step",
                "check": "Check this step", "all": "Check every step"}[props.direction]

    def execute(self, context):
        runner = runner_for(context)
        if runner is None:
            return fail(self, "Start a project first")
        runner.index = context.scene.d3_studio.step
        if self.direction == "next":
            moved = runner.next()
            issues = runner.issues
            if moved:
                write_fields(context.scene, runner.wizard, runner.values)
        elif self.direction == "back":
            runner.back()
            issues = []
        elif self.direction == "check":
            issues = runner.check()
        else:
            issues = runner.validate_all()
        context.scene.d3_studio.step = runner.index
        show_issues(context, issues)
        save_project(context, runner)
        return {"FINISHED"}


def save_project(context, runner):
    state = context.scene.d3_studio
    if state.project_file:
        runner.project.save(state.project_file)


class D3STUDIO_OT_save(bpy.types.Operator):
    bl_idname = "d3studio.save_project"
    bl_label = "Save project"
    bl_description = "Write the project file: your inputs and stock IDs only, no game data"
    filepath: StringProperty(subtype="FILE_PATH")

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        runner = runner_for(context)
        if runner is None:
            return fail(self, "Start a project first")
        path = Path(self.filepath)
        if path.suffix != ".json":
            path = path.with_suffix(".d3studio.json")
        try:
            import library_index
            library_index.outside_git(path.parent)
            runner.project.save(path)
        except (ValueError, OSError) as err:
            return fail(self, err)
        context.scene.d3_studio.project_file = str(path)
        return {"FINISHED"}


class D3STUDIO_OT_open(bpy.types.Operator):
    bl_idname = "d3studio.open_project"
    bl_label = "Open project"
    filepath: StringProperty(subtype="FILE_PATH")

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        from wizard.project import Project
        try:
            ensure_fields(prefs_of(context))
            project = Project.load(self.filepath)
        except (ValueError, OSError, KeyError) as err:
            return fail(self, err)
        state = context.scene.d3_studio
        state.project_file, state.project_shelf, state.step = self.filepath, project.shelf, 0
        Studio.runners.pop(context.scene.name, None)
        runner = runner_for(context)
        write_fields(context.scene, runner.wizard, runner.values)
        state.tab = "wizard"
        return {"FINISHED"}


def stage(op, context):
    """Checks every step, exports the scene's body if the shelf brings one, writes the overlay."""
    import importlib
    prefs = prefs_of(context)
    runner = runner_for(context)
    if runner is None:
        raise ValueError("Start a project first")
    gd = Studio.data(prefs)
    issues = runner.validate_all()
    show_issues(context, issues)
    if any(i.level == "error" for i in issues):
        raise ValueError(f"{sum(i.level == 'error' for i in issues)} problem(s): see the list")
    module = importlib.import_module(f"wizard.{runner.wizard.shelf}")
    name = runner.values.get("asset_name") or runner.wizard.shelf
    body = None
    if getattr(module, "BODY", None):
        import blender_body
        folder = work(prefs, "bodies", name)
        blender_body.export_for(module.BODY, runner.values, context.scene, folder)
        body = module.load_body(folder)
    writer = runner.wizard.writer(runner.project, gd, target(prefs), body)
    found = writer.issues()
    show_issues(context, found)
    if any(i.level == "error" for i in found):
        raise ValueError("the new files collide with the game's: see the list")
    out = writer.stage(work(prefs, "overlays", f"{name}-{prefs.build_kind}"))
    save_project(context, runner)
    context.scene.d3_studio.last_overlay = str(out)
    context.scene.d3_studio.status = f"staged {len(writer.planned())} new files in {out}"
    return out


class D3STUDIO_OT_stage(bpy.types.Operator):
    bl_idname = "d3studio.stage"
    bl_label = "Stage"
    bl_description = "Write the new files to a private overlay folder (nothing else is changed)"

    def execute(self, context):
        try:
            stage(self, context)
        except (ValueError, KeyError, OSError) as err:
            return fail(self, err)
        return {"FINISHED"}


class D3STUDIO_OT_test(bpy.types.Operator):
    bl_idname = "d3studio.test"
    bl_label = "Stage and test in game"
    bl_description = ("Stage, then start the game build on the overlay with a new throwaway save, "
                      "a throwaway hero, and the new asset brought to it")

    def execute(self, context):
        prefs = prefs_of(context)
        try:
            out = stage(self, context)
            from wizard.launch import launch
            game = bpy.path.abspath(prefs.game)
            save = work(prefs, "saves", "test")
            proc, save = launch(game, out, save, log=str(save.parent / f"{save.name}.log"))
        except (ValueError, KeyError, OSError) as err:
            return fail(self, err)
        Studio.last_test = (proc, save)
        context.scene.d3_studio.status = f"testing: game started (pid {proc.pid}), save {save}"
        return {"FINISHED"}


# Drawing.
class D3STUDIO_PT_main(bpy.types.Panel):
    bl_label = "D3 Studio"
    bl_idname = "D3STUDIO_PT_main"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "D3 Studio"

    def draw(self, context):
        layout = self.layout
        state = context.scene.d3_studio
        prefs = prefs_of(context)
        if not prefs.studio or not prefs.library or not prefs.work:
            box = layout.box()
            box.label(text="Choose the studio checkout, your library", icon="INFO")
            box.label(text="and a work folder in the add-on's settings.")
            for name in ("studio", "library", "work"):
                box.prop(prefs, name)
            return
        layout.row().prop(state, "tab", expand=True)
        if state.tab == "library":
            self.draw_library(context, layout, state)
        else:
            self.draw_wizard(context, layout, state)
        if state.status:
            layout.label(text=state.status, icon="INFO")

    def draw_library(self, context, layout, state):
        layout.prop(state, "shelf")
        row = layout.row(align=True)
        row.prop(state, "search", text="")
        row.operator("d3studio.search", text="", icon="VIEWZOOM")
        layout.template_list("D3STUDIO_UL_rows", "results", state, "results", state, "result", rows=8)
        row = selected(context)
        if row is None:
            return
        box = layout.box()
        box.label(text=row.label)
        box.operator("d3studio.details", icon="OUTLINER")
        if len(state.uses):
            box.label(text="Uses:")
            box.template_list("D3STUDIO_UL_rows", "uses", state, "uses", state, "result", rows=3)
        if len(state.used_by):
            box.label(text="Used by:")
            box.template_list("D3STUDIO_UL_rows", "used_by", state, "used_by", state, "result", rows=3)
        if row.group == "Actor":
            box.operator("d3studio.export_to_blender", icon="IMPORT")
        try:
            from wizard import shelves
            key = shelves.shelf_of_group(row.group)
            sh = shelves.shelf(key) if key else None
        except Exception:  # noqa: BLE001
            sh = None
        if sh is not None:
            if sh.ready:
                op = box.operator("d3studio.new_project", text=f"Make a {sh.title.lower()} like this",
                                  icon="ADD")
                op.shelf, op.like_selected = sh.key, True
            else:
                box.label(text=f"{sh.title} wizard: coming later (phase {sh.phase})")

    def draw_wizard(self, context, layout, state):
        row = layout.row(align=True)
        op = row.operator("d3studio.new_project", icon="ADD")
        op.shelf = state.shelf or "monster"
        row.operator("d3studio.open_project", text="", icon="FILE_FOLDER")
        row.operator("d3studio.save_project", text="", icon="FILE_TICK")
        if not state.project_shelf or Studio.fields_class is None:
            layout.label(text="Pick a shelf in Library, then New")
            return
        runner = Studio.runners.get(context.scene.name) or runner_for(context)
        wizard = runner.wizard
        step = wizard.steps[min(state.step, len(wizard.steps) - 1)]
        layout.label(text=f"{wizard.title}: step {state.step + 1} of {len(wizard.steps)}", icon="SEQUENCE")
        box = layout.box()
        box.label(text=step.title)
        if step.help:
            box.label(text=step.help)
        pg = context.scene.d3_studio_fields
        values = read_fields(context.scene, wizard)
        for f in step.fields:
            if not f.shown(values):
                continue
            name = prop_name(wizard.shelf, f.key)
            if f.kind in ("object", "action", "image"):
                box.prop_search(pg, name, bpy.data, {"object": "objects", "action": "actions",
                                                     "image": "images"}[f.kind])
            elif f.kind == "stock":
                r = box.row(align=True)
                r.prop(pg, name)
                r.operator("d3studio.pick_stock", text="", icon="VIEWZOOM").key = f.key
            else:
                box.prop(pg, name)
        if not step.fields:
            # The review step: what will be written.
            try:
                writer = wizard.writer(runner.project, Studio.gamedata, target(prefs_of(context)))
                for group, sno, name in writer.planned():
                    box.label(text=f"{group} {sno}  {name}")
            except Exception as err:  # noqa: BLE001
                box.label(text=str(err), icon="ERROR")
        for issue in state.issues:
            layout.label(text=issue.text, icon="ERROR" if issue.level == "error" else "INFO")
        row = layout.row(align=True)
        row.operator("d3studio.step", text="Back", icon="TRIA_LEFT").direction = "back"
        row.operator("d3studio.step", text="Validate", icon="CHECKMARK").direction = "check"
        row.operator("d3studio.step", text="Next", icon="TRIA_RIGHT").direction = "next"
        row = layout.row(align=True)
        row.operator("d3studio.stage", icon="EXPORT")
        row.operator("d3studio.test", icon="PLAY")


CLASSES = (D3StudioPreferences, D3StudioRow, D3StudioIssue, D3StudioState, D3STUDIO_UL_rows,
           D3STUDIO_OT_search, D3STUDIO_OT_details, D3STUDIO_OT_export, D3STUDIO_OT_new,
           D3STUDIO_OT_pick_stock, D3STUDIO_OT_step, D3STUDIO_OT_save, D3STUDIO_OT_open,
           D3STUDIO_OT_stage, D3STUDIO_OT_test, D3STUDIO_PT_main)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.d3_studio = PointerProperty(type=D3StudioState)
    try:
        ensure_fields(bpy.context.preferences.addons[ADDON].preferences)
    except Exception:  # noqa: BLE001 - before the settings are chosen; New builds them
        pass


def unregister():
    if Studio.fields_class is not None:
        del bpy.types.Scene.d3_studio_fields
        bpy.utils.unregister_class(Studio.fields_class)
        Studio.fields_class = None
    del bpy.types.Scene.d3_studio
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)

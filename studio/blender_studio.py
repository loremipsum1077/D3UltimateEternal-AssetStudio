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
    "version": (1, 0, 0),
    "blender": (4, 4, 0),
    "location": "3D View > Sidebar > D3 Studio",
    "description": "Browse your own game library and make new assets with step-by-step wizards",
    "category": "Import-Export",
}

import json
import os
import re
import shutil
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
    previews = None         # bpy.utils.previews collection of library thumbnails
    thumbs = {}             # (library, sno) -> cached preview path, or None

    @classmethod
    def load(cls, prefs):
        if not prefs.studio:
            raise ValueError("Settings: choose the D3 Ultimate Eternal Asset Studio checkout")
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
            named = sno_types.Types(types)
            if not named.named:
                raise ValueError(sno_types.DECOMP_NEEDED)
            cls.gamedata, cls.library_folder = GameData(lib, named), library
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


# Drawing helpers for a narrow sidebar.
GROUP_ICONS = {"Actor": "OUTLINER_OB_ARMATURE", "Monster": "GHOST_ENABLED", "Appearance": "MESH_DATA",
               "Textures": "TEXTURE", "Material": "MATERIAL", "Anim": "ACTION", "AnimSet": "ACTION",
               "AnimTree": "NODETREE", "Sound": "SOUND", "SoundBank": "SOUND", "GameBalance": "PRESET",
               "TreasureClass": "FUND", "StringList": "FONT_DATA", "Power": "LIGHT_SUN",
               "LevelArea": "WORLD", "Worlds": "WORLD", "Scene": "SCENE_DATA"}


def group_icon(group):
    return GROUP_ICONS.get(group, "FILE")


def wrap(context, layout, text, icon="NONE", indent=0):
    """Text broken into lines that fit the sidebar, as labels (the first with `icon`)."""
    import textwrap
    width = context.region.width if context.region else 300
    scale = context.preferences.system.ui_scale or 1
    chars = max(16, int(width / (7.6 * scale)) - 4 - indent)
    col = layout.column(align=True)
    col.scale_y = 0.8
    for i, line in enumerate(textwrap.wrap(str(text), chars) or [""]):
        col.label(text=line, icon=icon if i == 0 else "BLANK1" if icon != "NONE" else "NONE")
    return col


def draw_thumbnail(context, layout, row):
    """The selected file's preview (a texture's picture, an actor's body), made once and
    cached in the library's thumbnails folder."""
    if Studio.gamedata is None or Studio.previews is None:
        return
    import thumbnails
    if row.group not in thumbnails.GROUPS:
        return
    key = (str(Studio.library_folder), row.sno)
    if key not in Studio.thumbs:
        try:
            Studio.thumbs[key] = thumbnails.cached(Studio.gamedata.lib, row.sno,
                                                   str(Studio.gamedata.types.path))
        except (OSError, ValueError, KeyError) as err:
            print("D3 Studio: no preview:", err)
            Studio.thumbs[key] = None
    path = Studio.thumbs[key]
    if path is None:
        layout.label(text="No preview for this file", icon="IMAGE_DATA")
        return
    name = str(path)
    if name not in Studio.previews:
        Studio.previews.load(name, name, "IMAGE")
    layout.template_icon(icon_value=Studio.previews[name].icon_id, scale=7)


def labelled(layout, data, name, text, icon="NONE"):
    """A property with its label on its own line above, so long values keep their room."""
    col = layout.column(align=True)
    col.label(text=text, icon=icon)
    col.prop(data, name, text="")
    return col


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
            elif f.kind in ("file", "folder"):
                annotations[name] = StringProperty(name=label, description=f.help,
                                                   subtype="FILE_PATH" if f.kind == "file" else "DIR_PATH")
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
        elif f.kind in ("file", "folder"):
            if v:
                values[f.key] = str(Path(bpy.path.abspath(v)).resolve())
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
    registry, key = registry_for(context)
    return Context(gd, tgt, scene=blender_body.SceneAdapter(context.scene), wizard=wizard,
                   fps=context.scene.render.fps, registry=registry, project_key=key,
                   body=layout_preview(context, wizard))


def layout_preview(context, wizard):
    """For a shelf with a layout field (Place): the layout as it stands in the scene, without its
    props' meshes (Stage exports those), so steps and the review can be checked before Stage."""
    import importlib
    spec = getattr(importlib.import_module(f"wizard.{wizard.shelf}"), "SCENE", None) or {}
    fields = getattr(context.scene, "d3_studio_fields", None)
    for key in spec.get("layouts", ()):
        name = getattr(fields, prop_name(wizard.shelf, key), "") if fields is not None else ""
        root = bpy.data.objects.get(name) if name else None
        if root is not None and root.get("d3_layout"):
            import blender_place
            return {"layout": blender_place.layout_of(root)[0], "props": {}, "preview": True}
    return None


def registry_for(context):
    """The work folder's ID registry and this project's key in it, or (None, None)."""
    from wizard.registry import Registry, RegistryError, project_key
    prefs = prefs_of(context)
    if not prefs.work:
        return None, None
    state = context.scene.d3_studio
    try:
        registry = Registry(Path(bpy.path.abspath(prefs.work)))
    except (OSError, ValueError, RegistryError):
        return None, None
    fields = context.scene.d3_studio_fields
    shelf = state.project_shelf
    name = getattr(fields, f"{shelf}__asset_name", "") if shelf else ""
    return registry, project_key(state.project_file or None, name or shelf or "project")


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
        elif f.kind in ("stock", "text", "file", "folder", "object", "action", "image"):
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
    label: StringProperty()     # the file's name
    note: StringProperty()      # shown on the right: its number, or the field that links it


class D3StudioIssue(bpy.types.PropertyGroup):
    text: StringProperty()
    level: StringProperty()


_SHELF_ITEMS = []


def shelf_items(self, context):
    # Blender keeps only pointers to a dynamic enum's strings: the list must outlive the call.
    items = [("ALL", "All shelves", "Every group of the library")]
    try:
        Studio.load(prefs_of(context))
        from wizard import shelves
        items += [(s.key, s.title + ("" if s.ready else " (browse)"), s.summary) for s in shelves.shelves()]
    except Exception:  # noqa: BLE001 - settings not chosen yet
        pass
    if items != _SHELF_ITEMS:
        _SHELF_ITEMS[:] = items
    return _SHELF_ITEMS


def _result_changed(self, context):
    load_details(context)


def _search_changed(self, context):
    if self.search or len(self.results):
        try:
            run_search(context)
        except (ValueError, KeyError) as err:
            self.library_status = str(err)


class D3StudioState(bpy.types.PropertyGroup):
    tab: EnumProperty(items=(("library", "Library", "Browse the stock files of your copy"),
                             ("wizard", "Wizard", "Make a new asset, step by step")))
    shelf: EnumProperty(name="Shelf", items=shelf_items, update=_search_changed)
    search: StringProperty(name="Search", description="A part of a file's name; Enter searches",
                           update=_search_changed)
    results: CollectionProperty(type=D3StudioRow)
    result: IntProperty(update=_result_changed)
    uses: CollectionProperty(type=D3StudioRow)
    uses_index: IntProperty()
    used_by: CollectionProperty(type=D3StudioRow)
    used_by_index: IntProperty()
    library_status: StringProperty()
    checked: BoolProperty()     # the current step was checked and has no problems
    project_shelf: StringProperty()
    project_file: StringProperty(name="Project file", subtype="FILE_PATH")
    step: IntProperty()
    issues: CollectionProperty(type=D3StudioIssue)
    status: StringProperty()
    last_overlay: StringProperty()


class D3STUDIO_UL_rows(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index=0):
        row = layout.row(align=True)
        row.label(text=item.label, icon=group_icon(item.group))
        note = row.row()
        note.alignment = "RIGHT"
        note.label(text=item.note)


def fail(op, err):
    op.report({"ERROR"}, str(err))
    return {"CANCELLED"}


def run_search(context):
    gd = Studio.data(prefs_of(context))
    from wizard import browse
    state = context.scene.d3_studio
    shelf = None if state.shelf in ("", "ALL") else state.shelf
    rows = browse.entries(gd.lib, shelf, state.search, limit=300)
    state.results.clear()
    for r in rows:
        item = state.results.add()
        item.sno, item.group = r["sno"], r["group_name"]
        item.label, item.note = r["name"], str(r["sno"])
    state.result = 0
    load_details(context)
    state.library_status = (f"{len(rows)} files" + (": the first 300, type more to narrow"
                                                     if len(rows) == 300 else "")
                            if rows else "Nothing matches: try a shorter search or All shelves")


# Library.
class D3STUDIO_OT_search(bpy.types.Operator):
    bl_idname = "d3studio.search"
    bl_label = "Search"
    bl_description = "List the shelf's stock files whose names hold the search text"

    def execute(self, context):
        try:
            run_search(context)
        except (ValueError, KeyError) as err:
            return fail(self, err)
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
            item.sno, item.group, item.label, item.note = sno, group, name, field.split(".")[-1]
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
            report = bundle(row.label, source, source, out, 0, None)
        except (ValueError, KeyError, OSError) as err:
            return fail(self, err)
        for sub in report["exportedSubobjects"]:
            bpy.ops.import_scene.gltf(filepath=str(out / sub["file"]))
        context.scene.d3_studio.library_status = (f"imported {len(report['exportedSubobjects'])} meshes with "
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
            chosen = context.scene.d3_studio.shelf
            sh = shelves.shelf(self.shelf or (chosen if chosen not in ("", "ALL") else "monster"))
        except (ValueError, KeyError) as err:
            return fail(self, err)
        if not sh.ready:
            return fail(self, f"The {sh.title} wizard is coming later (roadmap phase {sh.phase})")
        state = context.scene.d3_studio
        state.step = 0
        state.status = ""
        state.checked = False
        runner = runner_for(context, sh.key)
        row = selected(context)
        if self.like_selected and row is not None:
            from wizard import browse
            start = next((f for f in sh.wizard.steps[0].fields if f.kind == "stock"), None)
            sno = browse.related(Studio.gamedata.lib, row.sno, start.group) if start else None
            if sno is not None:
                runner.set(start.key, Studio.gamedata.ref(start.group, sno))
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
            rows = Studio.data(prefs_of(context)).choices(f.group)
        except (ValueError, KeyError) as err:
            return fail(self, err)
        # A row's number is its GameBalance file's, so the same name can come twice: keep one.
        seen, items = set(), []
        for name, sno in rows:
            text = f"{name} ({sno})"
            if text not in seen:
                seen.add(text)
                items.append((text, text, ""))
        D3STUDIO_OT_pick_stock._items = items[:8000]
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
                pg = context.scene.d3_studio_fields
                for key in runner.cleared - set(runner.values):
                    f = runner.wizard.field(key)
                    if f.kind in ("stock", "text", "file", "folder", "object", "action", "image"):
                        setattr(pg, prop_name(runner.wizard.shelf, key), "")
                runner.cleared.clear()
                write_fields(context.scene, runner.wizard, runner.values)
        elif self.direction == "back":
            runner.back()
            issues = []
        elif self.direction == "check":
            issues = runner.check()
        else:
            issues = runner.validate_all()
        state = context.scene.d3_studio
        state.step = runner.index
        state.checked = self.direction in ("check", "all") and not any(i.level == "error" for i in issues)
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
        registry, old = registry_for(context)
        context.scene.d3_studio.project_file = str(path)
        if registry is not None and registry.block(old):
            # The block the project took before it had this file is its own still.
            from wizard.registry import project_key
            registry.rename(old, project_key(path))
            try:
                registry.save()
            except (OSError, ValueError):
                pass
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
    body, folder = None, None
    if getattr(module, "BODY", None):
        import blender_body
        folder = work(prefs, "bodies", name)
        blender_body.export_for(module.BODY, runner.values, context.scene, folder)
        body = module.load_body(folder)
    elif getattr(module, "SCENE", None):
        import blender_body
        folder = work(prefs, "bodies", name)
        blender_body.export_scene(module.SCENE, runner.values, context.scene, folder)
        body = module.load_body(folder)
    writer = runner.wizard.writer(runner.project, gd, target(prefs), body)
    found = writer.issues()
    if body is not None and hasattr(module, "body_issues"):
        found = list(found) + list(module.body_issues(body))
    show_issues(context, found)
    if any(i.level == "error" for i in found):
        raise ValueError("the new files collide with the game's: see the list")
    registry, key = registry_for(context)
    out = writer.stage(work(prefs, "overlays", f"{name}-{prefs.build_kind}"), registry, key, folder)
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


class D3STUDIO_OT_preview(bpy.types.Operator):
    bl_idname = "d3studio.preview"
    bl_label = "Preview in Blender"
    bl_description = ("Show what the answers make here in Blender (the Effect wizard: its particles "
                      "as glowing cards; play the timeline)")

    def execute(self, context):
        prefs = prefs_of(context)
        try:
            runner = runner_for(context)
            if runner is None:
                raise ValueError("Start a project first")
            gd = Studio.data(prefs)
            writer = runner.wizard.writer(runner.project, gd, target(prefs))
            if not hasattr(writer, "preview"):
                raise ValueError(f"the {runner.wizard.title} wizard has no preview")
            spec = writer.preview()
            image, path = None, None
            values = runner.values
            if values.get("texture_from") == "picture" and values.get("picture"):
                image = bpy.data.images.get(values["picture"])
            else:
                sno = writer.preview_texture() if hasattr(writer, "preview_texture") else None
                if sno is not None:
                    import thumbnails
                    path = thumbnails.cached(gd.lib, sno, gd.types)
            import blender_effect_preview
            n = blender_effect_preview.build(context, spec, image, path)
        except (ValueError, KeyError, OSError) as err:
            return fail(self, err)
        context.scene.d3_studio.status = f"preview: {n} particles over two seconds; play the timeline"
        return {"FINISHED"}


# The Place shelf's layout tools (blender_place.py) and recipes (recipe.py).
def place_root(context, create=False):
    Studio.load(prefs_of(context))
    import blender_place
    root = blender_place.root_of(context)
    if root is None and create:
        root = blender_place.new_layout(context)
    if root is None:
        raise ValueError("Make a layout first (New layout), or select one")
    fields = getattr(context.scene, "d3_studio_fields", None)
    if fields is not None and context.scene.d3_studio.project_shelf == "place":
        setattr(fields, prop_name("place", "layout"), root.name)
    return root


def cursor_xy(context):
    c = context.scene.cursor.location
    return c.x, c.y


class D3STUDIO_OT_place_layout(bpy.types.Operator):
    bl_idname = "d3studio.place_layout"
    bl_label = "New layout"
    bl_description = "An empty to hold a place's tiles, markers and props, seen from above"

    def execute(self, context):
        try:
            Studio.load(prefs_of(context))
            import blender_place
            root = blender_place.new_layout(context)
            context.view_layer.objects.active = root
            place_root(context)
        except (ValueError, OSError) as err:
            return fail(self, err)
        return {"FINISHED"}


class D3STUDIO_OT_place_tile(bpy.types.Operator):
    bl_idname = "d3studio.place_tile"
    bl_label = "Add tile"
    bl_description = ("A tile of the game's from your library, its corner at the 3D cursor (snapped to "
                      "10): its walkable ground is drawn so you can see where things can stand")
    bl_property = "choice"
    _items = []

    @staticmethod
    def load(context):
        rows = Studio.data(prefs_of(context)).choices("Scene")
        names = sorted({name for name, _ in rows if name and "_Sub" not in name})
        D3STUDIO_OT_place_tile._items = [(n, n, "") for n in names[:8000]]

    def items(self, context):
        if not D3STUDIO_OT_place_tile._items:
            try:
                D3STUDIO_OT_place_tile.load(context)
            except (ValueError, KeyError):
                pass
        return D3STUDIO_OT_place_tile._items

    choice: EnumProperty(items=items)

    def invoke(self, context, event):
        try:
            self.load(context)
        except (ValueError, KeyError) as err:
            return fail(self, err)
        context.window_manager.invoke_search_popup(self)
        return {"FINISHED"}

    def execute(self, context):
        try:
            root = place_root(context, create=True)
            import blender_place
            x, y = cursor_xy(context)
            obj = blender_place.add_tile(context, root, Studio.data(prefs_of(context)), self.choice, x, y)
            context.view_layer.objects.active = obj
        except (ValueError, KeyError) as err:
            return fail(self, err)
        return {"FINISHED"}


class D3STUDIO_OT_place_marker(bpy.types.Operator):
    bl_idname = "d3studio.place_marker"
    bl_label = "Add marker"
    bl_description = "The start, waypoint, boss or a way out, at the 3D cursor; turn it about z to face"
    kind: EnumProperty(items=(("start", "Start", "Where heroes arrive"),
                              ("waypoint", "Waypoint", "The place's waypoint"),
                              ("boss", "Boss", "Where the boss waits"),
                              ("exit", "Way out", "A door: to town, the hideout or another zone")))
    to: StringProperty(name="Leads to", default="town",
                       description="town, hideout, or a zone's file name")

    def execute(self, context):
        try:
            root = place_root(context, create=True)
            import blender_place
            x, y = cursor_xy(context)
            obj = blender_place.add_marker(context, root, self.kind, x, y, to=self.to)
            context.view_layer.objects.active = obj
        except ValueError as err:
            return fail(self, err)
        return {"FINISHED"}


class D3STUDIO_OT_place_import(bpy.types.Operator):
    bl_idname = "d3studio.place_import"
    bl_label = "Import layout"
    bl_description = "The tiles and markers of a zone file or the hideout builder's layout.txt"
    filepath: StringProperty(subtype="FILE_PATH")

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        try:
            gd = Studio.data(prefs_of(context))
            root = place_root(context, create=True)
            import blender_place
            n = blender_place.import_layout(context, root, gd, Path(self.filepath).read_text())
        except (ValueError, KeyError, OSError) as err:
            return fail(self, err)
        context.scene.d3_studio.status = f"layout: {n} tiles"
        return {"FINISHED"}


class D3STUDIO_OT_export_recipe(bpy.types.Operator):
    bl_idname = "d3studio.export_recipe"
    bl_label = "Export recipe"
    bl_description = ("A small file of your own inputs and the stock names you picked (none of the "
                      "game's data), from the last staged overlay: anyone with their own PS4 or "
                      "Switch copy can build it")
    filepath: StringProperty(subtype="FILE_PATH")

    def invoke(self, context, event):
        if not context.scene.d3_studio.last_overlay:
            return fail(self, "Stage the project first")
        name = Path(context.scene.d3_studio.last_overlay).name.rsplit("-", 3)[0]
        self.filepath = f"{name}.d3recipe"
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        try:
            Studio.load(prefs_of(context))
            import recipe
            out = Path(self.filepath)
            if out.suffix == ".zip":
                out = out.with_suffix("")
            if out.suffix != ".d3recipe":
                out = out.with_name(out.name + ".d3recipe")
            recipe.pack([context.scene.d3_studio.last_overlay], out, zip_too=True)
            shutil.rmtree(out)          # the zip is the one to share
        except (ValueError, OSError) as err:
            return fail(self, err)
        context.scene.d3_studio.status = f"recipe: {out}.zip"
        return {"FINISHED"}


class D3STUDIO_OT_import_recipe(bpy.types.Operator):
    bl_idname = "d3studio.import_recipe"
    bl_label = "Import recipe"
    bl_description = ("Check a recipe, then build it from your own copy (the build kind in Settings) "
                      "into the work folder, and open its last project")
    filepath: StringProperty(subtype="FILE_PATH")

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        prefs = prefs_of(context)
        lines = []
        try:
            gd = Studio.data(prefs)
            ensure_fields(prefs)
            import recipe
            out = recipe.build(self.filepath, gd, target(prefs), work(prefs, "recipes", "built"),
                               progress=lines.append)
        except (ValueError, KeyError, OSError) as err:
            return fail(self, err)
        project = next(Path(out).parent.glob("*.d3studio.json"), None)
        state = context.scene.d3_studio
        if project is not None:
            bpy.ops.d3studio.open_project(filepath=str(project))
        state.last_overlay = str(out)
        state.status = "; ".join(lines[-3:]) + f" · overlay {out}"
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
            wrap(context, box, "To begin, choose your studio checkout, the library you indexed "
                 "from your own copy, and a work folder outside any Git checkout.", icon="INFO")
            for name, text in (("studio", "Studio checkout"), ("library", "Library"),
                               ("work", "Work folder")):
                labelled(box, prefs, name, text)
            wrap(context, box, "The rest (game build, PS4 pack) is in Edit > Preferences > "
                 "Add-ons > D3 Studio.")
            return
        layout.row().prop(state, "tab", expand=True)
        if state.tab == "library":
            self.draw_library(context, layout, state)
        else:
            self.draw_wizard(context, layout, state)

    def draw_library(self, context, layout, state):
        layout.prop(state, "shelf", text="")
        row = layout.row(align=True)
        row.prop(state, "search", text="", icon="VIEWZOOM", placeholder="Search names") \
            if bpy.app.version >= (4, 1, 0) else row.prop(state, "search", text="", icon="VIEWZOOM")
        row.operator("d3studio.search", text="", icon="FILE_REFRESH")
        if not len(state.results):
            wrap(context, layout.box(), state.library_status or
                 "Type part of a name (Skeleton, Sword, Goatman) and press Enter, or the button "
                 "beside the box to list the whole shelf.", icon="INFO")
            return
        layout.template_list("D3STUDIO_UL_rows", "results", state, "results", state, "result", rows=8)
        if state.library_status:
            wrap(context, layout, state.library_status)
        row = selected(context)
        if row is None:
            return
        box = layout.box()
        head = box.row()
        head.label(text=row.label, icon=group_icon(row.group))
        box.label(text=f"{row.group} {row.sno}")
        draw_thumbnail(context, box, row)
        if len(state.uses) or len(state.used_by):
            if len(state.uses):
                box.label(text="Uses")
                box.template_list("D3STUDIO_UL_rows", "uses", state, "uses", state, "uses_index", rows=3)
            if len(state.used_by):
                box.label(text="Used by")
                box.template_list("D3STUDIO_UL_rows", "used_by", state, "used_by", state,
                                  "used_by_index", rows=3)
        elif Studio.gamedata is not None:
            from wizard import browse
            if not browse.has_graph(Studio.gamedata.lib):
                wrap(context, box, "Run `library.py refs` on the library to see what this file "
                     "uses and what uses it.")
        col = box.column(align=True)
        if row.group == "Actor":
            col.operator("d3studio.export_to_blender", icon="IMPORT")
        try:
            from wizard import shelves
            key = shelves.shelf_of_group(row.group)
            if state.shelf not in ("", "ALL"):
                key = state.shelf
            sh = shelves.shelf(key) if key else None
        except Exception:  # noqa: BLE001
            sh = None
        if sh is not None:
            if sh.ready:
                op = col.operator("d3studio.new_project", text=f"Make a {sh.title.lower()} like this",
                                  icon="ADD")
                op.shelf, op.like_selected = sh.key, True
            else:
                wrap(context, box, f"{sh.title} wizard: coming in roadmap phase {sh.phase}")

    def draw_wizard(self, context, layout, state):
        row = layout.row(align=True)
        op = row.operator("d3studio.new_project", text="New", icon="ADD")
        op.shelf = state.shelf if state.shelf not in ("", "ALL") else "monster"
        row.operator("d3studio.open_project", text="Open", icon="FILE_FOLDER")
        row.operator("d3studio.save_project", text="Save", icon="FILE_TICK")
        if not state.project_shelf or Studio.fields_class is None:
            wrap(context, layout.box(), "Pick a shelf in the Library tab, then New, or select a "
                 "stock file there and Make one like it.", icon="INFO")
            return
        runner = Studio.runners.get(context.scene.name) or runner_for(context)
        wizard = runner.wizard
        index = min(state.step, len(wizard.steps) - 1)
        step = wizard.steps[index]
        last = index == len(wizard.steps) - 1
        if state.project_file:
            layout.label(text=Path(state.project_file).name, icon="FILE")
        head = layout.row(align=True)
        head.label(text=f"{wizard.title} · step {index + 1} of {len(wizard.steps)}")
        dots = head.row(align=True)
        dots.alignment = "RIGHT"
        dots.scale_x = 0.8
        for i in range(len(wizard.steps)):
            dots.label(text="", icon="RADIOBUT_ON" if i <= index else "RADIOBUT_OFF")
        box = layout.box()
        box.label(text=step.title, icon="FORWARD" if not last else "CHECKMARK")
        if step.help:
            wrap(context, box, step.help)
        pg = context.scene.d3_studio_fields
        values = read_fields(context.scene, wizard)
        problems = {i.text.split(":", 1)[0] for i in state.issues}
        for f in step.fields:
            if not f.shown(values):
                continue
            name = prop_name(wizard.shelf, f.key)
            col = box.column(align=True)
            col.separator(factor=0.5)
            icon = "ERROR" if f.key in problems else "NONE"
            if f.kind in ("object", "action", "image"):
                col.label(text=f.label, icon=icon)
                col.prop_search(pg, name, bpy.data, {"object": "objects", "action": "actions",
                                                     "image": "images"}[f.kind], text="")
            elif f.kind == "stock":
                col.label(text=f.label, icon=icon)
                r = col.row(align=True)
                r.prop(pg, name, text="")
                r.operator("d3studio.pick_stock", text="", icon="VIEWZOOM").key = f.key
            elif f.kind in ("text", "file", "folder", "choice"):
                col.label(text=f.label, icon=icon)
                col.prop(pg, name, text="")
            else:
                col.prop(pg, name, text=f.label, icon=icon)
            if f.help:
                wrap(context, col, f.help, indent=2).enabled = False
        if last:
            # The review: what will be written.
            try:
                writer = wizard.writer(runner.project, Studio.gamedata, target(prefs_of(context)))
                planned = writer.planned()
                stem = os.path.commonprefix([n for _, _, n in planned]).rstrip("_") if planned else ""
                wrap(context, box, f"{len(planned)} new files" + (f", each named {stem}…"
                                                                    if stem and len(planned) > 1 else ""),
                     icon="FILE_NEW")
                for group, sno, name in planned:
                    r = box.row(align=True)
                    part = name[len(stem):].strip("_") if stem and len(planned) > 1 else name
                    r.label(text=f"{part.replace('_', ' ')} ({group})" if part else group,
                            icon=group_icon(group))
                    n = r.row()
                    n.alignment = "RIGHT"
                    n.label(text=str(sno))
            except Exception as err:  # noqa: BLE001
                wrap(context, box, str(err), icon="ERROR")
        for issue in state.issues:
            wrap(context, layout, issue.text, icon="ERROR" if issue.level == "error" else "INFO")
        if state.checked and not len(state.issues):
            layout.label(text="This step looks good", icon="CHECKMARK")
        row = layout.row(align=True)
        back = row.row(align=True)
        back.enabled = index > 0
        back.operator("d3studio.step", text="Back", icon="TRIA_LEFT").direction = "back"
        row.operator("d3studio.step", text="Check", icon="CHECKMARK").direction = "check" if not last else "all"
        nxt = row.row(align=True)
        nxt.enabled = not last
        nxt.operator("d3studio.step", text="Next", icon="TRIA_RIGHT").direction = "next"
        if last:
            col = layout.column(align=True)
            col.scale_y = 1.4
            col.operator("d3studio.stage", text="Stage files", icon="EXPORT")
            col.operator("d3studio.test", text="Test in game", icon="PLAY")
        if runner.wizard.writer is not None and hasattr(runner.wizard.writer, "preview"):
            layout.operator("d3studio.preview", icon="PARTICLES")
        if state.status:
            wrap(context, layout, state.status, icon="INFO")
        if state.last_overlay and last:
            wrap(context, layout, f"Overlay: {state.last_overlay}")
        if wizard.shelf == "place":
            box = layout.box()
            box.label(text="Layout (seen from above)", icon="MOD_BUILD")
            col = box.column(align=True)
            col.operator("d3studio.place_layout", icon="EMPTY_AXIS")
            col.operator("d3studio.place_tile", icon="MESH_GRID")
            r = col.row(align=True)
            for kind, icon in (("start", "PLAY"), ("waypoint", "RADIOBUT_ON"), ("boss", "GHOST_ENABLED"),
                               ("exit", "FORWARD")):
                r.operator("d3studio.place_marker", text="", icon=icon).kind = kind
            col.operator("d3studio.place_import", icon="IMPORT")
            wrap(context, box, "Tiles and markers go at the 3D cursor. Any other mesh under the "
                 "layout is a prop of yours: its mesh is its kind, its material's picture its colours.")
        row = layout.row(align=True)
        r = row.row(align=True)
        r.enabled = bool(state.last_overlay)
        r.operator("d3studio.export_recipe", icon="PACKAGE")
        row.operator("d3studio.import_recipe", icon="IMPORT")


CLASSES = (D3StudioPreferences, D3StudioRow, D3StudioIssue, D3StudioState, D3STUDIO_UL_rows,
           D3STUDIO_OT_search, D3STUDIO_OT_details, D3STUDIO_OT_export, D3STUDIO_OT_new,
           D3STUDIO_OT_pick_stock, D3STUDIO_OT_step, D3STUDIO_OT_save, D3STUDIO_OT_open,
           D3STUDIO_OT_stage, D3STUDIO_OT_test, D3STUDIO_OT_preview, D3STUDIO_OT_place_layout,
           D3STUDIO_OT_place_tile, D3STUDIO_OT_place_marker, D3STUDIO_OT_place_import,
           D3STUDIO_OT_export_recipe, D3STUDIO_OT_import_recipe, D3STUDIO_PT_main)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.d3_studio = PointerProperty(type=D3StudioState)
    from bpy.utils import previews
    Studio.previews = previews.new()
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
    if Studio.previews is not None:
        from bpy.utils import previews
        previews.remove(Studio.previews)
        Studio.previews = None
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)

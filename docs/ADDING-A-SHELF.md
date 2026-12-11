# How to add a shelf

A shelf is one kind of asset (Monster, Item, Look, Animation, Sound, Effect, Skill, Place).
Every shelf is listed in the browser from day one; giving it a wizard takes three pieces, all
plain Python in `studio/wizard/`, and no Blender or command-line code of its own:

1. **Steps**: what the user answers, declared as data.
2. **A writer**: turns the answers into new game files in an overlay.
3. **A launch plan**: how the one-button test brings the new asset to the hero.

The Monster shelf (`studio/wizard/monster.py`) is the worked example of all three.

## 1. Declare the steps

```python
from .model import Field, Issue, Step, Wizard
from . import validate

STEPS = (
    Step("start", "Start from a stock item", (
        Field("start_from", "Stock item", "stock", group="GameBalance"),
        Field("display_name", "Name", "text", default="Ember Ring",
              check=lambda v, values, ctx: validate.display_name(v)),
        Field("first_id", "First asset ID", "int", default=910600,
              minimum=validate.ID_MIN, maximum=validate.ID_MAX),
    )),
    Step("stats", "Stats", (
        Field("level", "Item level", "int", default=1, minimum=1, maximum=70),
        Field("rarity", "Rarity", "choice", choices=(("0", "Normal"), ("1", "Magic"))),
    ), checks=(my_cross_field_check,)),
    Step("review", "Review and stage", ()),
)
WIZARD = Wizard("item", "New item", STEPS, writer=ItemWriter)
```

- Field kinds: `text`, `int`, `float`, `bool`, `choice`, `stock` (a game file of `group`, picked
  from the library; `GameBalance/Items`, `GameBalance/ItemTypes` and `GameBalance/Affixes` pick a
  row of those tables), `object`, `action`, `image` (Blender data, by name), `frame`, and `file`
  or `folder` (a path; Blender shows a picker).
- A `default` that depends on an earlier answer is worked out again when the user goes on to its
  step, unless they changed it; `validate.first_id(BLOCK)` gives the next free block of IDs.
- An overlay another project staged can be built on: `overlay.include(folder)` copies its files
  and names (the Item wizard does this with a Look's overlay, the Sound wizard with an
  Animation's). Shared writers: `texture_writer`, `material_writer`, `names` (`overlay.name`),
  `clip_writer`, `sound_writer`, and `overlay.icon` for item icons.
- `default` may be a function `(ctx, values)`, so it can follow the stock asset the user picked
  (`ctx.stock_monster(...)` is how the Monster wizard copies the stock monster's family).
- `when=lambda values: ...` hides a field; `check=` and a step's `checks=` return problems.
- Use `wizard/validate.py` for the shared rules: ID range and collisions, names, bone counts,
  texture sizes, clip lengths, and value ranges from the type tables (`field_value`).
- A project file keeps only these answers and stock IDs (`wizard/project.py`). If a later
  version renames a field, add a function to `project.MIGRATIONS` and raise `VERSION`.

If the shelf brings art from Blender, also declare what to export. The Monster wizard
declares a whole body; the others declare a `SCENE` of images, meshes, actions and sounds by
field (`blender_body.export_scene`), for example the Look's
`SCENE = {"images": ("map1", ...), "meshes": ("body",)}`. The Monster's:

```python
BODY = {"rig": "rig", "atlas": "atlas",
        "clips": {"idle": ("idle", "idle_end", None), "attack": ("attack", "attack_end", "contact")}}
def load_body(folder): ...       # read what blender_body.export_for wrote
def body_issues(body): ...       # checks on it, shown before anything is written
```

A `SCENE` can also name a `layouts` field (the Place's): the add-on writes the Place tools'
layout under that root empty (`blender_place.export_layout`: `layout.json` and each prop's mesh
and atlas), and while the project is open it gives the checks a preview of the layout without
the props' meshes (`body["preview"]`), so steps can be checked before Stage exports them.

## 2. Write the writer

```python
from .writer import Writer

class ItemWriter(Writer):
    shelf = "item"

    def planned(self):           # every new file, before anything is read or written
        b = self.project.inputs["first_id"]
        return [("GameBalance", b, "AssetStudio_EmberRing")]

    def build(self):             # an Overlay with every file, each checked
        overlay = Overlay(self.target, self.gamedata)
        doc = self.gamedata.doc("GameBalance", self.project.stock["start_from"]["sno"])
        ...                      # change the tree (sno_json's JSON) from the answers
        overlay.add("GameBalance", b, self.gamedata.write("GameBalance", doc, b), "AssetStudio_EmberRing")
        return overlay
```

- Read stock files with `self.gamedata.doc(group, sno)` and write new ones with
  `self.gamedata.write(group, doc, sno)`: it writes through the type tables, reads the result
  back and refuses a file that does not round-trip.
- `Writer.issues()` already refuses IDs and names the game, the library or the PS4 pack has.
- Changed copies of stock files (a string list with a new name) go in with `overlay.replace`.
- Never write inside a Git checkout; `Overlay.write` refuses to.

## 3. Say how to test it

```python
    def launch(self):
        return {"actor": None, "world": "trOUT_Town", "mods": {},
                "commands": ["item AssetStudio_EmberRing"], "zones": {}}
```

`wizard/launch.py` starts the build in `world` with a new throwaway save and hero, writes `mods`
to its `mods.txt` and `zones` to its `zones/` folder, and sends `commands` to the Cheats mod once
the hero is in the game. If a test needs a new cheat command, add it to NSD3Recomp's Cheats mod.

## 4. Make it shareable

Recipes (`recipe.py`) rebuild a project from another player's copy, so a shelf must keep
everything it needs in the project's answers, the stock names it picked and its inputs:

- `Writer.stage` copies the folder exported from Blender and every file a `file` field names
  into the overlay's `studio_inputs/` (listed in the manifest's `inputs`). The game never reads
  it; `recipe pack` packs it. Inputs must be the user's own work in a kind the recipe check
  knows (`recipe.INPUT_KINDS`, and the JSON shapes in `recipe._json_problem`); add the shape of
  any new export there.
- A `folder` field that names another project's overlay becomes `@project:<id>` in the recipe,
  and is built first on the other side; a `file` field becomes `@input:<path>`.
- Stock files are matched by name on the other copy (`gamedata.ref(group, name)`), so pick stock
  files by name, not by number alone.
- If a shelf's input is a stock file the user changed (a reshaped mesh, an edited clip), say so
  in `recipe.derived`: a recipe cannot carry it.

## 5. Put it on the shelf

In `wizard/shelves.py`, add the shelf's module to `WIZARDS` (a module `wizard/<name>.py` with
`WIZARD`, and `load_body` if it brings art). The browser,
the Blender add-on's wizard tab and `studio.py steps|new|set|validate|stage` pick it up from
there. Then add tests with made-up data (`studio/test_wizard.py`, `test_wizards3.py`) (no game files: the tests run
in CI) and tick the shelf's line in [ROADMAP.md](ROADMAP.md).

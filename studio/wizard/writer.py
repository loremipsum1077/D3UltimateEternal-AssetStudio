"""What every shelf's writer does: turn a project into an overlay, and say how to try it.

A writer gets the project (the user's inputs and stock IDs), the library it reads stock files
from (GameData), the build it writes for (overlay.Target) and, for shelves that bring art
from Blender, the exported scene (`body`). It plans its new files first, so the wizard can
show and check them before anything is written.
"""
from pathlib import Path

from .overlay import Overlay

INPUTS = "studio_inputs"


class Writer:
    shelf = ""

    def __init__(self, project, gamedata, target, body=None):
        if project.shelf != self.shelf:
            raise ValueError(f"a {project.shelf} project is not for the {self.shelf} writer")
        self.project, self.gamedata, self.target, self.body = project, gamedata, target, body

    def id_block(self):
        """(first ID, count) of the block the project takes, for the ID registry, or None."""
        first = self.project.get("first_id")
        count = getattr(self, "block", None)
        return (int(first), count) if first is not None and count else None

    def claim(self, registry, key):
        """Records the project's ID block in the registry (raises RegistryError on a clash)."""
        ids = self.id_block()
        if ids is not None:
            name = self.project.get("asset_name") or self.shelf
            registry.claim(key, self.shelf, name, ids[0], ids[1])
            registry.save()

    def planned(self):
        """[(group, sno, name)] of the files this project adds to the game."""
        raise NotImplementedError

    def issues(self):
        """Problems found before writing: IDs or names taken, stock files it cannot use."""
        return _collisions(self)

    def build(self):
        """An Overlay with every file gathered and checked; nothing written yet."""
        raise NotImplementedError

    def launch(self):
        """How to try it in game: {"actor": name to spawn, "commands": [cheats lines],
        "zones": {file name: text}}."""
        return {"actor": None, "commands": [], "zones": {}}

    def stage(self, out, registry=None, key=None, body_folder=None):
        """Writes the overlay. The user's own inputs go beside its files, in studio_inputs/:
        the folder exported from Blender (`body_folder`) and each file a field names (a sound),
        so a recipe can be packed from the overlay (recipe.py). The game never reads them."""
        overlay = self.build()
        if registry is not None:
            self.claim(registry, key)
        inputs = self.inputs(body_folder)
        out = overlay.write(out, manifest={"shelf": self.shelf, "project": self.project.to_json(),
                                           "launch": self.launch(), "inputs": sorted(inputs)})
        for rel, src in sorted(inputs.items()):
            dst = out / INPUTS / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(Path(src).read_bytes())
        return out

    def inputs(self, body_folder=None):
        """{path under studio_inputs: file} of the user's own inputs to this project."""
        from .shelves import shelf
        out = {}
        if body_folder:
            body_folder = Path(body_folder)
            for f in sorted(body_folder.rglob("*")):
                if f.is_file():
                    out["body/" + f.relative_to(body_folder).as_posix()] = f
        wizard = shelf(self.shelf).wizard
        values = {**self.project.inputs, **self.project.stock}
        for field in wizard.fields:
            if field.kind == "file" and values.get(field.key) and field.shown(values):
                path = Path(values[field.key]).expanduser()
                if path.is_file():
                    out[f"files/{field.key}/{path.name}"] = path
        return out


def _collisions(writer):
    overlay = Overlay(writer.target, writer.gamedata)
    overlay.entries = list(writer.planned())
    return overlay.issues()

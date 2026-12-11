"""What a wizard can ask about while it runs: the library, the build, and the Blender scene.

Every part is optional, so a wizard also runs (and its tests pass) with none of them: a
check that needs the library is skipped without one. The Blender add-on passes a `scene`
adapter answering has(kind, name), action_end(name), marker_frame(word) and
body_issues(values); the command line passes an exported `body` instead.
"""
import importlib

from .project import Project


class Context:
    def __init__(self, gamedata=None, target=None, scene=None, body=None, wizard=None, fps=30,
                 registry=None, project_key=None):
        self.gamedata, self.target, self.scene, self.body = gamedata, target, scene, body
        self.wizard, self.fps = wizard, fps
        self.registry, self.project_key = registry, project_key  # registry.Registry, its key
        self._monsters = {}

    # The library.
    def stock_exists(self, group, sno):
        return True if self.gamedata is None else self.gamedata.has_id(group, sno)

    def stock_ref(self, group, name):
        if self.gamedata is None:
            return None
        try:
            return self.gamedata.ref(group, name)
        except KeyError:
            return None

    def stock_monster(self, actor_ref):
        """The Monster definition (sno_json data) of a stock actor, or None if it has none."""
        if self.gamedata is None or not actor_ref:
            return None
        sno = actor_ref["sno"]
        if sno not in self._monsters:
            actor = self.gamedata.doc("Actor", sno)["data"]
            monster = actor.get("snoMonster", -1)
            self._monsters[sno] = (self.gamedata.doc("Monster", monster)["data"]
                                   if monster not in (-1, None) and self.gamedata.has_id("Monster", monster)
                                   else None)
        return self._monsters[sno]

    def stock_monster_ref(self, actor_ref, field, group):
        m = self.stock_monster(actor_ref)
        if m is None or m.get(field, -1) in (-1, None):
            return None
        try:
            return self.gamedata.ref(group, m[field])
        except KeyError:
            return None

    # New IDs.
    def id_taken(self, sno):
        """Whether the game or the build already has `sno` in any group a shelf writes."""
        if self.gamedata is None:
            return False
        from .overlay import Known
        known = Known(self.gamedata, self.target) if self.target is not None else None
        for group in ("Actor", "Appearance", "Anim", "AnimSet", "Monster", "Textures", "GameBalance",
                      "Material", "SoundBank", "Sound", "Particle", "EffectGroup", "Light", "Power",
                      "AIBehavior", "AIState", "Scene"):
            if known.has_id(group, sno) if known else self.gamedata.has_id(group, sno):
                return True
        return False

    def next_id(self, count, fallback):
        """The first ID of a free block of `count` (the registry's), or `fallback`."""
        if self.registry is None:
            return fallback
        return self.registry.next_free(count, self.project_key, taken=self.id_taken)

    def id_issue(self, first, count):
        if self.registry is None:
            return None
        return self.registry.issue(first, count, self.project_key)

    # The Blender scene.
    def scene_has(self, kind, name):
        return True if self.scene is None else self.scene.has(kind, name)

    def action_end(self, name):
        return self.scene.action_end(name) if self.scene is not None and name else None

    def marker_frame(self, word):
        return self.scene.marker_frame(word) if self.scene is not None else None

    def image_size(self, name):
        """(width, height) of a Blender image by name, or None (no scene, or no such image)."""
        if self.scene is not None and hasattr(self.scene, "image_size"):
            return self.scene.image_size(name)
        return None

    def body_issues(self, values):
        if self.scene is not None:
            return self.scene.body_issues(values)
        if self.body is not None and self.wizard is not None:
            check = getattr(importlib.import_module(f"wizard.{self.wizard.shelf}"), "body_issues", None)
            return check(self.body) if check else []
        return []

    # The whole project.
    def writer_issues(self, values):
        if self.gamedata is None or self.target is None or self.wizard is None or self.wizard.writer is None:
            return []
        stock = {f.key: values[f.key] for f in self.wizard.fields if f.kind == "stock" and values.get(f.key)}
        inputs = {k: v for k, v in values.items() if k not in stock}
        try:
            return self.wizard.writer(Project(self.wizard.shelf, inputs, stock), self.gamedata,
                                      self.target, self.body).issues()
        except (KeyError, ValueError) as err:
            from .model import Issue
            return [Issue(str(err))]

"""The studio's shelves: every kind of asset, what it is made of, and its wizard.

The library browser lists each shelf's SNO groups, so every stock asset is browsable today.
A shelf with a wizard can make new ones; the others say "coming later" and name the roadmap
phase that brings theirs (docs/ROADMAP.md). docs/ADDING-A-SHELF.md says how to add one.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Shelf:
    key: str
    title: str
    groups: tuple            # SNO groups the browser lists under this shelf, main one first
    summary: str
    phase: int               # the roadmap phase that brings its wizard
    wizard: object = None    # a model.Wizard, set by the shelf's module
    only: tuple = ()         # (group, other group): the browser lists a file of `group` only
                             # if it uses a file of `other group` (an Actor with a Monster)

    @property
    def ready(self):
        return self.wizard is not None and self.wizard.writer is not None


# The shelves with a wizard, and the module (in this package) that declares it as WIZARD.
WIZARDS = {"monster": "monster", "look": "look", "item": "item", "animation": "animation", "sound": "sound",
           "effect": "effect", "skill": "skill", "place": "place"}


def _wizard(key):
    import importlib
    name = WIZARDS.get(key)
    return importlib.import_module(f"{__package__}.{name}").WIZARD if name else None


_SHELVES = (
    Shelf("monster", "Monster", ("Monster", "Actor", "TreasureClass"),
          "A new monster: body, rig and clips from Blender, stats, family, drops, a zone", 2,
          only=(("Actor", "Monster"),)),
    Shelf("item", "Item", ("GameBalance", "Recipe", "TreasureClass"),
          "A new item: name, slot, affixes, rarity, where it drops", 3),
    Shelf("look", "Look", ("Actor", "Appearance", "Textures", "Material"),
          "A stock actor or item with new maps or a reshaped body, added beside it", 3,
          only=(("Actor", "Appearance"),)),
    Shelf("animation", "Animation", ("Anim", "AnimSet", "AnimTree", "Actor"),
          "New or edited animations on a stock rig", 3,
          only=(("Actor", "AnimSet"),)),
    Shelf("sound", "Sound", ("Sound", "SoundBank", "Music", "AmbientSound"),
          "New sounds in a bank, for actors, powers and places", 3),
    Shelf("effect", "Effect", ("Particle", "EffectGroup", "Rope", "Trail", "Light"),
          "Particles and effect groups, with a Blender preview", 4),
    Shelf("skill", "Skill", ("Power", "SkillKit", "Condition"),
          "Player powers and monster attacks, one rune first", 4),
    Shelf("place", "Place", ("Worlds", "Scene", "LevelArea", "MarkerSet", "Encounter"),
          "A zone of your own from the game's tiles: your monsters, a boss, props from Blender", 5),
)


def shelves():
    """Every shelf, with its wizard where one exists."""
    out = []
    for s in _SHELVES:
        out.append(Shelf(s.key, s.title, s.groups, s.summary, s.phase, _wizard(s.key), s.only))
    return out


def shelf(key):
    for s in shelves():
        if s.key == key:
            return s
    raise KeyError(f"no shelf {key}")


def shelf_of_group(group):
    """The shelf that lists a group first, or any that lists it."""
    found = [s for s in _SHELVES if group in s.groups]
    return (sorted(found, key=lambda s: s.groups.index(group))[0].key) if found else None

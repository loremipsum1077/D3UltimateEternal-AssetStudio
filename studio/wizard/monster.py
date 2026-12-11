"""The Monster wizard: a new monster from a stock one, with its body, rig and clips from Blender.

Steps: start from a stock monster; bring the body, rig and clips; stats; drops; the attack test;
where it lives (a zone); review. The writer makes every file the monster needs under a block
of new IDs, so nothing of the stock monster is replaced:

    first ID +0  Actor       the stock monster's actor settings, pointing at the files below
             +1  Appearance  the author's mesh and skeleton (on the body template's layout)
             +2  Textures    the author's colour atlas
             +3  Anim        idle            +8  Anim  walk (optional)
             +4  Anim        attack          +9  Anim  death (or a generated sink)
             +5  AnimSet     every animation tag the stock monster has, on the clips above
             +6  Monster     the stock monster's definition: stats, family, drops changed
             +7  AnimTree    a copy of the stock monster's animation tree

and the Monsters string list's copy with the monster's name added. The zone the wizard makes
is a file for NSD3Recomp's zones (docs/ZONES.md there), with a "monster" line that puts the
new monster among the zone's ordinary ones.
"""
import json
import math
import re
import struct
from pathlib import Path

from .model import Field, Issue, Step, Wizard
from . import validate
from .writer import Writer

BLOCK = 16
OFFSET = {"Actor": 0, "Appearance": 1, "Textures": 2, "idle": 3, "attack": 4, "AnimSet": 5,
          "Monster": 6, "AnimTree": 7, "walk": 8, "death": 9}
# The body template: the layout the author's mesh and atlas are written in (actor_body.py).
TEMPLATE_ACTOR = "Skeleton_A"
TEMPLATE_APPEARANCE = 15379
TEMPLATE_TEXTURE = 48550
MONSTERS_STRINGS = "Monsters"          # GLOBALSNO_STRINGLIST_MONSTERS: a monster's name
# MonsterDefinition.pctAttributeModifiers: GameBalanceAttribute indexes (GameBalanceDefinition.h).
HEALTH = (4, 7)                         # GBA_HITPOINTS, GBA_HPRANGE
DAMAGE = tuple(range(22, 36)) + (109, 110)   # GBA_DAMAGE.._SIEGE ranges, GBA_DAMAGE_HOLY
EXPERIENCE = (58,)                      # GBA_EXPERIENCE


def label_hash(text):
    """The game's string label hash (XHashKey<LPCSTR>): h * 33 + c, as a signed 32-bit int."""
    h = 0
    for c in text.encode("utf-8"):
        h = (h * 33 + (c - 256 if c > 127 else c)) & 0xFFFFFFFF
    return h - (1 << 32) if h >= 1 << 31 else h


def ident(text):
    """An asset name from a display name: "Cinder Wisp" -> "CinderWisp"."""
    words = re.findall(r"[A-Za-z0-9]+", text or "")
    name = "".join(w[:1].upper() + w[1:] for w in words)
    if name and not name[0].isalpha():
        name = "M" + name
    return name[:32] or None


# Animation tags by kind. The decompilation's AnimTagsSwig.h names them all; these few are
# enough to sort a stock monster's tags when it is not checked out.
_TAG_NAMES = {69632: "NEUTRAL", 69648: "DEATH_01", 69664: "IDLE_01", 69680: "STUNNED",
              69712: "GET_HIT_01", 69728: "RUN", 69744: "WALK", 69776: "NORMAL_ATTACK_01",
              69792: "NORMAL_ATTACK_02", 69840: "RANGED_ATTACK_01", 69904: "SPECIAL_ATTACK_01",
              69968: "IDLE_NEUTRAL"}
_TAGS = {}


def tag_names():
    if not _TAGS:
        import sno_types
        root = sno_types.find_decomp()
        header = root / "src/X/Common/TagMaps/AnimTagsSwig.h" if root else None
        if header and header.is_file():
            for m in re.finditer(r"TAG_ACTOR_ANIMATION_(\w+)\s*=\s*(\d+)", header.read_text()):
                _TAGS[int(m.group(2))] = m.group(1)
        if not _TAGS:
            _TAGS.update(_TAG_NAMES)
    return _TAGS


def tag_kind(tag):
    """Which of the monster's clips plays for an animation tag: idle, walk, attack or death."""
    name = tag_names().get(tag, "")
    if "DEATH" in name or "DEAD" in name:
        return "death"
    if any(w in name for w in ("ATTACK", "SPELL", "CAST", "CHANNEL", "SPECIAL")):
        return "attack"
    if any(w in name for w in ("WALK", "RUN", "CHARGE", "STRAFE")):
        return "walk"
    return "idle"


# Defaults taken from the chosen stock monster (through the context).
def _from_monster(field, fallback):
    def default(ctx, values):
        m = ctx.stock_monster(values.get("start_from")) if ctx is not None else None
        return fallback if m is None else field(m)
    return default


def _start_default(ctx, values):
    return ctx.stock_ref("Actor", TEMPLATE_ACTOR) if ctx is not None else None


def _check_start(value, values, ctx):
    if ctx is None or getattr(ctx, "gamedata", None) is None:
        return None
    try:
        if ctx.stock_monster(value) is None:
            return "that actor is not a monster (it has no Monster file)"
    except (KeyError, ValueError) as err:
        return str(err)
    return None


def _check_first_id(value, values, ctx):
    return validate.id_block(value, BLOCK)


def _check_clips(values, ctx):
    issues = []
    for key, end in (("idle", "idle_end"), ("attack", "attack_end"), ("walk", "walk_end"),
                     ("death", "death_end")):
        if values.get(key) and values.get(end):
            message = validate.clip(values[end], getattr(ctx, "fps", 30),
                                    values.get("contact") if key == "attack" else None)
            if message:
                issues.append(Issue(message, end))
    body = getattr(ctx, "body_issues", None)
    if body is not None:
        issues += body(values)
    return issues


def _check_stats(values, ctx):
    types = getattr(getattr(ctx, "gamedata", None), "types", None)
    if types is None:
        return []
    issues = []
    for key, field, enum in (("monster_type", "eMonsterType", "MT_"), ("family", "eMonsterFamily", "MF_"),
                             ("gold", "nGoldGranted", None)):
        message = validate.field_value(types, "Monster", field, int(values[key]), enum)
        if message:
            issues.append(Issue(message, key))
    return issues


def _check_review(values, ctx):
    plan = getattr(ctx, "writer_issues", None)
    return plan(values) if plan is not None else []


def _name_default(ctx, values):
    return ident(values.get("display_name"))


STEPS = (
    Step("start", "Start from a stock monster", (
        Field("start_from", "Stock monster", "stock", group="Actor", default=_start_default,
              check=_check_start,
              help="Its actor, Monster, powers and AI are the new one's starting point"),
        Field("display_name", "Name", "text", default="Cinder Wisp",
              check=lambda v, vals, ctx: validate.display_name(v),
              help="What players see over its health bar"),
        Field("asset_name", "Asset name", "text", default=_name_default,
              check=lambda v, vals, ctx: validate.asset_name(v),
              help="Files are named AssetStudio_<asset name>"),
        Field("first_id", "First asset ID", "int", default=910400, minimum=validate.ID_MIN,
              maximum=validate.ID_MAX - BLOCK + 1, check=_check_first_id,
              help=f"The monster takes {BLOCK} IDs from here"),
    ), help="Pick the monster whose behaviour the new one starts with."),
    Step("body", "Body, rig and clips", (
        Field("rig", "Armature", "object", help="Every mesh skinned to it is the body"),
        Field("atlas", "Colour atlas", "image", required=False,
              help="Square RGBA, 32 to 512 pixels; without one, a sample palette"),
        Field("idle", "Idle", "action"),
        Field("idle_end", "Idle last frame", "frame", minimum=2, maximum=255,
              default=lambda ctx, v: ctx.action_end(v.get("idle")) if ctx else None),
        Field("attack", "Attack", "action"),
        Field("attack_end", "Attack last frame", "frame", minimum=2, maximum=255,
              default=lambda ctx, v: ctx.action_end(v.get("attack")) if ctx else None),
        Field("contact", "Attack contact frame", "frame", minimum=2, maximum=254,
              default=lambda ctx, v: ctx.marker_frame("contact") if ctx else None,
              help="The frame the blow lands; a timeline marker with 'contact' in its name sets it"),
        Field("walk", "Walk", "action", required=False, help="Without one, it walks in its idle"),
        Field("walk_end", "Walk last frame", "frame", minimum=2, maximum=255,
              when=lambda v: bool(v.get("walk")),
              default=lambda ctx, v: ctx.action_end(v.get("walk")) if ctx else None),
        Field("death", "Death", "action", required=False,
              help="Without one, it sinks into the ground"),
        Field("death_end", "Death last frame", "frame", minimum=2, maximum=255,
              when=lambda v: bool(v.get("death")),
              default=lambda ctx, v: ctx.action_end(v.get("death")) if ctx else None),
    ), help="Model, rig, paint and animate in Blender; clips start at frame 1.",
        checks=(_check_clips,)),
    Step("stats", "Stats", (
        Field("health", "Health ×", "float", default=1.0, minimum=.1, maximum=20,
              help="Times the stock monster's; it still grows with the zone's level"),
        Field("damage", "Damage ×", "float", default=1.0, minimum=.1, maximum=20),
        Field("experience", "Experience ×", "float", default=1.0, minimum=0, maximum=20),
        Field("monster_type", "Type", "choice", choices=validate.enum_choices("MT_"),
              default=_from_monster(lambda m: str(m["eMonsterType"]), "0")),
        Field("family", "Family", "choice", choices=validate.enum_choices("MF_"),
              default=_from_monster(lambda m: str(m["eMonsterFamily"]), "0")),
        Field("gold", "Gold it drops", "int", minimum=0, maximum=100000,
              default=_from_monster(lambda m: m["nGoldGranted"], 0)),
    ), help="Level scaling is the game's: health and damage follow the zone's monster level.",
        checks=(_check_stats,)),
    Step("drops", "Drops", (
        Field("treasure_class", "Treasure class", "stock", group="TreasureClass",
              default=lambda ctx, v: ctx.stock_monster_ref(v.get("start_from"), "snoTreasureClass",
                                                           "TreasureClass") if ctx else None,
              help="What it drops when it dies"),
    )),
    Step("attack", "Attack test", (
        Field("test_damage", "Test hit (% of max life)", "float", default=8, minimum=1, maximum=40,
              help="For the 'asset slam' cheat; in a zone it fights with the stock monster's powers"),
        Field("test_radius", "Test hit radius", "float", default=3.1, minimum=.25, maximum=15),
        Field("test_reach", "Test start range", "float", default=9, minimum=1, maximum=30),
        Field("test_cooldown", "Test recovery (s)", "float", default=1.5, minimum=.25, maximum=20),
    )),
    Step("zone", "Where it lives", (
        Field("zone_title", "Zone name", "text",
              default=lambda ctx, v: f"{v.get('display_name') or 'Monster'} Hollow",
              check=lambda v, vals, ctx: validate.display_name(v)),
        Field("spawn_like", "Monsters of", "stock", group="LevelArea",
              default=lambda ctx, v: ctx.stock_ref("LevelArea", "A1_trDun_Level04") if ctx else None,
              help="The place whose monsters, elites and chests the zone borrows"),
        Field("share", "Share of its groups (%)", "float", default=50, minimum=1, maximum=100),
        Field("density", "How many monsters", "float", default=1.5, minimum=.5, maximum=5),
    ), help="A zone for NSD3Recomp's Player hideout mod, with the new monster in it."),
    Step("review", "Review and stage", (), checks=(_check_review,),
         help="Validate checks everything; Stage writes the private overlay."),
)


# A small Cathedral zone: rooms of the game's own, by name and position (docs/ZONES.md).
ZONE_SCENES = (
    ("trDun_Cath_E_Entrance_02", 480, 240), ("trDun_Cath_NSW_01", 480, 480),
    ("trDun_Cath_SE_02", 240, 480), ("trDun_Cath_NE_Hall_01", 720, 480),
    ("trDun_Cath_SEW_02", 240, 720), ("trDun_Cath_NS_01", 480, 720),
    ("trDun_Cath_NEW_01", 720, 720), ("trDun_Cath_SW_Hall_01", 240, 960),
    ("trDun_Cath_NSE_01", 480, 960), ("trDun_Cath_NW_Hall_01", 720, 960),
    ("trDun_Cath_EW_02", 480, 1200), ("trDun_Cath_W_01", 480, 1440))


def zone_text(title, spawn_like, actor, share, density):
    lines = ["# A zone made by D3 Ultimate Eternal Asset Studio (NSD3Recomp docs/ZONES.md).",
             f"title {title}", "act 1", "world a1trDun_Level04", f"spawnlike {spawn_like}",
             f"density {density:g}", f"monster {actor} {share:g}", ""]
    lines += [f"scene {n} {x} {y}" for n, x, y in ZONE_SCENES]
    lines += ["", "start 545 400 90", "place Waypoint 560 425 0", ""]
    return "\n".join(lines)


def zone_file(asset_name):
    return f"studio-{asset_name.lower()}"


class MonsterWriter(Writer):
    shelf = "monster"

    def value(self, key, default=None):
        v = self.project.get(key, default)
        return default if v is None else v

    @property
    def first(self):
        return int(self.value("first_id"))

    @property
    def stem(self):
        return "AssetStudio_" + self.value("asset_name")

    def has_clip(self, kind):
        return bool(self.body and self.body["rig"].get(kind)) or (
            self.body is None and bool(self.value(kind)))

    def planned(self):
        stem, b = self.stem, self.first
        rows = [("Actor", b, stem), ("Appearance", b + 1, stem + "_Body"),
                ("Textures", b + 2, stem + "_Atlas"), ("Anim", b + 3, stem + "_Idle"),
                ("Anim", b + 4, stem + "_Attack"), ("AnimSet", b + 5, stem + "_AnimSet"),
                ("Monster", b + 6, stem), ("AnimTree", b + 7, stem + "_AnimTree")]
        if self.has_clip("walk"):
            rows.append(("Anim", b + 8, stem + "_Walk"))
        rows.append(("Anim", b + 9, stem + "_Death"))
        return rows

    def issues(self):
        from .writer import _collisions
        return _collisions(self)

    def actor_project(self):
        from actor_project import ActorProject
        return ActorProject(self.value("asset_name"), self.first, self.value("test_damage") / 100,
                            self.value("test_radius"), self.value("test_reach"),
                            self.value("test_cooldown"))

    # The files.
    def build(self):
        from .overlay import Overlay
        if self.body is None:
            raise ValueError("bring the body from Blender first")
        gd, b, stem = self.gamedata, self.first, self.stem
        project = self.actor_project()
        start = self.project.stock["start_from"]
        actor = gd.doc("Actor", start["sno"])
        a = actor["data"]
        monster = gd.doc("Monster", a["snoMonster"])
        tree = gd.doc("AnimTree", a["snoAnimTree"])
        template = gd.doc("Actor", TEMPLATE_ACTOR)["data"]
        overlay = Overlay(self.target, gd)

        app, tex, rig = self.body_files(project)
        overlay.add("Appearance", b + 1, app, stem + "_Body")
        overlay.add("Textures", b + 2, tex, stem + "_Atlas")
        clips = self.clips(rig, project)
        names = {"idle": "_Idle", "attack": "_Attack", "walk": "_Walk", "death": "_Death"}
        for kind, data in clips.items():
            overlay.add("Anim", b + OFFSET[kind], data, stem + names[kind])
        tags = self.stock_tags(a["snoAnimSet"])
        overlay.add("AnimSet", b + 5, self.animset(tags, clips), stem + "_AnimSet")

        a.update(snoAppearance=b + 1, snoAnimSet=b + 5, snoAnimTree=b + 7, snoMonster=b + 6,
                 snoPhysics=-1, arActorLooks=template["arActorLooks"])
        overlay.add("Actor", b, gd.write("Actor", actor, b), stem)
        overlay.add("Monster", b + 6, gd.write("Monster", self.monster(monster, start["sno"]), b + 6), stem)
        overlay.add("AnimTree", b + 7, gd.write("AnimTree", tree, b + 7), stem + "_AnimTree")
        sno, data, localized = self.strings()
        overlay.replace("StringList", sno, data, locale="enUS")
        overlay.replace("StringList", sno, data)
        overlay.text("asset_studio_encounter.txt", project.encounter())
        for name, text in self.launch()["zones"].items():
            overlay.text(f"{name}.zone.txt", text)
        return overlay

    def body_files(self, project):
        import actor_body
        from actor_rig import Rig
        from export_glb import appearance
        gd = self.gamedata
        rig = Rig(self.body["rig"], project)
        app = actor_body.make_appearance(gd.read("Appearance", TEMPLATE_APPEARANCE),
                                         self.body["mesh"], rig, project)
        *_, primitives = appearance(app, 0)
        if sum(len(m[3]) // 3 for m in primitives) != len(self.body["mesh"]["triangles"]):
            raise ValueError("the new Appearance does not read back with every triangle")
        size, rgba = self.body.get("texture") or (128, None)
        tex, _ = actor_body.make_texture(gd.read("Textures", TEMPLATE_TEXTURE), size,
                                         project=project, rgba=rgba)
        return app, tex, rig

    def clips(self, rig, project):
        from actor_rig import native_clip
        doc, b = self.body["rig"], self.first
        out = {"idle": native_clip(b + 3, doc["idle"], rig.hashes, True, b + 1),
               "attack": native_clip(b + 4, doc.get("attack") or doc["slam"], rig.hashes, False, b + 1)}
        if doc.get("walk"):
            out["walk"] = native_clip(b + 8, doc["walk"], rig.hashes, True, b + 1)
        # A clip that does not loop names a contact frame; a death's is its second.
        death = dict(doc["death"], contact=doc["death"].get("contact", 1)) if doc.get("death") \
            else sink(doc["idle"], rig)
        out["death"] = native_clip(b + 9, death, rig.hashes, False, b + 1)
        return out

    def stock_tags(self, animset_sno):
        """The animation tags of the stock monster's AnimSet (and the sets it inherits from)."""
        import actor_clips
        tags, seen, sno = set(), set(), animset_sno
        while sno not in (-1, None) and sno not in seen:
            seen.add(sno)
            parent, refs = actor_clips.animset(self.gamedata.read("AnimSet", sno), sno)
            tags |= {r["tag"] for rows in refs.values() for r in rows if r["weapon"] == -1}
            sno = parent
        return tags

    def animset(self, tags, clips):
        from actor_rig import make_set
        b = self.first
        ids = {kind: b + OFFSET[kind] for kind in clips}
        ids.setdefault("walk", ids["idle"])
        mapping = {tag: ids[tag_kind(tag)] for tag in tags}
        # Always these, whatever the stock monster has: idle, neutral, walk, run, attack, death.
        for tag, kind in ((69632, "idle"), (69968, "idle"), (69744, "walk"), (69728, "walk"),
                          (69776, "attack"), (69648, "death")):
            mapping.setdefault(tag, ids[kind])
        return make_set(mapping, b + 5)

    def monster(self, doc, stock_actor):
        m, b = doc["data"], self.first
        pct = m["pctAttributeModifiers"]
        for indexes, key in ((HEALTH, "health"), (DAMAGE, "damage"), (EXPERIENCE, "experience")):
            for i in indexes:
                pct[i] = pct[i] * float(self.value(key))
        m.update(snoActor=b, eMonsterType=int(self.value("monster_type")),
                 eMonsterFamily=int(self.value("family")), nGoldGranted=int(self.value("gold")),
                 szInternalName=self.stem)
        drops = self.project.stock.get("treasure_class")
        if drops:
            m["snoTreasureClass"] = drops["sno"]
        for group in m.get("arChampionSpawnGroups", []):
            for item in group.get("arSpawnItems", []):
                if item.get("snoActor") == stock_actor:
                    item["snoActor"] = b
        return doc

    def strings(self):
        gd = self.gamedata
        entry = gd.entry("StringList", MONSTERS_STRINGS)
        doc = gd.doc("StringList", entry["sno"])
        rows = doc["data"]["arStrings"]
        label = label_hash(self.stem)
        rows[:] = [r for r in rows if r["hLabel"] != label]
        rows.append({"szText": self.value("display_name"), "hLabel": label, "dwPad": 0})
        return entry["sno"], gd.write("StringList", doc, entry["sno"]), bool(entry["localized"])

    def launch(self):
        name = zone_file(self.value("asset_name"))
        spawn = self.project.stock.get("spawn_like") or {"name": "A1_trDun_Level04"}
        zone = zone_text(self.value("zone_title"), spawn["name"], self.stem,
                         float(self.value("share", 50)), float(self.value("density", 1.5)))
        # A new save has no zone but this one, so it is the first zone world; the developer
        # start puts the throwaway hero straight into it, and one monster is brought next to
        # the hero once in game (the zone's own are spread through it).
        return {"actor": self.stem, "zones": {name: zone}, "world": "W_D3Mod_Zone_1",
                "commands": ["level 20", f"spawn {self.stem} normal 12 0"], "mods": {"hideout": "1"}}


def sink(idle, rig, frames=30):
    """A death clip from the idle's first pose: the root sinks and shrinks away."""
    first = idle["poses"][0]
    root = rig.parent.index(-1)
    poses = []
    for f in range(frames):
        k = f / (frames - 1)
        pose = [list(p) for p in first]
        q, t, s = pose[root][:4], pose[root][4:7], pose[root][7]
        pose[root] = q + [t[0], t[1], t[2] - 2.5 * k * k] + [max(.05, s * (1 - .9 * k))]
        poses.append(pose)
    return {"name": "Death", "fps": idle["fps"], "poses": poses, "contact": 1}


# What this shelf brings from Blender, by field: the armature, the colour atlas, and each clip as
# (action field, last-frame field, contact-frame field or None). The add-on exports exactly
# these (blender_body.export_for), so the scene side needs no monster-only code.
BODY = {"rig": "rig", "atlas": "atlas",
        "clips": {"idle": ("idle", "idle_end", None), "attack": ("attack", "attack_end", "contact"),
                  "walk": ("walk", "walk_end", None), "death": ("death", "death_end", None)}}


def load_body(folder):
    """A body exported from Blender: mesh.json, rig.json (joints and clips), atlas.rgba."""
    folder = Path(folder)
    body = {"mesh": json.loads((folder / "mesh.json").read_text()),
            "rig": json.loads((folder / "rig.json").read_text())}
    atlas = folder / "atlas.rgba"
    if atlas.is_file():
        raw = atlas.read_bytes()
        size = math.isqrt(len(raw) // 4)
        if size * size * 4 != len(raw):
            raise ValueError("atlas.rgba is not a square RGBA image")
        body["texture"] = (size, raw)
    return body


def body_issues(body):
    """Checks of an exported body the wizard shows before anything is written."""
    issues = []
    rig = body["rig"]
    message = validate.bone_count(len(rig.get("joints", [])))
    if message:
        issues.append(Issue(message, "rig"))
    if not body["mesh"].get("triangles"):
        issues.append(Issue("no skinned mesh triangles", "rig"))
    if body.get("texture"):
        size = body["texture"][0]
        message = validate.texture_size(size, size)
        if message:
            issues.append(Issue(message, "atlas"))
    for key in ("idle", "attack", "walk", "death"):
        clip = rig.get(key) or (rig.get("slam") if key == "attack" else None)
        if clip is None:
            continue
        message = validate.clip(len(clip["poses"]), clip["fps"],
                                clip.get("contact", 0) + 1 if key == "attack" else None)
        if message:
            issues.append(Issue(message, key))
    return issues


WIZARD = Wizard("monster", "Monster", STEPS, MonsterWriter,
                "A new monster from a stock one, with its body, rig and clips from Blender")

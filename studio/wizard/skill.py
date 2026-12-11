"""The Skill wizard: a new skill for one class, from a stock skill of that class.

Steps: start from a stock skill (the class, the skill, the name); words (its description, the
level it unlocks at); numbers (damage, cost, cooldown, animation); its rune; how it looks and
sounds (icon, contact effect, sound); review. The writer copies the stock skill's Power under a
block of new IDs and adds it to the class's SkillKit, so the skill shows in skill selection
beside the stock ones and goes on the hotbar like them:

    first ID +0  Power        the stock skill, its numbers changed (its own script kept)
             +1  Textures     the icon, when the user brings one
             +2  EffectGroup  what plays at the contact frame: an effect and a sound

and the class's SkillKit with the new skill added (the overlay's copy of the stock file), the
skill's name and descriptions (Powers string list: <name>_name, _desc, _simple_desc) and its
runes' names and descriptions (AttributeDescriptions: NameRune_A#<name>, Rune_A#<name> and the
console menu's Simple_Rune_A#<name>), and
its icon (icons.txt). One rune is the skill's own (name, description, level); the other four
keep the stock skill's words, and its script decides what every rune does.

Pure Python over the library's sno_json trees; no bpy.
"""
import copy
import re
from pathlib import Path

import names
import power_writer as pw

from .attacks import CONTACT_FIELDS, contact_group
from .gamedata import gbid
from .model import Field, Issue, Step, Wizard
from . import validate
from .writer import Writer

BLOCK = 16
OFFSET = {"Power": 0, "icon": 1, "EffectGroup": 2}
SCENE = {"images": ("icon",), "meshes": ()}
POWERS_STRINGS = "Powers"                       # GLOBALSNO_STRINGLIST_POWERS
RUNE_STRINGS = "AttributeDescriptions"          # GLOBALSNO_STRINGLIST_ATTRIBUTE_DESCRIPTIONS
RUNES = "ABCDE"
# The console's skill menu shows at most five skills of a category (UISkillsConsole.cpp,
# MAX_SKILLS_PER_CATEGORY_CONSOLE).
CATEGORY_MAX = 5
ICON_COLLECTIONS = (0, 2)                      # IMAGE_COLLECTION_ITEM and _UI: the icon is found in both
# The heroes' classes: (SkillKit, label, developer-start class word, a stock skill to start from).
CLASSES = (
    ("Barbarian", "Barbarian", "barb", "Barbarian_Bash"),
    ("X1_Crusader", "Crusader", "crusader", "X1_Crusader_Punish"),
    ("Demonhunter", "Demon Hunter", "dh", "DemonHunter_Impale"),
    ("Monk", "Monk", "monk", "Monk_CripplingWave"),
    ("Necromancer", "Necromancer", "necro", "P6_Necro_BoneSpikes"),
    ("WitchDoctor", "Witch Doctor", "wd", "Witchdoctor_PoisonDart"),
    ("Wizard", "Wizard", "wiz", "Wizard_MagicMissile"),
)
KIT = {c[0]: c for c in CLASSES}


def label_hash(text):
    """The string lists' label hash (XHashKey<LPCSTR>): h * 33 + c, signed 32-bit."""
    h = 0
    for c in str(text).encode("utf-8"):
        h = (h * 33 + (c - 256 if c > 127 else c)) & 0xFFFFFFFF
    return h - (1 << 32) if h >= 1 << 31 else h


def string(gd, stringlist, label, default=""):
    """A stock string list's text for `label`, or `default`."""
    doc = gd.doc("StringList", stringlist)["data"]
    h = label_hash(label)
    return next((s["szText"] for s in doc.get("arStrings", []) if s["hLabel"] == h), default)


def damage_formulas(text):
    """The script formulas a stock description shows as damage: {Script Formula N} in a sentence
    that says "damage"."""
    found = []
    for sentence in re.split(r"(?<=[.!?])\s+|\n", text or ""):
        if "damage" not in sentence.lower():
            continue
        for n in re.findall(r"Script Formula (\d+)", sentence):
            if int(n) not in found:
                found.append(int(n))
    return found


def _kit_entry(ctx, values, kit=None):
    """The stock skill's SkillKit entry, or None."""
    gd = getattr(ctx, "gamedata", None) if ctx is not None else None
    ref = values.get("start_from")
    if gd is None or not isinstance(ref, dict):
        return None
    kit = kit or gd.doc("SkillKit", values.get("hero_class") or "Wizard")["data"]
    return next((e for e in kit["arActiveSkillEntries"] if e["snoPower"] == ref["sno"]), None)


def _stock(ctx, values):
    gd = getattr(ctx, "gamedata", None) if ctx is not None else None
    ref = values.get("start_from")
    if gd is None or not isinstance(ref, dict):
        return None
    try:
        return gd.doc("Power", ref["sno"])
    except (KeyError, ValueError):
        return None


def _name(ctx, values):
    """The stock skill's SNO name (its strings' labels start with it)."""
    ref = values["start_from"]
    return ref.get("name") or ctx.gamedata.ref("Power", ref["sno"])["name"]


def renamed(text, ctx, values):
    """A stock text with the stock skill's name in it changed to the new skill's."""
    old = string(ctx.gamedata, POWERS_STRINGS, _name(ctx, values) + "_name")
    new = values.get("display_name")
    return text.replace(old, new) if old and new and text else text


def _from_stock_text(suffix, fallback=""):
    def default(ctx, values):
        doc = _stock(ctx, values)
        if doc is None:
            return fallback
        return renamed(string(ctx.gamedata, POWERS_STRINGS, _name(ctx, values) + suffix, fallback), ctx, values)
    return default


def _rune_text(prefix, fallback=""):
    def default(ctx, values):
        doc = _stock(ctx, values)
        rune = values.get("rune") or "A"
        if doc is None:
            return fallback
        return renamed(string(ctx.gamedata, RUNE_STRINGS, f"{prefix}_{rune}#{_name(ctx, values)}", fallback), ctx, values)
    return default


def _from_power(read, fallback):
    def default(ctx, values):
        doc = _stock(ctx, values)
        v = read(pw.Power(doc)) if doc is not None else None
        return fallback if v is None else round(float(v), 3)
    return default


def _from_entry(field, fallback):
    def default(ctx, values):
        e = _kit_entry(ctx, values)
        return fallback if e is None else e[field]
    return default


def _start_default(ctx, values):
    kit = KIT.get(values.get("hero_class") or "Wizard")
    return ctx.stock_ref("Power", kit[3]) if ctx is not None and kit else None


def _check_start(value, values, ctx):
    if getattr(ctx, "gamedata", None) is None:
        return None
    if _kit_entry(ctx, dict(values, start_from=value)) is None:
        return f"not a skill of the {values.get('hero_class')} SkillKit: pick one of that class's skills"
    return None


def _check_category(values, ctx):
    gd = getattr(ctx, "gamedata", None) if ctx is not None else None
    if gd is None or not values.get("start_from"):
        return []
    kit = gd.doc("SkillKit", values.get("hero_class") or "Wizard")["data"]
    entry = _kit_entry(ctx, values, kit)
    if entry is None:
        return []
    n = sum(1 for e in kit["arActiveSkillEntries"] if e["eCategoryNew"] == entry["eCategoryNew"])
    if n >= CATEGORY_MAX:
        return [Issue(f"its category already has {n} skills, the most the skill menu shows: "
                      "start from a skill of another category", "start_from")]
    return []


def _check_review(values, ctx):
    plan = getattr(ctx, "writer_issues", None)
    return plan(values) if plan is not None else []


STEPS = (
    Step("start", "Start from a stock skill", (
        Field("hero_class", "Class", "choice", choices=tuple((c[0], c[1]) for c in CLASSES),
              default="Wizard"),
        Field("start_from", "Stock skill", "stock", group="Power", default=_start_default,
              check=_check_start, help="A skill of that class: its script, runes and category"),
        Field("display_name", "Name", "text", default="Frost Bolt",
              check=lambda v, vals, ctx: validate.display_name(v),
              help="What players see in skill selection and on the hotbar"),
        validate.other_languages(),
        Field("asset_name", "Asset name", "text",
              default=lambda ctx, v: re.sub(r"[^A-Za-z0-9]", "", v.get("display_name") or "") or None,
              check=lambda v, vals, ctx: validate.asset_name(v),
              help="Files are named AssetStudio_<asset name>"),
        validate.first_id(BLOCK),
    ), checks=(_check_category,),
        help="The new skill sits beside the stock one, in the same category of the skill menu."),
    Step("words", "What it says", (
        Field("description", "Description", "text", default=_from_stock_text("_desc"),
              help="The long tooltip; {Script Formula 1} and the like show the skill's numbers"),
        Field("simple_description", "Short description", "text", default=_from_stock_text("_simple_desc")),
        Field("unlock_level", "Unlocks at level", "int", minimum=1, maximum=70,
              default=_from_entry("nMasteryReq", 1)),
    )),
    Step("numbers", "Damage, cost and cooldown", (
        Field("damage", "Damage ×", "float", default=1.0, minimum=.05, maximum=20,
              help="The damage numbers the stock description shows, times this"),
        Field("cost", "Resource cost", "float", minimum=0, maximum=500, required=False,
              default=_from_power(lambda p: p.general.value(pw.RESOURCE_COST), None),
              help="Empty keeps the stock skill's cost"),
        Field("cooldown", "Cooldown (s)", "float", minimum=0, maximum=120, required=False,
              default=_from_power(lambda p: p.general.value(pw.COOLDOWN), None),
              help="Empty keeps the stock skill's (none, for most)"),
        Field("animation_like", "Animation like", "stock", group="Power", required=False,
              help="Another skill whose cast animation it plays (empty keeps its own)"),
    )),
    Step("rune", "Its rune", (
        Field("rune", "Rune", "choice", choices=tuple((r, f"Rune {r}") for r in RUNES), default="A",
              help="Which of the stock skill's runes becomes this skill's own"),
        Field("rune_name", "Rune name", "text", default=_rune_text("NameRune"),
              check=lambda v, vals, ctx: validate.display_name(v)),
        Field("rune_description", "Rune description", "text", default=_rune_text("Rune")),
        Field("rune_level", "Rune unlocks at level", "int", minimum=1, maximum=70,
              default=lambda ctx, v: v.get("unlock_level") or 1),
    ), help="One rune first: the other four keep the stock skill's names, and its script "
            "decides what each rune does."),
    Step("look", "Icon, effect and sound", (
        Field("icon", "Own icon", "image", required=False,
              help="Square, 64x64 or 128x128 pixels; without one, the stock skill's icon"),
    ) + CONTACT_FIELDS, help="The effect and sound play on the hero at the skill's contact frame."),
    Step("review", "Review and stage", (), checks=(_check_review,),
         help="Check looks over every step; Stage files writes the private overlay, and Test "
              "in game starts your test build with a hero of the class who has it."),
)


class SkillWriter(Writer):
    shelf = "skill"
    block = BLOCK

    def value(self, key, default=None):
        v = self.project.get(key, default)
        return default if v is None else v

    @property
    def first(self):
        return int(self.value("first_id"))

    @property
    def stem(self):
        return "AssetStudio_" + self.value("asset_name")

    @property
    def kit(self):
        return self.value("hero_class", "Wizard")

    def planned(self):
        b, stem = self.first, self.stem
        rows = [("Power", b, stem)]
        if self.value("icon"):
            rows.append(("Textures", b + OFFSET["icon"], stem + "_Icon"))
        if self.value("effect_from", "none") != "none" or self.value("sound_from", "none") != "none":
            rows.append(("EffectGroup", b + OFFSET["EffectGroup"], stem + "_Contact"))
        return rows

    def issues(self):
        from .writer import _collisions
        return _collisions(self)

    def icon_handle(self):
        return gbid(self.stem + "_Icon")

    def icon_texture(self, handle):
        import numpy as np
        import texture_writer as tw
        img = (self.body or {}).get("images", {}).get("icon")
        if img is None:
            raise ValueError("bring the icon picture from Blender first")
        return tw.make(self.first + OFFSET["icon"], np.asarray(img, np.uint8), "switch",
                       frames=[(handle & 0xFFFFFFFF, 0.0, 0.0, 1.0, 1.0)])

    def power(self, stock, stock_name, effect_group=None, icon=None):
        """The new skill's Power tree from the stock one's."""
        gd = self.gamedata
        p = pw.Power(stock)
        k = float(self.value("damage", 1.0))
        if k != 1.0:
            desc = string(gd, POWERS_STRINGS, stock_name + "_desc")
            scaled = [n for n in damage_formulas(desc) if p.general.scale(pw.script_formula(n), k)]
            if not scaled:
                p.scale_damage(k)
        if self.value("cost") is not None:
            p.set_cost(float(self.value("cost")))
        if self.value("cooldown") is not None:
            p.set_cooldown(float(self.value("cooldown")))
        like = self.project.stock.get("animation_like")
        if like:
            tag = pw.Power(gd.doc("Power", like["sno"])).general.value(pw.ANIMATION_TAG)
            if tag is not None:
                p.set_animation(int(tag))
        if effect_group is not None:
            p.set_contact_effect(effect_group)
        if icon is not None:
            p.set_icon([icon] * len(pw.ICON_TAGS))
        return p

    def skill_kit(self, new):
        """The class's SkillKit tree with the new skill added after the stock one."""
        gd = self.gamedata
        kit = gd.doc("SkillKit", self.kit)
        entries = kit["data"]["arActiveSkillEntries"]
        stock = self.project.stock["start_from"]["sno"]
        i = next(i for i, e in enumerate(entries) if e["snoPower"] == stock)
        entry = copy.deepcopy(entries[i])
        entry.update(snoPower=new, nMasteryReq=int(self.value("unlock_level", entry["nMasteryReq"])),
                     fInitiallyGranted=0, bNew=0, bRuneNew=[0] * len(entry.get("bRuneNew", [0] * 5)))
        entry[f"nRune{self.value('rune', 'A')}Req"] = int(self.value("rune_level", 1))
        entries.insert(i + 1, entry)
        return kit

    def build(self):
        from .overlay import Overlay
        gd, b, stem = self.gamedata, self.first, self.stem
        overlay = Overlay(self.target, gd)
        ref = self.project.stock["start_from"]
        stock = gd.doc("Power", ref["sno"])
        stock_name = ref.get("name") or gd.ref("Power", ref["sno"])["name"]

        group = contact_group(gd, self.value, self.project.stock, overlay)
        effect = None
        if group is not None:
            effect = b + OFFSET["EffectGroup"]
            overlay.add("EffectGroup", effect, gd.write("EffectGroup", group, effect), stem + "_Contact")
        icon = None
        if self.value("icon"):
            icon = self.icon_handle()
            overlay.add("Textures", b + OFFSET["icon"], self.icon_texture(icon), stem + "_Icon")
            for c in ICON_COLLECTIONS:
                overlay.icon(icon, b + OFFSET["icon"], 0, collection=c)
        p = self.power(stock, stock_name, effect, icon)
        overlay.add("Power", b, gd.write("Power", p.doc, b), stem)

        kit_sno = gd.entry("SkillKit", self.kit)["sno"]
        overlay.replace("SkillKit", kit_sno, gd.write("SkillKit", self.skill_kit(b), kit_sno))
        self.words(overlay, stock_name)
        return overlay

    def words(self, overlay, stock_name):
        gd, stem = self.gamedata, self.stem
        powers = gd.entry("StringList", POWERS_STRINGS)["sno"]
        runes = gd.entry("StringList", RUNE_STRINGS)["sno"]
        overlay.name(powers, stem + "_name", self.value("display_name"),
                     names.parse_translations(self.value("other_languages")))
        overlay.name(powers, stem + "_desc", self.value("description") or "")
        overlay.name(powers, stem + "_simple_desc", self.value("simple_description") or "")
        stats = string(gd, POWERS_STRINGS, stock_name + "_var_stats")
        if stats:
            overlay.name(powers, stem + "_var_stats", stats)
        own = self.value("rune", "A")
        for r in RUNES:
            name = self.value("rune_name") if r == own else string(gd, RUNE_STRINGS, f"NameRune_{r}#{stock_name}")
            desc = self.value("rune_description") if r == own else string(gd, RUNE_STRINGS, f"Rune_{r}#{stock_name}")
            if name:
                overlay.name(runes, f"NameRune_{r}#{stem}", name)
            if desc:
                overlay.name(runes, f"Rune_{r}#{stem}", desc)
            # The console's skill menu shows the short one.
            simple = self.value("rune_description") if r == own else \
                string(gd, RUNE_STRINGS, f"Simple_Rune_{r}#{stock_name}") or desc
            if simple:
                overlay.name(runes, f"Simple_Rune_{r}#{stem}", simple)

    def launch(self):
        level = max(int(self.value("unlock_level", 1)), int(self.value("rune_level", 1)))
        return {"actor": None, "zones": {}, "world": None, "hero": KIT[self.kit][2],
                "commands": [f"level {max(level, 2)}", "numbers on",
                             f"skill {self.stem} 0 {self.value('rune', 'A')}"], "power": self.first}


def load_body(folder):
    """What Blender exported for a skill: icon.png (optional)."""
    import texture_writer as tw
    path = Path(folder) / "icon.png"
    return {"images": {"icon": tw.read_png(path.read_bytes())} if path.is_file() else {}}


WIZARD = Wizard("skill", "Skill", STEPS, SkillWriter,
                "A new skill for one class from a stock one: damage, cost, cooldown, rune, icon, "
                "effect and sound")

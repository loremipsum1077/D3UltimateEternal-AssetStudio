"""The Item wizard: a new item from a stock one: its name, kind, rarity, stats, icon, look on
the ground and in the hand, and where it drops.

Steps: start from a stock item; name and kind (item type, rarity, level); stats (up to four
affixes of the game's, fixed on the item); look (the stock model or a Look project's, and an
icon of the stock item's or the user's own picture); where it drops (the item cheat only, a
stock treasure class, or a Monster project's monster); review. The writer makes, under a block
of new IDs:

    first ID +0  GameBalance    one item row (a copy of the stock item's, renamed and changed)
             +1  Textures       the icon, when the user brings one (one frame, its handle)
             +2  Actor          the item's actor (stock or the Look project's), when the icon
                                or the model is new: its inventory pictures name the new icon
             +3  TreasureClass  a copy of the treasure class the item joins
             +4  TreasureClass  the Monster project's monster's drops: its own, plus the item

plus the item's name in every language (strings.txt), its icon (icons.txt), and the treasure
class it joins replaced by one that drops what it did and, at the chance given, the new item.
A Look or Monster project the item uses is staged first; its overlay's files come along.

The game finds the item by its name: `item AssetStudio_<asset name>` gives it (Cheats mod).
"""
import copy
from pathlib import Path

from .gamedata import gbid, name_field
from .model import Field, Issue, Step, Wizard
from . import validate
from .writer import Writer

BLOCK = 16
OFFSET = {"GameBalance": 0, "icon": 1, "Actor": 2, "TreasureClass": 3, "monster_drops": 4}
ITEMS_STRINGS = "Items"            # GLOBALSNO_STRINGLIST_ITEMS: an item's name, by its row name
LEGENDARY_BIT = 1 << 0             # ItemFlags ITEM_LEGENDARY_BIT (GameBalanceDefinition.h): the
                                   # old style, which needs a family of base items to pick from
SPECIAL_BIT = 1 << 1               # ITEM_SPECIAL_BIT: what the game's own legendaries
                                   # (Unique_*) set, with gbidBaseItem naming their base item
NO_RANDOM_DROP_BIT = 1 << 4        # ITEM_NO_RANDOM_DROP_BIT: drops only where a treasure class names it
LDT_TREASURECLASS, LDT_ITEM = 0, 2  # LootDropType
TCC_ALL_OF = 1                     # TreasureClassChooseType: every entry, each at its chance
AFFIXES = 4
SCENE = {"images": ("icon",), "meshes": ()}


def _start_row(ctx, values):
    ref = values.get("start_from")
    if ctx is None or ctx.gamedata is None or not ref:
        return None
    try:
        return ctx.gamedata.row(ref)[1]
    except (KeyError, ValueError):
        return None


def _type_default(ctx, values):
    row = _start_row(ctx, values)
    if row is None:
        return None
    names = {gbid(r["name"]): r["name"] for r in ctx.gamedata.rows("GameBalance/ItemTypes")}
    name = names.get(row["gbidItemType"])
    return ctx.gamedata.ref("GameBalance/ItemTypes", name) if name else None


def _level_default(ctx, values):
    row = _start_row(ctx, values)
    return max(1, int(row.get("nItemLevel") or 1)) if row else 1


def _actor_default(ctx, values):
    row = _start_row(ctx, values)
    if row is None or row.get("snoActor", -1) in (-1, None):
        return None
    try:
        return ctx.gamedata.ref("Actor", row["snoActor"])
    except KeyError:
        return None


def _check_overlay(kind):
    def check(value, values, ctx):
        from .overlay import read_manifest
        try:
            manifest = read_manifest(value)
        except (OSError, ValueError):
            manifest = None
        if manifest is None:
            return "not a staged overlay: stage that project first"
        if manifest.get("shelf") != kind:
            return f"a {manifest.get('shelf')} project's overlay, not a {kind} project's"
        target = getattr(ctx, "target", None) if ctx is not None else None
        if target is not None and manifest.get("build") != target.kind:
            return f"staged for the {manifest.get('build')}-data build: stage it for this one"
        return None
    return check


def _check_affixes(values, ctx):
    seen, issues = set(), []
    for i in range(1, AFFIXES + 1):
        a = values.get(f"affix{i}")
        if a:
            if a["name"] in seen:
                issues.append(Issue("this affix is already on the item", f"affix{i}"))
            seen.add(a["name"])
    return issues


def _check_review(values, ctx):
    return list(ctx.writer_issues(values)) if ctx is not None else []


RARITY = (("legendary", "Legendary: orange, always these stats"),
          ("rolled", "Rolled: white to rare as it drops, with these stats too"))
DROP = (("cheat", "Only given by the item cheat"),
        ("treasure", "From a stock treasure class"),
        ("monster", "From a Monster project's monster"))
MODEL = (("stock", "A stock actor's model"), ("look", "A Look project's"))


STEPS = (
    Step("start", "Start from a stock item", (
        Field("start_from", "Stock item", "stock", group="GameBalance/Items",
              default=lambda ctx, v: ctx.stock_ref("GameBalance/Items", "Sword_1H_001") if ctx else None,
              help="Its row is the new item's starting point: slot, damage or armour, prices"),
        Field("display_name", "Name", "text", default="Ember Blade",
              check=lambda v, vals, ctx: validate.display_name(v),
              help="What players see on the item"),
        validate.other_languages(),
        Field("asset_name", "Asset name", "text",
              default=lambda ctx, v: _ident(v.get("display_name")),
              check=lambda v, vals, ctx: validate.asset_name(v),
              help="The item's row is AssetStudio_<asset name>; the item cheat takes that name"),
        validate.first_id(BLOCK),
    ), help="Pick the stock item the new one is like."),
    Step("kind", "Kind and rarity", (
        Field("item_type", "Item type", "stock", group="GameBalance/ItemTypes", default=_type_default,
              help="Its slot and who can use it (Sword, Helm, Ring...)"),
        Field("rarity", "Rarity", "choice", choices=RARITY, default="legendary"),
        Field("level", "Item level", "int", default=_level_default, minimum=1, maximum=70,
              help="Also the level a hero needs to use it"),
    ), help="What kind of item it is."),
    Step("stats", "Stats", tuple(
        Field(f"affix{i}", f"Affix {i}", "stock", group="GameBalance/Affixes", required=False,
              help="An affix of the game's (1xx_Damage IV, say): its stats are always on the item"
              if i == 1 else "")
        for i in range(1, AFFIXES + 1)), checks=(_check_affixes,),
         help="Fixed stats, on top of the stock item's own. Leave them empty for none."),
    Step("look", "Icon and model", (
        Field("model", "Model", "choice", choices=MODEL, default="stock"),
        Field("actor", "Stock model", "stock", group="Actor", default=_actor_default,
              when=lambda v: v.get("model", "stock") == "stock",
              help="On the ground and in the hero's hand"),
        Field("look_overlay", "Look project's overlay", "folder", required=False,
              when=lambda v: v.get("model") == "look", check=_check_overlay("look"),
              help="The folder Stage files wrote for a Look project (a reskinned weapon, say)"),
        Field("icon", "Own icon", "image", required=False,
              help="Tall, 64x128 or 128x256 pixels; without one, the model's own icon"),
    ), help="How the item looks in the inventory, on the ground and on the hero."),
    Step("drops", "Where it drops", (
        Field("drop", "Drops", "choice", choices=DROP, default="cheat"),
        Field("treasure_class", "Treasure class", "stock", group="TreasureClass",
              default=lambda ctx, v: ctx.stock_ref("TreasureClass", "Normal") if ctx else None,
              when=lambda v: v.get("drop") == "treasure",
              help="Everything that drops from it can now also drop the item"),
        Field("monster_overlay", "Monster project's overlay", "folder", required=False,
              when=lambda v: v.get("drop") == "monster", check=_check_overlay("monster"),
              help="The folder Stage files wrote for a Monster project"),
        Field("chance", "Drop chance (%)", "float", default=100, minimum=.1, maximum=100,
              when=lambda v: v.get("drop") in ("treasure", "monster")),
    ), help="The item cheat gives it in every case."),
    Step("review", "Review and stage", (), checks=(_check_review,),
         help="Check looks over every step; Stage files writes the private overlay, and Test "
              "in game gives the new item to a test hero."),
)


def _ident(text):
    from .monster import ident
    return ident(text)


class ItemWriter(Writer):
    shelf = "item"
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

    def new_actor(self):
        return bool(self.value("icon")) or self.value("model") == "look"

    def planned(self):
        b, stem = self.first, self.stem
        out = [("GameBalance", b, stem)]
        if self.value("icon"):
            out.append(("Textures", b + OFFSET["icon"], stem + "_Icon"))
        if self.new_actor():
            out.append(("Actor", b + OFFSET["Actor"], stem + "_Actor"))
        drop = self.value("drop", "cheat")
        if drop == "treasure":
            out.append(("TreasureClass", b + OFFSET["TreasureClass"], stem + "_StockDrops"))
        elif drop == "monster":
            out.append(("TreasureClass", b + OFFSET["monster_drops"], stem + "_MonsterDrops"))
        return out

    def issues(self):
        issues = list(super().issues())
        for key, kind in (("look_overlay", "look"), ("monster_overlay", "monster")):
            path = self.value(key)
            if path and self.value("model" if kind == "look" else "drop") == kind:
                from .overlay import read_manifest
                manifest = read_manifest(path) or {}
                mine = {(g, s) for g, s, _ in self.planned()}
                for f in manifest.get("files", []):
                    if (f["group"], f["sno"]) in mine:
                        issues.append(Issue(f"{f['group']} {f['sno']} is in the {kind} project too: "
                                            "give one of them another first ID", "first_id"))
        return issues

    # The files.
    def build(self):
        from .overlay import Overlay
        gd, b, stem = self.gamedata, self.first, self.stem
        overlay = Overlay(self.target, gd)
        actor_sno = self.value("actor", {}).get("sno") if isinstance(self.value("actor"), dict) else None
        actor_doc = None
        if self.value("model") == "look":
            manifest = overlay.include(self.value("look_overlay"))
            actors = [f for f in manifest["files"] if f["group"] == "Actor"]
            if not actors:
                raise ValueError("the Look project's overlay has no actor")
            actor_sno = actors[0]["sno"]
            actor_doc = self._read_overlay_doc(overlay, "Actor", actor_sno)
        elif actor_sno is None:
            raise ValueError("pick the item's model")
        if self.new_actor():
            if actor_doc is None:
                actor_doc = gd.doc("Actor", actor_sno)
            if self.value("icon"):
                handle = self.icon_handle()
                for slot in actor_doc["data"]["tInvImages"]:
                    slot["hDefaultImage"], slot["hFemaleImage"] = handle, 0
                overlay.add("Textures", b + OFFSET["icon"], self.icon_texture(handle), stem + "_Icon")
                overlay.icon(handle, b + OFFSET["icon"], 0)
            actor_sno = b + OFFSET["Actor"]
            overlay.add("Actor", actor_sno, gd.write("Actor", actor_doc, actor_sno), stem + "_Actor")
        doc = self.item_file(actor_sno)
        overlay.add("GameBalance", b, gd.write("GameBalance", doc, b), stem)
        overlay.name(gd.entry("StringList", ITEMS_STRINGS)["sno"], stem, self.value("display_name"),
                     _translations(self.value("other_languages")))
        drop = self.value("drop", "cheat")
        if drop == "treasure":
            tc = self.project.stock["treasure_class"]["sno"]
            copy_id = b + OFFSET["TreasureClass"]
            original = gd.doc("TreasureClass", tc)
            overlay.add("TreasureClass", copy_id, gd.write("TreasureClass", original, copy_id),
                        stem + "_StockDrops")
            overlay.replace("TreasureClass", tc, gd.write("TreasureClass", self.drops(original, copy_id), tc))
        elif drop == "monster":
            manifest = overlay.include(self.value("monster_overlay"))
            monsters = [f for f in manifest["files"] if f["group"] == "Monster"]
            if not monsters:
                raise ValueError("the Monster project's overlay has no Monster file")
            m = monsters[0]["sno"]
            mdoc = self._read_overlay_doc(overlay, "Monster", m)
            tc = mdoc["data"].get("snoTreasureClass", -1)
            new_tc = b + OFFSET["monster_drops"]
            base = gd.doc("TreasureClass", tc if tc not in (-1, None) else "Normal")
            overlay.add("TreasureClass", new_tc,
                        gd.write("TreasureClass", self.drops(base, tc if tc not in (-1, None) else None), new_tc),
                        stem + "_MonsterDrops")
            mdoc["data"]["snoTreasureClass"] = new_tc
            overlay.files[f"Monster/{m}.mon"] = gd.write("Monster", mdoc, m)
        return overlay

    def _read_overlay_doc(self, overlay, group, sno):
        import sno_json
        from .gamedata import extension
        data = overlay.files[f"{group}/{sno}.{extension(group)}"]
        return sno_json.read(self.gamedata.types, data, self.gamedata.types.root(group))

    def icon_handle(self):
        """The new icon's image handle: a hash of its name, as the game's own are."""
        return gbid(self.stem + "_Icon")

    def icon_texture(self, handle):
        import numpy as np
        import texture_writer as tw
        img = (self.body or {}).get("images", {}).get("icon")
        if img is None:
            raise ValueError("bring the icon picture from Blender first")
        img = np.asarray(img, np.uint8)
        return tw.make(self.first + OFFSET["icon"], img, "switch",
                       frames=[(handle & 0xFFFFFFFF, 0.0, 0.0, 1.0, 1.0)])

    def item_file(self, actor_sno):
        gd = self.gamedata
        doc, row = gd.row(self.project.stock["start_from"])
        doc = copy.deepcopy(doc)
        doc.pop("_layout", None)
        data = doc["data"]
        for table, columns in data.items():
            if isinstance(columns, dict):
                for column, rows in columns.items():
                    if isinstance(rows, list):
                        columns[column] = []
        row["tHeader_szName"] = name_field(self.stem)
        row["tHeader_gbid"] = 0
        row["snoActor"] = actor_sno
        item_type = self.project.stock.get("item_type")
        if item_type:
            row["gbidItemType"] = gbid(item_type["name"])
        level = int(self.value("level", row.get("nItemLevel") or 1))
        row["nItemLevel"] = level
        row["nNormalRequiredLevel"] = min(level, 70)
        flags = int(row.get("dwFlags", 0)) & ~(LEGENDARY_BIT | SPECIAL_BIT | NO_RANDOM_DROP_BIT)
        flags |= NO_RANDOM_DROP_BIT       # only where the wizard puts it, not every drop
        if self.value("rarity", "legendary") == "legendary":
            # On the stock item as its base item, as the game's legendaries are; the legendary
            # bit gives it legendary quality however it is made (the item cheat included),
            # and the base item its damage or armour at the hero's level.
            flags |= LEGENDARY_BIT | SPECIAL_BIT
            if row.get("gbidBaseItem", -1) in (-1, 0, None):
                row["gbidBaseItem"] = gbid(self.project.stock["start_from"]["name"])
        row["dwFlags"] = flags
        if "dwFlags_0x20" in row:
            row["dwFlags_0x20"] = flags
        row["nLegendaryDropWeight"] = 0
        row["gbidSet"] = -1
        row["ptAttributes"] = self.attributes(row.get("ptAttributes") or [])
        data["tItemTable"]["ptItems"] = [row]
        return doc

    def attributes(self, stock):
        """The stock item's fixed stats, then each affix's (the same stat once: the affix's)."""
        out = {}
        for a in stock:
            if a.get("eAttribute", -1) != -1:
                out[(a["eAttribute"], a.get("nParam", -1))] = copy.deepcopy(a)
        for i in range(1, AFFIXES + 1):
            ref = self.project.stock.get(f"affix{i}")
            if not ref:
                continue
            _, affix = self.gamedata.row(ref)
            for a in affix.get("ptAffixAttributes") or []:
                if a.get("eAttribute", -1) != -1:
                    entry = {k: copy.deepcopy(v) for k, v in a.items() if k != "_pad"}
                    out[(a["eAttribute"], a.get("nParam", -1))] = entry
        return list(out.values())

    def drops(self, base, original):
        """A treasure class that drops what `original` does (when given) and, at the chance
        given, the new item: every entry each at its own chance (TCC_ALL_OF)."""
        doc = copy.deepcopy(base)
        doc.pop("_layout", None)
        data = doc["data"]
        template = copy.deepcopy(data["ptModifierList"][0])
        mods = []
        if original is not None:
            sub = copy.deepcopy(template)
            sub.update(eDropType=LDT_TREASURECLASS, snoSubTreasureClass=original, flChance=1.0,
                       nWeight=100, snoCondition=-1)
            sub["tSpecificItem"]["gbidItem"] = -1
            mods.append(sub)
        item = copy.deepcopy(template)
        item.update(eDropType=LDT_ITEM, snoSubTreasureClass=-1, nWeight=100, snoCondition=-1,
                    flChance=float(self.value("chance", 100)) / 100, nQuantity=1, nQuantityDelta=0,
                    gbidQualityClass=-1, nItemLabel=-1, nItemLabel2=-1)
        item["tSpecificItem"].update(gbidItem=gbid(self.stem), nNumAffixes=0,
                                     gbidAffixes=[-1] * len(item["tSpecificItem"]["gbidAffixes"]))
        mods.append(item)
        data.update(ptModifierList=mods, nModifierCount=len(mods), eChooseType=TCC_ALL_OF,
                    flNoDrop=0.0)
        return doc

    def launch(self):
        out = {"actor": None, "zones": {}, "world": None,
               "commands": [f"level {max(int(self.value('level', 1)), 1)}", f"item {self.stem}"]}
        if self.value("drop") == "monster" and self.value("monster_overlay"):
            from .launch import plan
            mplan = plan(self.value("monster_overlay"))
            out.update(zones=mplan.get("zones", {}), world=mplan.get("world"),
                       mods=mplan.get("mods", {}))
            out["commands"] += [c for c in mplan.get("commands", []) if c.startswith("spawn")]
        return out


def _translations(text):
    import names
    return names.parse_translations(text)


def load_body(folder):
    """What Blender exported for an item: icon.png (optional)."""
    import texture_writer as tw
    path = Path(folder) / "icon.png"
    return {"images": {"icon": tw.read_png(path.read_bytes())} if path.is_file() else {}}


WIZARD = Wizard("item", "Item", STEPS, ItemWriter,
                "A new item from a stock one: name, kind, rarity, stats, icon, model and drops")

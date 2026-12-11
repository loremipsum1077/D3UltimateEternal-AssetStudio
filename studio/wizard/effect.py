"""The Effect wizard: a new particle effect from a stock one, in an effect group of its own.

Steps: start from a stock particle; how its particles look (texture, colours, sizes, life);
how they are emitted (rate, radius, looping); where it attaches (a hardpoint) and an optional
light; how to test it; review. The writer makes, under a block of new IDs:

    first ID +0  Particle     the stock particle with the answers (effect_writer.py)
             +1  EffectGroup  the particle at the hardpoint, and the light
             +2  Light        a stock light in the effect's colour (optional)
             +3  Textures     the author's picture, on the stock sheet's frames (optional)

An effect group is what the game plays on an actor: a power's contact frame plays one (the
Monster wizard's Attacks step and the Skill wizard take this project's overlay), and so does
the Cheats mod's `effect` command, which the test sends to play it on the hero.
"""
from pathlib import Path

import effect_writer as ew
from actor_rig import HARDPOINTS

from .model import Field, Issue, Step, Wizard
from . import validate
from .writer import Writer

BLOCK = 16
OFFSET = {"Particle": 0, "EffectGroup": 1, "Light": 2, "Textures": 3}
SCENE = {"images": ("picture",)}
# Sparks on a grey texture, so a colour shows as itself (a coloured texture tints every colour).
DEFAULT_PARTICLE = "ItemPassive_Mighty_1H_006_coldAura_sparkles"
DEFAULT_LIGHT = "g_explosionLight"
# A stock effect group whose header and settings a new one takes (any would do).
TEMPLATE_GROUP = "actor_fire_burning_tall"
ATTACH = tuple((name, name.replace("HP_", "").replace("Default", "Feet (the actor's origin)"))
               for name, _ in HARDPOINTS if name not in ("HP_light", "HP_Explosion", "HP_curse", "HP_aura"))
TEXTURE = (("stock", "The stock particle's"), ("other", "Another stock texture"),
           ("picture", "A picture from Blender"))


def stock_summary(ctx, values):
    """The chosen stock particle's summary (effect_writer.summary), or None."""
    ref = values.get("start_from")
    if ctx is None or getattr(ctx, "gamedata", None) is None or not ref:
        return None
    cache = ctx.__dict__.setdefault("_particles", {})
    if ref["sno"] not in cache:
        cache[ref["sno"]] = ew.summary(ctx.gamedata.doc("Particle", ref["sno"]))
    return cache[ref["sno"]]


def _from_stock(key, fallback):
    def default(ctx, values):
        s = stock_summary(ctx, values)
        return fallback if s is None else s[key]
    return default


def _check_colour(value, values, ctx):
    try:
        ew.parse_colour(value)
    except ValueError as err:
        return str(err)
    return None


def _check_start(value, values, ctx):
    if ctx is None or getattr(ctx, "gamedata", None) is None:
        return None
    try:
        s = stock_summary(ctx, {"start_from": value})
    except (KeyError, ValueError) as err:
        return str(err)
    if s["texture"] in (-1, None):
        return "this particle draws no texture of its own (a mesh or a ribbon): pick another"
    return None


def _check_picture(values, ctx):
    if values.get("texture_from", "stock") != "picture":
        return []
    size = ctx.image_size(values.get("picture")) if ctx is not None and values.get("picture") else None
    if size is None:
        return []
    message = validate.texture_size(*size, square=False, smallest=4, largest=1024)
    return [Issue(message, "picture")] if message else []


def _check_review(values, ctx):
    plan = getattr(ctx, "writer_issues", None)
    return plan(values) if plan is not None else []


STEPS = (
    Step("start", "Start from a stock particle", (
        Field("start_from", "Stock particle", "stock", group="Particle",
              default=lambda ctx, v: ctx.stock_ref("Particle", DEFAULT_PARTICLE) if ctx else None,
              check=_check_start,
              help="Its motion, texture sheet and blending are the new one's starting point"),
        Field("asset_name", "Asset name", "text", default="NewEffect",
              check=lambda v, vals, ctx: validate.asset_name(v),
              help="The effect group is AssetStudio_<asset name>; a power or the test plays it"),
        validate.first_id(BLOCK),
    ), help="Search the Effect shelf for a particle whose movement you like: fire, sparks, "
            "smoke, a glow."),
    Step("look", "How it looks", (
        Field("texture_from", "Texture", "choice", choices=TEXTURE, default="stock"),
        Field("texture", "Stock texture", "stock", group="Textures", required=False,
              when=lambda v: v.get("texture_from") == "other",
              help="A sheet laid out like the stock one (the particle steps through its frames)"),
        Field("picture", "Picture", "image", required=False,
              when=lambda v: v.get("texture_from") == "picture",
              help="RGBA, powers of two from 4 to 1024 a side; laid on the stock sheet's frames"),
        Field("colour_start", "Colour at birth", "text", default=_from_stock("colour_start", "ffffff"),
              check=_check_colour, help="Six hex digits, like ff8020. It multiplies the texture's own colours: on a yellow "
                   "texture blue comes out green; the preview shows the mix"),
        Field("colour_end", "Colour at death", "text", default=_from_stock("colour_end", "ffffff"),
              check=_check_colour),
        Field("size_start", "Size at birth", "float", default=_from_stock("size_start", 1.0),
              minimum=0.01, maximum=50),
        Field("size_end", "Size at death", "float", default=_from_stock("size_end", 1.0),
              minimum=0.0, maximum=50),
        Field("life", "Life (seconds)", "float", default=_from_stock("life", 1.0), minimum=0.05,
              maximum=20, help="How long each particle lasts"),
    ), checks=(_check_picture,)),
    Step("emit", "How it is emitted", (
        Field("rate", "Particles a second", "float", default=_from_stock("rate", 20), minimum=0.1,
              maximum=500),
        Field("radius", "Emitter radius", "float", default=_from_stock("radius", 0.5), minimum=0,
              maximum=30, help="Particles start anywhere within it"),
        Field("loops", "Keeps going", "bool", default=_from_stock("loops", True),
              help="Off: one burst for the stock particle's own duration"),
    )),
    Step("attach", "Where it attaches", (
        Field("hardpoint", "Attach point", "choice", choices=ATTACH, default="HP_chest",
              help="A point on the actor's body every studio monster and most stock actors have"),
        Field("scale", "Scale", "float", default=1.0, minimum=0.05, maximum=20),
        Field("light", "Light", "bool", default=False, help="A light in the effect's colour"),
        Field("light_from", "Stock light", "stock", group="Light", required=False,
              when=lambda v: bool(v.get("light")),
              default=lambda ctx, v: ctx.stock_ref("Light", DEFAULT_LIGHT) if ctx else None),
        Field("light_colour", "Light colour", "text", required=False, check=_check_colour,
              when=lambda v: bool(v.get("light")),
              default=lambda ctx, v: v.get("colour_start") or "ffffff"),
        Field("light_radius", "Light radius", "float", default=12, minimum=1, maximum=80,
              when=lambda v: bool(v.get("light"))),
    )),
    Step("test", "Testing it", (
        Field("every", "Play it every (seconds)", "float", default=3, minimum=0, maximum=60,
              help="Test in game plays it on the hero this often (0: once)"),
    ), help="A power plays an effect group at its contact frame: the Monster wizard's Attacks "
            "step and the Skill wizard can take this project's overlay."),
    Step("review", "Review and stage", (), checks=(_check_review,),
         help="Check looks over every step; Stage files writes the private overlay, and Test "
              "in game plays the effect on a throwaway hero."),
)


class EffectWriter(Writer):
    shelf = "effect"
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

    def planned(self):
        b, stem = self.first, self.stem
        rows = [("Particle", b, stem + "_Particle"), ("EffectGroup", b + 1, stem)]
        if self.value("light"):
            rows.append(("Light", b + 2, stem + "_Light"))
        if self.value("texture_from") == "picture":
            rows.append(("Textures", b + 3, stem + "_Texture"))
        return rows

    def particle(self, texture_sno=None):
        start = self.project.stock["start_from"]
        doc = self.gamedata.doc("Particle", start["sno"])
        return ew.edit_particle(
            doc, colour_start=ew.parse_colour(self.value("colour_start", "ffffff")),
            colour_end=ew.parse_colour(self.value("colour_end", "ffffff")),
            size_start=float(self.value("size_start", 1)), size_end=float(self.value("size_end", 1)),
            life=float(self.value("life", 1)), rate=float(self.value("rate", 20)),
            radius=float(self.value("radius", 0.5)), loops=bool(self.value("loops", True)),
            texture_sno=texture_sno)

    def picture(self, stock_texture):
        """The author's picture as a texture on the stock sheet's frames."""
        import texture_writer as tw
        img = (self.body or {}).get("images", {}).get("picture")
        if img is None:
            raise ValueError("picture: bring the picture from Blender first")
        stock = self.gamedata.read("Textures", stock_texture)
        header = stock[:16] if self.target.kind == "switch" and self.gamedata.platform == "switch" else None
        b = self.first + OFFSET["Textures"]
        return tw.make(b, img, "switch", frames=tw.frames_of(stock), header=header)

    def build(self):
        from .overlay import Overlay
        gd, b, stem = self.gamedata, self.first, self.stem
        overlay = Overlay(self.target, gd)
        choice = self.value("texture_from", "stock")
        stock_texture = ew.texture(gd.doc("Particle", self.project.stock["start_from"]["sno"]))
        texture_sno = None
        if choice == "other" and self.project.stock.get("texture"):
            texture_sno = self.project.stock["texture"]["sno"]
        elif choice == "picture":
            texture_sno = b + OFFSET["Textures"]
            overlay.add("Textures", texture_sno, self.picture(stock_texture), stem + "_Texture")
        overlay.add("Particle", b, gd.write("Particle", self.particle(texture_sno), b), stem + "_Particle")
        hardpoint = self.value("hardpoint", "HP_chest")
        events = [ew.event("particle", ew.GROUP_PARTICLE, b, hardpoint, float(self.value("scale", 1)))]
        if self.value("light"):
            light = gd.doc("Light", self.project.stock["light_from"]["sno"])
            colour = ew.parse_colour(self.value("light_colour") or self.value("colour_start", "ffffff"))
            light = ew.edit_light(light, colour=colour, radius=float(self.value("light_radius", 12)))
            overlay.add("Light", b + 2, gd.write("Light", light, b + 2), stem + "_Light")
            events.append(ew.event("light", ew.GROUP_LIGHT, b + 2, hardpoint))
        group = ew.effect_group(gd.doc("EffectGroup", TEMPLATE_GROUP), events)
        overlay.add("EffectGroup", b + 1, gd.write("EffectGroup", group, b + 1), stem)
        return overlay

    def launch(self):
        every = float(self.value("every", 3))
        play = f"effect {self.stem}" + (f" every {every:g}" if every > 0 else "")
        return {"actor": None, "zones": {}, "world": None, "commands": ["level 20", play],
                "effect_group": self.first + 1}

    # The Blender preview.
    def preview(self):
        """What the add-on draws: particles over two seconds, and the texture's picture."""
        values = {k: self.value(k) for k in ("colour_start", "colour_end", "size_start", "size_end",
                                             "life", "rate", "radius")}
        return {"particles": ew.simulate(values, frames=60), "fps": 30,
                "hardpoint": self.value("hardpoint", "HP_chest")}

    def preview_texture(self):
        """The Textures SNO the preview shows: the chosen stock texture, else the particle's."""
        if self.value("texture_from") == "other" and self.project.stock.get("texture"):
            return self.project.stock["texture"]["sno"]
        start = self.project.stock.get("start_from")
        return ew.texture(self.gamedata.doc("Particle", start["sno"])) if start else None


def effect_group_of(folder):
    """(the EffectGroup SNO, the manifest) of a staged Effect project's overlay."""
    from .overlay import read_manifest
    manifest = read_manifest(folder)
    if manifest is None or manifest.get("shelf") != "effect":
        raise ValueError(f"{folder} is not a staged Effect project's overlay")
    groups = [f["sno"] for f in manifest.get("files", []) if f["group"] == "EffectGroup"]
    if not groups:
        raise ValueError(f"{folder}: the Effect project's overlay has no effect group")
    return groups[0], manifest


def check_effect_overlay(value, values, ctx):
    """A field check for "an Effect project's overlay" (Monster Attacks step, Skill wizard)."""
    if not value:
        return None
    if not Path(str(value)).is_dir():
        return "no such folder: stage the Effect project first"
    try:
        _, manifest = effect_group_of(value)
    except ValueError as err:
        return str(err)
    target = getattr(ctx, "target", None) if ctx is not None else None
    if target is not None and manifest.get("build") != target.kind:
        return f"staged for the {manifest.get('build')}-data build: stage it for this one"
    return None


def load_body(folder):
    """What Blender exported for an effect: picture.png (optional)."""
    import texture_writer as tw
    path = Path(folder) / "picture.png"
    return {"images": {"picture": tw.read_png(path.read_bytes())}} if path.is_file() else {"images": {}}


WIZARD = Wizard("effect", "Effect", STEPS, EffectWriter,
                "A new particle effect from a stock one, with its colours, sizes, texture and a light")

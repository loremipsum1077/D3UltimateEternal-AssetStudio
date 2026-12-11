"""The Sound wizard: a new sound, from a WAV, FLAC, MP3 or Ogg file, played by a clip.

Steps: the sound (its file, and a stock sound whose falloff and priority it takes); how it
plays (volume, pitch variation); what plays it (a frame of an Animation project's clip, or
nothing yet); review. The writer makes, under a block of new IDs:

    first ID +0  SoundBank  one sample, plain Ogg Vorbis (sound_writer.py)
             +1  Sound      playing that sample, with the stock sound's falloff

and the sample file, SoundBank/AssetStudio_<asset name>/0000.ogg. With an Animation
project, its overlay's files come along and its clip plays the sound at the frame given.
Ogg Vorbis samples play on both builds: NSD3Recomp's sound host decodes them whatever the
platform (the game's own PS4 banks are ATRAC9, its Switch banks FMOD ADPCM).
"""
from pathlib import Path

from .model import Field, Issue, Step, Wizard
from . import validate
from .writer import Writer

BLOCK = 16
SCENE = {"images": (), "meshes": (), "sounds": ("sound_file",)}
AUDIO = (".wav", ".ogg", ".flac", ".mp3", ".aif", ".aiff", ".m4a")


def _check_file(value, values, ctx):
    path = Path(str(value)).expanduser()
    if not path.is_file():
        return "no such file"
    if path.suffix.lower() not in AUDIO:
        return f"a sound file: {', '.join(AUDIO)}"
    return None


def _check_overlay(value, values, ctx):
    from .overlay import read_manifest
    manifest = read_manifest(value) if Path(str(value)).is_dir() else None
    if manifest is None:
        return "not a staged overlay: stage the Animation project first"
    if manifest.get("shelf") != "animation":
        return f"a {manifest.get('shelf')} project's overlay, not an Animation project's"
    target = getattr(ctx, "target", None) if ctx is not None else None
    if target is not None and manifest.get("build") != target.kind:
        return f"staged for the {manifest.get('build')}-data build: stage it for this one"
    return None


def _check_review(values, ctx):
    return list(ctx.writer_issues(values)) if ctx is not None else []


PLAY_ON = (("animation", "A frame of an Animation project's clip"), ("none", "Nothing yet"))

STEPS = (
    Step("start", "The sound", (
        Field("sound_file", "Sound file", "file",
              check=_check_file, help="A WAV, FLAC, MP3 or Ogg file; mono or stereo"),
        Field("like", "Falloff like", "stock", group="Sound",
              default=lambda ctx, v: ctx.stock_ref("Sound", "Monster_SkeletonAttack") if ctx else None,
              help="A stock sound whose reach, priority and instance limit it takes"),
        Field("asset_name", "Asset name", "text", default="NewSound",
              check=lambda v, vals, ctx: validate.asset_name(v),
              help="The sound is AssetStudio_<asset name>"),
        validate.first_id(BLOCK),
    ), help="Bring the sound. It is written as Ogg Vorbis, which both builds play."),
    Step("plays", "How it plays", (
        Field("volume", "Volume (dB)", "float", default=-6, minimum=-40, maximum=6),
        Field("pitch", "Pitch variation (semitones)", "float", default=2, minimum=0, maximum=12,
              help="Each play is pitched a little differently, up to this much in all"),
    )),
    Step("trigger", "What plays it", (
        Field("play_on", "Played by", "choice", choices=PLAY_ON, default="animation"),
        Field("anim_overlay", "Animation project's overlay", "folder", required=False,
              when=lambda v: v.get("play_on", "animation") == "animation", check=_check_overlay,
              help="The folder Stage files wrote for an Animation project"),
        Field("frame", "At frame", "frame", default=0, minimum=0, maximum=254,
              when=lambda v: v.get("play_on", "animation") == "animation"),
    ), help="A clip's event plays it each time the clip reaches that frame. A monster plays "
            "its clips' events in a fight (an attack, a hit); standing calm, its idle's are "
            "not played, so a sound to hear each time goes on an attack clip."),
    Step("review", "Review and stage", (), checks=(_check_review,),
         help="Check looks over every step; Stage files writes the private overlay, and Test "
              "in game spawns the Animation project's actor, whose clip plays the sound."),
)


class SoundWriter(Writer):
    shelf = "sound"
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
        return [("SoundBank", self.first, self.stem), ("Sound", self.first + 1, self.stem)]

    def ogg(self):
        import sound_writer as sw
        data = (self.body or {}).get("sound")
        if data is None:
            data = sw.encode(Path(str(self.value("sound_file"))).expanduser())
        sw.ogg_info(data)
        return data

    def build(self):
        import clip_writer as cw
        import sno_json
        import sound_writer as sw
        from .gamedata import extension
        from .overlay import Overlay
        gd, b, stem = self.gamedata, self.first, self.stem
        overlay = Overlay(self.target, gd)
        like = gd.doc("Sound", self.project.stock["like"]["sno"])
        stock_bank = gd.doc("SoundBank", like["data"]["ptPermutations"][0]["snoSoundBank"])
        h = sw.sample_hash(stem)
        ogg = self.ogg()
        overlay.add("SoundBank", b, gd.write("SoundBank", sw.bank_doc(stock_bank, [(h, ogg)]), b), stem)
        overlay.files[sw.sample_path(stem)] = ogg
        sound = sw.sound_doc(like, b, h, self.value("volume", -6), self.value("pitch", 2))
        overlay.add("Sound", b + 1, gd.write("Sound", sound, b + 1), stem)
        if self.value("play_on", "animation") == "animation" and self.value("anim_overlay"):
            manifest = overlay.include(self.value("anim_overlay"))
            anims = [f for f in manifest["files"] if f["group"] == "Anim"]
            if not anims:
                raise ValueError("the Animation project's overlay has no clip")
            rel = f"Anim/{anims[0]['sno']}.{extension('Anim')}"
            doc = sno_json.read(gd.types, overlay.files[rel], gd.types.root("Anim"))
            template = cw.sound_template(doc) or cw.sound_template(_any_sound_clip(gd))
            cw.add_sound(doc, int(self.value("frame", 0)), b + 1, template)
            overlay.files[rel] = gd.write("Anim", doc, anims[0]["sno"])
        return overlay

    def launch(self):
        if self.value("play_on", "animation") == "animation" and self.value("anim_overlay"):
            from .launch import plan
            steps = dict(plan(self.value("anim_overlay")))
            # A calm monster stands still, its clip's events silent: spawn it ordinary.
            steps["commands"] = [c[:-len(" calm")] if c.startswith("spawn ") and c.endswith(" calm")
                                 else c for c in steps.get("commands", [])]
            return steps
        return {"actor": None, "zones": {}, "world": None, "commands": ["level 20"]}


def _any_sound_clip(gd):
    """A stock clip with a keyed sound, to model a new event on (a skeleton's idle has one)."""
    return gd.doc("Anim", gd.entry("Anim", "Skeleton_idle_01")["sno"])


def load_body(folder):
    """What Blender exported for a sound: sound_file.ogg."""
    path = Path(folder) / "sound_file.ogg"
    return {"sound": path.read_bytes()} if path.is_file() else {}


WIZARD = Wizard("sound", "Sound", STEPS, SoundWriter,
                "A new sound from a file, in a bank of its own, played by a clip's event")

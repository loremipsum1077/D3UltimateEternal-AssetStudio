"""The Animation wizard: one of a stock actor's clips, edited in Blender or retimed, with its
events (the hit frame and sounds by frame), on a copy of the actor.

Steps: start from a stock actor and one of its clips; motion (an action from Blender on the
armature Export to Blender brought in, or the stock motion kept; its speed; the frame it
hits on); events (the stock clip's sounds and effects kept or dropped, and up to two sounds
of the game's, or of a Sound project's, by frame); review. The writer makes, under a block of
new IDs:

    first ID +0  Actor    a copy of the stock actor, playing the AnimSet below
             +1  AnimSet  a copy of the stock actor's, the new clip in the stock one's place
             +2  Anim     the new clip (clip_writer.py): the stock rig's bones, the motion
                          from Blender, the events

The stock actor is untouched: `spawn AssetStudio_<asset name>` puts the copy beside it. A
Sound project can add its sound to this clip's events (the Sound wizard's "play on" step).
"""
import json
from pathlib import Path

from .model import Field, Issue, Step, Wizard
from . import validate
from .writer import Writer

BLOCK = 16
SOUNDS = 2
SCENE = {"images": (), "meshes": (), "actions": (("action", "fps"),)}
IDLE_TAGS = {69632, 69968}          # NEUTRAL, UNALERT_NEUTRAL (AnimTagsSwig.h)


def actor_clips(ctx, actor_ref):
    """{Anim SNO: [tags]} of the stock actor's AnimSet (and the sets it inherits from)."""
    if ctx is None or ctx.gamedata is None or not actor_ref:
        return {}
    gd = ctx.gamedata
    try:
        sno = gd.doc("Actor", actor_ref["sno"])["data"]["snoAnimSet"]
    except (KeyError, ValueError):
        return {}
    out, seen = {}, set()
    while sno not in (-1, None) and sno not in seen:
        seen.add(sno)
        try:
            data = gd.doc("AnimSet", sno)["data"]
        except (KeyError, ValueError):
            break
        for key, entries in data.items():
            if key.startswith("hTagMap") and isinstance(entries, list):
                for e in entries:
                    out.setdefault(e["value"], []).append(e["tag"])
        sno = data.get("snoParentAnimSet", -1)
    return out


def _clip_default(ctx, values):
    clips = actor_clips(ctx, values.get("start_from"))
    for sno, tags in clips.items():
        if IDLE_TAGS & set(tags):
            try:
                return ctx.gamedata.ref("Anim", sno)
            except KeyError:
                pass
    return None


def stock_info(ctx, values):
    """(fps, frame count, contact frame, looping) of the chosen stock clip, or None."""
    ref = values.get("clip_from")
    if ctx is None or ctx.gamedata is None or not ref:
        return None
    try:
        doc = ctx.gamedata.doc("Anim", ref["sno"])
    except (KeyError, ValueError):
        return None
    d = doc["data"]
    p = (d.get("ptPermutations") or [{}])[0]
    return (round(float(p.get("flFrameRate", .5)) * 60), int(p.get("nKeyframeCount", 0)),
            int(p.get("flContactKeyframe_0", -1)), d.get("ePlaybackMode") == 2)


def _check_clip(value, values, ctx):
    clips = actor_clips(ctx, values.get("start_from"))
    if clips and value["sno"] not in clips:
        return "not one of this actor's clips (its AnimSet does not play it)"
    return None


def _check_events(values, ctx):
    issues = []
    info = stock_info(ctx, values)
    frames = info[1] if info else None
    if ctx is not None and getattr(ctx, "body", None) and ctx.body.get("action"):
        frames = len(ctx.body["action"]["frames"])
    for i in range(1, SOUNDS + 1):
        frame = values.get(f"sound{i}_frame")
        if values.get(f"sound{i}") and frames and frame is not None and not 0 <= frame < frames:
            issues.append(Issue(f"the clip has frames 0 to {frames - 1}", f"sound{i}_frame"))
    return issues


def _check_review(values, ctx):
    return list(ctx.writer_issues(values)) if ctx is not None else []


STEPS = (
    Step("start", "Start from a stock clip", (
        Field("start_from", "Stock actor", "stock", group="Actor",
              default=lambda ctx, v: ctx.stock_ref("Actor", "Skeleton_A") if ctx else None,
              help="A monster or NPC: the copy plays the new clip in the stock one's place"),
        Field("clip_from", "Stock clip", "stock", group="Anim", default=_clip_default,
              check=_check_clip,
              help="One of its clips (Export to Blender brings them all in as actions)"),
        Field("asset_name", "Asset name", "text", default="NewMoves",
              check=lambda v, vals, ctx: validate.asset_name(v),
              help="The copy is AssetStudio_<asset name>; spawn it by that name"),
        validate.first_id(BLOCK),
    ), help="Pick the actor and the clip to change."),
    Step("motion", "Motion", (
        Field("action", "Blender action", "action", required=False,
              help="The clip's action, edited, on the armature Export to Blender brought in; "
                   "leave empty to keep the stock motion"),
        Field("fps", "Frames a second", "int", minimum=1, maximum=60,
              default=lambda ctx, v: (stock_info(ctx, v) or (30,))[0],
              help="How fast the action is read from Blender (the stock clip's rate)"),
        Field("speed", "Speed (%)", "float", default=100, minimum=10, maximum=400,
              help="Plays it faster or slower; events keep their frames"),
        Field("contact", "Hit frame", "frame", minimum=-1, maximum=254,
              default=lambda ctx, v: (stock_info(ctx, v) or (0, 0, -1))[2],
              help="The frame an attack lands on (-1: none)"),
    ), help="The new motion. Blender's frame range is the clip's."),
    Step("events", "Events", (
        Field("keep_events", "Keep the stock clip's events", "bool", default=True,
              help="Its footsteps, swooshes and effects, at their frames"),
        *[f for i in range(1, SOUNDS + 1) for f in (
            Field(f"sound{i}", f"Sound {i}", "stock", group="Sound", required=False,
                  help="A sound of the game's to play at a frame" if i == 1 else ""),
            Field(f"sound{i}_frame", f"Sound {i}: frame", "frame", default=0, minimum=0, maximum=254,
                  when=lambda v, i=i: bool(v.get(f"sound{i}"))))],
    ), checks=(_check_events,), help="What the clip plays as it runs. The Sound wizard adds new "
                                     "sounds here too."),
    Step("review", "Review and stage", (), checks=(_check_review,),
         help="Check looks over every step; Stage files writes the private overlay, and Test "
              "in game spawns the copy beside the hero."),
)


class AnimationWriter(Writer):
    shelf = "animation"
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
        return [("Actor", b, stem), ("AnimSet", b + 1, stem + "_AnimSet"),
                ("Anim", b + 2, stem + "_Clip")]

    def sounds(self):
        out = []
        for i in range(1, SOUNDS + 1):
            ref = self.project.stock.get(f"sound{i}")
            if ref:
                out.append((int(self.value(f"sound{i}_frame", 0)), ref["sno"]))
        return out

    def build(self):
        from .overlay import Overlay
        gd, b, stem = self.gamedata, self.first, self.stem
        overlay = Overlay(self.target, gd)
        actor = gd.doc("Actor", self.project.stock["start_from"]["sno"])
        clip_sno = self.project.stock["clip_from"]["sno"]
        aset_sno = actor["data"]["snoAnimSet"]
        aset = gd.doc("AnimSet", aset_sno)
        if not swap_clip(aset["data"], clip_sno, b + 2):
            raise ValueError("the actor's own AnimSet does not play this clip (a set it "
                             "inherits from does): pick one of its own clips")
        overlay.add("Anim", b + 2, self.clip(actor["data"]["snoAppearance"], clip_sno), stem + "_Clip")
        overlay.add("AnimSet", b + 1, gd.write("AnimSet", aset, b + 1), stem + "_AnimSet")
        actor["data"]["snoAnimSet"] = b + 1
        overlay.add("Actor", b, gd.write("Actor", actor, b), stem)
        return overlay

    def clip(self, app_sno, clip_sno):
        """The new Anim file: the motion, the speed, the events."""
        import clip_writer as cw
        import sno_json
        gd = self.gamedata
        rig = cw.Rig(gd.read("Appearance", app_sno))
        stock = gd.read("Anim", clip_sno)
        stock_doc = gd.doc("Anim", clip_sno)
        loop = stock_doc["data"].get("ePlaybackMode") == 2     # PlaybackMode 2: loops
        action = (self.body or {}).get("action")
        if self.value("action"):
            if not action:
                raise ValueError("bring the action from Blender first")
            frames, fps = cw.poses(rig, action), float(action["fps"])
        else:
            frames, fps = cw.stock_poses(rig, stock)
        fps = max(1.0, min(60.0, fps * float(self.value("speed", 100)) / 100))
        contact = int(self.value("contact", -1))
        data = cw.clip(self.first + 2, rig, frames, fps, self.stem + "_Clip", loop,
                       stock_doc["data"].get("snoAppearance", app_sno), contact)
        doc = sno_json.read(gd.types, data, gd.types.root("Anim"))
        cw.events(doc, stock_doc["data"]["ptPermutations"][0], bool(self.value("keep_events", True)),
                  self.sounds(), contact, len(frames) / max(1, stock_doc["data"]["ptPermutations"][0]
                                                              .get("nKeyframeCount", len(frames))))
        return gd.write("Anim", doc, self.first + 2)

    def launch(self):
        calm = " calm" if self._idle() else ""
        return {"actor": self.stem, "zones": {}, "world": None,
                "commands": ["level 20", f"spawn {self.stem} normal 8 0{calm}"]}

    def _idle(self):
        try:
            from .context import Context
            clips = actor_clips(Context(self.gamedata), self.project.stock["start_from"])
            return bool(IDLE_TAGS & set(clips.get(self.project.stock["clip_from"]["sno"], [])))
        except (KeyError, ValueError, TypeError):
            return True


def swap_clip(animset, old, new):
    """Every tag of an AnimSet tree's that plays `old` plays `new`; how many were changed."""
    n = 0
    for key, entries in animset.items():
        if key.startswith("hTagMap") and isinstance(entries, list):
            for e in entries:
                if e.get("value") == old:
                    e["value"] = new
                    n += 1
    return n


def load_body(folder):
    """What Blender exported for a clip: action.json (sampled world matrices), optional."""
    path = Path(folder) / "action.json"
    return {"action": json.loads(path.read_text())} if path.is_file() else {}


WIZARD = Wizard("animation", "Animation", STEPS, AnimationWriter,
                "One of a stock actor's clips edited in Blender, retimed, with new events")

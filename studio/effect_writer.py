"""Particles, lights and effect groups: stock ones copied and changed, new effect groups made.

The trees are sno_json's (Particle, Light and EffectGroup files read through the type tables).

A Particle's look over a particle's life, and its system's over the system's, are interpolation
paths: a header and nodes {"_0x0": low, "_0x4": high, "_0x8": time 0..1}, the game picking
between low and high for each particle. In a Particle a path is a list holding one path (or
none); in a Light a path is the dict itself. Colours are [r, g, b, a] bytes.

The texture a particle draws is slot 1 of its uber material (tUberMaterial._0x58: entries
{"_0x0": slot, "_0x8": {"_0x10": Textures SNO, ...}}), a sheet the particle may step through.

An EffectGroup is a list of triggered events (ptEffects). Each adds one thing to the actor the
group plays on (eType 0, ADD_OBJECT) at a hardpoint, named by its string hash: a particle
system (eAttachmentType 1), a light (2), a sound (3) or another effect group (eType 16,
ADD_EFFECT_GROUP). The hardpoints every studio body has are actor_rig.HARDPOINTS.

Particle files differ by platform (platform_layout.py): a copy keeps its stock file's header,
so a Switch library's copy is the Switch's version 213 and a PS4 library's is version 192 with
the Switch's body, as the PS4 pack holds it.
"""
import copy
import math
import random

# SNO groups (game_copy.GROUPS).
GROUP_EFFECTGROUP, GROUP_LIGHT, GROUP_PARTICLE, GROUP_SOUND = 14, 23, 27, 40
# TriggeredEventType and attachment types (AttachmentDefinition.h).
ADD_OBJECT, ADD_EFFECT_GROUP = 0, 16
ATTACH_PARTICLE, ATTACH_LIGHT, ATTACH_SOUND = 1, 2, 3
# MsgTriggeredEvent keys the stock groups use: 5000 "when the group plays", trigger keys 4
# (a particle or light) and 2 (a sound).
GROUP_PLAYED = 5000
TEXTURE_SLOT = 1
INFINITE_BIT = 1 << 0           # PARTICLE_DEF_INFINITE_DURATION_BIT
TICKS = 60                      # paths count durations in game ticks


def string_hash(name):
    """The game's case-blind name hash (StringHashI), signed as the files keep it."""
    h = 0
    for c in name.lower().encode("ascii"):
        h = (h * 33 + c) & 0xFFFFFFFF
    return h - (1 << 32) if h >= 1 << 31 else h


def parse_colour(text):
    """'#ff8020', 'ff8020' or 'ff8020c0' -> [r, g, b, a]."""
    t = str(text).strip().lstrip("#")
    if len(t) not in (6, 8) or any(c not in "0123456789abcdefABCDEF" for c in t):
        raise ValueError(f"{text}: a colour is six hex digits, like ff8020")
    rgba = [int(t[i:i + 2], 16) for i in range(0, len(t), 2)]
    return rgba + [255] if len(rgba) == 3 else rgba


def colour_text(rgba):
    return "".join(f"{v:02x}" for v in rgba[:3])


# Interpolation paths.
def path_of(value):
    """The path dict in a field (a Particle's one-element list, or a Light's dict), or None."""
    if isinstance(value, list):
        return value[0] if value else None
    return value or None


def nodes(path):
    return path["_0x20"] if path else []


def _set_nodes(path, new):
    path["_0x20"] = new
    path["_0x0"]["nNodeCount"] = len(new)


def first_last(value):
    """(first node, last node) of a path field, or (None, None)."""
    n = nodes(path_of(value))
    return (n[0], n[-1]) if n else (None, None)


def mid(node):
    """A node's middle value (a number) or its low colour."""
    lo, hi = node["_0x0"], node["_0x4"]
    if isinstance(lo, list):
        return lo
    if isinstance(lo, dict):
        return lo
    return (lo + hi) / 2


def set_ramp(value, start, end):
    """The path from `start` at time 0 to `end` at time 1, keeping each node's spread (high
    over low) of the stock path's first and last nodes."""
    path = path_of(value)
    if path is None:
        return False
    old = nodes(path)
    a, b = old[0], old[-1]

    def node(stock, v, t):
        lo, hi = stock["_0x0"], stock["_0x4"]
        if isinstance(v, list):                       # a colour: the same low and high
            return {"_0x0": list(v), "_0x4": list(v), "_0x8": t}
        # `v` is the middle of low and high (as summary() reads it back).
        spread = (hi / lo) if isinstance(lo, (int, float)) and lo else 1.0
        low = 2 * float(v) / (1 + spread)
        if isinstance(lo, int) and isinstance(hi, int):
            return {"_0x0": max(0, int(round(low))), "_0x4": max(0, int(round(low * spread))), "_0x8": t}
        return {"_0x0": low, "_0x4": low * spread, "_0x8": t}
    _set_nodes(path, [node(a, start, 0.0), node(b, end, 1.0)])
    return True


def scale_path(value, k):
    """Every node's low and high times k (numbers only)."""
    path = path_of(value)
    if path is None:
        return False
    for n in nodes(path):
        for key in ("_0x0", "_0x4"):
            v = n[key]
            if isinstance(v, int) and not isinstance(v, bool):
                n[key] = max(0, int(round(v * k)))
            elif isinstance(v, float):
                n[key] = v * k
    return True


def set_constant(value, v):
    path = path_of(value)
    if path is None:
        return False
    for n in nodes(path):
        n["_0x0"] = n["_0x4"] = type(n["_0x0"])(v)
    return True


# Particles.
def texture(particle):
    """The Textures SNO a particle draws (its uber material's slot 1), or -1."""
    for e in (particle["data"].get("tUberMaterial") or {}).get("_0x58") or []:
        if e.get("_0x0") == TEXTURE_SLOT:
            return e["_0x8"]["_0x10"]
    return -1


def set_texture(particle, sno):
    for e in particle["data"]["tUberMaterial"]["_0x58"]:
        if e.get("_0x0") == TEXTURE_SLOT:
            e["_0x8"]["_0x10"] = int(sno)
            return
    raise ValueError("the stock particle draws no texture in slot 1: start from another")


def summary(particle):
    """What the wizard shows of a stock particle, and starts its answers from."""
    d = particle["data"]
    c0, c1 = first_last(d.get("pathParticleColor"))
    s0, s1 = first_last(d.get("pathParticleScale"))
    life0, _ = first_last(d.get("pathParticleDuration"))
    r0, _ = first_last((d.get("tEmitterParams") or {}).get("pathRadius"))
    rate0, _ = first_last(d.get("pathSystemSpawnRate"))
    return {
        "colour_start": colour_text(c0["_0x0"]) if c0 else "ffffff",
        "colour_end": colour_text(c1["_0x0"]) if c1 else "ffffff",
        "size_start": round(mid(s0), 3) if s0 else 1.0,
        "size_end": round(mid(s1), 3) if s1 else 1.0,
        "life": round(mid(life0) / TICKS, 3) if life0 else 1.0,
        "rate": round(mid(rate0) * TICKS, 2) if rate0 else 0.0,
        "radius": round(r0["_0x4"], 3) if r0 else 0.0,
        "loops": bool(d.get("dwFlags", 0) & INFINITE_BIT),
        "texture": texture(particle),
    }


def edit_particle(particle, colour_start=None, colour_end=None, size_start=None, size_end=None,
                  life=None, rate=None, radius=None, texture_sno=None, loops=None):
    """A copy of a Particle tree with the answers given (None keeps the stock value).

    colour_*: [r, g, b, a]; size_*: the particle's scale at birth and death; life: seconds a
    particle lives (its low and high keep their spread); rate: particles a second (the spawn
    rate curve's shape is kept, scaled to it); radius: the emitter's; loops: the system plays
    until its effect ends (else once, for its own duration)."""
    p = copy.deepcopy(particle)
    d = p["data"]
    before = summary(particle)
    if colour_start is not None or colour_end is not None:
        c0 = colour_start or parse_colour(before["colour_start"])
        c1 = colour_end or parse_colour(before["colour_end"])
        if not set_ramp(d.get("pathParticleColor"), c0, c1):
            raise ValueError("the stock particle has no colour curve: start from another")
    if size_start is not None or size_end is not None:
        a = before["size_start"] if size_start is None else size_start
        b = before["size_end"] if size_end is None else size_end
        if not set_ramp(d.get("pathParticleScale"), a, b):
            raise ValueError("the stock particle has no size curve: start from another")
    if life is not None and before["life"]:
        scale_path(d.get("pathParticleDuration"), life / before["life"])
    if rate is not None:
        if before["rate"]:
            scale_path(d.get("pathSystemSpawnRate"), rate / before["rate"])
        else:
            set_constant(d.get("pathSystemSpawnRate"), rate / TICKS)
    if radius is not None:
        r = path_of((d.get("tEmitterParams") or {}).get("pathRadius"))
        if r is None:
            raise ValueError("the stock particle's emitter has no radius: start from another")
        for n in nodes(r):
            n["_0x4"] = float(radius)
            n["_0x0"] = min(n["_0x0"], float(radius))
    if texture_sno is not None:
        set_texture(p, texture_sno)
    if loops is not None:
        d["dwFlags"] = (d["dwFlags"] | INFINITE_BIT) if loops else (d["dwFlags"] & ~INFINITE_BIT)
    return p


# Lights.
LIGHT_COLOURS = ("pathColor", "pathSpecularColor")


def edit_light(light, colour=None, radius=None, intensity=None):
    lt = copy.deepcopy(light)
    for state in ("tStateA", "tStateB"):
        s = lt["data"].get(state)
        if not s:
            continue
        if colour is not None:
            for key in LIGHT_COLOURS:
                path = path_of(s.get(key))
                for n in nodes(path):
                    n["_0x0"] = n["_0x4"] = list(colour[:3]) + [n["_0x0"][3]]
        if radius is not None:
            first, _ = first_last(s.get("pathRadius"))
            if first and first["_0x4"]:
                scale_path(s.get("pathRadius"), radius / first["_0x4"])
                scale_path(s.get("pathInnerRadius"), radius / first["_0x4"])
        if intensity is not None:
            first, _ = first_last(s.get("pathIntensity"))
            peak = max((max(n["_0x0"], n["_0x4"]) for n in nodes(path_of(s.get("pathIntensity")))), default=0)
            if peak:
                scale_path(s.get("pathIntensity"), intensity / peak)
    return lt


# Effect groups.
def event(kind, group, sno, hardpoint="Default", scale=1.0, attached=True):
    """One triggered event of an effect group: `kind` "particle", "light", "sound" or "group"."""
    attach = {"particle": ATTACH_PARTICLE, "light": ATTACH_LIGHT, "sound": ATTACH_SOUND,
              "group": 0}[kind]
    hp = string_hash(hardpoint)
    trigger = {
        "eType": ADD_EFFECT_GROUP if kind == "group" else ADD_OBJECT,
        "tConditions": {"bChance": 255, "dwDelayMin": 0, "dwDelayDelta": 0, "dwRepeatTimeMin": 0,
                        "dwRepeatTimeDelta": 0, "flImpulseMin": 0.0, "flImpulseDelta": 0.0,
                        "eMaterial": 0, "dwConditionFlags": 0},
        "eAttachmentType": attach,
        "snoname": {"snoGroup": int(group), "snoHandle": int(sno)},
        "dwID": 0, "dwPinFlags": 0 if attached else 1,
        "tHardpointLinks": [{"tHash": {"dwHash": hp, "dwHashFlag": 0}, "eSource": 0},
                            {"tHash": {"dwHash": hp if kind == "sound" else 0, "dwHashFlag": 0}, "eSource": 0}],
        "tLookLink": {"dwLookHash": 0, "dwLookHashPadding": 0},
        "tConstraintLink": {"dwHash": 0, "dwHashPadding": 0},
        "dwAnimTag": 69632, "flAlpha": 0.0, "eMsgPassMethod": 0,
        "dwMsgKey": 2 if kind == "sound" else 4,
        "dwTriggerFlags": 0, "fIgnoreOwnerScale": 0, "fIgnoreOwnerAlpha": 0,
        "flScale": float(scale), "flFadeTime": 0.5, "eFootstepType": 0, "eOutroAnimType": 0,
        "fUseParticleScalar": 0, "flParticleScalar": 0.0, "fUseMinimumSpeed": 0,
        "flMinimumSpeed": 0.0, "dwSpawnedActorLife": 600, "eRuneType": 0, "bUseRuneType": 0,
        "rgbaColorAdd": [0, 0, 0, 255], "nHitFlashAddDuration": 0,
        "rgbaColorMul": [255, 255, 255, 255], "nHitFlashMulDuration": 0}
    return {"dwWeight": 100, "dwHash": 0,
            "tMsgTriggeredEvents": {"dwMsgKey": GROUP_PLAYED, "tTriggerEvent": trigger}}


def effect_group(template, events):
    """A new EffectGroup tree: a stock group's settings (its header and flags), these events,
    all played each time (none picked at random)."""
    g = copy.deepcopy(template)
    d = g["data"]
    d.update(dwEffectFlags=0, nEffectWeightMethod=2, nMinToPick=0, nMaxToPick=0, snoPower=-1,
             ptEffects=list(events), nEffectCount=len(events))
    d["fPlayedBit"] = [0] * len(d.get("fPlayedBit") or [0] * 16)
    return g


def group_events(group):
    """[(kind, group number, sno)] of an EffectGroup tree's events."""
    out = []
    for e in group["data"].get("ptEffects") or []:
        t = e["tMsgTriggeredEvents"]["tTriggerEvent"]
        kind = {ATTACH_PARTICLE: "particle", ATTACH_LIGHT: "light", ATTACH_SOUND: "sound"}.get(
            t["eAttachmentType"], "group" if t["eType"] == ADD_EFFECT_GROUP else "other")
        out.append((kind, t["snoname"]["snoGroup"], t["snoname"]["snoHandle"]))
    return out


# A preview: where each particle is, frame by frame, for Blender to show without the game.
def simulate(s, frames=60, fps=30, seed=1, limit=200):
    """Particles of a summary (or answers of the same names) over `frames` frames:
    [{"born": frame, "die": frame, "pos": [(x, y, z) per frame alive], "size": [..],
    "colour": [[r, g, b] 0..1 per frame]}]. Particles rise from a disc of the emitter's radius
    at about a metre a second; it is a picture of the answers, not the game's own motion."""
    rng = random.Random(seed)
    rate = max(0.0, float(s["rate"]))
    life = max(1, int(round(float(s["life"]) * fps)))
    c0, c1 = parse_colour(s["colour_start"]), parse_colour(s["colour_end"])
    out, carry = [], 0.0
    for f in range(frames):
        carry += rate / fps
        while carry >= 1 and len(out) < limit:
            carry -= 1
            a, r = rng.uniform(0, 2 * math.pi), float(s["radius"]) * math.sqrt(rng.random())
            x, y = r * math.cos(a), r * math.sin(a)
            vz, vx, vy = rng.uniform(.6, 1.2), rng.uniform(-.2, .2), rng.uniform(-.2, .2)
            p = {"born": f, "die": min(frames, f + life), "pos": [], "size": [], "colour": []}
            for g in range(p["born"], p["die"]):
                t = (g - f) / life
                sec = (g - f) / fps
                p["pos"].append((x + vx * sec, y + vy * sec, vz * sec))
                p["size"].append(float(s["size_start"]) + (float(s["size_end"]) - float(s["size_start"])) * t)
                p["colour"].append([(a0 + (a1 - a0) * t) / 255 for a0, a1 in zip(c0[:3], c1[:3])])
            out.append(p)
    return out

"""A stock actor's clip, written back from Blender: motion, speed and events.

Export to Blender brings a stock actor in with every clip (export_glb.py: one node per bone,
named Bone_<hash>, under a root that turns the game's Z-up into glTF's Y-up, which Blender's
importer turns back, so Blender's world is the game's). Blender's importer may turn bones to
suit its own conventions, but it turns the rest pose and every posed frame alike, so the
motion is read as each bone's change from rest in world space:

    delta = world(pose) @ inverse(world(rest))      (Blender, per bone and frame)
    model = delta @ model rest                      (the stock appearance's bind pose)
    local = inverse(model of parent) @ model        (what a clip stores)

blender_body.sample_world() writes the world matrices (16 floats each, rows), and poses()
turns them into the clip's local poses, in the stock appearance's bone order. clip() writes
the Anim file (actor_rig.native_clip's encoding) and events() sets its contact frame and
keyed events (sounds, by frame).
"""
import copy
import math

from export_glb import appearance, compose, unit

IDENTITY = ((0., 0., 0., 1.), (0., 0., 0.), 1.)
SOUND_GROUP = 40       # SNOGROUP_Sound, in a keyed event's SNOName
EVENT_PLAY = 0         # TriggeredEventType 0: play the named file (a sound, a particle...)


def inverse(prs):
    q, t, s = prs
    iq = (-q[0], -q[1], -q[2], q[3])
    from export_glb import rotate
    return iq, rotate(iq, tuple(-v / s for v in t)), 1 / s


class Rig:
    """A stock appearance's bones: hashes, parents, rest pose (local and model)."""

    def __init__(self, app):
        self.hashes, self.parents, self.local, _, _ = appearance(app, 0)
        self.model = []
        for local, p in zip(self.local, self.parents):
            self.model.append(compose(self.model[p], local) if p >= 0 else local)
        self.index = {h: i for i, h in enumerate(self.hashes)}

    def bone(self, name):
        """The bone a Blender bone named Bone_<hash> is, or None."""
        if not name.startswith("Bone_"):
            return None
        try:
            return self.index.get(int(name[5:], 16))
        except ValueError:
            return None


# 4x4 matrices as 16 floats, rows first (Blender's Matrix order).
def mat(values):
    return [list(map(float, values[i * 4:i * 4 + 4])) for i in range(4)]


def mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]


def invert(m):
    """The inverse of an affine matrix (rotation, uniform scale, translation)."""
    r = [row[:3] for row in m[:3]]
    s2 = sum(r[i][0] ** 2 for i in range(3))
    rt = [[r[j][i] / s2 for j in range(3)] for i in range(3)]
    t = [m[i][3] for i in range(3)]
    it = [-sum(rt[i][k] * t[k] for k in range(3)) for i in range(3)]
    return [rt[0] + [it[0]], rt[1] + [it[1]], rt[2] + [it[2]], [0., 0., 0., 1.]]


def to_matrix(prs):
    q, t, s = prs
    x, y, z, w = q
    r = [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
         [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
         [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]
    return [[r[i][0] * s, r[i][1] * s, r[i][2] * s, t[i]] for i in range(3)] + [[0., 0., 0., 1.]]


def to_prs(m):
    cols = [[m[i][j] for i in range(3)] for j in range(3)]
    scales = [math.sqrt(sum(c * c for c in col)) for col in cols]
    s = sum(scales) / 3
    if s <= 0 or max(scales) - min(scales) > 1e-3 * max(1, s):
        raise ValueError("only uniform bone scale can be written to a clip")
    r = [[m[i][j] / s for j in range(3)] for i in range(3)]
    tr = r[0][0] + r[1][1] + r[2][2]
    if tr > 0:
        k = math.sqrt(tr + 1) * 2
        q = ((r[2][1] - r[1][2]) / k, (r[0][2] - r[2][0]) / k, (r[1][0] - r[0][1]) / k, k / 4)
    elif r[0][0] > r[1][1] and r[0][0] > r[2][2]:
        k = math.sqrt(1 + r[0][0] - r[1][1] - r[2][2]) * 2
        q = (k / 4, (r[0][1] + r[1][0]) / k, (r[0][2] + r[2][0]) / k, (r[2][1] - r[1][2]) / k)
    elif r[1][1] > r[2][2]:
        k = math.sqrt(1 + r[1][1] - r[0][0] - r[2][2]) * 2
        q = ((r[0][1] + r[1][0]) / k, k / 4, (r[1][2] + r[2][1]) / k, (r[0][2] - r[2][0]) / k)
    else:
        k = math.sqrt(1 + r[2][2] - r[0][0] - r[1][1]) * 2
        q = ((r[0][2] + r[2][0]) / k, (r[1][2] + r[2][1]) / k, k / 4, (r[1][0] - r[0][1]) / k)
    return unit(q), (m[0][3], m[1][3], m[2][3]), s


def poses(rig, doc):
    """[frame][bone] = (q, t, s) local poses, in the rig's bone order, from sample_world's
    {"bones": [names], "rest": [16 floats], "frames": [[16 floats per bone]]}. Bones the
    scene does not have keep their rest pose."""
    where = {}
    for k, name in enumerate(doc["bones"]):
        i = rig.bone(name)
        if i is not None:
            where[i] = k
    if not where:
        raise ValueError("the armature has none of the stock actor's bones (Bone_<hash>): "
                         "animate the armature Export to Blender brought in")
    rest_inv = {i: invert(mat(doc["rest"][k])) for i, k in where.items()}
    model_rest = [to_matrix(m) for m in rig.model]
    out = []
    for frame in doc["frames"]:
        model = []
        for i, p in enumerate(rig.parents):
            if i in where:
                m = mul(mul(mat(frame[where[i]]), rest_inv[i]), model_rest[i])
            else:
                m = mul(model[p], to_matrix(rig.local[i])) if p >= 0 else model_rest[i]
            model.append(m)
        out.append([to_prs(mul(invert(model[p]), m)) if p >= 0 else to_prs(m)
                    for m, p in zip(model, rig.parents)])
    return out


def stock_poses(rig, clip, index=0):
    """A stock clip sampled frame by frame as local poses, in the rig's bone order (for a
    clip whose motion is kept: a new speed or new events only)."""
    import animation as ani
    from export_glb import curve, sample, exact
    info, _, _ = ani.describe(clip, index)
    count = info["frame_count"]
    p, floor = ani.permutation(clip, index)
    order = {int(b["hash"], 16): b["index"] for b in info["bones"]}
    rt = exact(clip, p + 0xc0, len(order), 16, floor)
    st = exact(clip, p + 0xd0, len(order), 16, floor)
    tracks = []
    for joint, h in enumerate(rig.hashes):
        j = order.get(h)
        q, t, s = rig.local[joint]
        if j is None:
            tracks.append(([0], [t], [0], [q], [0], [(s,)]))
            continue
        if info["bones"][j]["translation_bytes"]:
            _, _, ti, tv = ani.read_track(clip, index, j)
        else:
            ti, tv = [0], [t]
        ri, rv = curve(clip, rt + j * 16, count, floor, True)
        si, sv = curve(clip, st + j * 16, count, floor, False)
        tracks.append((ti, tv, ri, rv, si, sv))
    out = []
    for f in range(count):
        row = []
        for ti, tv, ri, rv, si, sv in tracks:
            sc = sample(si, sv, f)
            row.append((unit(sample(ri, rv, f, True)), tuple(sample(ti, tv, f)),
                        sc[0] if isinstance(sc, (tuple, list)) else sc))
        out.append(row)
    return out, info["frames_per_second"]


def flat(pose):
    q, t, s = pose
    return [*q, *t, s]


def clip(sno, rig, frames, fps, name, loop, app, contact=-1):
    """The Anim file (actor_rig.native_clip's encoding) for local poses on a stock rig."""
    from actor_rig import native_clip
    doc = {"name": name[:67], "fps": fps, "poses": [[flat(p) for p in row] for row in frames]}
    if not loop:
        doc["contact"] = contact if 0 <= contact < len(frames) - 1 else max(0, len(frames) // 2)
    return native_clip(sno, doc, rig.hashes, loop, app)


def retime(frames, factor):
    """Frames resampled to len * factor (nearest frame; at least two)."""
    n = max(2, min(255, round(len(frames) * factor)))
    return [frames[min(len(frames) - 1, round(i * (len(frames) - 1) / (n - 1)))] for i in range(n)]


def events(doc, stock_perm, keep, sounds, contact, scale=1.0):
    """Sets an Anim tree's first permutation's events: the stock clip's own keyed events
    (when `keep`, their frames scaled by `scale`), plus a sound at each (frame, Sound SNO) of
    `sounds`, and its contact frame. `stock_perm` is the stock clip's first permutation."""
    perm = doc["data"]["ptPermutations"][0]
    stock = stock_perm.get("ptKeyedAttachments") or []
    out = []
    if keep:
        for e in stock:
            e = copy.deepcopy(e)
            e["flKeyframeIndex"] = float(e["flKeyframeIndex"]) * scale
            out.append(e)
    template = copy.deepcopy(stock[0]) if stock else None
    for frame, sound in sounds:
        if template is None:
            raise ValueError("the stock clip has no keyed events to model a sound on: "
                             "pick a clip that has some")
        e = copy.deepcopy(template)
        e["flKeyframeIndex"] = float(frame)
        ev = e["tTriggeredEvent"]
        ev["eType"] = EVENT_PLAY
        ev["snoname"] = {"snoGroup": SOUND_GROUP, "snoHandle": int(sound)}
        out.append(e)
    out.sort(key=lambda e: e["flKeyframeIndex"])
    perm["ptKeyedAttachments"] = out
    perm["nKeyedAttachmentCount"] = len(out)
    if contact is not None and contact >= 0:
        perm["flContactKeyframe_0"] = float(contact)
    return doc


def add_sound(doc, frame, sound, template):
    """Adds a sound at `frame` to an Anim tree's first permutation, modelled on `template` (a
    keyed event of any clip's: its hardpoint and flags)."""
    perm = doc["data"]["ptPermutations"][0]
    e = copy.deepcopy(template)
    e["flKeyframeIndex"] = float(frame)
    e["tTriggeredEvent"]["eType"] = EVENT_PLAY
    e["tTriggeredEvent"]["snoname"] = {"snoGroup": SOUND_GROUP, "snoHandle": int(sound)}
    out = list(perm.get("ptKeyedAttachments") or []) + [e]
    out.sort(key=lambda x: x["flKeyframeIndex"])
    perm["ptKeyedAttachments"] = out
    perm["nKeyedAttachmentCount"] = len(out)
    return doc


def sound_template(doc):
    """A keyed sound event of an Anim tree's, or None."""
    for p in doc["data"].get("ptPermutations") or []:
        for e in p.get("ptKeyedAttachments") or []:
            if e["tTriggeredEvent"].get("snoname", {}).get("snoGroup") == SOUND_GROUP:
                return e
    return None

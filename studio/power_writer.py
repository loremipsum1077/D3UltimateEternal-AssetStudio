"""Power files: a stock power copied under a new ID, with its numbers changed.

A Power file holds tag maps (sno_json's lists of {"type", "tag", "value"} entries): a general
map read whatever the moment, and one map per contact frame ("hContactTagMap_0".."_3"). A
number the game works out (range, cooldown, damage) is a formula: its source text and the
compiled code the game runs (PowerGetFormulaValue). The game looks a formula up in the general
map first and in the contact frame's map only when the general map does not have it.

The code is a small stack program of 32-bit words: 6 <float> pushes a number, 13 multiplies the
top two, 0 ends. A constant is "6, value, 0"; a stock formula times k is its code with "6, k,
13" put before its end. This module writes only those two shapes, so it needs no compiler.

Tag numbers are the decompilation's (X/Common/TagMaps/PowerTags.h). Entry types: 0 an integer,
1 a float, 2 an SNO, 4 a formula.
"""
import copy
import struct

# Power tags (PowerTags.h).
ANIMATION_TAG = 262656
PROJECTILE_SNO = 262400
CASTING_EFFECT_GROUP = 262660
CONTACT_FRAME_EFFECT_GROUP = 264192
# The contact frame's effect as PowerDetermineContactFrameEffect picks it: male, alternate
# animation (_2), female hero, female alternate.
CONTACT_EFFECT_TAGS = (264192, 264194, 264275, 264277)
CASTING_EFFECT_TAGS = (262660, 264273)            # TAG_POWER_CASTING_EFFECT_GROUP, _FEMALE
COOLDOWN = 327768
ATTACK_RADIUS = 329808
ESCAPE_ATTACK_RADIUS = 329744
PAYLOAD_TYPE = 329760
PAYLOAD_PARAM_0 = 329776
BASE_DAMAGE_SCALAR = 329840
PROJECTILE_SPEED = 331184
RESOURCE_COST = 329616            # TAG_POWER_COST_RESOURCE
CUSTOM_TARGET_MAX_RANGE = 328784
ICON_TAGS = (329472, 329488, 329504, 329512, 716800)  # NORMAL, MOUSEOVER, PUSHED, INACTIVE, ROUND


def script_formula(n):
    """TAG_POWER_SCRIPT_FORMULA_<n>: in tens, each ten 256 apart (0 is 266496, 10 is 266752)."""
    return 266496 + 256 * (n // 10) + 16 * (n % 10)


SCRIPT_FORMULA = tuple(script_formula(i) for i in range(40))   # TAG_POWER_SCRIPT_FORMULA_0..39
# The damage formulas: *_DAMAGE_MIN and *_DAMAGE_DELTA of every damage type.
DAMAGE_TAGS = (329984, 330000, 330048, 330064, 330112, 330128, 330176, 330192, 330240, 330256,
               330304, 330320, 330432, 330448)
# Animation tags (AnimTagsSwig.h): the one a monster's attack clip plays for (wizard/monster.py).
NORMAL_ATTACK_01 = 69776
# PayloadType: 2 and 3 are a sphere around the source of radius PAYLOAD_PARAM_0.
AREA_PAYLOADS = (2, 3)

GENERAL = "hGeneralTagMap"
CONTACT = tuple(f"hContactTagMap_{i}" for i in range(4))

OP_END, OP_PUSH, OP_MUL = 0, 6, 13


def _f32(v):
    return struct.unpack("<f", struct.pack("<f", float(v)))[0]


def _num(v):
    v = _f32(v)
    return f"{v:g}" if abs(v) >= 1e-4 or v == 0 else repr(v)


def formula(value):
    """A tag map entry's formula part for a constant: {"head", "text", "code"}."""
    text = _num(value).encode() + b"\0"
    code = struct.pack("<IfI", OP_PUSH, float(value), OP_END)
    return {"head": [0, 0, 0, 0, 0, len(text), 0, len(code)], "text": text.hex(), "code": code.hex()}


def formula_text(entry):
    return bytes.fromhex(entry["text"]).split(b"\0")[0].decode("latin1")


def constant(entry):
    """The value of a constant formula entry, or None if it is not one."""
    code = bytes.fromhex(entry["code"])
    if len(code) == 12:
        op, value, end = struct.unpack("<IfI", code)
        if op == OP_PUSH and end == OP_END:
            return value
    return None


def scaled(entry, k):
    """A formula entry times k (a constant stays a constant)."""
    value = constant(entry)
    if value is not None:
        return dict(entry, **formula(value * k))
    code = bytes.fromhex(entry["code"])
    if len(code) < 4 or len(code) % 4 or struct.unpack_from("<I", code, len(code) - 4)[0] != OP_END:
        raise ValueError(f"tag {entry['tag']}: a formula that does not end as expected")
    code = code[:-4] + struct.pack("<IfII", OP_PUSH, float(k), OP_MUL, OP_END)
    text = f"({formula_text(entry)}) * {_num(k)}".encode("latin1") + b"\0"
    head = list(entry["head"])
    head[5], head[7] = len(text), len(code)
    return dict(entry, head=head, text=text.hex(), code=code.hex())


class TagMap:
    """A sno_json tag map (a list of entries), edited in place."""

    def __init__(self, entries):
        self.entries = entries

    def find(self, tag):
        for e in self.entries:
            if e["tag"] == tag:
                return e
        return None

    def __contains__(self, tag):
        return self.find(tag) is not None

    def value(self, tag, default=None):
        e = self.find(tag)
        if e is None:
            return default
        if e["type"] == 4:
            v = constant(e)
            return default if v is None else v
        return e.get("value", default)

    def _put(self, entry):
        old = self.find(entry["tag"])
        if old is None:
            self.entries.append(entry)
        else:
            old.clear()
            old.update(entry)

    def set_formula(self, tag, value):
        self._put({"type": 4, "tag": tag, **formula(value)})

    def set_int(self, tag, value):
        self._put({"type": 0, "tag": tag, "value": int(value)})

    def set_sno(self, tag, sno):
        self._put({"type": 2, "tag": tag, "value": int(sno)})

    def remove(self, tag):
        self.entries[:] = [e for e in self.entries if e["tag"] != tag]

    def scale(self, tag, k):
        e = self.find(tag)
        if e is None or e["type"] != 4:
            return False
        self._put(scaled(e, k))
        return True


class Power:
    """A Power file's tree (sno_json), with the edits the wizards make."""

    def __init__(self, doc):
        self.doc = copy.deepcopy(doc)
        self.data = self.doc["data"]
        p = self.data["tPower"]
        for key in (GENERAL,) + CONTACT:
            if p.get(key) is None:
                p[key] = []

    def map(self, key):
        return TagMap(self.data["tPower"][key])

    @property
    def general(self):
        return self.map(GENERAL)

    def contact(self, i=0):
        return self.map(CONTACT[i])

    def maps(self):
        return [self.general] + [self.contact(i) for i in range(4)]

    @property
    def scripted(self):
        return bool(self.data.get("bScripted"))

    def tag_anywhere(self, tag):
        return any(tag in m for m in self.maps())

    # Reading what a stock power does.
    def kind(self):
        """'ranged' (fires a projectile), 'area' (hits all around it) or 'melee'."""
        if self.tag_anywhere(PROJECTILE_SNO):
            return "ranged"
        if any(m.value(PAYLOAD_TYPE) in AREA_PAYLOADS for m in self.maps()[1:]):
            return "area"
        return "melee"

    def number(self, tag, default=None):
        """A constant's value, the general map's first, else the first contact frame's."""
        for m in self.maps():
            v = m.value(tag)
            if v is not None:
                return v
        return default

    # Changing it.
    def set_range(self, value):
        self.general.set_formula(ATTACK_RADIUS, value)
        if ESCAPE_ATTACK_RADIUS in self.general:
            self.general.set_formula(ESCAPE_ATTACK_RADIUS, max(value, self.general.value(ESCAPE_ATTACK_RADIUS, 0) or 0))
        if CUSTOM_TARGET_MAX_RANGE in self.general:
            self.general.set_formula(CUSTOM_TARGET_MAX_RANGE, max(value, 1))

    def set_cooldown(self, seconds):
        if seconds > 0:
            self.general.set_formula(COOLDOWN, seconds)
        else:
            self.general.remove(COOLDOWN)

    def scale_damage(self, k):
        """Every damage number times k: the base damage scalar and each damage formula, in every
        map. A power with none of them (a plain weapon hit) gets a base damage scalar of k."""
        found = False
        for m in self.maps():
            for tag in (BASE_DAMAGE_SCALAR,) + DAMAGE_TAGS:
                found |= m.scale(tag, k)
        if not found:
            self.general.set_formula(BASE_DAMAGE_SCALAR, k)

    def set_area(self, radius):
        for m in self.maps()[1:]:
            if m.value(PAYLOAD_TYPE) in AREA_PAYLOADS:
                m.set_formula(PAYLOAD_PARAM_0, radius)

    def set_animation(self, tag=NORMAL_ATTACK_01):
        self.general.set_int(ANIMATION_TAG, tag)

    def set_projectile(self, actor_sno, speed=None):
        for m in self.maps()[1:]:
            if PROJECTILE_SNO in m:
                m.set_sno(PROJECTILE_SNO, actor_sno)
                if speed is not None:
                    m.set_formula(PROJECTILE_SPEED, speed)

    def set_contact_effect(self, effect_group):
        """An EffectGroup the game plays on the caster at the contact frame (for heroes of
        either sex, and with an alternate animation)."""
        for tag in CONTACT_EFFECT_TAGS:
            self.contact(0).set_sno(tag, effect_group)

    def set_cast_effect(self, effect_group):
        for tag in CASTING_EFFECT_TAGS:
            self.contact(0).set_sno(tag, effect_group)

    def set_cost(self, value):
        if value > 0:
            self.general.set_formula(RESOURCE_COST, value)
        else:
            self.general.remove(RESOURCE_COST)

    def set_icon(self, handles):
        """Icon handles (normal, mouse-over, pushed, inactive, round) the UI looks up."""
        for tag, handle in zip(ICON_TAGS, handles):
            if handle is not None:
                self.general.set_int(tag, handle)


def replace_power(ai_state, old, new):
    """An AIState's tree with every decision entry that uses power `old` using `new`; returns
    how many entries changed."""
    n = 0
    for decision in ai_state["data"].get("arDecision", []):
        for entry in decision.get("arEntries", []):
            if entry.get("snoPower") == old:
                entry["snoPower"] = new
                n += 1
            for cond in entry.get("arCondition", []):
                if cond.get("snoPower") == old:
                    cond["snoPower"] = new
    return n


# AIState conditions (X/Server/AI/AIStates.cpp sgConditionFuncs) and target types
# (ActorAIStatesSwig.h) for a ranged attack's "the target is within reach".
COND_NONE, COND_TARGET_IN_RANGE, COND_HAS_TARGET = -1, 0, 4
TARGET_PRIMARY_ACTIVE_ENEMY = 32


def limit_range(ai_state, power, reach):
    """Entries using `power` fire only when the target is within `reach` (a condition slot that
    was "has a target" or empty takes "target in range 0..reach")."""
    for decision in ai_state["data"].get("arDecision", []):
        for entry in decision.get("arEntries", []):
            if entry.get("snoPower") != power:
                continue
            conds = entry.get("arCondition", [])
            slot = next((c for c in conds if c.get("eCondition") == COND_TARGET_IN_RANGE), None) or \
                next((c for c in conds if c.get("eCondition") in (COND_HAS_TARGET, COND_NONE)), None)
            if slot is None:
                continue
            slot.update(eCondition=COND_TARGET_IN_RANGE, eConditionTargetType=TARGET_PRIMARY_ACTIVE_ENEMY,
                        snoPower=-1)
            parms = list(slot.get("flConditionParm") or [0.0] * 4)
            parms[:2] = [0.0, float(reach)]
            slot["flConditionParm"] = parms

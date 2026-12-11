"""The Monster wizard's Attacks step: a real Power file the game's own AI uses.

The attack starts from a stock monster power (a melee hit, a projectile or a ground slam) and
copies it under the monster's block with its numbers changed: damage, range, area, cooldown,
projectile, and what plays at the contact frame (an effect and a sound). The monster's AI
(its AIBehavior and the AIStates that used the stock power) is copied too, using the new power
in the stock one's place, so the game's own decisions pick it; no cheat is involved.

    monster block +10  Power       the attack
                  +11  AIBehavior  the stock behaviour, pointing at the states below
                  +12.. AIState    each stock state that used the stock attack (at most three)
                  +15  EffectGroup what plays at the contact frame: the effect and the sound

Pure Python over the library's sno_json trees (power_writer, effect_writer); no bpy.
"""
from pathlib import Path

import effect_writer as ew
import power_writer as pw

from .model import Field, Issue

OFFSET = {"Power": 10, "AIBehavior": 11, "AIState": 12, "EffectGroup": 15}
MAX_STATES = 3
TICKS = 60                      # AIState cool-downs are in game ticks, 60 a second
EFFECT_TEMPLATE = "actor_fire_burning_tall"   # an EffectGroup whose header and flags a new one takes
SOUND_HARDPOINT = "HP_chest"


def stock_attack(ctx, values):
    """The stock monster's first power: the attack the new one starts from."""
    m = ctx.stock_monster(values.get("start_from")) if ctx is not None else None
    if m is None:
        return None
    for skill in m.get("tSkills", []):
        sno = skill.get("snoPower", -1)
        if sno not in (-1, None):
            try:
                return ctx.gamedata.ref("Power", sno)
            except KeyError:
                return None
    return None


def _stock_power(ctx, values):
    ref = values.get("attack_from")
    if ctx is None or getattr(ctx, "gamedata", None) is None or not isinstance(ref, dict):
        return None
    try:
        return pw.Power(ctx.gamedata.doc("Power", ref["sno"]))
    except (KeyError, ValueError):
        return None


def _from_power(read, fallback):
    def default(ctx, values):
        p = _stock_power(ctx, values)
        v = read(p) if p is not None else None
        return fallback if v is None else round(float(v), 3)
    return default


def _check_power(value, values, ctx):
    p = _stock_power(ctx, dict(values, attack_from=value))
    if p is None:
        return None
    if p.scripted:
        return ("a scripted power (its own Lua): pick a plain one, such as Weapon_Melee_Instant, "
                "SkeletonSummoner_Projectile or SiegebreakerDemon_Stomp")
    return None


def _check_sound_overlay(value, values, ctx):
    from .overlay import read_manifest
    if not value:
        return None
    manifest = read_manifest(value) if Path(str(value)).is_dir() else None
    if manifest is None:
        return "not a staged overlay: stage the Sound project first"
    if manifest.get("shelf") != "sound":
        return f"a {manifest.get('shelf')} project's overlay, not a Sound project's"
    target = getattr(ctx, "target", None) if ctx is not None else None
    if target is not None and manifest.get("build") != target.kind:
        return f"staged for the {manifest.get('build')}-data build: stage it for this one"
    return None


def _check_effect_overlay(value, values, ctx):
    from .effect import check_effect_overlay
    return check_effect_overlay(value, values, ctx)


def check_attack(values, ctx):
    """Step checks: a ranged attack needs a projectile; an area radius needs an area attack."""
    p = _stock_power(ctx, values)
    if p is None:
        return []
    issues = []
    kind = p.kind()
    if values.get("projectile") and kind != "ranged":
        issues.append(Issue(f"a {kind} attack fires no projectile: leave Projectile empty", "projectile"))
    return issues


SOURCES = (("none", "Nothing"), ("stock", "A stock one"), ("project", "A project of mine"))

FIELDS = (
    Field("attack_from", "Start from power", "stock", group="Power", default=stock_attack,
          check=_check_power,
          help="A stock monster power: a melee hit, a projectile or a ground slam"),
    Field("attack_damage", "Damage ×", "float", default=1.0, minimum=.05, maximum=20,
          help="Its damage numbers times this (on top of the monster's own damage)"),
    Field("attack_range", "Range", "float", minimum=1, maximum=80,
          default=_from_power(lambda p: p.number(pw.ATTACK_RADIUS), 8),
          help="How near the target must be for it to attack"),
    Field("attack_area", "Area radius", "float", minimum=1, maximum=40, required=False,
          default=_from_power(lambda p: next((m.value(pw.PAYLOAD_PARAM_0) for m in p.maps()[1:]
                                              if m.value(pw.PAYLOAD_TYPE) in pw.AREA_PAYLOADS), None), None),
          help="For a ground slam: how far around it the hit reaches"),
    Field("attack_cooldown", "Cooldown (s)", "float", minimum=0, maximum=30,
          default=_from_power(lambda p: p.number(pw.COOLDOWN), 1.5),
          help="How long before it uses the attack again"),
    Field("projectile", "Projectile", "stock", group="Actor", required=False,
          help="For a ranged attack: the actor it fires (empty keeps the stock one)"),
    Field("effect_from", "Contact effect", "choice", choices=SOURCES, default="none",
          help="What plays on the monster at the attack's contact frame"),
    Field("attack_effect", "Stock effect", "stock", group="EffectGroup",
          when=lambda v: v.get("effect_from") == "stock"),
    Field("effect_overlay", "Effect project's overlay", "folder", check=_check_effect_overlay,
          when=lambda v: v.get("effect_from") == "project",
          help="The folder an Effect project staged (for this build)"),
    Field("sound_from", "Contact sound", "choice", choices=SOURCES, default="none"),
    Field("attack_sound", "Stock sound", "stock", group="Sound",
          when=lambda v: v.get("sound_from") == "stock"),
    Field("sound_overlay", "Sound project's overlay", "folder", check=_check_sound_overlay,
          when=lambda v: v.get("sound_from") == "project",
          help="The folder a Sound project staged (for this build)"),
)


def _manifest_sno(folder, group):
    from .overlay import read_manifest
    manifest = read_manifest(folder) or {}
    for f in manifest.get("files", []):
        if f["group"] == group:
            return f["sno"]
    raise ValueError(f"{folder}: its overlay has no {group}")


def contact_group(gd, value, stock, overlay):
    """The contact frame's EffectGroup tree (the chosen effect and sound), or None; an Effect or
    Sound project's overlay it uses is included in `overlay`. `value` reads the answers
    (effect_from, effect_overlay, sound_from, sound_overlay); `stock` holds the stock picks."""
    events = []
    source = value("effect_from", "none")
    if source == "stock" and stock.get("attack_effect"):
        events.append(ew.event("group", ew.GROUP_EFFECTGROUP, stock["attack_effect"]["sno"]))
    elif source == "project" and value("effect_overlay"):
        overlay.include(value("effect_overlay"))
        events.append(ew.event("group", ew.GROUP_EFFECTGROUP, _manifest_sno(value("effect_overlay"), "EffectGroup")))
    source = value("sound_from", "none")
    sound = None
    if source == "stock" and stock.get("attack_sound"):
        sound = stock["attack_sound"]["sno"]
    elif source == "project" and value("sound_overlay"):
        overlay.include(value("sound_overlay"))
        sound = _manifest_sno(value("sound_overlay"), "Sound")
    if sound is not None:
        events.append(ew.event("sound", ew.GROUP_SOUND, sound, SOUND_HARDPOINT))
    if not events:
        return None
    return ew.effect_group(gd.doc("EffectGroup", EFFECT_TEMPLATE), events)


# The contact effect and sound fields, shared with the Skill wizard.
CONTACT_FIELDS = FIELDS[-6:]


class Attack:
    """Builds the attack's files for a MonsterWriter (`w`): value(), project, gamedata, first."""

    def __init__(self, w):
        self.w = w
        self.gd = w.gamedata
        self.b = w.first
        self.template = w.project.stock["attack_from"]["sno"]
        self.old = None                 # the stock monster's attack, which the new one replaces

    def stock_attack(self, monster):
        """The stock monster's first power (its tSkills), which its AI decides to use."""
        if self.old is None:
            self.old = next((s["snoPower"] for s in monster.get("tSkills", [])
                             if s.get("snoPower") not in (-1, None)), -1)
        return self.old

    @property
    def power_sno(self):
        return self.b + OFFSET["Power"]

    def ai(self, monster):
        """[(behaviour sno, [state snos that use the stock attack])] of a Monster tree."""
        self.stock_attack(monster)
        out = []
        for beh in monster.get("arAIBehaviors", []):
            if beh in (-1, None) or not self.gd.has_id("AIBehavior", beh):
                continue
            states = [s for s in self.gd.doc("AIBehavior", beh)["data"].get("arAIState", [])
                      if s not in (-1, None) and self.gd.has_id("AIState", s)
                      and self._uses(self.gd.doc("AIState", s))]
            if states:
                out.append((beh, states[:MAX_STATES]))
        return out[:1]

    def _uses(self, state):
        return any(e.get("snoPower") == self.old
                   for d in state["data"].get("arDecision", []) for e in d.get("arEntries", []))

    def planned(self, monster):
        stem, b = self.w.stem, self.b
        rows = [("Power", self.power_sno, stem + "_Attack")]
        for beh, states in self.ai(monster):
            rows.append(("AIBehavior", b + OFFSET["AIBehavior"], stem + "_AI"))
            rows += [("AIState", b + OFFSET["AIState"] + i, f"{stem}_AIState{i}") for i in range(len(states))]
        if self.has_contact():
            rows.append(("EffectGroup", b + OFFSET["EffectGroup"], stem + "_AttackEffect"))
        return rows

    def has_contact(self):
        return self.w.value("effect_from", "none") != "none" or self.w.value("sound_from", "none") != "none"

    def power(self, effect_group=None):
        v = self.w.value
        p = pw.Power(self.gd.doc("Power", self.template))
        if p.scripted:
            raise ValueError("the attack's stock power is scripted: pick a plain one")
        p.scale_damage(float(v("attack_damage", 1.0)))
        p.set_range(float(v("attack_range")))
        if v("attack_area") and p.kind() == "area":
            p.set_area(float(v("attack_area")))
        p.set_cooldown(float(v("attack_cooldown", 0) or 0))
        projectile = self.w.project.stock.get("projectile")
        if projectile and p.kind() == "ranged":
            p.set_projectile(projectile["sno"])
        p.set_animation(pw.NORMAL_ATTACK_01)
        if effect_group is not None:
            p.set_contact_effect(effect_group)
        return p

    def contact_group(self, overlay):
        return contact_group(self.gd, self.w.value, self.w.project.stock, overlay)

    def build(self, overlay, monster):
        """Writes the attack's files into `overlay`; changes the Monster tree to use them."""
        gd, b, stem, v = self.gd, self.b, self.w.stem, self.w.value
        m = monster["data"]
        self.stock_attack(m)
        group = self.contact_group(overlay)
        effect_sno = None
        if group is not None:
            effect_sno = b + OFFSET["EffectGroup"]
            overlay.add("EffectGroup", effect_sno, gd.write("EffectGroup", group, effect_sno),
                        stem + "_AttackEffect")
        p = self.power(effect_sno)
        new = self.power_sno
        overlay.add("Power", new, gd.write("Power", p.doc, new), stem + "_Attack")

        # The monster's skills: the stock attack's slot (or the first free one) is the new power.
        slots = m["tSkills"]
        i = next((k for k, s in enumerate(slots) if s.get("snoPower") == self.old), None)
        if i is None:
            i = next(k for k, s in enumerate(slots) if s.get("snoPower") in (-1, None))
        slots[i]["snoPower"] = new
        reach = float(v("attack_range"))
        if "tMonsterSkills" in m and i < len(m["tMonsterSkills"]):
            ms = m["tMonsterSkills"][i]
            if ms.get("flUseRangeMax"):
                ms["flUseRangeMax"] = reach
            ms["flTimer"] = float(v("attack_cooldown", 0) or 0)

        # Its AI: the behaviour and the states that used the stock attack, now using the new one.
        cooldown = int(round(float(v("attack_cooldown", 0) or 0) * TICKS))
        for beh, states in self.ai(m):
            behaviour = gd.doc("AIBehavior", beh)
            remap = {}
            for k, s in enumerate(states):
                sno = b + OFFSET["AIState"] + k
                state = gd.doc("AIState", s)
                pw.replace_power(state, self.old, new)
                if p.kind() != "melee":
                    pw.limit_range(state, new, reach)
                for d in state["data"].get("arDecision", []):
                    for e in d.get("arEntries", []):
                        if e.get("snoPower") == new:
                            e["dwCoolDownMin"], e["dwCoolDownDelta"] = cooldown, min(cooldown // 4, 30)
                overlay.add("AIState", sno, gd.write("AIState", state, sno), f"{stem}_AIState{k}")
                remap[s] = sno
            behaviour["data"]["arAIState"] = [remap.get(s, s) for s in behaviour["data"]["arAIState"]]
            nb = b + OFFSET["AIBehavior"]
            overlay.add("AIBehavior", nb, gd.write("AIBehavior", behaviour, nb), stem + "_AI")
            m["arAIBehaviors"] = [nb if x == beh else x for x in m["arAIBehaviors"]]
        return p

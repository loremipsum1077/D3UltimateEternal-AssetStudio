"""Steps, fields and the runner every wizard shares.

A wizard is declared, not drawn: a list of Steps, each a list of Fields with a kind, a
default and limits, plus checks that look at several fields at once. The Blender add-on and
the command line render any wizard from this declaration, so a new shelf needs no new UI code.

Field kinds:
    text, int, float, bool, choice      plain values (choice: one of `choices`, (value, label))
    stock                               a stock game file of `group`, picked from the library
    object, action, image               a Blender armature or mesh, action, or image, by name
    frame                               a frame number in a Blender action
    file, folder                        a path on disk (Blender shows a file or folder picker)

`default` may be a value or a function of the wizard's context and the values so far (a
default taken from the chosen stock asset, say). `when` hides a field unless it returns true.
"""
from dataclasses import dataclass, field
import math

KINDS = {"text", "file", "folder", "int", "float", "bool", "choice", "stock", "object", "action", "image", "frame"}


@dataclass(frozen=True)
class Issue:
    message: str
    field: str = None
    level: str = "error"

    def __str__(self):
        return (f"{self.field}: " if self.field else "") + self.message


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    kind: str
    default: object = None
    minimum: float = None
    maximum: float = None
    choices: tuple = ()
    group: str = None            # stock: the SNO group to pick from
    required: bool = True
    help: str = ""
    when: object = None          # function(values) -> bool: shown and checked only then
    check: object = None         # function(value, values, ctx) -> message or None

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError(f"unknown field kind {self.kind}")
        if self.kind == "stock" and not self.group:
            raise ValueError(f"{self.key}: a stock field names its group")

    def shown(self, values):
        return self.when is None or bool(self.when(values))

    def default_for(self, ctx, values):
        return self.default(ctx, values) if callable(self.default) else self.default

    def coerce(self, value):
        """The value in this field's type, or ValueError."""
        if value is None or value == "":
            return None
        if self.kind in ("int", "frame"):
            if isinstance(value, bool) or (isinstance(value, float) and not value.is_integer()):
                raise ValueError("a whole number")
            return int(value)
        if self.kind == "float":
            v = float(value)
            if not math.isfinite(v):
                raise ValueError("a finite number")
            return v
        if self.kind == "bool":
            return bool(value)
        if self.kind == "stock":
            if isinstance(value, dict) and type(value.get("sno")) is int:
                return {"group": value.get("group", self.group), "sno": value["sno"],
                        "name": value.get("name", "")}
            raise ValueError(f"a {self.group} from the library")
        return str(value)

    def validate(self, value, values, ctx):
        """Issues with one field's value."""
        if not self.shown(values):
            return []
        try:
            value = self.coerce(value)
        except (TypeError, ValueError) as err:
            return [Issue(f"expected {err}", self.key)]
        if value is None:
            return [Issue("required", self.key)] if self.required else []
        if self.kind in ("int", "float", "frame"):
            if self.minimum is not None and value < self.minimum:
                return [Issue(f"at least {self.minimum:g}", self.key)]
            if self.maximum is not None and value > self.maximum:
                return [Issue(f"at most {self.maximum:g}", self.key)]
        if self.kind == "choice" and value not in [str(c[0]) for c in self.choices]:
            return [Issue("not one of the choices", self.key)]
        if self.kind == "stock":
            if value["group"] != self.group:
                return [Issue(f"pick a {self.group}, not a {value['group']}", self.key)]
            lookup = getattr(ctx, "stock_exists", None)
            if lookup is not None and not lookup(self.group, value["sno"]):
                return [Issue(f"{self.group} {value['sno']} is not in this library", self.key)]
        if self.kind in ("object", "action", "image"):
            lookup = getattr(ctx, "scene_has", None)
            if lookup is not None and not lookup(self.kind, value):
                return [Issue(f"no {self.kind} named {value!r} in this Blender file", self.key)]
        if self.check is not None:
            message = self.check(value, values, ctx)
            if message:
                return [Issue(message, self.key)]
        return []


@dataclass(frozen=True)
class Step:
    key: str
    title: str
    fields: tuple
    help: str = ""
    checks: tuple = ()           # functions(values, ctx) -> [Issue]: across fields

    def validate(self, values, ctx):
        issues = []
        for f in self.fields:
            issues += f.validate(values.get(f.key), values, ctx)
        if not any(i.level == "error" for i in issues):
            for check in self.checks:
                issues += list(check(values, ctx) or [])
        return issues


@dataclass(frozen=True)
class Wizard:
    shelf: str
    title: str
    steps: tuple
    writer: object = None        # a writer.Writer class, or None: "coming later"
    summary: str = ""

    def __post_init__(self):
        keys = [f.key for s in self.steps for f in s.fields]
        if len(keys) != len(set(keys)):
            raise ValueError(f"{self.shelf}: two fields share a key")

    @property
    def fields(self):
        return [f for s in self.steps for f in s.fields]

    def field(self, key):
        return next(f for f in self.fields if f.key == key)

    def defaults(self, ctx, values=None):
        """Every field's default, each able to see those before it."""
        values = dict(values or {})
        for f in self.fields:
            if values.get(f.key) is None:
                default = f.default_for(ctx, values)
                if default is not None:
                    values[f.key] = default
        return values

    def validate(self, values, ctx):
        return [i for s in self.steps for i in s.validate(values, ctx)]


class Runner:
    """Walks a project through a wizard's steps: Back, Next, Validate and Stage."""

    def __init__(self, wizard, project, ctx=None):
        if project.shelf != wizard.shelf:
            raise ValueError(f"a {project.shelf} project is not for the {wizard.shelf} wizard")
        self.wizard, self.project, self.ctx = wizard, project, ctx
        self.index = 0
        self.issues = []
        self.auto = {}          # field -> the default it was given and still has
        self.cleared = set()    # fields refreshed since a form last showed them

    @property
    def values(self):
        return {**self.project.inputs, **self.project.stock}

    @property
    def step(self):
        return self.wizard.steps[self.index]

    @property
    def first(self):
        return self.index == 0

    @property
    def last(self):
        return self.index == len(self.wizard.steps) - 1

    def set(self, key, value):
        f = self.wizard.field(key)
        value = f.coerce(value)
        if f.kind == "stock":
            if value is None:
                self.project.stock.pop(key, None)
            else:
                self.project.stock[key] = value
        else:
            self.project.inputs[key] = value

    def fill_defaults(self, refresh=False):
        """Gives each empty field its default. With refresh, a field of this step or a later
        one that still has the default it was given gets the default again, worked out from
        the answers so far (a stock map from the actor chosen since, say)."""
        values = self.values
        if refresh:
            later = {f.key for s in self.wizard.steps[self.index:] for f in s.fields}
            for key, given in list(self.auto.items()):
                if key in later and values.get(key) == given:
                    values.pop(key, None)
                    self.auto.pop(key)
                    self.unset(key)
                    self.cleared.add(key)
        filled = self.wizard.defaults(self.ctx, values)
        for f in self.wizard.fields:
            if f.key in filled and values.get(f.key) is None:
                self.set(f.key, filled[f.key])
                self.auto[f.key] = self.values.get(f.key)

    def unset(self, key):
        self.project.stock.pop(key, None)
        self.project.inputs.pop(key, None)

    def check(self):
        self.issues = self.step.validate(self.values, self.ctx)
        return self.issues

    def ok(self):
        return not any(i.level == "error" for i in self.check())

    def next(self):
        """Moves on if this step has no errors; returns whether it moved."""
        if not self.ok() or self.last:
            return False
        self.index += 1
        self.fill_defaults(refresh=True)
        self.issues = []
        return True

    def back(self):
        if self.first:
            return False
        self.index -= 1
        self.issues = []
        return True

    def validate_all(self):
        return self.wizard.validate(self.values, self.ctx)

"""A studio project: what the user chose in a wizard, saved as versioned JSON.

A project holds only the user's own inputs (names, numbers, choices, the names of their
Blender objects and actions) and the IDs of stock game files it starts from or points at.
It never holds game data, so a project file can be kept and shared; whoever opens it
rebuilds the asset from their own copy.

    {
      "format": "d3-studio-project",
      "version": 1,
      "shelf": "monster",
      "inputs": {"asset_name": "CinderWisp", "health": 1.5, ...},
      "stock": {"start_from": {"group": "Actor", "sno": 5393, "name": "Skeleton_A"}, ...}
    }
"""
import json
import math
from dataclasses import dataclass, field
from pathlib import Path

FORMAT = "d3-studio-project"
VERSION = 1
# Older versions and how to bring them up to this one: {version: function(doc) -> doc}.
MIGRATIONS = {}


class ProjectError(ValueError):
    pass


def _plain(value, where):
    """Inputs are JSON scalars or short lists of them: nothing that could carry a file."""
    if value is None or isinstance(value, (bool, int, str)):
        if isinstance(value, str) and len(value) > 512:
            raise ProjectError(f"{where}: text longer than 512 characters")
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ProjectError(f"{where}: not a finite number")
        return value
    if isinstance(value, (list, tuple)) and len(value) <= 64:
        return [_plain(v, f"{where}[{i}]") for i, v in enumerate(value)]
    raise ProjectError(f"{where}: only text, numbers, true/false and short lists are kept")


def stock_ref(group, sno, name=""):
    """A reference to a stock game file: its group, number and name, nothing else."""
    if not isinstance(group, str) or not group or type(sno) is not int or not isinstance(name, str):
        raise ProjectError("a stock reference is a group name, an SNO number and a name")
    return {"group": group, "sno": sno, "name": name}


@dataclass
class Project:
    shelf: str
    inputs: dict = field(default_factory=dict)
    stock: dict = field(default_factory=dict)
    version: int = VERSION

    def __post_init__(self):
        if not isinstance(self.shelf, str) or not self.shelf.isidentifier():
            raise ProjectError("a project names its shelf, such as \"monster\"")
        self.inputs = {str(k): _plain(v, f"inputs.{k}") for k, v in self.inputs.items()}
        stock = {}
        for key, ref in self.stock.items():
            if ref is None:
                continue
            if not isinstance(ref, dict) or set(ref) - {"group", "sno", "name"}:
                raise ProjectError(f"stock.{key}: only group, sno and name are kept")
            stock[str(key)] = stock_ref(ref.get("group"), ref.get("sno"), ref.get("name", ""))
        self.stock = stock

    def get(self, key, default=None):
        if key in self.stock:
            return self.stock[key]
        return self.inputs.get(key, default)

    def to_json(self):
        return {"format": FORMAT, "version": VERSION, "shelf": self.shelf,
                "inputs": dict(sorted(self.inputs.items())),
                "stock": dict(sorted(self.stock.items()))}

    @classmethod
    def from_json(cls, doc):
        if not isinstance(doc, dict) or doc.get("format") != FORMAT:
            raise ProjectError("not a D3 Studio project file")
        version = doc.get("version")
        if type(version) is not int or version < 1:
            raise ProjectError("the project file has no version")
        if version > VERSION:
            raise ProjectError(f"the project is version {version}; this studio reads up to {VERSION}")
        while version < VERSION:
            doc = MIGRATIONS[version](dict(doc))
            version = doc["version"]
        unknown = set(doc) - {"format", "version", "shelf", "inputs", "stock"}
        if unknown:
            raise ProjectError(f"unknown project keys: {', '.join(sorted(unknown))}")
        return cls(doc.get("shelf"), dict(doc.get("inputs") or {}), dict(doc.get("stock") or {}))

    def save(self, path):
        path = Path(path)
        path.write_text(json.dumps(self.to_json(), indent=1) + "\n", encoding="utf-8")
        return path

    @classmethod
    def load(cls, path):
        try:
            doc = json.loads(Path(path).read_text(encoding="utf-8"))
        except json.JSONDecodeError as err:
            raise ProjectError(f"{path}: not JSON ({err})") from err
        return cls.from_json(doc)

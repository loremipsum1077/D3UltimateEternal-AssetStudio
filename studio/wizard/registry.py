"""The ID registry: one place that hands out new asset IDs and catches clashes across every
project a user has.

Each project takes a block of IDs in validate.ID_MIN..ID_MAX (a monster takes 16 from its
first asset ID). Two projects staged into one overlay folder, or into the same game, must not
share an ID: the registry keeps each project's block in id_registry.json in the user's work
folder (outside Git), and the wizards ask it for a free block as the first ID's default and
check the chosen block against it.

    {"format": "d3-studio-ids", "version": 1,
     "blocks": [{"project": "/work/CinderWisp.d3studio.json", "shelf": "monster",
                 "name": "CinderWisp", "first": 910400, "count": 16}]}

A project is known by its project file's path; a project not yet saved by its asset name.
"""
import json
import os
from pathlib import Path

from . import validate

FORMAT = "d3-studio-ids"
VERSION = 1
FILE = "id_registry.json"
ALIGN = 16


class RegistryError(ValueError):
    pass


def project_key(path=None, name=None):
    if path:
        return str(Path(path).expanduser().resolve())
    if name:
        return f"unsaved:{name}"
    raise RegistryError("a project is known by its file or its asset name")


class Registry:
    def __init__(self, folder):
        self.path = Path(folder) / FILE
        self.blocks = []
        if self.path.is_file():
            doc = json.loads(self.path.read_text(encoding="utf-8"))
            if doc.get("format") != FORMAT:
                raise RegistryError(f"{self.path} is not an ID registry")
            if doc.get("version", 0) > VERSION:
                raise RegistryError(f"{self.path} is from a newer studio (version {doc['version']})")
            for b in doc.get("blocks", []):
                if not all(type(b.get(k)) is int for k in ("first", "count")) or not b.get("project"):
                    raise RegistryError(f"{self.path}: a block without a project, first and count")
                self.blocks.append(dict(b))

    def save(self):
        import library_index
        library_index.outside_git(self.path.parent)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        doc = {"format": FORMAT, "version": VERSION,
               "blocks": sorted(self.blocks, key=lambda b: (b["first"], b["project"]))}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)

    def clashes(self, first, count, project):
        """The other projects' blocks that share an ID with first..first+count-1."""
        return [b for b in self.blocks if b["project"] != project
                and b["first"] < first + count and first < b["first"] + b["count"]]

    def issue(self, first, count, project):
        """A message naming the projects first..first+count-1 clashes with, or None."""
        hit = self.clashes(first, count, project)
        if not hit:
            return None
        names = ", ".join(f"{b.get('name') or Path(b['project']).stem} "
                          f"({b['first']}-{b['first'] + b['count'] - 1})" for b in hit)
        return f"IDs {first}-{first + count - 1} are taken by {names}; try {self.next_free(count, project)}"

    def next_free(self, count, project=None, taken=None, start=validate.ID_MIN):
        """The lowest first ID (a multiple of 16) whose block clashes with no other project and
        none of whose IDs taken(sno) says the game or the build already has."""
        own = self.block(project)
        if own and own["count"] >= count and not self.clashes(own["first"], count, project):
            return own["first"]
        first = -(-start // ALIGN) * ALIGN
        while first + count - 1 <= validate.ID_MAX:
            hit = self.clashes(first, count, project)
            if hit:
                first = -(-max(b["first"] + b["count"] for b in hit) // ALIGN) * ALIGN
                continue
            if taken is not None and any(taken(i) for i in range(first, first + count)):
                first += ALIGN
                continue
            return first
        raise RegistryError("no free block of IDs is left")

    def block(self, project):
        return next((b for b in self.blocks if b["project"] == project), None)

    def claim(self, project, shelf, name, first, count):
        """Records the project's block (replacing its old one); raises on a clash."""
        message = self.issue(first, count, project)
        if message:
            raise RegistryError(message)
        self.blocks = [b for b in self.blocks if b["project"] != project]
        self.blocks.append({"project": project, "shelf": shelf, "name": name,
                            "first": first, "count": count})

    def rename(self, old, new):
        """A project saved under a new file keeps its block."""
        for b in self.blocks:
            if b["project"] == old:
                b["project"] = new

    def release(self, project):
        self.blocks = [b for b in self.blocks if b["project"] != project]

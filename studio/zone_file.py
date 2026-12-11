"""NSD3Recomp's zone and layout files (its docs/ZONES.md and docs/HIDEOUT.md), read and written.

A zone is a text file of names and positions: the tiles (`scene <name> <x> <y> [<z>] [fill]
[lit] [piece <name>]`), where heroes arrive (`start`), things placed (`place`, `boss`, `exit`)
and the zone's settings (`title`, `act`, `world`, `spawnlike`, `density`, `pin`, `monster`).
The game builds the zone from the player's own copy, so the file holds no game data, and
neither does this module: it only reads and writes the lines.

    layout = read(text)          # {"title", "act", ..., "scenes": [...], "placed": [...]}
    text = write(layout)
"""

SETTINGS = ("title", "act", "world", "spawnlike", "density", "pin")


def _num(word):
    v = float(word)
    return int(v) if v.is_integer() else v


def read(text):
    """A zone or layout file as a dict; lines it does not know are kept in "unknown"."""
    out = {"scenes": [], "placed": [], "monsters": [], "unknown": []}
    for number, line in enumerate(text.splitlines(), 1):
        words = line.strip().split()
        if not words or words[0].startswith("#"):
            continue
        key, rest = words[0], words[1:]
        try:
            if key == "title":
                out["title"] = line.strip()[len("title"):].strip()
            elif key in ("world", "spawnlike"):
                out[key] = rest[0]
            elif key == "act":
                out["act"] = int(rest[0])
            elif key == "density":
                out["density"] = float(rest[0])
            elif key == "pin":
                out["pin"] = [int(rest[0]), int(rest[1])]
            elif key == "monster":
                out["monsters"].append({"actor": rest[0], "share": float(rest[1])})
            elif key == "scene":
                scene = {"name": rest[0], "x": _num(rest[1]), "y": _num(rest[2])}
                i = 3
                while i < len(rest):
                    if rest[i] in ("fill", "lit"):
                        scene[rest[i]] = True
                    elif rest[i] == "piece":
                        scene["piece"] = rest[i + 1]
                        i += 1
                    else:
                        scene["z"] = _num(rest[i])
                    i += 1
                out["scenes"].append(scene)
            elif key == "start":
                out["placed"].append({"kind": "start", "x": _num(rest[0]), "y": _num(rest[1]),
                                      "angle": _num(rest[2])})
            elif key == "place":
                p = {"kind": "place", "actor": rest[0], "x": _num(rest[1]), "y": _num(rest[2]),
                     "angle": _num(rest[3])}
                if len(rest) > 4:
                    p["scale"] = _num(rest[4])
                if len(rest) > 5:
                    p["z"] = _num(rest[5])
                out["placed"].append(p)
            elif key == "boss":
                out["placed"].append({"kind": "boss", "actor": rest[0], "x": _num(rest[1]),
                                      "y": _num(rest[2]), "angle": _num(rest[3])})
            elif key == "exit":
                out["placed"].append({"kind": "exit", "to": rest[0], "x": _num(rest[1]),
                                      "y": _num(rest[2]), "angle": _num(rest[3])})
            else:
                out["unknown"].append(line)
        except (IndexError, ValueError):
            raise ValueError(f"line {number}: cannot read {line.strip()!r}") from None
    return out


def _fmt(v):
    v = float(v)
    return str(int(v)) if v.is_integer() else f"{v:.2f}".rstrip("0").rstrip(".")


def write(layout, comment="A zone made by D3 Ultimate Eternal Asset Studio (NSD3Recomp docs/ZONES.md)."):
    lines = [f"# {comment}"] if comment else []
    for key in SETTINGS:
        if layout.get(key) is None:
            continue
        v = layout[key]
        lines.append(f"{key} {_fmt(v[0])} {_fmt(v[1])}" if key == "pin" else
                     f"{key} {_fmt(v)}" if key in ("act", "density") else f"{key} {v}")
    for m in layout.get("monsters", ()):
        lines.append(f"monster {m['actor']} {_fmt(m['share'])}")
    lines.append("")
    for s in layout.get("scenes", ()):
        line = f"scene {s['name']} {_fmt(s['x'])} {_fmt(s['y'])}"
        if s.get("z") is not None:
            line += f" {_fmt(s['z'])}"
        for flag in ("fill", "lit"):
            if s.get(flag):
                line += f" {flag}"
        if s.get("piece"):
            line += f" piece {s['piece']}"
        lines.append(line)
    lines.append("")
    for p in layout.get("placed", ()):
        where = f"{_fmt(p['x'])} {_fmt(p['y'])} {_fmt(p.get('angle', 0))}"
        if p["kind"] == "start":
            lines.append(f"start {where}")
        elif p["kind"] == "boss":
            lines.append(f"boss {p['actor']} {where}")
        elif p["kind"] == "exit":
            lines.append(f"exit {p['to']} {where}")
        else:
            line = f"place {p['actor']} {where}"
            if p.get("scale") is not None or p.get("z") is not None:
                line += f" {_fmt(p.get('scale', 1))}"
            if p.get("z") is not None:
                line += f" {_fmt(p['z'])}"
            lines.append(line)
    lines += layout.get("unknown", [])
    return "\n".join(lines).rstrip() + "\n"

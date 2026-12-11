"""A scene's walkable ground: its nav cells and navigation squares, read, changed and rebuilt.

A Scene file (X/Common/Definitions/SceneDefinition.h) keeps the ground twice:

    tNavZoneDef     rectangles ("nav cells") with flags, the game's paths and collision
                    run on: each cell lists the cells it shares an edge with, a 10-foot grid
                    lists the cells over each square, and the cells on the scene's edges are
                    listed for stitching scenes together
    tNavMeshData    a grid of 2.5-foot squares with a height and flags each, for heights,
                    spawning and the minimap; rows and columns at the edges that all match
                    tEdge are left out (nEdge*Size)

Everything but the cells and the squares themselves follows from them, so this module changes
those and works the rest out again (`rebuild`): a prop placed on a tile becomes a hole in its
ground (`carve`), and the hero and monsters go around it. (A walkable floor of one's own is not
made yet: docs/ROADMAP.md says what it still needs.)

The rules were read off the game's own scenes (tests in test_navzone.py use made-up ones):
neighbours share an edge of some length and are listed by index with their flags less the
rounded-corner bits, then one entry for the cell's place in the border list if it has one; the
grid lists every cell that overlaps a square, by index, with the AND of their flags.
"""
import math

SQUARE = 2.5                 # feet a navigation square
GRID = 10.0                  # feet a grid square of the nav zone
WALK = 1                     # CELL_STATIC_ALLOW_WALK
BLOCK = 64                   # CELL_STATIC_MASK_BLOCK: nothing passes
WALL = 3136                  # 0xc40: what a wall cell has (projectiles and ghosts pass)
NEIGHBOUR_MASK = 0x0FFF      # the rounded-corner bits are the cell's own
BORDER_ENTRY = 0x8000        # a neighbour entry that is the cell's border index
MIN_X, MAX_X, MIN_Y, MAX_Y = 1, 2, 4, 8


def _box(c):
    return c["tMin"][0], c["tMin"][1], c["tMax"][0], c["tMax"][1]


def _near(a, b):
    return abs(a - b) <= 1e-3


def shares_edge(a, b):
    ax0, ay0, ax1, ay1 = _box(a)
    bx0, by0, bx1, by1 = _box(b)
    if (_near(ax1, bx0) or _near(bx1, ax0)) and min(ay1, by1) - max(ay0, by0) > 1e-3:
        return True
    if (_near(ay1, by0) or _near(by1, ay0)) and min(ax1, bx1) - max(ax0, bx0) > 1e-3:
        return True
    return False


def _first_contact(c, n):
    """Where the game meets a neighbour going round a cell row by row: (row, column) of the first
    square of `n` beside `c` (below first, then the sides, then above)."""
    cx0, cy0, cx1, cy1 = _box(c)
    nx0, ny0, nx1, ny1 = _box(n)
    if _near(ny1, cy0):
        return (cy0 - SQUARE, max(nx0, cx0))
    if _near(ny0, cy1):
        return (cy1, max(nx0, cx0))
    return (max(ny0, cy0), cx0 - SQUARE if _near(nx1, cx0) else cx1)


def size(scene):
    """(width, height) of a scene's ground in feet."""
    m = scene["tNavMeshData"]
    return m["nSizeX"] * SQUARE, m["nSizeY"] * SQUARE


def rebuild(scene):
    """Works the nav zone's neighbours, grid, lookups and border list out again from its cells."""
    z = scene["tNavZoneDef"]
    cells = z["arNavCells"]
    width, height = size(scene)
    borders = []
    for i, c in enumerate(cells):
        x0, y0, x1, y1 = _box(c)
        flags = (MIN_X if _near(x0, 0) else 0) | (MAX_X if _near(x1, width) else 0) | \
                (MIN_Y if _near(y0, 0) else 0) | (MAX_Y if _near(y1, height) else 0)
        if flags:
            borders.append({"uCellIndex": i, "uBorderFlags": flags})
    border_of = {b["uCellIndex"]: n for n, b in enumerate(borders)}
    # Neighbours: cells sorted by their lower x let each look only at those that can touch it.
    order = sorted(range(len(cells)), key=lambda i: cells[i]["tMin"][0])
    found = [[] for _ in cells]
    for a_pos, i in enumerate(order):
        ax1 = cells[i]["tMax"][0]
        for j in order[a_pos + 1:]:
            if cells[j]["tMin"][0] > ax1 + 1e-3:
                break
            if shares_edge(cells[i], cells[j]):
                found[i].append(j)
                found[j].append(i)
    neighbours = []
    for i, c in enumerate(cells):
        c["uNeighborOffset"] = len(neighbours)
        for j in sorted(found[i], key=lambda j: _first_contact(c, cells[j])):
            neighbours.append({"uCellFlags": cells[j]["uFlags"] & NEIGHBOUR_MASK, "uCellIndex": j})
        if i in border_of:
            neighbours.append({"uCellFlags": 0xFFFF, "uCellIndex": BORDER_ENTRY | border_of[i]})
        c["uNeighborCount"] = len(neighbours) - c["uNeighborOffset"]
    grid = z.get("flGridSizeFeet") or GRID
    gx, gy = int(math.ceil(width / grid - 1e-6)), int(math.ceil(height / grid - 1e-6))
    over = [[] for _ in range(gx * gy)]
    for i, c in enumerate(cells):
        x0, y0, x1, y1 = _box(c)
        for sy in range(max(0, int(y0 // grid)), min(gy, int(math.ceil(y1 / grid - 1e-6)))):
            for sx in range(max(0, int(x0 // grid)), min(gx, int(math.ceil(x1 / grid - 1e-6)))):
                if min(x1, (sx + 1) * grid) - max(x0, sx * grid) > 1e-3 and \
                        min(y1, (sy + 1) * grid) - max(y0, sy * grid) > 1e-3:
                    over[sx + sy * gx].append(i)
    squares, lookups = [], []
    for n, members in enumerate(over):
        sx0, sy0 = (n % gx) * grid, (n // gx) * grid
        # In the order a row-by-row walk over the grid square meets them.
        members.sort(key=lambda i: (max(cells[i]["tMin"][1], sy0), max(cells[i]["tMin"][0], sx0)))
        flags = 0xFFFF
        for i in members:
            flags &= cells[i]["uFlags"] & NEIGHBOUR_MASK
        squares.append({"uCellFlags": flags if members else 0, "uCellCount": len(members),
                        "uLookupOffset": len(lookups)})
        lookups += [{"uCellFlags": cells[i]["uFlags"] & NEIGHBOUR_MASK, "uCellIndex": i} for i in members]
    z.update(uNavCellCount=len(cells), arNavCellNeighbors=neighbours, uNavCellNeighborCount=len(neighbours),
             tGridSize=[gx, gy], arGridSquares=squares, arCellLookups=lookups, uCellLookupCount=len(lookups),
             arBorderData=borders, uBorderDataCount=len(borders))
    return scene


# The navigation squares.
def squares(scene):
    """Every square, row by row: [(height, flags)], the edges filled in from tEdge."""
    m = scene["tNavMeshData"]
    nx, ny = m["nSizeX"], m["nSizeY"]
    left, right, top, bottom = m["nEdgeLeftSize"], m["nEdgeRightSize"], m["nEdgeTopSize"], m["nEdgeBottomSize"]
    inner = nx - left - right
    packed = m.get("ptCompNavMeshArraySquares") or []
    lo, span = m["flMinZ"], m["flMaxZ"] - m["flMinZ"]
    edge = (m["tEdge"]["wdSquareZ"], m["tEdge"]["dwSquareFlags"])
    out = []
    for y in range(ny):
        for x in range(nx):
            ix, iy = x - left, y - top
            if 0 <= ix < inner and 0 <= iy < ny - top - bottom and packed:
                s = packed[iy * inner + ix]
                out.append((lo + span * s["wdSquareZ"] / 65535.0, s["dwSquareFlags"]))
            else:
                out.append(edge)
    return out


def set_squares(scene, grid):
    """Writes [(height, flags)] back, with no edges left out (each square kept as it is)."""
    m = scene["tNavMeshData"]
    nx, ny = m["nSizeX"], m["nSizeY"]
    if len(grid) != nx * ny:
        raise ValueError("a square for each of the scene's")
    heights = [h for h, _ in grid]
    lo, hi = min(heights), max(heights)
    span = hi - lo
    packed = [{"wdSquareZ": 0 if span <= 0 else max(0, min(65535, round((h - lo) / span * 65535))),
               "dwSquareFlags": f} for h, f in grid]
    m.update(nEdgeLeftSize=0, nEdgeRightSize=0, nEdgeTopSize=0, nEdgeBottomSize=0, flMinZ=lo, flMaxZ=hi,
             nNumSquares=nx * ny, ptCompNavMeshArraySquares=packed)
    special = m.get("ptCompNavMeshArraySquaresSpecialFlags")
    if isinstance(special, dict) and "b64" in special:
        import base64
        raw = base64.b64decode(special["b64"])
        want = (nx * ny + 1) // 2
        if len(raw) != want:      # its layout followed the left-out edges: none now
            special["b64"] = base64.b64encode(bytes(want)).decode()
    return scene


# Holes.
def footprint(points, x, y, angle, scale=1.0, margin=0.0):
    """A prop's outline on the ground: the convex hull of its (x, y) points, turned by `angle`
    degrees, scaled, moved to (x, y) and grown by `margin` feet."""
    hull = convex_hull([(px * scale, py * scale) for px, py in points])
    if margin:
        cx = sum(p[0] for p in hull) / len(hull)
        cy = sum(p[1] for p in hull) / len(hull)
        grown = []
        for px, py in hull:
            d = math.hypot(px - cx, py - cy) or 1
            grown.append((px + (px - cx) / d * margin, py + (py - cy) / d * margin))
        hull = grown
    a = math.radians(angle)
    ca, sa = math.cos(a), math.sin(a)
    return [(x + px * ca - py * sa, y + px * sa + py * ca) for px, py in hull]


def convex_hull(points):
    pts = sorted(set((round(p[0], 4), round(p[1], 4)) for p in points))
    if len(pts) < 3:
        raise ValueError("a prop needs an outline of at least three points on the ground")

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def inside(poly, x, y):
    n, hit = len(poly), False
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        if (y0 > y) != (y1 > y) and x < (x1 - x0) * (y - y0) / (y1 - y0) + x0:
            hit = not hit
    return hit


def blocked_squares(scene, outlines):
    """The (column, row) of every square whose middle is inside one of the outlines (scene feet)."""
    m = scene["tNavMeshData"]
    out = set()
    for poly in outlines:
        xs, ys = [p[0] for p in poly], [p[1] for p in poly]
        for sy in range(max(0, int(min(ys) // SQUARE)), min(m["nSizeY"], int(max(ys) // SQUARE) + 1)):
            for sx in range(max(0, int(min(xs) // SQUARE)), min(m["nSizeX"], int(max(xs) // SQUARE) + 1)):
                if inside(poly, (sx + .5) * SQUARE, (sy + .5) * SQUARE):
                    out.add((sx, sy))
    return out


def _rectangles(cells_set):
    """Squares (column, row) in as few rectangles as a greedy sweep gives: [(x0, y0, x1, y1)]."""
    left = set(cells_set)
    out = []
    while left:
        y0, x0 = min((y, x) for x, y in left)
        x1 = x0
        while (x1 + 1, y0) in left:
            x1 += 1
        y1 = y0
        while all((x, y1 + 1) in left for x in range(x0, x1 + 1)):
            y1 += 1
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                left.discard((x, y))
        out.append((x0, y0, x1 + 1, y1 + 1))
    return out


def carve(scene, outlines, flags=BLOCK):
    """Makes a hole in a scene's ground where the outlines are (in the scene's own feet): the
    walkable cells under them are cut, the part inside given `flags`, and the squares there too.
    Returns how many squares were walkable and are not now."""
    blocked = blocked_squares(scene, outlines)
    if not blocked:
        return 0
    z = scene["tNavZoneDef"]
    cells = []
    for c in z["arNavCells"]:
        x0, y0, x1, y1 = _box(c)
        mine = {(sx, sy) for sx, sy in blocked
                if x0 - 1e-3 <= sx * SQUARE and (sx + 1) * SQUARE <= x1 + 1e-3
                and y0 - 1e-3 <= sy * SQUARE and (sy + 1) * SQUARE <= y1 + 1e-3}
        if not mine or not c["uFlags"] & WALK:
            cells.append(c)
            continue
        whole = {(sx, sy) for sx in range(round(x0 / SQUARE), round(x1 / SQUARE))
                 for sy in range(round(y0 / SQUARE), round(y1 / SQUARE))}
        for part, part_flags in ((whole - mine, c["uFlags"]), (mine, flags)):
            for rx0, ry0, rx1, ry1 in _rectangles(part):
                cells.append({"tMin": [rx0 * SQUARE, ry0 * SQUARE, c["tMin"][2]],
                              "tMax": [rx1 * SQUARE, ry1 * SQUARE, c["tMax"][2]],
                              "uFlags": part_flags, "uNeighborCount": 0, "uNeighborOffset": 0})
    z["arNavCells"] = cells
    rebuild(scene)
    grid = squares(scene)
    nx = scene["tNavMeshData"]["nSizeX"]
    lost = 0
    for sx, sy in blocked:
        h, f = grid[sy * nx + sx]
        if f & WALK:
            lost += 1
        grid[sy * nx + sx] = (h, flags)
    set_squares(scene, grid)
    m = scene["tNavMeshData"]
    counts = m.get("arNumNodesForDistByLevelArea")
    if counts and counts[0] >= lost:
        counts[0] -= lost
    return lost


def reproducible(scene):
    """Whether rebuild() gives this scene's own neighbours, grid and borders back: true of the
    game's dungeon and most outdoor tiles; a few outdoor edge tiles keep more than their cells
    say, and are left as they are."""
    import copy
    if not scene["tNavZoneDef"]["arNavCells"]:
        return False
    z0 = scene["tNavZoneDef"]
    z = rebuild(copy.deepcopy(scene))["tNavZoneDef"]
    return all(z[k] == z0[k] for k in ("arNavCellNeighbors", "arGridSquares", "arCellLookups",
                                         "arBorderData", "tGridSize"))


def height_at(scene, x, y):
    """The ground's height under (x, y) in the scene's feet: the walkable cell's, else None."""
    for c in scene["tNavZoneDef"]["arNavCells"]:
        x0, y0, x1, y1 = _box(c)
        if x0 <= x <= x1 and y0 <= y <= y1 and c["uFlags"] & WALK:
            return c["tMax"][2]
    return None


def walkable_at(scene, x, y):
    """Whether the cell under (x, y), in the scene's feet, is walkable."""
    for c in scene["tNavZoneDef"]["arNavCells"]:
        x0, y0, x1, y1 = _box(c)
        if x0 <= x < x1 and y0 <= y < y1:
            return bool(c["uFlags"] & WALK)
    return False

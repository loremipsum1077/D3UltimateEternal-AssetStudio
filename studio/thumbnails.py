"""Small previews for the library browser: a texture's picture and an actor's body.

    python3 thumbnails.py LIBRARY SNO [SNO ...]

Each preview is a 128x128 PNG made from the user's own copy and cached in the library
folder's thumbnails/ (outside Git, beside the index), so it is made once. Pure Python and
numpy: the actor preview is the body in its bind pose, drawn from the front, three-quarters on, with flat
shading and each triangle the colour its diffuse map has there; a texture's is its largest
level, shrunk.
"""
import argparse
import math
import struct
import sys
from pathlib import Path

import numpy as np

import animation as ani

SIZE = 128
GROUPS = ("Textures", "Actor", "Appearance", "Monster")
BACKGROUND = (40, 40, 44, 255)


def cache_dir(lib):
    import library_index
    folder = Path(lib.folder) / "thumbnails"
    library_index.outside_git(folder)
    return folder


def shrink(img, size=SIZE):
    """An RGBA picture fitted into size x size (box filter down, nearest up), centred."""
    img = np.asarray(img, np.uint8)
    h, w = img.shape[:2]
    k = max(1, max(h, w) // size)
    if k > 1:
        h2, w2 = h // k * k, w // k * k
        img = img[:h2, :w2].reshape(h2 // k, k, w2 // k, k, 4).mean(axis=(1, 3)).astype(np.uint8)
        h, w = img.shape[:2]
    scale = size / max(h, w)
    nh, nw = max(1, round(h * scale)), max(1, round(w * scale))
    ys = np.minimum((np.arange(nh) / scale).astype(int), h - 1)
    xs = np.minimum((np.arange(nw) / scale).astype(int), w - 1)
    img = img[ys][:, xs]
    out = np.zeros((size, size, 4), np.uint8)
    out[...] = BACKGROUND
    y0, x0 = (size - nh) // 2, (size - nw) // 2
    alpha = img[..., 3:4].astype(np.float32) / 255
    out[y0:y0 + nh, x0:x0 + nw, :3] = (img[..., :3] * alpha + out[y0:y0 + nh, x0:x0 + nw, :3] * (1 - alpha)).astype(np.uint8)
    return out


def render(meshes, size=SIZE, yaw=math.radians(125), pitch=math.radians(12)):
    """meshes: [(positions (n, 3), triangles (m, 3), colours (m, 3) or None)] in game space
    (z up). A size x size RGBA picture: orthographic, z-buffered, flat shaded."""
    out = np.zeros((size, size, 4), np.uint8)
    out[...] = BACKGROUND
    if not meshes:
        return out
    cy, sy, cp, sp = math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch)
    # Game space: x right, y forward (away), z up. View: turn about z, tip about x.
    turn = np.array([[cy, -sy, 0], [sy, cy, 0], [0, 0, 1]])
    tip = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]])
    view = tip @ turn
    allp = np.concatenate([np.asarray(m[0], np.float64) for m in meshes]) @ view.T
    lo, hi = allp.min(axis=0), allp.max(axis=0)
    span = max(hi[0] - lo[0], hi[2] - lo[2]) or 1.0
    scale = (size - 8) / span
    centre = (lo + hi) / 2
    depth = np.full((size, size), np.inf)
    light = np.array([-0.4, -0.7, 0.6])
    light /= np.linalg.norm(light)
    for positions, triangles, colours in meshes:
        p = np.asarray(positions, np.float64) @ view.T
        sx = (p[:, 0] - centre[0]) * scale + size / 2
        sy_ = size / 2 - (p[:, 2] - centre[2]) * scale
        dz = p[:, 1]
        tri = np.asarray(triangles, np.int64)
        a, b, c = p[tri[:, 0]], p[tri[:, 1]], p[tri[:, 2]]
        n = np.cross(b - a, c - a)
        length = np.linalg.norm(n, axis=1)
        n = n / np.where(length > 0, length, 1)[:, None]
        shade = 0.35 + 0.65 * np.abs(n @ light)
        base = np.asarray(colours, np.float64) if colours is not None else np.full((len(tri), 3), 190.0)
        rgb = np.clip(base * shade[:, None], 0, 255).astype(np.uint8)
        for t in np.argsort(-dz[tri].mean(axis=1)):       # far first; the z-buffer settles ties
            i0, i1, i2 = tri[t]
            xs, ys = sx[[i0, i1, i2]], sy_[[i0, i1, i2]]
            x0, x1 = max(int(xs.min()), 0), min(int(math.ceil(xs.max())), size - 1)
            y0, y1 = max(int(ys.min()), 0), min(int(math.ceil(ys.max())), size - 1)
            if x0 > x1 or y0 > y1:
                continue
            gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
            d = (ys[1] - ys[2]) * (xs[0] - xs[2]) + (xs[2] - xs[1]) * (ys[0] - ys[2])
            if abs(d) < 1e-9:
                continue
            w0 = ((ys[1] - ys[2]) * (gx - xs[2]) + (xs[2] - xs[1]) * (gy - ys[2])) / d
            w1 = ((ys[2] - ys[0]) * (gx - xs[2]) + (xs[0] - xs[2]) * (gy - ys[2])) / d
            w2 = 1 - w0 - w1
            inside = (w0 >= 0) & (w1 >= 0) & (w2 >= 0)
            z = w0 * dz[i0] + w1 * dz[i1] + w2 * dz[i2]
            region = depth[y0:y1 + 1, x0:x1 + 1]
            hit = inside & (z < region)
            region[hit] = z[hit]
            out[y0:y1 + 1, x0:x1 + 1][hit] = (*rgb[t], 255)
    return out


def _diffuse(source, app, sub, look=0):
    """The subobject's diffuse map as an RGBA array, or None."""
    import materials
    import texture_png
    try:
        p = ani.HEADER + ani.uint(app, ani.HEADER + 0x64) + 0xf0 * sub
        _, maps = materials.material(app, ani.uint(app, p + 0x64), look, source)
        sno = maps.get(1)
        if sno is None:
            return None
        img, _ = texture_png.image(source._read(sno, "Textures"), source.lib.platform)
        return img
    except (ValueError, KeyError, struct.error, texture_png.TextureError):
        return None


def actor_meshes(source, app):
    """[(positions, triangles, colours)] of an Appearance's high-detail subobjects."""
    from export_glb import appearance
    count = ani.uint(app, ani.HEADER + 0x60)
    out = []
    for sub in range(min(count, 64)):
        try:
            *_, primitives = appearance(app, sub)
        except (ValueError, struct.error):
            continue
        tex = _diffuse(source, app, sub)
        for xyz, _j, _w, indices, _n, uv0, _uv1 in primitives:
            tri = np.asarray(indices, np.int64).reshape(-1, 3)
            colours = None
            if tex is not None:
                uv = np.asarray(uv0, np.float64)[tri].mean(axis=1) % 1.0
                h, w = tex.shape[:2]
                colours = tex[(uv[:, 1] * h).astype(int) % h, (uv[:, 0] * w).astype(int) % w, :3]
            out.append((xyz, tri, colours))
    return out


def make(lib, sno, types=None):
    """The preview PNG bytes of a Textures, Appearance, Actor or Monster file."""
    import texture_png
    from export_actor import LibrarySource
    entry = lib.find(sno)
    group = entry["group_name"]
    source = LibrarySource(lib, types)
    if group == "Textures":
        img, _ = texture_png.image(lib.read(entry), lib.platform)
        if img.ndim == 2:
            img = np.repeat(img[..., None], 4, axis=2)
        return texture_png.png(shrink(img))
    if group == "Monster":
        import library_index  # noqa: F401
        from wizard import browse
        actor = browse.related(lib, sno, "Actor")
        if actor is None:
            raise ValueError("the monster names no actor")
        return make(lib, actor, types)
    if group == "Actor":
        from wizard import browse
        app_sno = browse.related(lib, sno, "Appearance")
        if app_sno is None:
            raise ValueError("the actor has no body")
    elif group == "Appearance":
        app_sno = sno
    else:
        raise ValueError(f"no preview for {group} files")
    app = source.appearance(app_sno)
    meshes = actor_meshes(source, app)
    if not meshes:
        raise ValueError("no body this preview can draw")
    return texture_png.png(render(meshes))


def cached(lib, sno, types=None):
    """The cached preview's path, made now if it is not there yet; None if there is none."""
    folder = cache_dir(lib)
    path = folder / f"{lib.platform}-{sno}.png"
    missing = folder / f"{lib.platform}-{sno}.none"
    if path.is_file():
        return path
    if missing.is_file():
        return None
    folder.mkdir(parents=True, exist_ok=True)
    try:
        data = make(lib, sno, types)
    except (ValueError, KeyError, struct.error) as err:
        missing.write_text(str(err) + "\n")
        return None
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return path


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("library")
    p.add_argument("sno", type=int, nargs="+")
    p.add_argument("--types")
    a = p.parse_args(argv)
    import library_index
    lib = library_index.Library(a.library)
    types = a.types or lib.meta.get("types")
    for sno in a.sno:
        print(sno, cached(lib, sno, types) or "no preview")
    return 0


if __name__ == "__main__":
    sys.exit(main())

# SPDX-License-Identifier: GPL-3.0-or-later
"""True scale patterns. Each printed sample retains a barycentric path to its PMX surface."""

from pathlib import Path
from collections import deque
import numpy as np
from PIL import Image, ImageDraw, ImageFilter
import math, io
import shapely
from . import solid as so, paint
from .core import unit, norm, bound, safe_name, save, write, table, digest


def cross2(u, v):
    return u[..., 0] * v[..., 1] - u[..., 1] * v[..., 0]


def edges2(f):
    return np.unique(np.sort(f[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), 1), axis=0)


def calibrate(x, v, e):
    rows = e[:, 0]
    cols = e[:, 1]
    d0 = norm(x[rows] - x[cols])
    d1 = norm(v[rows] - v[cols])
    return (x - x.mean(0)) * float((d0 @ d1) / max(1.0e-15, d0 @ d0))


def local2(t):
    """Triangle frame: (0,0), (l,0), (s,h), retaining intrinsic edge lengths."""
    a = t[:, 1] - t[:, 0]
    b = t[:, 2] - t[:, 0]
    l = norm(a)
    s = (unit(a) * b).sum(1)
    h = norm(np.cross(unit(a), b))
    if np.any(h < 1e-9) or np.any(l < 1e-9):
        raise ValueError("存在近零面积面")
    return np.stack((l, np.zeros(len(t)), s, h), axis=1).reshape(-1, 2, 2)


def unfold(v, f):
    """Triangle tree initialization. Each newly unfolded triangle is placed on its oriented side."""
    x = np.full((len(v), 2), np.nan)
    e, idx, st, n = so.edges(f)
    if (n > 2).any():
        raise ValueError("有三面共边，请先拆层")
    links = [[] for _ in range(len(f))]
    for k in st[n == 2]:
        i, j = idx[k] // 3, idx[k + 1] // 3
        links[i].append(j)
        links[j].append(i)
    root = int(np.argmax(so.area(v, f)))
    x[f[root]] = np.vstack(([0.0, 0.0], local2(v[f[root : root + 1]])[0]))
    queue = deque([root])
    found = {root}
    while queue:
        i = queue.popleft()
        for next_face in links[i]:
            if next_face in found:
                continue
            found.add(next_face)
            queue.append(next_face)
            face = f[next_face]
            missing = np.flatnonzero(np.isnan(x[face, 0]))
            if not len(missing):
                continue
            if len(missing) > 1:
                raise ValueError("纸样连接丢失")
            k = missing[0]
            ia, ib, ic = np.roll(face, -k - 1)
            d = unit(x[ib] - x[ia])
            r = v[ib] - v[ia]
            w = v[ic] - v[ia]
            delta = d * (unit(r) @ w) + np.array([-d[1], d[0]]) * norm(np.cross(unit(r), w))
            x[ic] = x[ia] + delta
    if not np.isfinite(x).all():
        raise ValueError("请选一个相连面岛，或用自动分片")
    return x


def planar(v, f):
    _, _, vt = np.linalg.svd(v - v.mean(0), full_matrices=False)
    return orient((v - v.mean(0)) @ vt[:2].T, f)


def orient(x, f):
    xy = x[f]
    signed = cross2(xy[:, 1] - xy[:, 0], xy[:, 2] - xy[:, 0])
    if signed.sum() < 0:
        x[:, 1] *= -1
    return x


def relax(x, v, f, iterations=180):
    """Edge metric + signed area barrier, deterministic limited-memory BFGS without external packages."""
    e = edges2(f)
    a, b = e.T
    length = norm(v[a] - v[b])
    goal = so.area(v, f) * 2.0
    high = max(np.percentile(length, 50) * 0.25, 0.0001)
    weights = 1.0 / np.maximum(high, length)
    scale2 = 1.0 / np.sqrt(np.maximum(goal, high * high))
    ia, ib, ic = f.T

    def energy(x):
        delta = x[a] - x[b]
        d = norm(delta)
        err = d - length
        grad = np.zeros_like(x)
        edge_grad = delta * (weights * err / np.maximum(d, 1e-12))[:, None]
        np.add.at(grad, a, edge_grad)
        np.add.at(grad, b, -edge_grad)
        A = x[ib] - x[ia]
        B = x[ic] - x[ia]
        area = cross2(A, B)
        bad = np.minimum(area / goal - 0.37, 0.0)
        pen = (area / goal - 1) * 0.11 + bad * 12.0
        g = pen * scale2
        g1 = np.column_stack((B[:, 1], -B[:, 0])) * g[:, None]
        g2 = np.column_stack((-A[:, 1], A[:, 0])) * g[:, None]
        np.add.at(grad, ib, g1)
        np.add.at(grad, ic, g2)
        np.add.at(grad, ia, -g1 - g2)
        value = 0.5 * float(
            (err**2 * weights).sum() + (((area / goal - 1) ** 2 * 0.11 + 12 * bad**2) * goal * scale2).sum()
        )
        return value, grad

    y = x.copy()
    value, g = energy(y)
    prior = []
    if value < 1e-12:
        return y
    for it in range(iterations):
        work = g.copy()
        al = []
        for dx, dg, rho in reversed(prior):
            beta = float((dx * work).sum() * rho)
            al.append(beta)
            work -= beta * dg
        if prior:
            work *= (
                1.0 / max(1.0e-15, rho * (dg * dg).sum())
                if len(prior) == 1
                else (float((prior[-1][0] * prior[-1][1]).sum()) / max(1.0e-15, float((prior[-1][1] ** 2).sum())))
            )
        else:
            work *= 0.16 * high
        for (dx, dg, rho), coef in zip(prior, reversed(al)):
            work += dx * (coef - rho * float((dg * work).sum()))
        step = 1.0
        m = float((g * work).sum())
        if m < 1.0e-16:
            break
        for _ in range(24):
            y0 = y - step * work
            en, grad = energy(y0)
            if en <= value - 1.0e-4 * step * m:
                break
            step *= 0.5
        if en >= value:
            break
        dx = y0 - y
        dg = grad - g
        t = float((dx * dg).sum())
        if t > 1.0e-16:
            prior = (prior + [(dx, dg, 1.0 / t)])[-9:]
        change = value - en
        y, value, g = y0, en, grad
        if change < 1.0e-13 or norm(grad).max() < 1.0e-8:
            break
    return y


def metric(v, f, flat):
    t = flat[f]
    origin = local2(v[f])
    real = t[:, 1:] - t[:, :1]
    mapping = np.linalg.solve(origin, real)
    sv = np.linalg.svd(mapping, compute_uv=False)
    strain = np.abs(sv - 1.0).max(1)
    flipped = np.linalg.det(mapping) <= 1e-9
    areas = so.area(v, f)
    sorted_idx = np.argsort(strain)
    cs = np.cumsum(areas[sorted_idx])
    p95 = strain[sorted_idx[int(np.searchsorted(cs, cs[-1] * 0.95))]]
    return dict(
        max_pct=float(strain.max() * 100),
        p95_pct=float(p95 * 100),
        rms_pct=float(np.sqrt(np.average(strain**2, weights=areas)) * 100),
        flipped=int(flipped.sum()),
        area_mm2=float(areas.sum()),
    ), strain


def spin(x):
    # Minimum-area orientation, long side placed vertically.
    poly = shapely.minimum_rotated_rectangle(shapely.MultiPoint(x))
    if poly.geom_type != "Polygon":
        raise ValueError("展开区域退化")
    q = np.array(poly.exterior.coords)
    e = np.diff(q, axis=0)
    up = unit(e[norm(e).argmax()])
    if up[1] < 0:
        up = -up
    out = x @ np.column_stack(([up[1], -up[0]], up))
    return out - out.min(0)


def flatten(d, kind="RELAX", tol=0.003, limit=4.0):
    """One connected sheet. The PMX UV image is sampled only after the physical sheet is solved."""
    if not len(d["f"]):
        raise ValueError("纸样为空")
    if "carrier_xy" in d:
        tol = min(tol, 1.0e-7)
    v, f, fi, ori = so.weld(d["v"], d["f"], tol)
    if len(f) != len(d["f"]):
        raise ValueError("选区存在重复或退化面，请先单层修复")
    if len(v) > 26000:
        raise ValueError("纸样太大，请按材质选一个局部")
    uv = d["uv"][fi].copy() if d.get("uv") is not None else None
    raw = dict(v=v, f=f, ids=d["ids"][fi], uv=uv, mats=d["mats"], poly=d["poly"][fi])
    if kind == "UV":
        if uv is None:
            raise ValueError("没有 UV，请改用按形状展开")
        # Split UV seams and preserve aspect ratio when the atlas is rectangular.
        q = uv.reshape(-1, 2)
        scale = [1, 1]
        mid = raw["ids"][0]
        if len(d["mats"]) > mid:
            im = paint.image_of(d["mats"][mid])
            if im:
                scale = list(im.size)
        _, order, flatf = np.unique(
            np.column_stack((f.ravel(), np.round(q, 7))), axis=0, return_index=True, return_inverse=True
        )
        orig = f.ravel()[order]
        flatf = flatf.reshape(-1, 3)
        v = v[orig]
        f = flatf
        raw.update(v=v, f=f)
        x = orient(calibrate(q[order] * scale, v, edges2(f)), f)
    elif kind == "PLANE":
        x = planar(v, f)
    elif kind == "RELAX" and "carrier_xy" in d:
        x = d["carrier_xy"][ori]
    else:
        candidates = []
        for fn in (unfold, planar):
            try:
                initial = fn(v, f)
                quality, _ = metric(v, f, initial)
                candidates.append((quality["flipped"], quality["rms_pct"], initial))
            except (ValueError, np.linalg.LinAlgError):
                pass
        if not candidates:
            raise ValueError("无法展开，请沿折线拆开局部")
        seed = min(candidates, key=lambda r: (r[0], r[1]))[-1]
        x = relax(seed, v, f)
    x = spin(x)
    raw["xy"] = x
    stats, strain = metric(v, f, x)
    domain = shapely.polygons(x[f])
    poly = shapely.union_all(domain)
    actual_area = float(poly.area)
    sumarea = float(shapely.area(domain).sum())
    q = max(0.0, sumarea - actual_area)
    parts = sum(p.geom_type == "Polygon" for p in shapely.get_parts(poly))
    stats.update(
        kind=kind,
        width_mm=float(x[:, 0].max()),
        height_mm=float(x[:, 1].max()),
        flat_mm2=actual_area,
        overlap_mm2=q,
        regions=parts,
        threshold=limit,
    )
    stats["ok"] = bool(
        stats["flipped"] == 0 and q < max(1.0e-7, actual_area * 1.0e-6) and parts == 1 and stats["max_pct"] <= limit
    )
    raw.update(region=poly, stats=stats, strain=strain)
    return raw


def auto(d, limit=4.0, tol=0.003, max_pieces=24, method="RELAX"):
    """Split disconnected islands and overstrained patches; preserve each source triangle exactly once."""
    from .studio import compact

    if len(d["f"]) > 12000:
        raise ValueError("先选衣片的纹样局部")
    if "carrier_xy" in d:
        tol = min(tol, 1.0e-7)
    original = so.parts(d["v"], d["f"], tol)
    if sum(map(len, original)) != len(d["f"]):
        raise ValueError("有重复面，请先分层")
    queue = deque([compact(d, p) for p in original])
    out = []
    while queue:
        if len(queue) + len(out) > max_pieces:
            raise ValueError(f"展开超过 {max_pieces} 片，请缩小区域或适当放宽容差")
        val = queue.popleft()
        if len(val["f"]) <= 4000:
            try:
                a = flatten(val, method, tol, limit)
                if a["stats"]["ok"]:
                    out.append(a)
                    continue
            except Exception as err:
                if len(val["f"]) < 2:
                    raise ValueError("局部退化，需手动划分") from err
        if len(val["f"]) < 2:
            raise ValueError("该面无法按给定方法展开")
        centers = val["v"][val["f"]].mean(1)
        _, _, r = np.linalg.svd(centers - centers.mean(0), full_matrices=False)
        proj = np.argsort(centers @ r[0], kind="stable")
        for rows in np.array_split(proj, 2):
            child = compact(val, rows)
            for island in so.parts(child["v"], child["f"], tol):
                queue.append(compact(child, island))
    if sum(len(q["f"]) for q in out) != len(d["f"]):
        raise ValueError("三角面追溯失败")
    return out


def pixels(a, dpi=600, bleed=0.22, stencil=None, target=None):
    """Barycentric raster on a millimetre grid. Top-left image origin only at the I/O boundary."""
    bound(dpi, 72, 2400, "DPI")
    bound(bleed, 0, 3, "出血")
    pitch = 25.4 / dpi
    high = a["xy"].max(0)
    margin = math.ceil(bleed / pitch) + 2
    w, h = np.ceil(high / pitch).astype(int) + margin * 2
    if w * h > 27000000 or max(w, h) > 31000:
        raise ValueError("纸样过大，请降低 DPI 或拆成小片")
    # Top-left coordinates in mm.
    start = np.array([-margin * pitch, (h - margin) * pitch])
    xy = (a["xy"] - start) / [pitch, -pitch]
    sheet = np.zeros((h, w, 4), "u1")
    owner = np.full((h, w), -1, "i")
    uv = a["uv"]
    ids = a["ids"]
    for mi in np.unique(ids):
        m = a["mats"][mi] if mi < len(a["mats"]) else None
        tex = paint.bitmap(m) if stencil is None else stencil
        if tex is None or uv is None:
            if target == "mask":
                raise ValueError("需要原贴图和有效的 UV")
            color = np.rint(np.r_[paint.color_slot(m), 1.0] * 255).astype("u1")
        for j in np.flatnonzero(ids == mi):
            pt = xy[a["f"][j]]
            x0, y0 = np.maximum(np.floor(pt.min(0)).astype(int), 0)
            x1, y1 = np.minimum(np.ceil(pt.max(0)).astype(int), [w, h])
            if x0 >= x1 or y0 >= y1:
                continue
            inv = np.linalg.inv(pt[1:] - pt[:1])
            for top in range(y0, y1, max(1, 500000 // (x1 - x0))):
                bottom = min(y1, top + max(1, 500000 // (x1 - x0)))
                py, px = np.mgrid[top:bottom, x0:x1]
                ab = (np.stack((px + 0.5, py + 0.5), axis=-1) - pt[0]) @ inv
                inside = (ab.min(2) >= -1.0e-7) & (ab.sum(2) <= 1.0000001)
                if not np.any(inside):
                    continue
                x, y = px[inside], py[inside]
                owner[y, x] = j
                if tex is not None and uv is not None:
                    coords = uv[j]
                    q = coords[0] + ab[inside] @ (coords[1:] - coords[0])
                    c = paint.sample(tex, q)
                    sheet[y, x] = np.rint(c * 255).astype("u1")
                else:
                    sheet[y, x] = color
    if not (owner >= 0).any():
        raise ValueError("没有可印像素，提高分辨率或放大图案")
    art = Image.fromarray(sheet)
    orig = art.copy()
    valid = owner >= 0
    if bleed > 0:
        # Extend the closest coloured boundary into empty exterior without filling intentional alpha holes.
        radius = round(bleed / pitch)
        import collections

        for _ in range(radius):
            b = valid.copy()
            src = sheet.copy()
            for k in (0, 1):
                for i in (-1, 1):
                    ii = ~valid & np.roll(b, i, k)
                    sheet[ii] = np.roll(src, i, k)[ii]
                    valid |= ii
        art = Image.fromarray(sheet)
    # Choke the white backing relative to the printed colour, to avoid a white fringe.
    alpha = orig.getchannel("A")
    choke = min(max(0, int(round(0.06 / pitch))), max(0, int(min(w, h) / 30)))
    white = alpha.point(lambda v: 255 if v > 72 else 0)
    if choke:
        white = white.filter(ImageFilter.MinFilter(2 * choke + 1))
    if white.getbbox() is None:
        white = alpha
    return dict(
        art=art,
        original=orig,
        white=white,
        dpi=dpi,
        start=start,
        pitch=pitch,
        owner=owner,
        high=high,
        mm=[float(w * pitch), float(h * pitch)],
        margin=margin,
        bleed=bleed,
    )


def loops(g):
    for region in shapely.get_parts(g):
        if region.geom_type == "Polygon":
            for ring in [region.exterior, *region.interiors]:
                yield np.array(ring.coords)
        elif region.geom_type in ("MultiPolygon", "GeometryCollection"):
            yield from loops(region)


def export_patch(a, where, tag, dpi=600, bleed=0.22, allow=False):
    if not a["stats"]["ok"] and not allow:
        raise ValueError("有伸缩、翻面或重叠，请先重切纸样")
    dest = Path(where)
    dest.mkdir(parents=True, exist_ok=True)
    r = pixels(a, dpi, bleed)
    name = safe_name(tag)
    src = r["original"]
    art = r["art"]
    art.save(dest / (name + "_彩.png"), dpi=(dpi, dpi))
    src.save(dest / (name + "_净.png"), dpi=(dpi, dpi))
    white = Image.new("RGBA", src.size, (0, 0, 0, 0))
    white.putalpha(r["white"])
    white.save(dest / (name + "_白墨.png"), dpi=(dpi, dpi))
    w, h = r["mm"]
    paths = []
    for ring in loops(a["region"]):
        xy = (ring - r["start"]) * [1, -1]
        val = "M" + " L".join("%.5f %.5f" % (x, y) for x, y in xy) + "Z"
        paths.append(f'<path d="{val}"/>')
    write(
        dest / (name + "_裁线.svg"),
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.7f}mm" height="{h:.7f}mm" viewBox="0 0 {w} {h}"><g fill="none" stroke="#a34e68" stroke-width=".075">'
        + "".join(paths)
        + "</g></svg>",
    )
    # XYZ refers to the posed world mesh. This archive is local project data.
    np.savez_compressed(
        dest / (name + "_定位.npz"),
        xyz_mm=a["v"],
        tri=a["f"],
        xy_mm=a["xy"],
        uv=a["uv"] if a["uv"] is not None else np.empty((0, 3, 2)),
        poly=a["poly"],
        mat=a["ids"],
        max_strain=a["strain"],
        pixel_origin=r["start"],
        pitch=r["pitch"],
    )
    save(
        dest / (name + "_检验.json"),
        dict(
            a["stats"],
            name=name,
            dpi=dpi,
            bleed=bleed,
            print_mm=r["mm"],
            file_hash=digest(dest / (name + "_定位.npz")),
            image_sha=digest(dest / (name + "_彩.png")),
            front="+Z",
            ppmm=dpi / 25.4,
        ),
    )
    return r


def bake_guide(a, r, name, offset=0.07):
    """A non-printing, UV-mapped overlay that reprojects the new flattened artwork onto its source."""
    from . import studio as s, ingest
    from .core import unit
    import bpy

    path = Path(r["file"])
    tex = ingest.image(path, str(path.name))
    mat = ingest.texture(
        0, {"name": "试贴 " + name, "tex": path.name, "color": [1.0, 1.0, 1.0, 1.0], "flags": 1}, tex
    )
    f = a["f"]
    v = a["v"]
    n, vn = so.normals(v, f)
    uv = (a["xy"] - r["start"]) / [r["mm"][0], r["mm"][1]] + [0, 1]
    o = s.mesh_object(
        "干贴 · " + name, "DECAL", "65 数字试贴", mats=[mat], v=v + vn * offset, f=f, uv=uv[f], smooth=True
    )
    o["mfw_reference_only"] = True
    o["mfw_offset_mm"] = offset
    return o


def uv_copy(a, name):
    """Copy with an island whose aspect ratio matches real mm. Source UV remains available."""
    from . import studio as s

    obj = s.mesh_object(
        "纸样 · " + name, "PATTERN", "64 纸样", v=a["v"], f=a["f"], mats=a["mats"], ids=a["ids"], uv=a["uv"]
    )
    layer = obj.data.uv_layers.new(name="MFW_实际比例")
    uv = a["xy"][a["f"]] / float(a["xy"].max())
    s.assign(layer.data, "uv", uv)
    # Workbench uses the active UV map for display. The normalized mm map is metadata,
    # never an atlas for the source textures. Leave the original PMX UV as the default.
    obj.data.uv_layers.active_index = 0
    obj.data.uv_layers[0].active_render = True
    v = a["v"][a["f"]]
    normal = np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0]).sum(0)
    if np.linalg.norm(normal) > 1.0e-8:
        obj["mfw_view_normal"] = (normal / np.linalg.norm(normal)).tolist()
    obj["mfw_uv_mm"] = float(a["xy"].max())
    obj["mfw_reference_only"] = True
    obj.shape_key_add(name="曲面")
    flat = obj.shape_key_add(name="等比平铺", from_mix=False)
    s.assign(flat.data, "co", np.column_stack((a["xy"], np.zeros(len(a["xy"])))) / s.mm())
    flat.value = 0.0
    obj.active_shape_key_index = 0
    return obj


def develop(
    o, d, kind="RELAX", auto_cut=False, dpi=600, bleed=0.22, limit=4.0, preview=True, folder=None, label=None
):
    from . import studio as s, page

    s.ensure_print(o)
    dest = Path(folder) if folder else s.step("07 水贴原稿")
    group = auto(d, limit=limit, method=kind) if auto_cut else [flatten(d, kind, limit=limit)]
    save(dest / "展开测量.json", [q["stats"] for q in group])
    if not all(a["stats"]["ok"] for a in group):
        a = next(a for a in group if not a["stats"]["ok"])
        q = a["stats"]
        s.cfg().last = str(dest)
        raise ValueError(
            "最大伸缩 %.2f%%，翻面 %d，覆盖 %.3f mm²。请沿硬折、UV 缝拆面或自动分片"
            % (q["max_pct"], q["flipped"], q["overlap_mm2"])
        )
    items = []
    for i, a in enumerate(group):
        tag = f"{i + 1:02d}_" + safe_name(label or s.cfg().title_part, 35)
        r = export_patch(a, dest / "分片", tag, dpi, bleed)
        r["file"] = dest / "分片" / (tag + "_净.png")
        items.append((tag, a, r))
        if preview:
            obj = bake_guide(a, r, tag)
            s.show(obj, False)
    page.packet(dest, items, s.cfg().credit, s.cfg().copies, s.cfg().mirror)
    s.record("纸样", f"{len(items)} 片 · 最大伸缩 {max(v['stats']['max_pct'] for v in group):.2f}%", [dest])
    return items, dest

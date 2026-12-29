# SPDX-License-Identifier: GPL-3.0-or-later
"""Exact connected components, critical contours, and non-voxel solid operations in mm."""

import math
import numpy as np
import manifold3d as mf
from .core import valid, unit, norm, bound

M = mf.Manifold


def frame(axis, up=None):
    z = unit(axis)
    if norm(z) < 0.99999:
        raise ValueError("方向向量不可为零")
    if up is None:
        up = [1.0, 0, 0] if abs(z[0]) < 0.97 else [0.0, 1, 0]
    y = unit(np.cross(z, up))
    if norm(y) < 0.99:
        return frame(axis)
    return np.array([np.cross(y, z), y, z]).T


def align(obj, point, axis, up=None):
    return obj.transform(np.column_stack((frame(axis, up), point)))


def volume(v, f):
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    return np.sum(np.einsum("ij,ij->i", a, np.cross(b, c)), dtype=np.float64) / 6


def area(v, f):
    return norm(np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])) * 0.5


def check(m, name="实体", allow_empty=False):
    if m.status() != mf.Error.NoError:
        raise ValueError(f"{name} 构造失败 · {m.status().name}")
    if not allow_empty and (m.is_empty() or m.volume() <= 1e-8):
        raise ValueError(name + " 为空或体积反向")
    return m


def extract(m):
    check(m)
    t = m.to_mesh64()
    a = np.array(t.vert_properties[:, :3], float)
    f = np.array(t.tri_verts, np.int32)
    if len(t.merge_from_vert):
        lut = np.arange(len(a))
        lut[t.merge_from_vert] = t.merge_to_vert
        f = lut[f]
        ids, f = np.unique(f.ravel(), return_inverse=True)
        a = a[ids]
        f = f.reshape(-1, 3)
    return a, f


def build(v, f, fix=True, allow_empty=False):
    v = valid(np.array(v, np.float64, order="C"))
    f = np.asarray(f)
    if len(f) == 0 or f.min() < 0 or f.max() >= len(v):
        raise ValueError("空件或坏索引")
    if fix and volume(v, f) < 0:
        f = f[:, ::-1]
    t = mf.Mesh64(v, np.array(f, np.uint64, order="C"))
    out = M(t)
    return check(out, "开放面或非流形网格，请先处理边界", allow_empty)


def batch(objs):
    if not objs:
        raise ValueError("没有可合并的实体")
    return check(M.batch_boolean(list(objs), mf.OpType.Add))


def overlap(a, b):
    lo = np.maximum(a.bounding_box()[:3], b.bounding_box()[:3])
    hi = np.minimum(a.bounding_box()[3:], b.bounding_box()[3:])
    if (hi - lo <= 1.0e-9).any():
        return 0.0
    return float(max(0.0, check(a ^ b, "交体", True).volume()))


def box(size, center=(0.0, 0.0, 0.0)):
    return M.cube(size, True).translate(center)


def cylinder(r, z0, z1, r2=None, n=56):
    if z1 <= z0 or r <= 0:
        raise ValueError("圆柱尺寸无效")
    return M.cylinder(z1 - z0, r, r if r2 is None else r2, n).translate((0, 0, z0))


def spin(rings, n=96):
    # Profile (radius,z) CCW in a meridian, radius may be zero.
    return M.revolve(mf.CrossSection([np.array(rings, float)]), n)


def circle_plate(d, h, kind="BEVEL"):
    bound(d, 6, 600, "底座直径")
    bound(h, 0.45, 90, "底座高度")
    r = d / 2.0
    w = min(h * 0.29, r * 0.13)
    k = min(0.65, h * 0.14, r * 0.075)
    if kind == "BEVEL":
        profile = [
            (0, 0),
            (r - k, 0),
            (r, k),
            (r, h * 0.27),
            (r - k, h * 0.27 + k),
            (r - w * 1.23, h * 0.27 + k),
            (r - w * 1.23, h * 0.56),
            (r - 0.64 * w, h * 0.56),
            (r - 0.64 * w, h - k),
            (r - 0.64 * w - k, h),
            (0, h),
        ]
    else:
        profile = [(0, 0), (r - k, 0), (r, k), (r, h - k), (r - k, h), (0, h)]
    b = check(spin(profile, 128), "底座")
    if kind == "OVAL":
        b = b.scale((1.0, 0.72, 1.0))
    return check(b.translate((0, 0, -h)))


def plug(style, r, h, embed, play=0, extra=0):
    p = r + play
    ch = min(h * 0.15, p * 0.14, 0.34)
    if play > 0:
        m = cylinder(p, -embed, h + extra)
    else:
        m = cylinder(p, -embed, h - ch) + cylinder(p, h - ch, h, p - ch)
    if style == "D":
        flat = 0.60 * r + play
        m = m - box((p * 2, p * 3, (h + extra + embed) * 1.5), (flat + p, 0, (h + extra - embed) / 2))
    return check(m)


def connector(a, b, point, axis, style, d, h, radial, axial, wall=0.42, up=None, allow_inset=False):
    """a is the male side. Connector lives along +axis from the mating surface."""
    if style == "GLUE":
        return a, b
    r = d / 2
    embed = min(h * 0.4, max(0.18, min(1.2, r * 0.45)))
    if radial < 0 or axial < 0 or min(d, h) <= 0:
        raise ValueError("销孔尺寸错误")
    pin = align(plug(style, r, h, embed), point, axis, up)
    cavity = align(plug(style, r, h, 0.06, radial, axial), point, axis, up)
    if not allow_inset:

        def inside(obj, q, reason):
            v = overlap(obj, q)
            if abs(v - q.volume()) > max(0.00015, q.volume() * 0.0006):
                raise ValueError(reason + " · 请将游标移到实体内部、减小销径或改胶接")

        stub = align(cylinder(r + wall, -embed, -0.008), point, axis, up)
        inside(a, stub, "公件承托不足")
        gauge = align(cylinder(r + radial + wall, 0.008, h + axial + wall), point, axis, up)
        inside(b, gauge, "孔周围或底部壁厚不足")
    if overlap(a, pin) < 0.0002 or overlap(b, cavity) < 0.0002:
        raise ValueError("插销或孔没有落在目标实体内")
    a = check(a + pin, "插销")
    b = check(b - cavity, "定位孔")
    if overlap(a, b) > 0.0003:
        raise ValueError("定位销完成后出现干涉")
    return a, b


def split(m, point, axis, style="D", d=3.2, h=3.6, radial=0.2, axial=0.25, wall=0.42, up=None):
    axis = unit(axis)
    if norm(axis) < 0.99:
        raise ValueError("法向不能为零")
    top, bottom = m.split_by_plane(axis, float(np.dot(axis, point)))
    check(top, "切面正侧")
    check(bottom, "切面负侧")
    if abs(m.volume() - top.volume() - bottom.volume()) > 0.0001 * max(m.volume(), 1):
        raise ValueError("切面体积异常")
    return connector(bottom, top, point, axis, style, d, h, radial, axial, wall, up)


def edges(f):
    e = f[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)
    u = np.minimum(e[:, 0], e[:, 1]).astype(np.int64) * (int(f.max()) + 1) + np.maximum(e[:, 0], e[:, 1])
    idx = np.argsort(u, kind="stable")
    start = np.r_[0, np.flatnonzero(np.diff(u[idx])) + 1]
    count = np.diff(np.r_[start, len(u)])
    return e, idx, start, count


def components(n, edges):
    # Parallel union-find using monotone hooking plus path halving.
    p = np.arange(n, dtype=np.int64)
    a, b = np.array(edges, dtype=np.int64).T
    while len(a):
        l = p[a]
        r = p[b]
        mask = l != r
        if not mask.any():
            break
        a = l[mask]
        b = r[mask]
        np.minimum.at(p, np.maximum(a, b), np.minimum(a, b))
        while np.any(p != p[p]):
            p = p[p]
    return p


def face_labels(f):
    e, idx, start, num = edges(f)
    paired = start[num == 2]
    pairs = np.stack((idx[paired] // 3, idx[paired + 1] // 3), 1)
    return components(len(f), pairs)


def mesh_stats(v, f):
    f = np.asarray(f)
    v = np.asarray(v, float)
    e, idx, start, num = edges(f)
    shared = start[num == 2]
    orient = e[idx[shared], 0] == e[idx[shared + 1], 0]
    sizes = area(v, f)
    islands = components(len(f), np.stack((idx[shared] // 3, idx[shared + 1] // 3), 1))
    comps, counts = np.unique(islands, return_counts=True)
    return dict(
        vertices=len(v),
        triangles=len(f),
        mm=np.ptp(v, axis=0).round(5).tolist(),
        min=v.min(0).round(5).tolist(),
        max=v.max(0).round(5).tolist(),
        open_edges=int(np.sum(num == 1)),
        overused_edges=int(np.sum(num > 2)),
        reversed_edges=int(orient.sum()),
        zero_faces=int((sizes < 1e-10).sum()),
        islands=len(comps),
        island_min_faces=int(counts.min()),
        surface_mm2=float(sizes.sum()),
        signed_mm3=float(volume(v, f)),
    )


def topology_ok(stats):
    return (
        not sum(stats[k] for k in ["open_edges", "overused_edges", "reversed_edges", "zero_faces"])
        and stats["signed_mm3"] > 0
    )


def weld(v, f, tol=0.00001):
    """Merge coincident seams only. Return the original face indices; never rebuild by voxels."""
    v = np.asarray(v, float)
    f = np.asarray(f, np.int32)
    if len(f) == 0:
        raise ValueError("没有面")
    if tol > 0:
        rounded = np.rint(v / tol).astype(np.int64)
        _, ids, rev = np.unique(rounded, axis=0, return_index=True, return_inverse=True)
        ids = ids.reshape(-1)
        rev = rev.reshape(-1)
        v = v[ids]
        f = rev[f]
    else:
        ids = np.arange(len(v))
    keep = np.flatnonzero(area(v, f) > 1e-10)
    if not len(keep):
        raise ValueError("只有退化面")
    _, j = np.unique(np.sort(f[keep], axis=1), axis=0, return_index=True)
    keep = keep[np.sort(j)]
    refs, faces = np.unique(f[keep].ravel(), return_inverse=True)
    return v[refs], faces.reshape(-1, 3), keep, ids[refs]


def parts(v, f, tol=0.0001):
    a, b, keep, _ = weld(v, f, tol)
    labels = face_labels(b)
    order = np.argsort(labels, kind="stable")
    group = np.split(order, np.flatnonzero(np.diff(labels[order])) + 1)
    areas = area(a, b)
    return [keep[g] for g in sorted(group, key=lambda x: -areas[x].sum())]


def normals(v, f):
    tri = v[f]
    face = unit(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]))
    sums = np.zeros_like(v, dtype=float)
    # Weighted by corner angle to avoid bias from triangulated planar strips.
    for i in range(3):
        a = unit(tri[:, (i + 1) % 3] - tri[:, i])
        b = unit(tri[:, (i + 2) % 3] - tri[:, i])
        w = np.arccos(np.clip((a * b).sum(1), -1.0, 1.0))
        np.add.at(sums, f[:, i], face * w[:, None])
    vertex = unit(sums)
    if np.any(norm(vertex) < 0.1):
        raise ValueError("邻面方向相反，先修正法线或分离双面图层")
    return face, vertex


def shell(v, f, wall, mode="IN", uv=None, relief=0.0, direction=None):
    """Keep the chosen original skin exactly; add its partner and bridge each boundary once."""
    v = np.array(v, float)
    f = np.array(f, np.int32)
    bound(wall, 0.005, 50, "厚度")
    e, idx, start, num = edges(f)
    border = e[idx[start[num == 1]]]
    shared = start[num == 2]
    if not len(border):
        raise ValueError("该块已闭合。可直接作为实体或先切开，再做穿脱外壳")
    if (num > 2).any():
        raise ValueError("选区包含超过两面共边，请先按层或相连岛拆开")
    if np.any(e[idx[shared], 0] == e[idx[shared + 1], 0]):
        raise ValueError("有反接面，请先统一朝向")
    if len(np.unique(border[:, 0])) != len(border):
        raise ValueError("边界环在顶点交叉，请先切开分叉")
    fn, vn = normals(v, f)
    dot = (fn[:, None, :] * vn[f]).sum(-1)
    lo = np.ones(len(v))
    np.minimum.at(lo, f.ravel(), dot.ravel())
    # At a sharp corner, compensate thickness using the dihedral bisector.
    delta = vn / np.clip(lo, 0.72, 1)[:, None]
    if direction is not None:
        direction = np.array(unit(direction))
        dot = fn @ direction
        if dot.mean() < 0:
            direction = -direction
            dot = -dot
        if dot.min() < 0.04:
            raise ValueError("沿该方向有叠面，请先按折角分片或调整方向")
        delta = np.broadcast_to(direction, (len(v), 3))
    offset = {"IN": 0.0, "CENTER": 0.5, "OUT": 1.0}[mode]
    outer = v + (offset * wall + relief) * delta
    inner = v + ((offset - 1) * wall + relief) * delta
    n = len(v)
    i, j = border.T
    rim = np.stack((np.stack((j, i, i + n), 1), np.stack((j, i + n, j + n), 1)), axis=1).reshape(-1, 3)
    coords = np.vstack((outer, inner))
    faces = np.vstack((f, (f + n)[:, ::-1], rim))
    result = dict(v=coords, f=faces)
    if uv is not None:
        buv = uv.reshape(-1, 2)[idx[start[num == 1]]]
        next_corner = idx[start[num == 1]]
        buv2 = uv.reshape(-1, 2)[(next_corner // 3) * 3 + (next_corner + 1) % 3]
        sideuv = np.stack((buv2, buv, buv, buv2, buv, buv2), axis=1).reshape(-1, 3, 2)
        result["uv"] = np.vstack((uv, uv[:, ::-1], sideuv))
    result.update(top_count=len(f), rim_source=idx[start[num == 1]] // 3, outer_count=n)
    return result


def rims(f):
    """Ordered, oriented free boundaries. Ambiguous T junctions are deliberately rejected."""
    e, idx, start, cnt = edges(f)
    boundary = e[idx[start[cnt == 1]]]
    if (cnt > 2).any():
        raise ValueError("存在多重边，先分层")
    nxt = {int(a): int(b) for a, b in boundary}
    if len(nxt) != len(boundary) or set(nxt.values()) != set(nxt.keys()):
        raise ValueError("边界有分叉或面朝向不一致")
    out = []
    while nxt:
        first = next(iter(nxt))
        chain = [first]
        cur = nxt.pop(first)
        while cur != first:
            chain.append(cur)
            cur = nxt.pop(cur)
        out.append(np.array(chain, np.int32))
    return sorted(out, key=len, reverse=True)


def plane_basis(p):
    v = np.array(p, float)
    center = v.mean(0)
    _, s, vt = np.linalg.svd(v - center, full_matrices=False)
    if s[1] < 1e-8:
        raise ValueError("轮廓退化为一条线")
    normal = vt[2]
    signed = np.cross(v - center, np.roll(v, -1, axis=0) - center).sum(0)
    if np.dot(normal, signed) < 0:
        normal = -normal
    return center, frame(normal, vt[0])


def capped(v, f, boundaries=None):
    v = np.asarray(v)
    f = np.asarray(f)
    add = [f]
    for ring in boundaries if boundaries is not None else rims(f):
        path = v[ring]
        center, R = plane_basis(path)
        flat = (path - center) @ R[:, :2]
        from shapely.geometry import Polygon

        tris = mf.triangulate([flat], epsilon=1.0e-9) if Polygon(flat).is_valid else None
        if tris is None or len(tris) != len(ring) - 2:
            # A non-planar cuff: use a ruled fan only when direct triangulation cannot retain the rim.
            q = len(v)
            v = np.vstack((v, center))
            add.append(np.column_stack((np.roll(ring, -1), ring, np.full(len(ring), q))))
        else:
            add.append(ring[np.array(tris, dtype=int)[:, ::-1]])
    fs = np.vstack(add)
    if volume(v, fs) < 0:
        fs = fs[:, ::-1]
    return v, fs


def ridge_groups(v, f, angle=45):
    fn, _ = normals(v, f)
    e, idx, start, cnt = edges(f)
    st = start[cnt == 2]
    pairs = np.stack((idx[st] // 3, idx[st + 1] // 3), 1)
    ok = (fn[pairs[:, 0]] * fn[pairs[:, 1]]).sum(-1) > math.cos(math.radians(angle))
    lab = components(len(f), pairs[ok])
    order = np.argsort(lab)
    groups = np.split(order, np.flatnonzero(np.diff(lab[order])) + 1)
    w = area(v, f)
    return sorted(groups, key=lambda g: -w[g].sum())


def loft(rr, closed=True):
    """Quads between smooth sections. Only end rings are capped."""
    rr = np.asarray(rr, float)
    nr, n, _ = rr.shape
    a = np.arange(n * (nr - 1)).reshape(-1, n).ravel()
    b = np.roll(a.reshape(-1, n), -1, axis=1).ravel()
    fs = np.vstack((np.column_stack((a, b, b + n)), np.column_stack((b + n, a + n, a))))
    if closed:
        return capped(rr.reshape(-1, 3), fs)
    return rr.reshape(-1, 3), fs


def ellipse_body(rows, steps=6, count=64):
    """Rows in increasing Z order. Interpolate the control contours, not cuts in clothing."""
    a = valid(np.array(rows, float))
    if (
        a.ndim != 2
        or len(a) < 2
        or a.shape[1] not in (5, 6)
        or (np.diff(a[:, 0]) <= 0).any()
        or (a[:, 3:5] <= 0).any()
    ):
        raise ValueError("截面行按 Z 递增，每行用 Z、中心 X、中心 Y、横半径、纵半径、可选旋转度数")
    if len(a) * steps * count > 800000:
        raise ValueError("截面细分过多")
    z = a[:, 0]
    q = a[:, 1:]
    slope = np.diff(q, axis=0) / np.diff(z)[:, None]
    derivative = np.vstack((slope[0], (slope[1:] + slope[:-1]) * 0.5, slope[-1]))
    same = slope[:-1] * slope[1:] > 0
    derivative[1:-1] = np.where(
        same,
        np.sign(slope[:-1])
        * np.minimum(np.abs(derivative[1:-1]), 2 * np.minimum(np.abs(slope[1:]), np.abs(slope[:-1]))),
        0.0,
    )
    rings = []
    angle = np.arange(count) * (2 * math.pi / count)
    circ = np.stack((np.cos(angle), np.sin(angle)), 1)
    for i in range(len(z) - 1):
        dz = z[i + 1] - z[i]
        for u in np.linspace(0, 1, steps + 1)[: None if i == len(z) - 2 else -1]:
            vals = q[i] * (1 - 3 * u * u + 2 * u**3) + q[i + 1] * (3 * u * u - 2 * u**3)
            vals += dz * (derivative[i] * u * (1 - u) ** 2 + derivative[i + 1] * u * u * (u - 1))
            t = math.radians(vals[4]) if len(vals) == 5 else 0.0
            xy = (circ * vals[2:4]) @ np.array([[math.cos(t), math.sin(t)], [-math.sin(t), math.cos(t)]]) + vals[:2]
            rings.append(np.column_stack((xy, np.full(count, z[i] + u * dz))))
    return loft(rings)


def section_body(m, axis=(0, 0, 1), play=1.0, rows=24, circular=64):
    """Reconstruct an independent smooth skin core from a *single* enclosed layer.
    The default profile is the largest contiguous cross-section. No garment details get subtracted.
    """
    from shapely.geometry import Polygon

    R = frame(axis)
    local = m.transform(np.column_stack((R.T, np.zeros(3))))
    if len([t for t in local.decompose() if t.volume() > 0]) > 1:
        raise ValueError("请选择一块独立的躯干或腿部体积")
    low, high = local.bounding_box()[2::3]
    z0 = low + max(0.08, 0.5 * play)
    z1 = high - max(0.08, 0.5 * play)
    if z1 <= z0:
        raise ValueError("截面高度不足")
    rings = []
    sizes = []
    rows = int(bound(rows, 4, 240, "环数"))
    for z in np.linspace(z0, z1, rows):
        contours = local.slice(float(z)).to_polygons()
        polys = [Polygon(q) for q in contours if len(q) >= 3]
        if not polys:
            continue
        p = max(polys, key=lambda g: g.area)
        inner = p.buffer(-play, quad_segs=6)
        if inner.is_empty:
            continue
        if hasattr(inner, "geoms"):
            inner = max(inner.geoms, key=lambda g: g.area)
        # Start each ring near +X; orient and align using the previous ring to prevent twists.
        coords = np.array(
            [inner.exterior.interpolate(i / circular, normalized=True).coords[0] for i in range(circular)]
        )
        if not inner.exterior.is_ccw:
            coords = coords[::-1].copy()
        if rings:
            ref = rings[-1][:, :2]
            k = np.argmin([np.sum((np.roll(coords, i, axis=0) - ref) ** 2) for i in range(circular)])
        else:
            k = -int(np.argmax(coords[:, 0]))
        coords = np.roll(coords, k, axis=0)
        rings.append(np.column_stack((coords, np.full(circular, z))))
        sizes.append([z, *coords.mean(0), *(np.ptp(coords, axis=0) * 0.5)])
    if len(rings) < 3:
        raise ValueError("截面不足，检查内缩量和切面方向")
    rings = np.array(rings)
    for _ in range(3):
        rings[:, :, :2] = 0.4 * rings[:, :, :2] + 0.3 * (
            np.roll(rings, 1, 1)[:, :, :2] + np.roll(rings, -1, 1)[:, :, :2]
        )
        rings[1:-1, :, :2] = 0.6 * rings[1:-1, :, :2] + 0.2 * (rings[2:, :, :2] + rings[:-2, :, :2])
    v, f = loft(rings)
    return v @ R.T, f, sizes


def guided_parting(layer, path, axis=(1.0, 0.0, 0.0), up=(0.0, 0.0, 1.0), kerf=0.0):
    """Cut a clamshell at a smoothly moving silhouette center. Inclined seams follow the limb."""
    co = unit(np.asarray(axis, float))
    z = unit(np.asarray(up, float))
    co = unit(co - z * co.dot(z))
    if norm(co) < 0.99:
        raise ValueError("开合方向需与身高轴垂直")
    basis = frame(z, co)
    points = valid(np.asarray(path, float)) @ basis
    points = points[np.argsort(points[:, 2])]
    centers = points[:, 0].copy()
    for _ in range(3):
        centers[1:-1] = 0.5 * centers[1:-1] + 0.25 * (centers[:-2] + centers[2:])
    slab = layer.transform(np.column_stack((basis.T, np.zeros(3))))
    x0, y0, z0, x1, y1, z1 = slab.bounding_box()
    z0 -= 2.0
    z1 += 2.0
    x0 -= 2.0
    x1 += 2.0
    y0 -= 2.0
    y1 += 2.0
    zrs = np.r_[z0, points[:, 2], z1]
    edge = np.r_[centers[0], centers, centers[-1]]

    def mask(offset):
        # x,z profile extruded along -Y.
        shape = np.vstack(([x0, z0], np.column_stack((edge + offset, zrs)), [x0, z1]))
        solid = M.extrude(mf.CrossSection([shape]), y1 - y0).rotate((90.0, 0.0, 0.0)).translate((0.0, y1, 0.0))
        return solid.transform(np.column_stack((basis, np.zeros(3))))

    a = check(layer ^ mask(-kerf * 0.5), "里侧半壳")
    b = check(layer - mask(kerf * 0.5), "外侧半壳")
    return a, b


def pad(m, direction, amount=0.62, centered=True):
    """Straight sweep of one closed, directionally monotone thin piece, retaining both detailed sides.
    Only the silhouette gets side quads. Concavities must pass a separate intersection test."""
    d = unit(direction)
    if norm(d) < 0.99 or not 0.001 <= amount <= 20:
        raise ValueError("请指定厚度和方向")
    v, f = extract(m)
    n, _ = normals(v, f)
    forward = n @ d >= 0.0
    ed, idx, start, count = edges(f)
    if np.any(count != 2):
        raise ValueError("仅适用于已封闭的薄件")
    a = idx[start]
    b = idx[start + 1]
    rim_a = forward[a // 3]
    rim_b = forward[b // 3]
    edge = ed[np.where(rim_a, a, b)[rim_a != rim_b]]
    if not len(edge):
        raise ValueError("未找到侧壁边界")
    fl = f + forward[:, None] * len(v)
    i, j = edge.T
    side = np.vstack((np.column_stack((i, j, j + len(v))), np.column_stack((i, j + len(v), i + len(v)))))
    pts = np.vstack((v, v + d * amount)) - d * (amount * 0.5 if centered else 0.0)
    ids, tri = np.unique(np.vstack((fl, side)).ravel(), return_inverse=True)
    return build(pts[ids], tri.reshape(-1, 3))

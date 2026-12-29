# SPDX-License-Identifier: GPL-3.0-or-later
"""Digital inspection. All distances in mm. Sampling is not a printer guarantee."""

from itertools import combinations
from pathlib import Path
import numpy as np
from mathutils.bvhtree import BVHTree
from mathutils import Vector
from . import solid as so
from .core import unit, valid, bound, norm, save, table


def bvh(v, f):
    return BVHTree.FromPolygons(np.asarray(v).tolist(), np.asarray(f).tolist(), all_triangles=True, epsilon=0.0)


def intersections(v, f, tree=None, max_count=500000):
    # Blender's triangle BVH returns face pairs, including adjacent topology in some versions.
    tree = tree or bvh(v, f)
    pairs = tree.overlap(tree)
    if len(pairs) > max_count * 8:
        raise ValueError("自交候选过多，请先分块或分层")
    if not pairs:
        return np.empty((0, 2), np.int32)
    a = np.array(pairs, dtype=np.int32)
    a = a[a[:, 0] < a[:, 1]]
    valid = ~(f[a[:, 0], :, None] == f[a[:, 1], None, :]).any(axis=(1, 2))
    return a[valid]


# Avoid dropping a narrow seam when a thin sheet contains many small colour facets.
# Caps apply per object. This is one inward ray per face centroid, not a thickness proof.
CENTROID_BUDGET = 100000


def walls(v, f, limit=0.8, n=5000, tree=None, classify=None):
    n = max(int(n), CENTROID_BUDGET) if n else 0
    tree = tree or bvh(v, f)
    tr = v[f]
    fn = unit(np.cross(tr[:, 1] - tr[:, 0], tr[:, 2] - tr[:, 0]))
    areas = so.area(v, f)
    if len(f) > n:
        # Stratify half the rays by face index and half by cumulative area.
        u = np.cumsum(areas)
        ids = np.unique(
            np.r_[
                np.linspace(0, len(f) - 1, n // 2, dtype=int),
                np.searchsorted(u, np.linspace(0, u[-1], n - n // 2, endpoint=False)),
            ]
        )
    else:
        ids = np.arange(len(f))
    points = tr[ids].mean(axis=1)
    normals = fn[ids]
    dist = np.empty(len(ids), float)
    dist.fill(np.nan)
    targets = np.full(len(ids), -1, int)
    eps = min(0.00075, max(0.00005, float(np.ptp(v, axis=0).max()) * 0.0000025))
    for k, (o, d) in enumerate(zip(points, -normals)):
        p, no, tid, dd = tree.ray_cast(Vector(o + d * eps), Vector(d))
        if tid is None or tid < 0 or tid == ids[k]:
            continue
        # Reject grazing and same-facing hits.
        if np.dot(fn[tid], d) < 0.32:
            continue
        dist[k] = dd + eps
        targets[k] = tid
    ok = np.isfinite(dist)
    thin = ok & (dist < limit - 0.0004)
    # Keep sharp trim/chamfer rays visible. A ray hitting a transverse surface at
    # a bevel or the very end of an open cut is distinct from a broad thin wall.
    face_dot = np.ones(len(ids))
    face_dot[ok] = -np.sum(fn[targets[ok]] * normals[ok], axis=1)
    projected = areas[ids]
    opposed = thin & (face_dot > 0.86)
    rim = thin & ~opposed
    if classify is not None:
        classify[ids[opposed]] = 1
        classify[ids[rim]] = 2
    q = np.percentile(dist[ok], [0, 1, 5, 50, 95]).round(5).tolist() if np.any(ok) else []
    i = np.argsort(dist[thin])
    thin_ids = ids[thin][i]
    return (
        dict(
            limit_mm=limit,
            rays=len(ids),
            all_centroids=len(ids) == len(f),
            missed=int((~ok).sum()),
            opposing=int(np.sum(ok)),
            thin=int(np.sum(thin)),
            thin_opposite=int(opposed.sum()),
            sharp_edge=int(rim.sum()),
            near_parallel_mm=points[opposed][:8].round(3).tolist(),
            sample_face_fraction=round(float(projected[opposed].sum() / max(1.0e-9, projected.sum())), 6),
            quantile_mm=q,
            near_mm=points[thin][i][:20].round(3).tolist(),
            note=("逐面质心法向检查。" if len(ids) == len(f) else "按面序和面积分层抽查。")
            + "分位依次为最小、1%、5%、中位及 95%。不覆盖全部角缝，射线长不代表整件壁厚。",
        ),
        thin_ids,
        dist[thin][i],
    )


def verify(v, f, limit=0.8, samples=6000, exact=True):
    v = valid(np.asarray(v, float))
    f = np.asarray(f, "i")
    report = so.mesh_stats(v, f)
    suspects = np.array([], int)
    thin = np.array([], int)
    report["closed"] = so.topology_ok(report)
    report["self_pairs"] = None
    tree = bvh(v, f) if exact or samples else None
    if exact:
        inter = intersections(v, f, tree)
        suspects = np.unique(inter.ravel())
        report["self_pairs"] = len(inter)
        report["self_loc"] = v[f[suspects[:15]]].mean(1).round(3).tolist()
    if samples:
        report["walls"], thin, vals = walls(v, f, limit, samples, tree)
    report["solid_valid"] = False
    if report["closed"]:
        try:
            m = so.build(v, f, False)
            report["solid_valid"] = True
            report["solids"] = sum(q.volume() > 0 for q in m.decompose()) if report["islands"] > 1 else 1
        except Exception as err:
            report["error"] = str(err)
    report["exportable"] = bool(report["closed"] and report["solid_valid"] and report["self_pairs"] == 0)
    report["review"] = bool(
        not report["exportable"] or report.get("solids", 1) != 1 or report.get("walls", {}).get("thin", 0) > 0
    )
    return report, suspects, thin


def notice(q):
    text = "开放边 %d · 非流形 %d · 反接 %d · 自交 %s" % (
        q["open_edges"],
        q["overused_edges"],
        q["reversed_edges"],
        "未查" if q["self_pairs"] is None else str(q["self_pairs"]),
    )
    if q.get("zero_faces"):
        text += f" · 退化 {q['zero_faces']}"
    if "walls" in q:
        text += f" · 对向薄点 {q['walls']['thin_opposite']} · 锐边 {q['walls']['sharp_edge']}"
    return text


def mesh_qc(o, limit=0.8, samples=6000, mark=True):
    from . import studio as s

    d = s.meshdata(o)
    q, inter, thin = verify(d["v"], d["f"], limit, samples)
    q["name"] = o.name
    if mark and int(d["poly"].max()) < len(o.data.polygons):
        for name, rows in [("MFW_薄壁", thin), ("MFW_自交", inter)]:
            attr = o.data.attributes.get(name)
            if attr and (attr.domain != "FACE" or attr.data_type != "BOOLEAN"):
                continue
            attr = attr or o.data.attributes.new(name, "BOOLEAN", "FACE")
            flags = np.zeros(len(o.data.polygons), bool)
            flags[d["poly"][rows]] = True
            s.assign(attr.data, "value", flags, bool)
    return q


def select_errors(o, what):
    from . import studio as s

    s.object_mode()
    attr = o.data.attributes.get("MFW_" + what)
    if not attr:
        raise ValueError("先执行「查网格与薄壁」")
    flags = s.values(attr.data, "value", 1, bool)
    if not np.any(flags):
        raise ValueError("本次未定位到" + what + "面")
    s.select(o)
    s.assign(o.data.vertices, "select", np.zeros(len(o.data.vertices), bool), bool)
    s.assign(o.data.edges, "select", np.zeros(len(o.data.edges), bool), bool)
    s.assign(o.data.polygons, "select", flags, bool)
    s.C.scene.tool_settings.mesh_select_mode = (False, False, True)
    import bpy

    bpy.ops.object.mode_set(mode="EDIT")
    return int(flags.sum())


def pairs(solids, radius=0.25, full=True):
    out = []
    for i, j in combinations(solids, 2):
        a = solids[i]
        b = solids[j]
        lo = np.maximum(a.bounding_box()[:3], b.bounding_box()[:3])
        hi = np.minimum(a.bounding_box()[3:], b.bounding_box()[3:])
        if (lo - hi > radius).any():
            continue
        inter = so.overlap(a, b)
        d = 0.0 if inter > 1e-7 else float(a.min_gap(b, max(0.001, radius)))
        if inter > 1e-7 or d < radius or full:
            out.append(dict(a=i, b=j, volume_mm3=inter, gap_capped_mm=d, conflict=inter > 1.0e-5))
    return out


def transform_at(axis, center, deg, move=None):
    z = unit(axis)
    c = np.cos(np.radians(deg))
    s = np.sin(np.radians(deg))
    x, y, w = z
    K = np.array([[0.0, -w, y], [w, 0.0, -x], [-y, x, 0.0]])
    R = np.eye(3) * c + (1 - c) * np.outer(z, z) + s * K
    p = np.array(center) - R @ center
    if move is not None:
        p += move
    return np.column_stack((R, p))


def travel(moving, fixed, axis=(0, 0, 1), distance=12, steps=20, rot=False, center=(0, 0, 0), continuous=True):
    """Sweep a full moving subgroup against all already installed parts.
    For translation, projected broad phase plus continuous triangle SAT
    reports contact intervals. Use samples for rotation."""
    axis = unit(axis)
    if not len(moving) or not len(fixed) or norm(axis) < 0.99:
        raise ValueError("需要移动组、固定组和非零方向")
    counts = bound(int(steps), 2, 1000)
    states = []
    max_hit = 0.0
    bad = None
    for x in np.linspace(0, distance, counts + 1):
        tx = transform_at(axis, np.array(center, float), x if rot else 0.0, None if rot else axis * x)
        hits = []
        for name, a in moving.items():
            m = a.transform(tx)
            for n, b in fixed.items():
                vol = so.overlap(m, b)
                if vol > 1e-5:
                    hits.append([name, n, round(vol, 7)])
                    max_hit = max(max_hit, vol)
        if hits and bad is None:
            bad = float(x)
        states.append(dict(at=float(x), hits=hits))
    sweep = []
    if not rot and continuous:
        from .sweep import linear

        for name, a in moving.items():
            for n, b in fixed.items():
                sweep.append(dict(part=name, obstacle=n, **linear(a, b, axis, distance)))
    return dict(
        type="rotation" if rot else "translation",
        axis=axis.tolist(),
        end=distance,
        center=list(center),
        interval=abs(distance) / counts,
        max_overlap_mm3=max_hit,
        first_collision=bad,
        states=states,
        sweep=sweep,
        clear_samples=bad is None,
        sweep_warning=any(not t["clear"] for t in sweep),
    )


def fit_skin(outer, garment, wall=0.84, clearance=0.22, axis=(0.0, 0.0, 1.0), rows=48, angular=64):
    """Choose sections from the closed overall reference and locally relax a new smooth skin.
    No clothing cut-outs, engraving, pins or belt negatives are stamped into the inner body."""
    z = unit(axis)
    v, f, control = so.section_body(outer, z, wall + clearance + 0.025, rows, angular)
    if len(v) != len(control) * angular:
        raise ValueError("截面封盖需人工复核")
    shells = so.extract(garment)
    tree = bvh(*shells)
    steps = []
    orig = v.copy()
    param = np.zeros(len(v))
    gap = 0.0
    for it in range(15):
        m = so.build(v, f)
        vol = so.overlap(garment, m)
        gap = 0.0 if vol > 0.000001 else float(m.min_gap(garment, clearance + 0.5))
        steps.append(dict(n=it, conflict_mm3=vol, min_gap_mm=gap))
        if gap >= clearance - 1.0e-5 and vol < 0.000001:
            break
        mid = v[f].mean(1)
        points = np.vstack((v, mid))
        # Cross-checked against the solid and ruled surface, not merely nearest vertices.
        inside = np.array(garment.winding_number(np.ascontiguousarray(points, np.float64))) != 0
        near = np.array([tree.find_nearest(Vector(p))[3] for p in points])
        err = np.maximum(clearance + 0.043 - np.where(inside, -near, near), 0.0)
        n = len(v)
        pull = err[:n].copy()
        np.maximum.at(pull, f.ravel(), np.repeat(err[n:], 3))
        if max(pull) < 1.0e-6:
            bad = so.extract(m ^ garment)[0] if vol > 1e-6 else None
            if bad is not None and len(bad):
                for p in bad[:: max(1, len(bad) // 300)]:
                    pull[np.argmin(norm(p - v))] = 0.09
            else:
                pull[np.argmin(near[:n])] = max(0.045, clearance - gap + 0.01)
        # Spread the local correction, maintaining a continuous skin tangent.
        a = pull.reshape(-1, angular)
        for _ in range(4):
            h = 0.5 * (np.roll(a, 1, axis=1) + np.roll(a, -1, axis=1))
            b = a.copy()
            b[1:-1] = 0.5 * (a[2:] + a[:-2])
            a = np.maximum(a, 0.5 * (h + b))
        a = np.clip(a * 1.17, 0.0, 0.48)
        c0 = v.reshape(-1, angular, 3).mean(1).repeat(angular, axis=0)
        vec = c0 - v
        vec -= np.outer(vec @ z, z)
        inward = unit(vec)
        # Locally steep cuts at a knee also require axial room.
        fn, vn = so.normals(v, f)
        inward = unit(inward * 0.6 - vn * 0.4)
        v = v + inward * a.ravel()[:, None]
        param += a.ravel()
    report = dict(
        iterations=steps,
        achieved_mm=gap,
        max_adaptation_mm=float(norm(v - orig).max()),
        local_sites=int(np.sum(param > 0.0)),
        sections=control,
        clear=bool(gap >= clearance - 1.0e-5 and vol < 0.000001),
    )
    return v, f, report


def backing(solid, patch, limit=0.8, step=0.24):
    """Additional planar backing test. Never replaces the all-face and edge warnings."""
    v, f = so.extract(solid)
    tree = bvh(v, f)
    fn, _ = so.normals(patch["v"], patch["f"])
    z = unit((fn * so.area(patch["v"], patch["f"])[:, None]).sum(0))
    if not len(fn) or np.min(fn @ z) < 0.65:
        return {"tested": False, "reason": "曲面转角大，请沿硬折拆片再查背衬"}
    ref = [1.0, 0.0, 0.0] if abs(z[0]) < 0.9 else [0.0, 1.0, 0.0]
    u = unit(np.cross(z, ref))
    b = np.stack([u, np.cross(z, u), z])
    pts = v @ b.T
    span = np.ptp(pts, axis=0)
    step = max(step, float(np.sqrt(span[0] * span[1] / 30000)), max(span[:2]) / 2000)
    t = np.arange(pts[:, 0].min(), pts[:, 0].max(), step)
    r = np.arange(pts[:, 1].min(), pts[:, 1].max(), step)
    result = []
    loc = []
    axis = Vector(-z)
    start = pts[:, 2].max() + 1
    eps = 0.0001
    for i in t:
        offset = b[0] * i + b[2] * start
        for j in r:
            p, nn, _, _ = tree.ray_cast(Vector(offset + b[1] * j), axis)
            if p is None or np.dot(nn, z) < 0.75:
                continue
            p1, n1, _, _ = tree.ray_cast(p + axis * eps, axis)
            if p1 is None or np.dot(n1, z) > -0.75:
                continue
            h = float(np.dot(p - p1, z))
            actual = h * min(abs(np.dot(n1, z)), np.dot(nn, z))
            result.append((h, actual))
            if actual < limit - 0.0004 and len(loc) < 10:
                loc.append(np.round(p, 4).tolist())
    if not result:
        return {"tested": False, "reason": "缺少有效对向点，请检查方向和边界"}
    r = np.array(result)
    return dict(
        tested=True,
        step_mm=step,
        threshold_mm=limit,
        samples=len(r),
        thin=int((r[:, 1] < limit - 0.0004).sum()),
        min_projected_mm=float(r[:, 1].min()),
        min_ray_mm=float(r[:, 0].min()),
        median_projected_mm=float(np.median(r[:, 1])),
        highlight_mm=loc,
        note="沿贴片主法向打射线。正反法向的投影都至少为 0.75 时，按较小法向余弦折算。窄线侧壁和锐角另看 walls 结果。",
    )

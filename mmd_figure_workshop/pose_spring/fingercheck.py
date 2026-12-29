# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional surface check on the CURRENT evaluated hand, independent of proxies.
Skip palm/wrist seams and same-finger attachments. A pass tests intersections,
not containment, minimum clearance, continuous motion or print tolerances.
"""

from array import array
from collections import Counter
from types import SimpleNamespace as NS
from mathutils.bvhtree import BVHTree
from mathutils import Vector
from . import mapping, hands, engine

_result = None
_drag = None


def clear(*args):
    global _result, _drag
    _result = None
    _drag = None


def clear_report():
    global _result
    _result = None


def key(arm):
    b = arm.pose.bones
    raw = array("f", [0.0]) * (16 * len(b))
    b.foreach_get("matrix", raw)
    return arm.as_pointer(), hash(raw.tobytes()), tuple(x for r in arm.matrix_world for x in r)


def current(arm):
    return _result if _result and _result.pose == key(arm) else None


def prior(arm):
    return _drag if _drag and _drag.pose == key(arm) else None


def record(arm, side, before):
    global _drag
    b = hands.lookup(arm)
    tip = b.get(side + "手首")
    if tip:
        _drag = NS(pose=key(arm), side=side, origin=before, target=tip.head.copy())
    clear_report()


def groups(arm):
    table = mapping.names(arm)
    labels = {}
    for side in "左右":
        for literal, label in [
            ("親指", "拇指"),
            ("人指", "食指"),
            ("人差指", "食指"),
            ("中指", "中指"),
            ("薬指", "无名指"),
            ("小指", "小指"),
        ]:
            for j in "0123先":
                b = table.get(side + literal + j)
                if b:
                    labels[b.name] = side + label
        for part in ("手首", "手先", "手首補助"):
            b = table.get(side + part)
            if b:
                labels[b.name] = side + "掌"
    return labels


def intersects(a, b):
    """Exclude tangencies and coincident PMX seams within relative precision."""
    for l, r in ((a, b), (b, a)):
        x, y, z = l
        u = y - x
        v = z - x
        normal = u.cross(v)
        if normal.length_squared < 1.0e-25:
            return False
        tol = normal.length * max(u.length, v.length) * 0.00012
        heights = [(p - x).dot(normal) for p in r]
        if not min(heights) < -tol or not max(heights) > tol:
            return False
    return True


def scan(ctx, cache=None):
    o = ctx.object
    name_map = groups(o)
    if not name_map:
        raise ValueError("没有匹配日文 MMD 手指骨")
    dg = ctx.evaluated_depsgraph_get()
    xyz = []
    tri = []
    labels = []
    refs = []
    mats = []
    count = Counter()
    for src in ctx.scene.objects:
        if src.type != "MESH" or not src.visible_get():
            continue
        if not (
            src.parent == o or any(m.type == "ARMATURE" and m.object == o and m.show_viewport for m in src.modifiers)
        ):
            continue
        ob = src.evaluated_get(dg)
        mesh = ob.data
        idx = len(xyz)
        mw = ob.matrix_world
        # Reuse labels only while probing this wrist drag. Re-evaluate the
        # position of every vertex at every trial. Recheck the chosen pose
        # without this cache so modifier changes cannot produce a false pass.
        loop = mesh.loop_triangles
        topo = None
        if cache is not None:
            topo = array("i", [0]) * (len(loop) * 3)
            loop.foreach_get("vertices", topo)
            ident = (src.as_pointer(), idx, len(mesh.vertices), hash(topo.tobytes()))
            old = cache.get(ident)
            if old is not None:
                raw = array("f", [0.0]) * (3 * len(mesh.vertices))
                mesh.vertices.foreach_get("co", raw)
                it = iter(raw)
                xyz.extend(mw @ Vector(v) for v in zip(it, it, it))
                first = len(tri)
                labels.extend(old[0])
                tri.extend(old[1])
                mats.extend(old[2])
                for k in old[3]:
                    refs.append(first + k)
                    count[old[0][k][0]] += 1
                continue
        first = len(tri)
        seq = len(refs)
        names = {g.index: name_map[g.name] for g in src.vertex_groups if g.name in name_map}
        values = []
        for v in mesh.vertices:
            xyz.append(mw @ v.co)
            group = max(v.groups, key=lambda item: item.weight, default=None) if names else None
            values.append(names.get(group.group, "") if group and group.weight > 0 else "")
        materials = [m.name if m else src.name for m in mesh.materials]
        for t in mesh.loop_triangles:
            a, b, c = t.vertices
            aa, bb, cc = values[a], values[b], values[c]
            label = bb if bb == cc else aa
            if label and not label.endswith("掌"):
                refs.append(len(tri))
                count[label[0]] += 1
            tri.append((a + idx, b + idx, c + idx))
            labels.append(label)
            mats.append(materials[t.material_index] if t.material_index < len(materials) else src.name)
        if cache is not None:
            cache[ident] = (labels[first:], tri[first:], mats[first:], [i - first for i in refs[seq:]])
    if not refs:
        raise ValueError("找不到有手指权重的可见网格。请检查骨架绑定和顶点组")
    finger = BVHTree.FromPolygons(xyz, [tri[i] for i in refs], all_triangles=True)
    body = BVHTree.FromPolygons(xyz, tri, all_triangles=True)
    contacts = Counter()
    stats = Counter()
    seen = set()
    ink = set()
    edge = set()
    for n, j in finger.overlap(body):
        i = refs[n]
        if i == j or (j, i) in seen:
            continue
        label = labels[i]
        other = labels[j]
        if other in (label, label[0] + "掌"):
            continue
        if any(a in tri[i] for a in tri[j]):
            continue
        if not intersects([xyz[v] for v in tri[i]], [xyz[v] for v in tri[j]]):
            continue
        seen.add((i, j))
        for side in {label[0], other[:1]}:
            if side:
                stats[side] += 1
        contacts[(label, other or mats[j])] += 1
        ink.add(i)
        edge.add(j)

    def outline(indices):
        lines = []
        for i in sorted(indices)[:1600]:
            a, b, c = (xyz[v] for v in tri[i])
            lines.extend((a, b, b, c, c, a))
        return lines

    return NS(
        pose=key(o),
        stats=stats,
        count=count,
        contacts=contacts,
        pairs=len(seen),
        fingers=outline(ink),
        edges=outline(edge - ink),
    )


def inspect(ctx):
    global _result
    _result = scan(ctx)
    return _result


def retreat(ctx):
    """Find a tested pose near the goal on the last wrist drag. Never edit the
    model if the current or starting conditions cannot be reproduced."""
    global _drag, _result
    arm = ctx.object
    previous = prior(arm)
    if not previous:
        raise ValueError("请先拖动左腕或右腕，保持姿势后再点退让")
    side = previous.side
    now = inspect(ctx)
    if not now.count[side]:
        raise ValueError("这只手缺少可用的指面")
    if not now.stats[side]:
        return side, 1.0, now
    saved = engine.snapshot(arm, previous.origin.keys())
    update = ctx.view_layer.update
    ok = False
    wm = ctx.window_manager
    wm.progress_begin(0, 11)
    try:
        engine.restore(arm, previous.origin)
        update()
        reach = hands.ArmReach(ctx, side)
        x0 = reach.start[-1]
        x1 = previous.target
        cache = {}
        home = scan(ctx, cache)
        if not home.count[side] or home.stats[side]:
            raise ValueError("原位置也有手指相交，已保留刚才的姿势")
        if (x0 - x1).length < 1.0e-6:
            raise ValueError("手腕位移过短")

        def trial(t, recheck=False):
            engine.restore(arm, previous.origin)
            update()
            if t > 0.0:
                reach.place(x0.lerp(x1, t))
            result = scan(ctx, None if recheck else cache)
            if result.count[side] != home.count[side]:
                raise ValueError("手指网格发生改变，已停止退让")
            return result

        low = 0.0
        high = 1.0
        for j in range(8):
            wm.progress_update(j + 1)
            t = 0.5 * (low + high)
            probe = trial(t)
            if probe.stats[side]:
                high = t
            else:
                low = t
        # Leave a little travel in reserve; never assume a clear interval between samples.
        value = max(0.0, low - 0.012)
        final = trial(value, True)
        if final.stats[side]:
            value = low
            final = trial(low, True)
        if final.stats[side]:
            raise ValueError("再次检查仍有重叠，已还原")
        _result = final
        ok = True
        _drag = None
        return side, value, final
    finally:
        if not ok:
            engine.restore(arm, saved)
            update()
            _result = now
        wm.progress_end()

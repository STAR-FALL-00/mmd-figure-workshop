# SPDX-License-Identifier: GPL-3.0-or-later
"""Link motions, keep rest matrices, and check entire subassemblies in the assembled coordinate system."""

from . import studio as s, parts, checks, solid as so
from .core import save, stamp, norm, unit
import numpy as np, uuid, math, bpy
from mathutils import Matrix, Vector


def selected(minimum=1):
    obs = [s.require_active(o) for o in s.C.selected_objects if o.type == "MESH" and o.visible_get()]
    if len(obs) < minimum:
        raise ValueError("需要选择至少 %d 件可见网格" % minimum)
    return obs


def visible():
    return [o for o in s.visible_meshes() if not o.get("mfw_reference_only") and not o.get("mfw_superseded")]


def only(objects, mode=None, focus=True):
    c = s.cfg()
    obs = list(objects)
    if not obs:
        raise ValueError("当前没有该组对象")
    s.object_mode()
    for o in s.members():
        if o.type in ("MESH", "ARMATURE"):
            s.show(o, o in obs or (o == c.rig and c.model in obs))
        if o.type == "ARMATURE":
            o.hide_render = True
    s.C.view_layer.update()
    s.select(*obs)
    if mode:
        s.shading(mode, obs if focus else None)
    return obs


def group(items, name, typ=None):
    identifier = uuid.uuid4().hex[:14]
    for o in items:
        o["mfw_group"] = identifier
        o["mfw_set"] = name
        o["mfw_rest"] = np.asarray(o.matrix_world, dtype=float).reshape(-1).tolist()
        if typ:
            o["mfw_mechanism"] = typ
    return identifier


def tag(items, tag):
    for o in items:
        o["mfw_view_set"] = tag
    return items


def viewer(key):
    items = [o for o in s.members() if o.get("mfw_view_set") == key]
    if not items:
        raise ValueError("请先生成对应套件")
    return only(items, "MATERIAL")


def view_rest(obs=None):
    for o in list(s.members() if obs is None else obs):
        if o.get("mfw_preview"):
            o.matrix_world = Matrix(np.array(o["mfw_rest"]).reshape(4, 4).tolist())
            o["mfw_preview"] = False
    s.C.view_layer.update()


def precheck(obs):
    if any(o.get("mfw_preview") for o in obs):
        raise ValueError("当前是运动预览。先点「回装配位」后再输出或取件")


def kit(o):
    if not (g := o.get("mfw_group")):
        raise ValueError("请选中一个由工坊生成的机构件")
    return [x for x in s.members() if x.get("mfw_group") == g and x.type == "MESH"]


def rotate(obs, angle=0, strict=False):
    if not obs:
        raise ValueError("未选机构件")
    models = {o.get("mfw_group"): o for o in obs if o.get("mfw_group")}
    if not models:
        raise ValueError("请先选机构件，或给选中的活动件指定转轴")
    moved = []
    for item in models.values():
        if item.get("mfw_mechanism") == "POST":
            raise ValueError("支架为直线装入，请检查退出路径")
        for o in kit(item):
            if not o.get("mfw_motion"):
                continue
            axis = Vector(o["mfw_axis"])
            center = Vector(o["mfw_center"]) / s.mm()
            rest = Matrix(np.asarray(o["mfw_rest"]).reshape(4, 4).tolist())
            current = o.matrix_world.copy()
            if not o.get("mfw_preview") and np.max(np.abs(np.asarray(current) - np.asarray(rest))) > 0.00001:
                raise ValueError("机构位置已手动改变，请重新指定转轴")
            o.matrix_world = (
                Matrix.Translation(center)
                @ Matrix.Rotation(math.radians(angle), 4, axis)
                @ Matrix.Translation(-center)
                @ rest
            )
            o["mfw_preview"] = abs(angle) > 0.000001
            moved.append(o)
    s.C.view_layer.update()
    if not moved:
        raise ValueError("没有活动件")
    return moved


def pivot(movers, point, axis, label="用户轴"):
    precheck(movers)
    if norm(axis) < 1.0e-6:
        raise ValueError("轴向长度为零")
    group(movers, label, "CUSTOM")
    for o in movers:
        o["mfw_motion"] = True
        o["mfw_center"] = list(map(float, point))
        o["mfw_axis"] = list(map(float, unit(axis)))
    return len(movers)


def test_path(move, obstacles, axis, amount, steps=22, rotation=False, center=(0.0, 0.0, 0.0)):
    if not move or not obstacles:
        raise ValueError("先选中全部移动件，并保持其余障碍物可见")
    if set(move) & set(obstacles):
        raise ValueError("移动组和固定组重叠")
    mp = lambda items: {o.name: parts.solid(o) for o in items}
    report = checks.travel(mp(move), mp(obstacles), axis, amount, steps, rotation, center)
    report.update(moving=[o.name for o in move], fixed=[o.name for o in obstacles])
    return report


def trajectory(rot=False):
    cf = s.cfg()
    selected0 = selected()
    if rot:
        arr = [o for o in kit(s.active()) if o.get("mfw_motion")]
        if not arr:
            raise ValueError("需先指定转轴")
        o = arr[0]
        center, axis = o["mfw_center"], o["mfw_axis"]
    else:
        arr = selected0
        center = (0.0, 0.0, 0.0)
        axis = cf.path_dir
    others = [o for o in visible() if o not in arr]
    precheck(arr + others)
    r = test_path(arr, others, axis, cf.angle if rot else cf.distance, cf.samples, rot, center)
    msg = "连续平移无穿入" if not rot else f"{cf.samples + 1} 个角度样点未检出穿入"
    if not r["clear_samples"]:
        msg = "干涉起始样点 %.3f" % r["first_collision"] + ("°" if rot else " mm")
    elif r["sweep_warning"]:
        msg = "存在可疑区间，请查路径报告"
    file = save(s.step("08 试装轨迹") / "路径检查.json", r)
    s.record("轨迹", msg, [file])
    return r


def coupled(leg0, leg1, extent=60, step=2):
    """Static, unilateral, synchronous and alternating motion; off-grid angles are not guaranteed."""
    fixed = {}
    sides = []
    for items in [leg0, leg1]:
        group1 = []
        for o in items:
            if o.get("mfw_motion"):
                group1.append((o.name, parts.solid(o), list(o["mfw_axis"]), list(o["mfw_center"])))
            else:
                fixed[o.name] = parts.solid(o)
        if not group1:
            raise ValueError("需要两个可动组")
        sides.append(group1)
    pose_cache = {}

    def at(i, angle):
        key = (i, angle)
        if key not in pose_cache:
            pose_cache[key] = {
                name: body.transform(checks.transform_at(axis, c, angle)) for name, body, axis, c in sides[i]
            }
        return pose_cache[key]

    results = []
    for a, b in [(1, 0), (0, 1), (1, 1), (1, -1)]:
        for sign in [-1, 1]:
            seq = []
            for k in range(0, int(extent) + 1, int(step)):
                l, r = sign * a * k, sign * b * k
                movers = {**at(0, l), **at(1, r)}
                contacts = []
                for name, ob in movers.items():
                    for label, other in fixed.items():
                        v = so.overlap(ob, other)
                        if v > 1.0e-5:
                            contacts.append([name, label, v])
                for label, m in at(0, l).items():
                    for other, n in at(1, r).items():
                        v = so.overlap(m, n)
                        if v > 1.0e-5:
                            contacts.append([label, other, v])
                seq.append(dict(angles=[l, r], contacts=contacts))
            results.append(
                dict(
                    direction=[a * sign, b * sign],
                    samples=seq,
                    first_hit=next((q for q in seq if q["contacts"]), None),
                )
            )
    return dict(
        extent=extent,
        step=step,
        tests=results,
        status=all(not r["first_hit"] for r in results),
        samples=sum(len(q["samples"]) for q in results),
        summary="右、左分别转动和同向、反向联动。角度正负沿各自骨轴。歧义骨轴须人工校准。仅检查指定组件的离散样点。",
    )


def explode(items, gap=15.0):
    view_rest(items)
    obs = [o for o in items if o.type == "MESH"]
    if len(obs) < 2:
        raise ValueError("至少选择两件进行分解")
    if all(o.get("mfw_timeline") for o in obs) and len(set(o["mfw_timeline"] for o in obs)) == 1:
        phase(obs, 100)
        return
    lo, hi = s.box(obs)
    center = (lo + hi) * 0.5
    for j, o in enumerate(obs):
        a, b = s.box([o])
        p = (a + b) * 0.5 - center
        if o.get("mfw_component") in ("负半壳", "正半壳"):
            p = np.asarray(o.get("mfw_separate", (1.0, 0.0, 0.0))) * (-1 if o["mfw_component"] == "负半壳" else 1)
        elif o.get("mfw_component") == "素体":
            p = np.array([0.0, 0.0, 0.0])
        elif norm(p) < 0.001:
            p = np.array([math.cos(j * 2.4), math.sin(j * 2.4), 0.0])
        if "mfw_rest" not in o or not o.get("mfw_group"):
            o["mfw_rest"] = np.asarray(o.matrix_world, dtype=float).reshape(-1).tolist()
        o.matrix_world = Matrix.Translation(Vector(unit(p) * gap / s.mm())) @ o.matrix_world
        o["mfw_preview"] = True
    s.C.view_layer.update()


def align_axes(data, strength=1.0, keep_slope=True):
    # Align chosen joints to a common yaw. Keep the local anatomical inclination if requested.
    normals = np.asarray([unit(n) for p, n, u in data], float)
    if not len(normals):
        raise ValueError("缺少转轴")
    signs = np.where(normals @ normals[0] < 0, -1.0, 1.0)
    average = unit((normals * signs[:, None]).sum(axis=0))
    if norm(average) < 0.5:
        raise ValueError("转轴方向不稳定")
    out = []
    for (p, v, u), sg in zip(data, signs):
        target = average * sg
        if keep_slope and norm(average[:2]) > 1.0e-6:
            target = unit([*(unit(target[:2]) * norm(v[:2])), v[2]])
        out.append((p, unit((1 - strength) * np.array(v) + strength * target), u))
    return out


def grid(right, left, angle=60, step=2, ceiling=0.5, readback=None):
    from itertools import product

    fixed = []
    moves = []
    sample = list(range(-int(angle), int(angle) + 1, int(step)))
    if len(sample) > 301:
        raise ValueError("每个关节最多 301 个采样点")
    for obs in [right, left]:
        mo = {}
        for o in obs:
            m = parts.solid(o) if readback is None else readback[o.name]
            if not o.get("mfw_motion"):
                fixed.append(m)
                continue
            for a in sample:
                mo[a] = m.transform(checks.transform_at(o["mfw_axis"], o["mfw_center"], a))
        if not mo:
            raise ValueError("需要左右各一个活动件")
        moves.append(mo)
    rows = []
    fixed_hits = [[a for a, m in q.items() if any(so.overlap(m, t) > 1.0e-5 for t in fixed)] for q in moves]
    for a, b in product(sample, sample):
        m = moves[0][a]
        n = moves[1][b]
        gap = float(m.min_gap(n, ceiling))
        v = so.overlap(m, n)
        if gap < ceiling or v > 1.0e-5:
            rows.append([a, b, gap, v])
    return dict(
        range_deg=[min(sample), max(sample)],
        step_deg=step,
        count=len(sample) ** 2,
        fixed_hits=fixed_hits,
        clear=not any(fixed_hits) and not any(t[3] > 1.0e-5 for t in rows),
        min_gap_capped_mm=min([t[2] for t in rows] + [ceiling]),
        gap_ceiling_mm=ceiling,
        min_pair=min(rows, key=lambda t: t[2]) if rows else None,
        near_pairs=rows,
        note="角度网格逐点测试，最小间隙只针对两活动件。表列右角、左角、间隙、交体积。不推断样点之间的转动。",
    )


def route_keys(objects, segments, follow=None):
    """Persist a sequence of real translations. A segment is a map of Blender objects to signed mm."""
    key = uuid.uuid4().hex
    follow = follow or {}
    members = list(objects) + list(follow)
    for o in members:
        o["mfw_timeline"] = key
        o["mfw_offsets"] = [float(axis) for stage in segments for axis in stage.get(follow.get(o, o), (0, 0, 0))]
        o["mfw_frame_matrix"] = np.array(o.matrix_world, dtype=float).ravel().tolist()
        o["mfw_paths_count"] = len(members)
    return key


def _family(obs):
    tags = {o.get("mfw_timeline") for o in obs}
    if len(tags) != 1 or None in tags:
        raise ValueError("请选择同一套已记录路径的件")
    group = [o for o in s.members() if o.get("mfw_timeline") in tags]
    if not group or len(group) != group[0].get("mfw_paths_count"):
        raise ValueError("路径包含已删或复制的件，请重新记录")
    return group


def phase(obs, pct):
    group = _family(obs)
    state = []
    if not 0.0 <= pct <= 100.0:
        raise ValueError("拆装进度应在 0 到 100 之间")
    for o in group:
        offsets = np.asarray(o["mfw_offsets"], float).reshape(-1, 3)
        if (
            not o.get("mfw_preview")
            and np.max(np.abs(np.array(o.matrix_world).ravel() - np.asarray(o["mfw_frame_matrix"]))) > 0.00002
        ):
            raise ValueError("零件已移动，请从装配位重建路径")
        steps = len(offsets)
        at = pct * 0.01 * steps
        v = np.clip(at - np.arange(steps), 0, 1) @ offsets
        state.append((o, v))
    for o, v in state:
        if not o.get("mfw_preview"):
            o["mfw_rest"] = list(o["mfw_frame_matrix"])
        rest = Matrix(np.asarray(o["mfw_frame_matrix"]).reshape(4, 4).tolist())
        o.matrix_world = Matrix.Translation(Vector(v) / s.mm()) @ rest
        o["mfw_preview"] = bool(pct > 0.00001)
    s.C.view_layer.update()
    return min(steps, math.ceil(at)), steps


def record_translation(remove=False):
    cf = s.cfg()
    move = selected()
    items = visible()
    precheck(items)
    if any(o not in items for o in move):
        raise ValueError("只选择要退出的实体，排除定位层")
    if {o.get("mfw_timeline") for o in items} == {None}:
        if remove:
            raise ValueError("尚未记录拆装路线")
        prior = []
    else:
        family = _family(items)
        if set(family) != set(items):
            raise ValueError("请显示该路线的完整实体组。含随动定位层的演示不改写")
        for o in family:
            if np.max(abs(np.asarray(o["mfw_frame_matrix"]) - np.array(o.matrix_world).ravel())) > 0.00002:
                raise ValueError("装配基准变化，请在副本上重新记录")
        prior = [
            dict(zip(items, per_stage))
            for per_stage in zip(*(np.asarray(o["mfw_offsets"]).reshape(-1, 3) for o in items))
        ]
    if remove:
        prior = prior[:-1]
        if not prior:
            for o in items:
                for name in ("mfw_timeline", "mfw_offsets", "mfw_frame_matrix", "mfw_paths_count"):
                    if name in o:
                        del o[name]
        else:
            route_keys(items, prior)
        return s.record("拆装", f"已撤销末步 · 剩余 {len(prior)} 步")
    if len(items) < 2 or len(move) == len(items):
        raise ValueError("保留可见的固定件，另选一件或一组作为移动组")
    if len(prior) > 99:
        raise ValueError("单套演示最多 100 步")
    solids = {}
    for o in items:
        offset = sum((row[o] for row in prior), start=np.zeros(3))
        solids[o] = parts.solid(o).translate(tuple(offset))
    z = unit(cf.path_dir)
    q = checks.travel(
        {o.name: solids[o] for o in move},
        {o.name: solids[o] for o in items if o not in move},
        z,
        cf.distance,
        cf.samples,
    )
    q["moving"] = [o.name for o in move]
    q["fixed"] = [o.name for o in items if o not in move]
    out = s.step("08 拆装步骤")
    path = save(out / "本步验证.json", q)
    if not q["clear_samples"] or q["sweep_warning"]:
        cf.last = str(path)
        raise ValueError("从上一步终点退出会接触其他件，本步未录入")
    prior.append({o: z * cf.distance for o in move})
    route_keys(items, prior)
    save(out / "位移表.json", [{o.name: offset for o, offset in k.items()} for k in prior])
    return s.record("拆装", f"已记第 {len(prior)} 步 · 从上一步终点检查通过", [path])


def check_sequence(pieces, steps, samples=12, full=False):
    """Sweep all participants from the previous end state, including subassemblies already withdrawn.
    In the rest frame of group B, pair motion is exactly (deltaA-deltaB).
    """
    states = {k: np.zeros(3) for k in pieces}
    result = []
    if not len(steps):
        raise ValueError("没有可检查的步骤")
    initial = checks.pairs(pieces, 0.40)
    for j, step in enumerate(steps):
        buckets = {}
        for k, piece in pieces.items():
            v = tuple(step.get(k, (0.0, 0.0, 0.0)))
            buckets.setdefault(v, {})[k] = piece.translate(tuple(states[k]))
            states[k] += np.asarray(v)
        groups = list(buckets.items())
        checks0 = []
        for i, (one, a) in enumerate(groups):
            for other, b in groups[i + 1 :]:
                delta = np.asarray(one) - other
                amount = float(norm(delta))
                if amount < 1.0e-7:
                    continue
                q = checks.travel(a, b, delta / amount, amount, samples)
                if not full:
                    q.pop("states", None)
                q.update(group_a=list(a), group_b=list(b))
                checks0.append(q)
        result.append(
            dict(
                stage=j + 1, clear=all(t["clear_samples"] and not t["sweep_warning"] for t in checks0), checks=checks0
            )
        )
    return dict(
        initial=initial,
        stages=result,
        clear=not any(p["conflict"] for p in initial) and all(t["clear"] for t in result),
    )


def audit_phase(obs):
    items = [o for o in _family(obs) if not o.get("mfw_reference_only")]
    precheck(items)
    solid = {o.name: parts.solid(o) for o in items}
    steps = [dict(zip(solid, row)) for row in zip(*(np.asarray(o["mfw_offsets"]).reshape(-1, 3) for o in items))]
    r = check_sequence(solid, steps, s.cfg().samples)
    save_path = save(s.step("08 分步复核") / "整组轨迹.json", r)
    s.record("复核", f"{len(steps)} 步 · " + ("连续退出通过" if r["clear"] else "存在可疑接触"), [save_path])
    return r


def mechanism_steps(obs, meta):
    """Record actual withdrawal order. Move the retaining part out of the remaining stroke first."""
    if meta["type"] == "POST":
        return [{obs[1]: meta["axis"] * (meta["depth"] + 8.0)}]
    d = meta["diameter"]
    r = meta["matrix"]
    if meta["type"] == "BALL":
        return [{obs[1]: r[:, 1] * (4 * d)}, {obs[2]: r[:, 1] * (2 * d)}]
    return [{obs[2]: r[:, 2] * (2 * d)}, {obs[1]: r[:, 0] * (2 * d)}]


def audit_files(obs, meshes):
    """Rebuild assembly state using only geometry read from one output container."""
    if set(meshes) != {o.name for o in obs}:
        raise ValueError("回读的零件集合有误")
    rows = checks.pairs(meshes, 0.4)
    q = dict(pairs=rows, clear=not any(t["conflict"] for t in rows), scope="装配位，未记录完整平移路线")
    if len(meshes) < 2:
        return q
    if {o.get("mfw_timeline") for o in obs} != {None}:
        try:
            family = {o.name for o in _family(obs) if not o.get("mfw_reference_only")}
        except ValueError:
            family = set()
        if family != set(meshes):
            q["scope"] = "仅核对装配位。所选不构成同一条完整路径，须另做全组复核"
        elif any(
            np.max(np.abs(np.array(o.matrix_world).ravel() - np.asarray(o["mfw_frame_matrix"]))) > 0.00002
            for o in obs
        ):
            q["scope"] = "装配位移动过，旧路径未采用，请重新录入退出"
        else:
            travel = [np.asarray(o["mfw_offsets"], float).reshape(-1, 3) for o in obs]
            if len(set(map(len, travel))) != 1:
                raise ValueError("退出路径步数不一致")
            q["scope"] = "装配位与整套直线退出。每步都计入此前已移出的零件。反向即装入"
            seq = [{o.name: r[i] for o, r in zip(obs, travel)} for i in range(len(travel[0]))]
            q["steps_mm"] = seq
            q["sequence"] = check_sequence(meshes, seq, 12)
            q["clear"] &= q["sequence"]["clear"]
            if len(obs) == 6 and all(o.get("mfw_view_set") == "D" for o in obs):
                groups = [[o for o in obs if o.get("mfw_side") == side] for side in ("R", "L")]
                if all(len(g) == 3 and sum(bool(o.get("mfw_motion")) for o in g) == 1 for g in groups):
                    q["knees"] = grid(*groups, angle=60, step=1, ceiling=1.25, readback=meshes)
                    q["clear"] &= q["knees"]["clear"]
    return q

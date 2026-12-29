# SPDX-License-Identifier: GPL-3.0-or-later
"""Production selection, garment routes, repair, joinery and safe side-by-side comparisons."""

from pathlib import Path
import math
import bpy, bmesh
import numpy as np
from mathutils import Vector, Matrix
from . import studio as s, checks, solid as so
from .core import save, table, valid, bound, norm, unit, encode, ranges, safe_name

COLORS = {
    "BODY": "#F0BB9D",
    "GARMENT": "#ECEDFA",
    "ORNAMENT": "#A7B1D8",
    "HAIR": "#DE8995",
    "SOCK": "#E6E9FF",
    "HAND": "#F7CAAD",
    "FACE": "#F7D2BF",
    "BASE": "#98ACC0",
    "OTHER": "#B0D6CA",
    "HINGE": "#87D5C8",
    "PIN": "#D2AC65",
}


def patch(o=None, how=None, materials=None, island=None, tol=None, angle=None):
    """Select triangle records without relying on viewport hidden states or camera selection."""
    cf = s.cfg()
    o = o or s.active()
    how = how or cf.selection
    data = s.meshdata(o)
    if how == "OBJECT":
        return data
    if how == "SELECT":
        if len(o.data.polygons) != data["poly"].max() + 1:
            raise ValueError("修改器改变拓扑，先定格后再选面")
        sel = s.values(o.data.polygons, "select", 1, bool)
        if not sel.any():
            raise ValueError("在编辑模式用面选择标出目标区域")
        return s.compact(data, sel[data["poly"]])
    ids = ranges(cf.material_ids if materials is None else materials, max(1, len(data["mats"])))
    d = s.compact(data, np.isin(data["ids"], ids))
    if how == "MATERIAL":
        return d
    threshold = cf.seam if tol is None else tol
    if how == "RIDGE":
        v, f, idx, _ = so.weld(d["v"], d["f"], threshold)
        g = [idx[isle] for isle in so.ridge_groups(v, f, angle or cf.angle_fold)]
    elif how == "ISLAND":
        g = so.parts(d["v"], d["f"], threshold)
    else:
        raise ValueError("不支持的取面方式 " + how)
    j = int(cf.island if island is None else island)
    if not 1 <= j <= len(g):
        raise ValueError(f"该材质只有 {len(g)} 个相连面岛")
    return s.compact(d, g[j - 1])


def islands(o):
    m = s.meshdata(o)
    items = []
    for mat in sorted(set(m["ids"].tolist())):
        q = s.compact(m, m["ids"] == mat)
        if s.cfg().selection == "RIDGE":
            v, f, idx, _ = so.weld(q["v"], q["f"], s.cfg().seam)
            groups = [idx[isle] for isle in so.ridge_groups(v, f, s.cfg().angle_fold)]
        else:
            groups = so.parts(q["v"], q["f"], s.cfg().seam)
        label = q["mats"][mat].name if mat < len(q["mats"]) and q["mats"][mat] else "默认"
        for k, idx in enumerate(groups):
            d = s.compact(q, idx)
            v, f, *_ = so.weld(d["v"], d["f"], s.cfg().seam)
            b = so.mesh_stats(v, f)
            items.append(
                [
                    mat,
                    label,
                    k + 1,
                    len(f),
                    *np.round(v.mean(0), 2),
                    *b["mm"],
                    round(b["surface_mm2"], 3),
                    b["open_edges"],
                    b["overused_edges"],
                ]
            )
    return table(
        s.step("04 面岛清单") / "按材质查找.csv",
        [
            [
                "材质",
                "名称",
                "岛",
                "三角数",
                "中心 X",
                "中心 Y",
                "中心 Z",
                "长",
                "宽",
                "高",
                "面积 mm²",
                "开放边",
                "多重边",
            ]
        ]
        + items,
    )


def part(o, kind=None, title=None, d=None, group="25 分层取件", hide=True):
    c = s.cfg()
    s.ensure_print(o)
    d = d or patch(o)
    s.object_mode()
    kind = kind or c.purpose
    new = s.mesh_object(title or c.title_part, kind, group, **d, smooth=True)
    new["mfw_from"] = o.name
    new["mfw_route"] = c.route
    attr = new.data.attributes.new("mfw_source_face", "INT", "FACE")
    s.assign(attr.data, "value", d["poly"], "i")
    if hide:
        s.show(o, False)
    s.select(new)
    return new


def repair(o, tol=0.003, fill=False, selected_boundary=False, title=None):
    """Re-orient a copy, preserving UV coordinates and all original sharp edges."""
    s.ensure_print(o)
    s.object_mode()
    d = s.meshdata(o)
    me = s.new_mesh("修复副本", **d)
    bm = bmesh.new()
    try:
        bm.from_mesh(me)
        bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=tol / s.mm())
        bmesh.ops.dissolve_degenerate(bm, edges=list(bm.edges), dist=max(1.0e-9, tol * 0.002) / s.mm())
        if fill:
            if selected_boundary:
                raise ValueError("指定边界请用「桥接两环」")
            bd = [e for e in bm.edges if e.is_boundary]
            bmesh.ops.holes_fill(bm, edges=bd, sides=0)
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        bm.normal_update()
        if bm.faces:
            bmesh.ops.triangulate(bm, faces=list(bm.faces))
        bm.to_mesh(me)
        me.update()
    finally:
        bm.free()
    new = s.add(bpy.data.objects.new(s.abbr(title or "修复 · " + o.name), me), "REPAIRED", "25 分层取件")
    new["mfw_from"] = o.name
    s.show(o, False)
    s.select(new)
    return new


def bridge(o):
    """Bridge two selected free loops with Blender's interpolation on a mesh copy."""
    s.ensure_print(o)
    if o.mode == "EDIT":
        o.update_from_editmode()
    s.object_mode()
    q = o.copy()
    q.data = o.data.copy()
    q.name = s.abbr("补形 · " + o.name)
    if q.data.shape_keys or q.modifiers:
        bpy.data.objects.remove(q, do_unlink=True)
        raise ValueError("请先定格复制，避免修改原始绑定")
    s.add(q, "BODY", "25 分层取件")
    try:
        s.select(q, mode="EDIT")
        bm = bmesh.from_edit_mesh(q.data)
        bd = [e for e in bm.edges if e.select and e.is_boundary]
        if len(bd) < 6:
            raise ValueError("在编辑模式仅选中两个开放边界环")
        labels = so.components(len(bm.verts), np.array([[v.index for v in e.verts] for e in bd]))
        ids = [v.index for e in bd for v in e.verts]
        if len(np.unique(labels[ids])) != 2 or (np.unique(ids, return_counts=True)[1] != 2).any():
            raise ValueError("需要两个独立且不分叉的开放环")
        iv = [e.index for e in bd]
        bpy.ops.mesh.select_all(action="DESELECT")
        bm.edges.ensure_lookup_table()
        for i in iv:
            bm.edges[i].select_set(True)
        bmesh.update_edit_mesh(q.data)
        r = bpy.ops.mesh.bridge_edge_loops(number_cuts=s.cfg().round_steps, interpolation="SURFACE", smoothness=0.72)
        if "FINISHED" not in r:
            raise ValueError("桥接失败，请确认两个开口")
        s.object_mode()
        s.show(o, False)
        s.select(q)
    except Exception:
        s.object_mode()
        bpy.data.objects.remove(q, do_unlink=True)
        s.select(o)
        raise
    return q


def boundary_axis(mode=None, object=None):
    cf = s.cfg()
    mode = mode or cf.plane_axis
    cursor = s.C.scene.cursor
    p = cursor.location.copy()
    n = {"X": (1, 0, 0), "Y": (0, 1, 0), "Z": (0, 0, 1)}.get(mode)
    if mode == "CURSOR":
        n = cursor.matrix.to_quaternion() @ Vector((0, 0, 1))
    if mode == "BONE":
        b = s.C.active_pose_bone
        a = object or cf.rig
        if b is None and a and a.data.bones.active:
            b = a.pose.bones[a.data.bones.active.name]
        if not b or not a:
            raise ValueError("请在姿势模式先选活动骨")
        p = a.matrix_world @ b.head
        n = a.matrix_world.to_3x3() @ (b.tail - b.head)
    if n is None or norm(n) < 1e-6:
        raise ValueError("没有有效切面轴")
    return np.array(p[:]) * s.mm(), unit(n)


def shell_part(d, kind="GARMENT", name="衣壳", wall=0.84, mode="IN", tol=0.003, direction=None):
    v, f, idx, org = so.weld(d["v"], d["f"], tol)
    q = so.shell(v, f, wall, mode, d["uv"][idx] if d["uv"] is not None else None, direction=direction)
    ids = d["ids"][idx]
    mat = np.r_[ids, ids, np.repeat(ids[q["rim_source"]], 2)]
    q["mats"] = d["mats"]
    q["ids"] = mat
    obj = s.mesh_object(name, kind, "30 结构", **q, color=COLORS.get(kind, "#DCE3ED"))
    count = q["top_count"]
    attr = obj.data.attributes.new("mfw_layer", "INT", "FACE")
    s.assign(attr.data, "value", np.r_[np.zeros(count), np.ones(count), np.full(len(mat) - 2 * count, 2)], "i")
    obj["mfw_wall"] = wall
    obj["mfw_offset"] = mode
    obj["mfw_nout"] = len(v)
    obj["mfw_faces"] = count
    obj["mfw_route"] = s.cfg().route
    obj["mfw_lock_delta_mm"] = float(norm(q["v"][: len(v)] - v).max())
    return obj


def make_shell(o, d=None, directional=False):
    cf = s.cfg()
    s.ensure_print(o)
    d = d or patch(o)
    direction = boundary_axis()[1] if directional else None
    obj = shell_part(d, cf.purpose, cf.title_part, cf.thickness, cf.offset_mode, cf.seam, direction)
    s.object_mode()
    obj["mfw_from"] = o.name
    s.show(o, False)
    s.select(obj)
    report = checks.mesh_qc(obj, cf.limit, 6000)
    obj["mfw_verified"] = report["exportable"]
    obj["mfw_warnings"] = checks.notice(report)
    path = save(s.step("05 衣装") / "验壳.json", dict(report, locked_mm=obj["mfw_lock_delta_mm"]))
    s.record("壳体", ("待处理  " if report["review"] else "已检查  ") + checks.notice(report), [path])
    return obj, report


def fold(o, angle=53.0):
    s.ensure_print(o)
    d = patch(o)
    s.object_mode()
    v, f, idx, org = so.weld(d["v"], d["f"], s.cfg().seam)
    patches = so.ridge_groups(v, f, angle)
    if len(patches) > 260:
        raise ValueError(f"会拆成 {len(patches)} 块，请选择更小区域或调大折角")
    obs = []
    for j, g in enumerate(patches):
        labels = s.compact(d, idx[g])
        new = s.mesh_object("%s · 折 %02d" % (s.cfg().title_part, j + 1), s.cfg().purpose, "25 分层取件", **labels)
        new["mfw_from"] = o.name
        obs.append(new)
    s.select(*obs)
    s.show(o, False)
    return obs


def solid(o, strict=True):
    d = s.meshdata(o)
    v, f = d["v"], d["f"]
    if strict:
        q = so.mesh_stats(v, f)
        if not so.topology_ok(q):
            raise ValueError(o.name + " 没有闭合或法线异常，先修复网格")
        if len(checks.intersections(v, f)):
            raise ValueError(o.name + " 自交，先在验收页定位")
    return so.build(v, f)


def add_solid(m, name, role="OTHER", color=None, group="30 结构", **tags):
    v, f = so.extract(m)
    o = s.mesh_object(name, role, group, color=color or COLORS.get(role, "#D2D7ED"), v=v, f=f)
    o["mfw_route"] = s.cfg().route
    for k, v in tags.items():
        o["mfw_" + k] = v
    return o


def skin(o, clearance=0.22, rows=54, axis=(0, 0, 1), cut=None):
    s.ensure_print(o)
    d = s.meshdata(o)
    n = o.get("mfw_nout")
    count = o.get("mfw_faces")
    if not n or len(d["v"]) != n * 2:
        raise ValueError("请先在工坊中建立独立衣壳，选择切开前的闭合壳体")
    body = solid(o)
    inner = so.build(*so.capped(d["v"][n:], d["f"][:count]))
    if cut is not None:
        inner = so.check(inner.trim_by_plane(axis, float(cut)))
        body = so.check(body.trim_by_plane(axis, float(cut)))
    v, f, report = checks.fit_skin(inner, body, 0.08, clearance, axis, rows, 48)
    r = checks.verify(v, f, samples=1200)[0]
    if not r["exportable"] or not report["clear"]:
        save(s.step("06 待复核") / "截面.json", dict(report, result=r))
        raise ValueError("截面存在回折或间隙不足。请缩小到单段、调整方向或改用手工截面")
    p = s.mesh_object("连续内体 · " + o.name, "BODY", "30 结构", v=v, f=f, color=COLORS["BODY"], smooth=True)
    p["mfw_from"] = o.name
    p["mfw_sections"] = encode(report["sections"])
    s.select(p)
    path = save(s.step("06 连续内体") / "截面与间隙.json", dict(report, result=r))
    s.record("连续内体", "最小间隙 %.3f mm" % report["achieved_mm"], [path])
    return p


def fill_volume(o):
    s.ensure_print(o)
    d = patch(o)
    s.object_mode()
    v, f, idx, _ = so.weld(d["v"], d["f"], s.cfg().seam)
    v, f = so.capped(v, f)
    new = add_solid(so.build(v, f), s.cfg().title_part, s.cfg().purpose)
    s.select(new)
    s.show(o, False)
    return new, checks.mesh_qc(new)


def skin_from_sections(filepath):
    from .core import read_json

    cf = s.cfg()
    s.ensure_print()
    p = read_json(filepath)
    if p.get("schema") != "mfw.sections/1":
        raise ValueError("请导入工坊截面 JSON")
    v, f = so.ellipse_body(p["rows"], max(2, cf.round_steps), 64)
    m = add_solid(so.build(v, f), p.get("title", "连续内体"), "BODY")
    s.select(m)
    return m


def cut(o, p, n, style="D", d=3.2, h=3.6, fit=0.2, axial=0.28, wall=0.45):
    s.ensure_print(o)
    m = solid(o)
    l, r = so.split(m, p, n, style, d, h, fit, axial, wall)
    role = o.get("mfw_role", "OTHER")
    meta = dict(split_style=style, split_normal=n.tolist(), split_point=p.tolist())
    label = o.get("mfw_recipe_name", o.name)
    a = add_solid(l, "负侧 · " + label, role, **meta)
    b = add_solid(r, "正侧 · " + label, role, **meta)
    from . import assembly

    assembly.route_keys([a, b], [{b: unit(n) * max(10.0, h + 4.0)}])
    s.stash([o])
    s.select(a, b)
    return a, b


def join_selected(objects=None):
    objects = objects or [o for o in s.C.selected_objects if o.type == "MESH"]
    if len(objects) < 2:
        raise ValueError("请同时选择需要合并的两件以上实体")
    s.ensure_print(*objects)
    parts = [solid(o) for o in objects]
    m = so.batch(parts)
    if len([v for v in m.decompose() if v.volume() > 1.0e-7]) != 1:
        raise ValueError("实体彼此悬空，请保留为独立件或先连接")
    new = add_solid(m, s.cfg().title_part, s.cfg().purpose)
    s.stash(objects)
    s.select(new)
    return new


def base(o=None, diameter=74, height=5, kind="BEVEL", xy=None, z=None):
    s.ensure_print(o)
    if xy is None or z is None:
        v = s.vertices(o)
        bottom = v[:, 2].min()
        if z is None:
            z = bottom
        contact = v[v[:, 2] < bottom + 0.8]
        if xy is None:
            xy = (contact.min(0)[:2] + contact.max(0)[:2]) * 0.5
    p = np.r_[xy, z]
    b = add_solid(
        so.circle_plate(diameter, height, kind).translate(p), "底座 · " + s.cfg().title, "BASE", group="35 底座与支撑"
    )
    b["mfw_top_mm"] = float(z)
    s.select(b)
    return b


def compare_routes(
    d,
    cut,
    up=(0, 0, 1),
    axis=(1, 0, 0),
    wall=0.84,
    play=0.22,
    rows=74,
    extra=0.08,
    tol=0.003,
    kerf=0.05,
    label="袜段",
    check=True,
):
    """Make clamshell + smooth core and single-surface options from exactly one patch.
    The datum trim excludes multiple irregular end openings, e.g. a shoe-covered toe."""
    up = unit(up)
    axis = unit(np.array(axis) - up * np.dot(axis, up))
    if norm(axis) < 0.99:
        raise ValueError("开合方向不能沿截面轴")
    v, f, idx, src = so.weld(d["v"], d["f"], tol)
    shell = so.shell(v, f, wall, "IN")
    if np.max(np.abs(shell["v"][: len(v)] - v)) > 1.0e-8:
        raise ValueError("外形发生移动")

    def keep(m):
        return so.check(m.trim_by_plane(up, float(cut)), "截面")

    # Use identical open contours and keep the original exterior as the trim datum.
    overall = keep(so.build(*so.capped(v, f)))
    layer = keep(so.build(shell["v"], shell["f"]))
    inside = keep(so.build(*so.capped(shell["v"][len(v) :], f)))

    def examined(m):
        results = checks.verify(*so.extract(m), limit=s.cfg().limit, samples=2600)[0]
        if (not results["exportable"]) or results.get("solids", 1) != 1:
            raise ValueError("截取结果存在重叠、开口或不相连的壳，请调整切口。" + checks.notice(results))
        return results

    rep = examined(overall)
    report = examined(layer)
    skinv, skinf, rec = checks.fit_skin(inside, layer, extra, play, axis=up, rows=rows, angular=48)
    body = so.build(skinv, skinf)
    bqc = examined(body)
    if not rec["clear"]:
        raise ValueError("内体仍有干涉或间隙不足，请调整近端切口")
    ctl = np.array(rec["sections"])
    guide = ctl[:, [1, 2, 0]] @ so.frame(up).T
    j = np.argmax(np.prod(ctl[:, 3:], axis=1))
    if j > len(guide) * 0.64:
        guide[j:] -= np.outer((guide[j:] - guide[j]) @ axis, axis)
    neg, pos = so.guided_parting(layer, guide, axis, up, kerf)
    nqc = examined(neg)
    pqc = examined(pos)
    objs = {"内体": body, "负半壳": neg, "正半壳": pos}
    results = {
        "schema": "mfw.outfit/1",
        "part": label,
        "cut_mm": float(cut),
        "wall_mm": float(wall),
        "kerf_mm": float(kerf),
        "play_mm": float(play),
        "original_vertices": len(v),
        "max_outer_change_mm": float(norm(shell["v"][: len(v)] - v).max()),
        "core": rec,
        "A": {"body": bqc, "negative": nqc, "positive": pqc},
        "B": rep,
        "shell": report,
        "pairs": checks.pairs(objs, max(play * 1.5, 0.5)),
        "routes": [],
    }
    if check:
        length = float(np.ptp(v @ axis) + 2)
        for name, mover, other, sg in [
            ("负半壳", neg, {"内体": body}, -1),
            ("正半壳", pos, {"内体": body, "负半壳": neg}, 1),
        ]:
            results["routes"].append(checks.travel({name: mover}, other, sg * axis, length, 25))
    results["passed_geometry"] = all(not pair["conflict"] for pair in results["pairs"])
    results["passed_path"] = bool(check) and all(
        q["clear_samples"] and not q["sweep_warning"] for q in results["routes"]
    )
    return [body, neg, pos], [overall], results


def create_compare(o, d, cut, **kw):
    s.ensure_print(o)
    body, one, report = compare_routes(d, cut, **kw)
    title = report["part"]
    assembled = {}
    for route, parts, labels in [("A", body, ["素体", "负半壳", "正半壳"]), ("B", one, ["衣身一体"])]:
        obs = []
        for i, (m, k) in enumerate(zip(parts, labels)):
            kind = "BODY" if route == "A" and not i else "SOCK"
            obj = add_solid(
                m,
                f"{route} · {title} · {k}",
                kind,
                group=f"31 {route} · " + ("独立衣壳" if route == "A" else "局部一体"),
            )
            obj["mfw_route"] = route
            obj["mfw_comparison"] = title
            obj["mfw_from"] = o.name
            obj["mfw_component"] = k
            obj["mfw_separate"] = unit(kw.get("axis", [1.0, 0.0, 0.0])).tolist()
            if route == "B":
                s.show(obj, False)
            obs.append(obj)
        assembled[route] = obs
    s.show(o, False)
    s.select(*assembled["A"])
    dest = save(s.step("06 结构对照") / "两种路线.json", report)
    s.record(
        "衣装试装",
        "已生成两种结构 · 间隙 %.3f mm · %s"
        % (report["core"]["achieved_mm"], "平移通过" if report["passed_path"] else "装入路径待查"),
        [dest],
    )
    return assembled, report


def switch_route(name):
    items = [o for o in s.members() if o.get("mfw_comparison") and not o.get("mfw_superseded")]
    if not items:
        raise ValueError("请先生成 A/B 或载入完整结构套装")
    shown = []
    for o in items:
        state = o.get("mfw_route") == name
        s.show(o, state)
        if state:
            shown.append(o)
    if shown:
        s.select(*shown)
        s.shading("MATERIAL", shown[0])
    s.cfg().route = name
    return shown


def guide_cut(o, skin, axis=(1.0, 0, 0), up=(0.0, 0.0, 1.0), kerf=0.05):
    import json

    s.ensure_print(o, skin)
    if not skin or not skin.get("mfw_sections"):
        raise ValueError("请在「另一件」选择沿截面生成的内体")
    p = np.asarray(json.loads(skin["mfw_sections"]))[:, [1, 2, 0]] @ so.frame(up).T
    a, b = so.guided_parting(solid(o), p, axis, up, kerf)
    obj = [add_solid(m, k + " · " + o.name, o.get("mfw_role", "GARMENT")) for k, m in zip(["负半", "正半"], [a, b])]
    s.stash([o])
    s.select(*obj)
    return obj

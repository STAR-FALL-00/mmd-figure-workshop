# SPDX-License-Identifier: GPL-3.0-or-later
"""Place a short key across an air gap, a keyed plinth, and decals on a printed receiver."""

from pathlib import Path
from mathutils import Vector
import bpy, numpy as np
from . import studio as s, solid as so, assembly as aa, parts, checks, exchange, pattern as pat, page
from .core import unit, norm, bound, save, table, encode, write, digest


def padded(o, d, amount=0.82, axis=None):
    s.ensure_print(o)
    v, f, *_ = so.weld(d["v"], d["f"], s.cfg().seam)
    src = so.build(v, f)
    axis = np.linalg.eigh(np.cov(v.T))[1][:, 0] if axis is None else unit(axis)
    thick = so.pad(src, axis, amount)
    q, selfp, th = checks.verify(*so.extract(thick), s.cfg().limit)
    if not q["exportable"]:
        raise ValueError("加固后存在穿面。请改用分区加固，或沿另一方向补厚")
    obj = parts.add_solid(thick, s.cfg().title_part + " · 定向加固", s.cfg().purpose)
    obj["mfw_sweep_mm"] = amount
    obj["mfw_axis"] = axis.tolist()
    s.object_mode()
    s.show(o, False)
    s.select(obj)
    s.shading("SINGLE", obj)
    file = save(s.step("05 闭合薄件") / "定向加固.json", dict(axis=axis, delta=amount, report=q))
    s.record("定向加固", "轮廓投影保持 · 定向增厚 %.2f mm" % amount, [file])
    return obj


def bridge_insert(
    body, moving, origin, axis, style="D", diameter=2.4, depth=3.6, fit=0.2, axial=0.25, gap=0.15, wall=0.8
):
    """Bridge air, then key into a closed socket. Origin must be INSIDE the root of the attachment."""
    o = np.asarray(origin, float)
    z = unit(axis)
    bound(diameter, 0.8, 20.0)
    bound(depth, 0.5, 18.0)
    if style not in ("D", "ROUND"):
        raise ValueError("跨间隙连接选择圆销或 D 形销")
    if moving.winding_number(o[None, :])[0] < 0.5:
        raise ValueError("起点须在挂件实体的根部内侧")
    tree = checks.bvh(*so.extract(body))
    p, n, idx, dist = tree.ray_cast(Vector(o), Vector(z), 60.0)
    if p is None:
        raise ValueError("沿指定方向没有遇到主体")
    p = np.array(p)
    if np.dot(np.array(n), z) > -0.47:
        raise ValueError("入射过斜，调整销轴方向")
    r = diameter / 2
    # One tapered collar embedded into the mobile piece and one shorter D-profile pin.
    shaft = so.align(so.plug(style, r, depth, float(dist) + 0.25), p, z)
    socket = so.align(so.plug(style, r, depth, float(dist) + 0.28, fit, axial), p, z)
    collar = so.align(so.cylinder(r * 1.27, -0.35, max(0.20, float(dist) - 0.42), r * 1.13), o, z)
    collar = so.check(collar)
    # If the pad consists of small slivers, a conservative shortened shank avoids bridging the clearance.
    try:
        if collar.min_gap(body, gap + 0.1) < gap:
            collar = so.check(so.align(so.cylinder(r * 1.26, -0.32, max(0.12, float(dist) - 0.4), r * 1.13), o, z))
            remaining = collar.trim_by_plane(-z, -np.dot(p, z) + 0.36)
            collar = so.check(remaining)
    except Exception:
        pass
    shoulder_gap = collar.min_gap(body, gap + 0.02)
    if shoulder_gap < gap * 0.8:
        vertices = so.extract(collar)[0]
        near = []
        for v in vertices:
            hit, n, j, d = tree.ray_cast(Vector(v - z * dist), Vector(z), 80.0)
            if hit is not None:
                near.append(np.dot(np.array(hit) - o, z))
        if not near:
            raise ValueError("销孔落在尖锐边缘")
        collar = so.align(so.cylinder(r * 1.2, -0.32, max(0.12, min(near) - gap), r * 1.08), o, z)
    gauge = so.align(so.cylinder(r + fit + wall, depth - 0.5, depth + axial + wall), p, z)
    if so.overlap(gauge, body) < gauge.volume() * 0.998:
        raise ValueError("孔底余量不足，减小入孔深度")
    fixed = so.check(body - socket)
    mounted = so.batch([moving, shaft, collar])
    if len(mounted.decompose()) != 1:
        raise ValueError("挂件根部悬空，请移动起点")
    vol = so.overlap(mounted, fixed)
    margin = mounted.min_gap(fixed, fit + 0.05)
    if vol > 1.0e-5 or margin < min(0.1, fit * 0.45):
        raise ValueError("接头有穿入或间隙过小，调整方向")
    return (
        fixed,
        mounted,
        dict(
            origin=o,
            axis=z,
            mouth=p,
            diameter=diameter,
            depth=depth,
            root_distance=dist,
            fit=fit,
            axial=axial,
            achieved_mm=margin,
        ),
    )


def apply_connector(body, moving, p, n):
    c = s.cfg()
    if body == moving or not body:
        raise ValueError("在「另一件」中指定承孔主体，选中挂件并把游标放到根部")
    s.require_active(body)
    s.ensure_print(body, moving)
    aa.precheck([body, moving])
    a, b, r = bridge_insert(
        parts.solid(body), parts.solid(moving), p, n, c.connector, c.pin_d, c.pin_h, c.fit, c.axial, wall=c.limit
    )
    q = checks.travel({"挂件": b}, {"主体": a}, -unit(n), c.distance, c.samples)
    if not q["clear_samples"] or q["sweep_warning"]:
        raise ValueError("新挂件装入有阻挡，换下销方向")
    o = parts.add_solid(a, "承孔 · " + body.name, body.get("mfw_role", "BODY"))
    t = parts.add_solid(b, "挂件 · " + moving.name, moving.get("mfw_role", "OTHER"))
    aa.route_keys([o, t], [{t: -unit(n) * c.distance}])
    s.stash([body, moving])
    s.select(o, t)
    path = save(s.step("08 挂件连接") / "配合.json", dict(geometry=r, assembly=q))
    s.record("挂件连接", "实测间隙 %.3f mm" % r["achieved_mm"], [path])
    return o, t


def reproject(d, carrier, axis=(0.0, 1.0, 0.0)):
    tree = checks.bvh(*so.extract(carrier))
    z = unit(axis)
    dst = []
    for p in d["v"]:
        hit, n, j, dist = tree.ray_cast(Vector(p - z * 6.0), Vector(z), 12.0)
        if hit is None:
            raise ValueError("贴片未命中承载表面")
        dst.append(hit[:])
    v = np.array(dst, float)
    return dict(d, v=v), norm(v - d["v"])


def puff_build(body, wing_r, wing_l, bow, pearl, thick=0.82, fit=0.20, axial=0.25):
    """Profile for the source-locked Sunna companion. All surfaces are millimetre PMX coordinates."""
    b = body
    # A small concealed neck under the bow connects both lobes to the body.
    stub = so.align(so.cylinder(1.11, -0.28, 2.6), [0.13086, -12.82, 58.18], [0, 1, -0.18])
    b = so.batch([b, bow, stub])
    if len(b.decompose()) != 1:
        raise ValueError("蝴蝶结根部未接合")
    wings = []
    report = {}
    for j, (key, wi, sign) in enumerate([("右翼", wing_r, -1), ("左翼", wing_l, 1)]):
        v, f = so.extract(wi)
        axis = np.linalg.eigh(np.cov(v.T))[1][:, 0]
        padded = so.pad(wi, axis, thick)
        center = np.array([0.13086 + 15.65 * sign, 8.34, 46.54])
        if not padded.winding_number(center[None])[0]:
            center = v[np.argmin(norm(v - center))]
        approach = unit([-sign, -0.47, -0.08])
        b, part, r = bridge_insert(b, padded, center, approach, "D", 2.44, 3.5, fit, axial)
        wings.append(part)
        report[key] = dict(
            r,
            before=checks.verify(v, f)[0]["walls"],
            reinforced=checks.verify(*so.extract(padded))[0]["walls"],
            sweep_mm=thick,
            sweep_axis=axis,
        )
    pc = np.asarray(so.extract(pearl)[0]).mean(axis=0)
    z = unit([0, -0.48, 1.0])
    up = [1.0, 0.138, 0.0]
    # D profile through original pearl and tail, only core material removed on the inside.
    seat = pc + z * 9.225
    tip = b.trim_by_plane(-z, -np.dot(z, seat) + 0.068)
    hole = so.align(so.plug("D", 1.39, 5.35, 0.44, fit, axial), seat, z, up)
    plug = so.align(so.plug("D", 1.39, 5.35, 9.18), seat, z, up)
    tail = so.check(b.trim_by_plane(z, np.dot(z, seat)) - hole)
    h = -3.65
    cc = pc + (h - pc[2]) / z[2] * z
    base = so.circle_plate(67.0, 7.8, "BEVEL").translate((0.13, 4.0, h))
    pin = so.align(so.plug("D", 1.95, 4.92, 0.25), cc, -z, up)
    socket = so.align(so.plug("D", 1.95, 4.92, 2.7, fit, axial), cc, -z, up)
    post = so.align(so.cylinder(1.95, -1.3, norm(pc - cc) + 0.16, 1.46), cc, z, up)
    # Match the cylindrical insertion below the tilted collar too.
    key = so.align(so.plug("D", 1.95, 4.92, norm(pc - cc) + 0.08), cc, -z, up)
    post = so.check(post ^ key)
    stem = so.batch([pearl, plug, post, pin, tip])
    final_base = so.check(base - socket)
    pieces = {
        "P01_泡泡与发结": tail,
        "P02_右翼": wings[0],
        "P03_左翼": wings[1],
        "P04_尾珠与撑杆": stem,
        "P05_双阶底座": final_base,
    }
    report["支撑"] = dict(
        axis=z,
        pearl_center=pc,
        base_top_mm=h,
        base_id_diameter=3.9,
        post_pin_diameter=2.78,
        pitch_mm=fit,
        axial_mm=axial,
        visible_seam_mm=0.068,
        note="外观接缝为两肩面间距，D 形插销和孔另计单侧配合、孔底余量。",
    )
    tests = []

    def trial(mobile, installed, direction, length):
        q = checks.travel({k: pieces[k] for k in mobile}, {k: pieces[k] for k in installed}, direction, length, 20)
        q.update(moving=mobile, fixed=installed)
        tests.append(q)

    idx = list(pieces)
    trial(idx[1:2], idx[:1], -report["右翼"]["axis"], 28.0)
    trial(idx[2:3], idx[:2], -report["左翼"]["axis"], 28.0)
    trial(idx[3:4], idx[4:], z, 15.0)
    trial(idx[:3], idx[3:], z, 37.0)
    report.update(
        paths=tests,
        gaps=checks.pairs(pieces, 0.55),
        path_clear=all(t["clear_samples"] and not t["sweep_warning"] for t in tests),
    )
    return pieces, report


def onto(ds, carrier, axis=(0.0, 1.0, 0.0), max_gap=2.0):
    """Clip artwork triangles to receiver triangles, front to back in a local orthographic projection.
    Earlier source patches win where artwork overlaps. Cull the back of closed receivers.
    Reject folds rather than stretching a second surface through the first.
    """
    import shapely as sh

    if not ds or sum(len(d["f"]) for d in ds) > 9000:
        raise ValueError("请限制在一块局部图案内")
    if any(d.get("uv") is None for d in ds):
        raise ValueError("贴片需要 UV")
    v, f = so.extract(carrier)
    z = unit(axis)
    ref = np.eye(3)[np.argmin(abs(z))]
    x = unit(ref - z * np.dot(ref, z))
    y = np.cross(x, z)
    xy = np.column_stack([x, y])
    board = v @ xy
    surface = board[f]
    m = surface[:, 1:] - surface[:, 0:1]
    ok = np.linalg.det(m) > 1.0e-7
    source = np.concatenate([d["v"] for d in ds])
    coords = source @ xy
    ok &= (surface.max(1) >= coords.min(0)).all(1) & (surface.min(1) <= coords.max(0)).all(1)
    faces = f[ok]
    target = surface[ok]
    if not len(target):
        raise ValueError("投射方向未穿过承载件")
    polys = sh.polygons(target)
    ix = sh.STRtree(polys)

    def bary(pt, tri):
        a = (pt - tri[0]) @ np.linalg.inv(tri[1:] - tri[:1])
        return np.column_stack([1.0 - a.sum(1), a])

    vs = []
    uv = []
    ids = []
    refpol = []
    error = []
    mask = None
    skipped = 0.0
    carrier_ids = []
    barycentric = []
    for d in ds:
        tri = d["v"][d["f"]]
        layer = tri @ xy
        batch = sh.polygons(layer)
        region = sh.union_all(batch)
        if sum(sh.area(batch)) - region.area > 1.0e-4:
            raise ValueError("贴片从当前方向自重叠，请拆开选择或旋转轴向")
        if mask is not None:
            skipped += float(region.intersection(mask).area)
        for j, patch in enumerate(batch):
            if mask is not None:
                patch = patch.difference(mask)
            if patch.area < 1.0e-8:
                continue
            for i in sorted(ix.query(patch)):
                shape = patch.intersection(polys[i])
                if shape.area < 1.0e-8:
                    continue
                for p in sh.get_parts(sh.constrained_delaunay_triangles(shape)):
                    if p.area < 1.0e-9:
                        continue
                    pt = np.array(p.exterior.coords[:3], float)
                    if np.linalg.det(pt[1:] - pt[:1]) < 0:
                        pt = pt[::-1]
                    where = bary(pt, layer[j])
                    weights = bary(pt, target[i])
                    points = weights @ v[faces[i]]
                    diff = norm(points - where @ tri[j])
                    if np.min(diff) > max_gap:
                        continue
                    if np.max(diff) > max_gap + 0.0001:
                        raise ValueError("部分点距离承载件过远，请拆开或修改投射方向")
                    carrier_ids.append(i)
                    barycentric.append(weights)
                    vs.append(points)
                    uv.append(where @ d["uv"][j])
                    ids.append(d["ids"][j])
                    refpol.append(d["poly"][j])
                    error.append(diff)
        mask = region if mask is None else mask.union(region)
    if not vs:
        raise ValueError("贴片未命中承载件，请调整方向或允许距离")
    triangles = np.array(vs)
    covered = float(sh.area(sh.polygons(triangles @ xy)).sum())
    if abs(covered - mask.area) > max(0.0001, mask.area * 0.0002):
        raise ValueError("存在漏投或重复命中，检查承载面的凹槽、方向和局部跨度")
    # Relax the carrier's original triangles first, then interpolate clipped artwork.
    # Narrow slivers at an intersection carry the metric of the underlying face.
    ids_f, tri_map = np.unique(carrier_ids, return_inverse=True)
    pts, grid = np.unique(faces[ids_f].ravel(), return_inverse=True)
    grid = grid.reshape(-1, 3)
    base = v[pts]
    flat = pat.relax((base - base.mean(0)) @ xy, base, grid)
    placed = np.einsum("bij,bjk->bik", np.array(barycentric), flat[grid[tri_map]])
    return dict(
        v=triangles.reshape(-1, 3),
        carrier_xy=placed.reshape(-1, 2),
        f=np.arange(len(vs) * 3).reshape(-1, 3),
        uv=np.array(uv),
        ids=np.array(ids),
        poly=np.array(refpol),
        mats=ds[0]["mats"],
    ), dict(
        source_count=len(ds),
        occluded_mm2=skipped,
        max_offset_mm=float(np.max(error)),
        area_mm2=covered,
        faces=len(vs),
        axis=z,
    )


def make_decal(o):
    c = s.cfg()
    receiver = c.part
    if not receiver or o == receiver:
        raise ValueError("选择原图案并在「另一件」指定承载实体")
    s.require_active(receiver)
    s.ensure_print(o, receiver)
    aa.precheck([o, receiver])
    d = parts.patch(o)
    ds = [s.compact(d, p) for p in so.parts(d["v"], d["f"], c.seam)]
    p, n = parts.boundary_axis()
    s.object_mode()
    q, r = onto(ds, parts.solid(receiver), n, c.distance)
    dest = s.step("07 承载面转印")
    save(dest / "贴合复核.json", r)
    return pat.develop(
        o,
        q,
        kind=c.flatten,
        auto_cut=c.auto_cut,
        dpi=c.dpi,
        bleed=c.bleed,
        limit=c.split_limit,
        preview=c.show_guide,
        folder=dest,
        label=c.title_part,
    )


def readback_travel(dir, plan):
    """Do the same tests against *each* delivery format after its own canonical read."""
    dir = Path(dir)
    solid_sets = {}
    for p in dir.glob("*.3mf"):
        solid_sets["3MF"] = {i["name"]: so.build(i["v"], i["f"], False) for i in exchange.iter3mf(p, strict=True)}
    if (dir / "STL").exists():
        solid_sets["STL"] = {
            p.stem.split("_", 1)[1]: so.build(*exchange.stl_read(p), False)
            for p in sorted((dir / "STL").glob("*.stl"))
        }
    if not solid_sets:
        raise ValueError("请先输出零件")
    report = {}
    for fmt, g in solid_sets.items():
        rows = []
        for t in plan:
            q = checks.travel({k: g[k] for k in t["moving"]}, {k: g[k] for k in t["fixed"]}, t["axis"], t["end"], 20)
            q.update(moving=t["moving"], fixed=t["fixed"])
            rows.append(q)
        pairs = checks.pairs(g, 0.6)
        segments = [{k: np.array(step["axis"]) * step["end"] for k in step["moving"]} for step in plan[::-1]]
        sequence = aa.check_sequence(g, segments, samples=12)
        report[fmt] = dict(
            paths=rows,
            pairs=pairs,
            sequence=sequence,
            clear=sequence["clear"]
            and all(t["clear_samples"] and not t["sweep_warning"] for t in rows)
            and not any(p["conflict"] for p in pairs),
        )
    save(dir / "导出后装配路径.json", report)
    if not all(r["clear"] for r in report.values()):
        raise ValueError("导出的零件存在装配干涉，请查看回读报告")
    return report


def puff():
    c = s.cfg()
    o = s.model()
    s.ensure_print(o)
    aa.precheck([o])
    if (
        c.source_sha != "634b33718ccb5df28028c0fdcaa1d7cb31a55538df86e7563683fcb1c4742bee"
        or abs(c.model_mm - 10.0) > 1.0e-6
    ):
        raise ValueError("这套插销位置只对应本机千夏包的泡泡.pmx，需原始尺寸")
    if any(o.get("mfw_view_set") == "PP" for o in s.members()):
        raise ValueError("已完成泡泡，请从原包重新运行")
    s.object_mode()
    solids = []
    for j in range(1, 6):
        d = parts.patch(o, "ISLAND", "0", j, 0.003)
        v, f, *_ = so.weld(d["v"], d["f"], 0.003)
        solids.append(so.build(v, f))
    pieces, plan = puff_build(*solids, thick=c.thickness, fit=c.fit, axial=c.axial)
    if not plan["path_clear"]:
        raise ValueError("装配有阻挡，建议从默认设置开始")
    dest = s.step("07 双眼原位转印")
    papers = []
    guides = []
    eyes = []
    body = pieces["P01_泡泡与发结"]
    for j, tag in [(1, "L_左眼"), (2, "R_右眼")]:
        d, r = onto([parts.patch(o, "ISLAND", "1", i, 0.003) for i in (j, j + 2)], body)
        a = pat.flatten(d, limit=4.0)
        if not a["stats"]["ok"]:
            raise ValueError("展开时变形过大，请检查源文件与尺寸")
        art = pat.export_patch(a, dest / "分片", tag, c.dpi, c.bleed)
        art["file"] = dest / "分片" / (tag + "_净.png")
        guide = pat.bake_guide(a, art, tag, offset=0.055)
        guide.data.materials[0].diffuse_color = (0.98, 0.96, 0.94, 1)
        guides.append(guide)
        papers.append((tag, a, art))
        eyes.append(dict(label=tag, surface=r, distortion=a["stats"]))
    page.packet(dest, papers, c.credit, c.copies, c.mirror)
    save(
        dest / "实体转印复核.json",
        dict(
            eyes=eyes,
            note="两个眼片均已合并各自的泪滴，使用白底水贴纸或支持白墨的服务。透明水贴纸配普通彩色打印机无法形成白色。",
        ),
    )
    aa.tag(guides, "PP_face")
    items = []
    for (k, g), col in zip(pieces.items(), ["#EE91A2", "#F4F2EF", "#F4F2EF", "#EE91A2", "#98B2CB"]):
        obj = parts.add_solid(g, k, "OTHER", col)
        items.append(obj)
    aa.tag(items, "PP")
    aa.only(items + guides, "MATERIAL")
    names = {k: o.name for k, o in zip(pieces, items)}
    for step in plan["paths"]:
        for side in ("moving", "fixed"):
            step[side] = [names[k] for k in step[side]]
    sequence = [
        {o: np.array(step["axis"]) * step["end"] for o in items if o.name in step["moving"]}
        for step in plan["paths"][::-1]
    ]
    aa.route_keys(items, sequence, {o: items[0] for o in guides})
    s.select(*items)
    c.tab = "LAB"
    c.lab_page = "QUICK"
    dest = s.step("09 泡泡 · 五件")
    save(dest / "装配设计.json", plan)
    report = exchange.export_scene(items, dest, title="泡泡 · 五件")
    result = readback_travel(dest, plan["paths"])
    write(
        dest / "装配顺序.txt",
        """泡泡  ·  五件结构 / 个人研究
原型是《绝区零》千夏包内的泡泡.pmx。模型制作 观海子，版权归 miHoYo 及原权利人。
保留同一装配坐标。P02 是角色自己的右翼，在正面图左侧。顺序可先做上部组件，再做底部组件。
1   将 P02 和 P03 的 D 形销分别沿自身轴向插入 P01 翼根孔，先右后左。
2   沿倾斜的支撑轴将 P04 末端插入 P05 阶梯底座。圆珠与杆在同一个打印件内。
3   保持轴线不变，将组好的 P01 至 P03 装在 P04 上端。不要垂直硬压。先干装再决定是否点胶。
    尾部肩面留缝 0.068 mm。这个外观缝和销孔侧隙是两处尺寸，按实际材料检查端面与销孔。
4   双眼属于水贴，单独印刷。贴好后按实际耗材试验保护层。请用白底水贴纸或白墨。
导出后装配路径.json 中的方向均从装配位向外。装入时方向相反。尺寸单位毫米。
未切片，未做实物载荷和耐久验证。检查翅尖、发结、斜插销层向和外壁。不得转发角色文件或商用。""",
    )
    s.record("泡泡", f"五件 · 双眼转印 · {len(result)} 种格式装配回读 · " + report["status"], [dest])
    return items

# SPDX-License-Identifier: GPL-3.0-or-later
"""Cut graphic contours before adding height. A crest is flat and has real side walls."""

from pathlib import Path
import numpy as np
from PIL import Image, ImageFilter
import math, shapely
from .core import valid, bound, unit, norm, write, save, digest
from . import solid as so, pattern as pat, paint, checks


def polygon_regions(a):
    for p in shapely.get_parts(a):
        if p.geom_type == "Polygon" and p.area > 1.0e-8:
            yield p
        elif p.geom_type in ("GeometryCollection", "MultiPolygon"):
            yield from polygon_regions(p)


def pixels_to_region(mask, r, tolerance=0.025, minimum=0.01):
    """Run length masks retain voids, corners, and nested islands. Coordinates change to mm."""
    import shapely.affinity

    arr = np.asarray(mask, bool)
    moves = np.diff(np.pad(arr.astype(np.int8), [(0, 0), (1, 1)]), axis=1)
    y, x = np.where(moves > 0)
    yy, x1 = np.where(moves < 0)
    if len(y) > 160000:
        raise ValueError("花纹过碎，请降低采样或先简化遮罩")
    if not len(y):
        raise ValueError("遮罩没有命中目标颜色，检查阈值或反相")
    united = shapely.union_all(shapely.box(x, y, x1, y + 1), grid_size=1.0)
    g = shapely.affinity.affine_transform(united, [r["pitch"], 0, 0, -r["pitch"], *r["start"]])
    g = shapely.simplify(g, max(r["pitch"] * 0.58, tolerance), preserve_topology=True)
    pieces = [p for p in polygon_regions(g) if p.area >= minimum]
    if not pieces:
        raise ValueError("仅有孤立噪点，检查最小面积阈值")
    return shapely.union_all(pieces)


def contour(
    a,
    source="DETAIL",
    file=None,
    level=0.05,
    invert=False,
    color=(0.5, 0.52, 0.71),
    tol=0.08,
    dpi=450,
    minimum=0.08,
    broaden=0.0,
    edge=0.1,
    directory=None,
):
    if not a["stats"]["ok"]:
        raise ValueError("纸样变形或重叠超限，请先划分衣片")
    image = None
    if source == "MASK":
        if not file or not Path(file).is_file():
            raise ValueError("请选择与原图同 UV 的灰度遮罩")
        with Image.open(file) as im:
            if im.width * im.height > 96000000:
                raise ValueError("遮罩过大")
            image = np.array(im.convert("RGBA"))
    r = pat.pixels(a, dpi, 0, image, "mask")
    vals = np.asarray(r["original"], float) / 255.0
    if source == "ALPHA":
        mask = vals[:, :, 3] >= level
    elif source == "COLOR":
        mask = norm(vals[:, :, :3] - np.asarray(color)[None, None, :]) <= tol
    elif source in ("MASK", "DETAIL", "LINES"):
        lum = vals[:, :, :3] @ [0.2126, 0.7152, 0.0722]
        if source == "MASK":
            mask = lum >= level
        else:
            # Local contrast isolates dark printed strokes without turning baked shading into geometry.
            valid = (r["owner"] >= 0) & (vals[:, :, 3] > 0.28)

            def low(x):
                return (
                    np.array(
                        Image.fromarray(np.rint(np.clip(x, 0, 1) * 255).astype("u1")).filter(
                            ImageFilter.GaussianBlur(radius=0.48 / r["pitch"])
                        ),
                        float,
                    )
                    / 255.0
                )

            bg = low(lum * valid) / np.maximum(low(valid), 0.02)
            mask = (np.abs(lum - bg) if source == "LINES" else ((lum - bg) if invert else (bg - lum))) >= level
    else:
        raise ValueError("未识别的纹样提取方式")
    if invert and source not in ("DETAIL", "LINES"):
        mask = ~mask
    mask = mask & (r["owner"] >= 0) & (vals[:, :, 3] > 0.22 if source != "ALPHA" else True)
    if directory:
        dest = Path(directory)
        dest.mkdir(exist_ok=True, parents=True)
        Image.fromarray((mask * 255).astype("u1")).save(dest / "阈值选区.png")
        r["original"].save(dest / "原图采样.png")
    g = pixels_to_region(mask, r, minimum=minimum)
    if broaden > 0:
        g = g.buffer(broaden, join_style="mitre", mitre_limit=2.0)
    if edge > 0:
        g = g.intersection(a["region"].buffer(-edge, join_style="mitre"))
    else:
        g = g.intersection(a["region"])
    g = shapely.union_all([p for p in polygon_regions(g) if p.area >= minimum])
    g = shapely.simplify(g, 0.027, preserve_topology=True)
    if g.is_empty:
        raise ValueError("没有剩余凸纹，请减小离边距离")
    if directory:
        write(dest / "轮廓.svg", svg_contour(a, g))
    return g


def svg_contour(a, g):
    w, h = a["xy"].max(0)

    def path(shape):
        return " ".join("M" + "L".join("%.5f %.5f" % (x, h - y) for x, y in q) + "Z" for q in pat.loops(shape))

    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}mm" height="{h}mm" viewBox="0 0 {w} {h}"><path d="{path(a["region"])}" fill="#eeeef3" fill-rule="evenodd"/><path d="{path(g)}" fill="#394963" fill-rule="evenodd"/></svg>'


def face_map(a, region):
    """Intersect the exact vector boundary with every physical triangle before lifting to 3D.
    The resulting surface retains the source triangulation and edge interpolation, including UV seams.
    """
    source = a["xy"][a["f"]]
    verts = a["v"][a["f"]]
    _, vn = so.normals(a["v"], a["f"])
    polys = shapely.polygons(source)
    hit = shapely.intersects(polys, region)
    shapes = shapely.intersection(polys[hit], region)
    batches = []
    idx = []
    for k, g in zip(np.flatnonzero(hit), shapes):
        if g.area < 1.0e-9:
            continue
        for z in polygon_regions(g):
            tr = shapely.constrained_delaunay_triangles(z)
            for t in shapely.get_parts(tr):
                if t.area < 1.0e-10:
                    continue
                q = np.array(t.exterior.coords)[:3]
                if not t.exterior.is_ccw:
                    q = q[[0, 2, 1]]
                batches.append(q)
                idx.append(k)
    if not batches:
        raise ValueError("没有图案与目标面相交")
    q = np.array(batches)
    idx = np.array(idx)
    triangles = source[idx]
    ab = (q - triangles[:, :1]) @ np.linalg.inv(triangles[:, 1:] - triangles[:, :1])
    W = np.concatenate((1.0 - ab.sum(2, keepdims=True), ab), axis=2)
    pts = (W @ verts[idx]).reshape(-1, 3)
    # Interpolate the displacement field affinely. Renormalizing after interpolation would
    # curve a planar subtriangle, causing sliver intersections along nearly straight contours.
    normal = (W @ vn[a["f"][idx]]).reshape(-1, 3)
    _, which, inv = np.unique(
        np.rint(q.reshape(-1, 2) * 1.0e6).astype(np.int64), axis=0, return_index=True, return_inverse=True
    )
    f = inv.reshape(-1, 3)
    keep = so.area(pts[which], f) > 1.0e-10
    return pts[which], f[keep], normal[which]


def relief(a, region, depth=0.32, wall=0.84, embed=0.14, inset=False, carrier=None):
    bound(depth, 0.01, 8.0, "雕刻深度")
    if wall < depth + 0.15 and inset:
        raise ValueError("凹刻后余厚不足，减小深度或加强背衬")
    v, f, normal = face_map(a, region)
    fn, _ = so.normals(a["v"], a["f"])
    pole = unit((fn * so.area(a["v"], a["f"])[:, None]).sum(0))
    if np.min(fn @ pole) > 0.65:
        normal = np.broadcast_to(pole, normal.shape)
    e, idx, st, num = so.edges(f)
    border = e[idx[st[num == 1]]]
    if (num > 2).any() or len(np.unique(border[:, 0])) != len(border):
        raise ValueError("轮廓存在点接触，请简化遮罩")
    top = embed if inset else depth
    bottom = -depth if inset else -min(wall * 0.32, embed)
    p = np.vstack((v + normal * top, v + normal * bottom))
    n = len(v)
    i, j = border.T
    sides = np.vstack((np.stack((j, i, i + n), 1), np.stack((j, i + n, j + n), 1)))
    mask = so.build(p, np.vstack((f, f[:, ::-1] + n, sides)))
    if carrier is None:
        raw = so.shell(a["v"], a["f"], wall, "IN")
        if len(checks.intersections(raw["v"], raw["f"])):
            raise ValueError("衣片内部自交，沿硬折先拆出可见表面")
        carrier = so.build(raw["v"], raw["f"])
    if so.overlap(carrier, mask) < 0.0001:
        raise ValueError("花纹未附着到实体上")
    result = so.check(carrier - mask if inset else carrier + mask, "图形雕刻")
    return result, mask, carrier


def hard_strip(line, normals, width=0.65, height=0.32, embed=0.12, closed=False):
    """Mitered, constant rectangular profile on a user edge chain."""
    p = np.array(line, float)
    z = unit(np.asarray(normals, float))
    if len(p) < 2 or np.any(norm(np.diff(p, axis=0)) < 1.0e-6):
        raise ValueError("路径太短或有重合点")
    a = unit(p - np.roll(p, 1, axis=0))
    b = unit(np.roll(p, -1, axis=0) - p)
    if not closed:
        a[0] = b[0]
        b[-1] = a[-1]
    x = unit(np.cross(unit(a + b), z))
    if np.any(norm(x) < 0.99):
        raise ValueError("路径打折或与法线平行")
    miter = np.clip((x * unit(np.cross(a, z))).sum(1), 0.34, 1.0)
    w = x * (0.5 * width / miter)[:, None]
    base = p - embed * z
    top = p + height * z
    ring = np.stack((base - w, base + w, top + w, top - w), axis=1)
    if not closed:
        v, f = so.loft(ring)
    else:
        idx = np.arange(len(p) * 4).reshape(-1, 4)
        n = np.roll(idx, -1, axis=1)
        nn = np.roll(n, -1, axis=0)
        m = np.roll(idx, -1, axis=0)
        f = np.stack((idx, n, nn, idx, nn, m), axis=2).reshape(-1, 3)
        v = ring.reshape(-1, 3)
    return so.build(v, f)


def selected_strip(o, width, height):
    from . import studio as s
    from .parts import add_solid

    s.ensure_print(o)
    if o.mode == "EDIT":
        o.update_from_editmode()
    if o.modifiers:
        raise ValueError("请先定格，随后在编辑模式选择一条边链")
    adj = {}
    for e in o.data.edges:
        if not e.select:
            continue
        x, y = e.vertices
        adj.setdefault(x, []).append(y)
        adj.setdefault(y, []).append(x)
    if not adj or max(map(len, adj.values())) > 2:
        raise ValueError("请选单条无分叉的边链")
    ends = [k for k, v in adj.items() if len(v) == 1]
    cur = ends[0] if ends else next(iter(adj))
    order = []
    while cur is not None:
        order.append(cur)
        cur = next((n for n in adj[cur] if n not in order), None)
    if len(order) != len(adj):
        raise ValueError("请逐条选择相连边线")
    s.object_mode()
    data = s.meshdata(o, normals=True)
    m = hard_strip(data["v"][order], data["vn"][order], width, height, closed=not ends)
    obj = add_solid(m, "硬边嵌条 · " + o.name, "ORNAMENT")
    s.select(obj)
    return obj


def cross_section(shape):
    geometry = shapely.orient_polygons(shape, exterior_cw=False)
    return so.mf.CrossSection([np.array(p[:-1], float) for p in pat.loops(geometry)])


def flat(shape, h, z=0.0):
    m = so.M.extrude(cross_section(shape), h).translate((0.0, 0.0, z))
    return so.check(m, "薄片")


def film(a, r, thickness=0.24, num=4, feature=0.42, fixed=None, face_down=True):
    """One flat base with bounded facet size on the decorated face; no terrain generated by texture luminance."""
    if not a["stats"]["ok"]:
        raise ValueError("纸样不满足伸缩要求")
    h = bound(thickness, 0.06, 5.0, "薄片厚度")
    visible_area = a["region"]
    step = max(0.12, feature * 0.52, math.sqrt(visible_area.area / 54000))
    shape = shapely.simplify(visible_area, 0.008, preserve_topology=True)
    g = flat(shape, h)
    t = g.refine_to_length(step)
    v, f = so.extract(t)
    if len(f) > 1100000:
        raise ValueError("细分过多，请拆小图案")
    verts = v[f]
    top = np.min(verts[:, :, 2], axis=1) > h - 0.00001
    if not top.any():
        raise ValueError("薄片没有有效正面")
    xy = verts[top, :, :2].mean(1)
    im = np.asarray(r["art"])
    uv = (xy - r["start"]) / np.array(r["mm"]) + [0.0, 1.0]
    rgba = paint.sample(im, uv)
    colors, idx = paint.classify(rgba[:, :3], so.area(v, f[top]), num, fixed)
    ids = np.zeros(len(f), int)
    ids[top] = idx
    if face_down:
        v[:, 1] = float(a["xy"][:, 1].max()) - v[:, 1]
        v[:, 2] = h - v[:, 2]
    return dict(
        v=v,
        f=f,
        ids=ids,
        colors=[(c, "薄片 %02d" % (i + 1)) for i, c in enumerate(colors)],
        step=step,
        h=h,
        front="-Z" if face_down else "+Z",
        name="等比彩色薄片",
    )


def strokes(a, document, directory=None):
    """Vector strokes drawn over texture pixels or physical XY. Repeated/mirrored UVs fan out naturally."""
    from .core import read_json

    q = read_json(document) if isinstance(document, (str, Path)) else document
    if q.get("schema") != "mfw.trace/1":
        raise ValueError("请选择工坊线稿 JSON")
    dims = q.get("pixels")
    if not isinstance(q.get("paths"), list) or not 1 <= len(q["paths"]) <= 2000:
        raise ValueError("线稿需要 1 至 2000 条线")
    if sum(len(r.get("xy", [])) for r in q["paths"]) > 60000:
        raise ValueError("线稿点数过多，请分段")
    if dims and q.get("texture_sha"):
        ids = np.unique(a["ids"])
        if len(ids) != 1:
            raise ValueError("线稿需要单一原图")
        source = paint.bitmap(a["mats"][ids[0]])
        if (
            source is None
            or list(source.shape[1::-1]) != dims
            or digest(np.ascontiguousarray(source).tobytes()) != q["texture_sha"]
        ):
            raise ValueError("当前表面和线稿使用了不同的原贴图")
    uv = a["uv"]
    tri = a["xy"][a["f"]]
    if dims and uv is None:
        raise ValueError("该网格没有源 UV")
    lookup = uv * [dims[0], -dims[1]] + [0, dims[1]] if dims else tri
    records = []
    outlines = []
    trees = shapely.STRtree(shapely.polygons(lookup))
    domain = a["region"].buffer(-bound(float(q.get("rim_mm", 0.1)), 0.0, 30.0, "留边"), join_style="mitre")
    for row in q["paths"]:
        path = shapely.LineString(valid(np.asarray(row["xy"], float)))
        actual = []
        if not dims:
            actual.append(path)
        else:
            for i in trees.query(path):
                v = lookup[i]
                inv = v[1:] - v[0]
                if abs(np.linalg.det(inv)) < 1.0e-10:
                    continue
                intersect = shapely.intersection(path, shapely.Polygon(v))
                for line in shapely.get_parts(intersect):
                    if line.geom_type != "LineString" or line.length < 1e-6:
                        continue
                    ab = (np.array(line.coords) - v[0]) @ np.linalg.inv(inv)
                    value = tri[i][0] + ab @ (tri[i][1:] - tri[i][0])
                    actual.append(shapely.LineString(np.round(value, 6)))
        if not actual:
            continue
        u = shapely.line_merge(shapely.union_all(actual))
        width = bound(float(row.get("width_mm", q.get("width_mm", 0.44))), 0.03, 30, "线宽")
        flat = u.buffer(width * 0.5, cap_style="flat", join_style="mitre", mitre_limit=3.0)
        flat = flat.intersection(domain)
        outlines.append(flat)
        records.append(dict(length_mm=u.length, area_mm2=flat.area, width_mm=width))
    if not outlines:
        raise ValueError("线稿未命中当前面岛")
    g = shapely.union_all(outlines, grid_size=1.0e-5)
    g = shapely.simplify(g, 0.012, preserve_topology=True)
    if g.is_empty:
        raise ValueError("留边过大或不在当前 UV")
    if directory:
        save(Path(directory) / "线稿定位.json", dict(recipe=q, measurements=records, area_mm2=g.area))
        write(Path(directory) / "轮廓.svg", svg_contour(a, g))
    return g


def apply(d, a=None, doc=None, label=None, inset=False, carrier_obj=None, dirpath=None, **kw):
    from . import studio as s, parts

    c = s.cfg()
    s.ensure_print(carrier_obj)
    a = a or pat.flatten(d, c.flatten, tol=c.seam, limit=c.split_limit)
    label = label or c.title_part
    dest = Path(dirpath) if dirpath else s.step("07 硬边纹样")
    if doc:
        g = strokes(a, doc, dest)
    else:
        g = contour(a, directory=dest, **kw)
    carrier = parts.solid(carrier_obj) if carrier_obj else None
    reserve = inset and c.reserve and carrier is None
    total = c.thickness + (c.sculpt_height if reserve else 0.0)
    result, mask, base = relief(a, g, c.sculpt_height, total, inset=inset, carrier=carrier)
    obj = parts.add_solid(result, label + (" · 凹刻" if inset else " · 平顶凸纹"), "ORNAMENT", group="32 硬边雕刻")
    s.select(obj)
    report = checks.mesh_qc(obj, c.limit, 6000)
    report.update(
        raised_mm=c.sculpt_height,
        wall_mm=total,
        requested_mm=c.thickness,
        reserved=bool(reserve),
        inset=inset,
        planar_area_mm2=g.area,
        added_volume_mm3=result.volume() - base.volume(),
        paths=len(list(polygon_regions(g))),
    )
    msg = checks.notice(report)
    if carrier is None:
        b = checks.backing(result, a, c.limit)
        report["backing"] = b
        if b["tested"]:
            msg += " · 背衬抽测 %.3f mm 起，低于阈值 %d/%d" % (b["min_projected_mm"], b["thin"], b["samples"])
        else:
            msg += " · " + b["reason"]
    save(dest / "硬纹几何.json", report)
    s.record("硬边纹样", msg, [dest])
    return obj, report


def make_film(a, r=None, thickness=0.24, cnt=4, feature=0.42):
    from . import studio as s

    c = s.cfg()
    s.ensure_print()
    r = r or pat.pixels(a, c.dpi, c.bleed)
    t = film(a, r, thickness, cnt, feature)
    mats = [s.material(n, clr) for clr, n in t["colors"]]
    obj = s.mesh_object(t["name"], "FILM", "66 平面薄片", mats=mats, v=t["v"], f=t["f"], ids=t["ids"])
    obj["mfw_front"] = t["front"]
    obj["mfw_thickness"] = thickness
    obj["mfw_base_codes"] = ",".join(c for c, _ in t["colors"])
    s.select(obj)
    s.shading("MATERIAL", obj)
    path = s.step("07 平面薄片")
    q = checks.mesh_qc(obj, min(0.85 * thickness, c.limit), 4000)
    save(
        path / "平片.json",
        dict(
            q,
            palette=t["colors"],
            pitch=t["step"],
            art_face=t["front"],
            thickness=thickness,
            notice="厚度按薄片设定。逐面 3MF 配色属于显示属性，需在切片器中确认实际耗材分配。",
        ),
    )
    s.record("平面薄片", "图面朝下 · %.2f mm · %d 色" % (thickness, len(mats)), [path])
    return obj, q


def trace_board(d, prior=None, where=None):
    """Draw over an undistorted atlas crop with the selected UV polygon visible."""
    import base64, io
    from . import reference as rf, studio as s, core

    if d.get("uv") is None:
        raise ValueError("先选带贴图和 UV 的原表面")
    if len(d["f"]) > 16000:
        raise ValueError("请先取出局部纹样，最多 16000 个三角面")
    ids = np.unique(d["ids"])
    if len(ids) != 1 or not len(d["mats"]):
        raise ValueError("一次只描一张材质图集上的局部")
    i = int(ids[0])
    m = d["mats"][i]
    tex = paint.bitmap(m)
    if tex is None:
        raise ValueError("此面片缺少原始贴图")
    h, w = tex.shape[:2]
    dims = [w, h]
    tri = valid(d["uv"]) * [w, -h] + [0, h]
    lo = tri.min((0, 1))
    hi = tri.max((0, 1))
    if np.any(lo < -1.0) or np.any(hi > np.asarray(dims) + 1.0):
        raise ValueError("此选区跨重复 UV 边界。请先在副本分离到一个贴图单元。")
    if min(hi - lo) < 1:
        raise ValueError("选区的 UV 太窄，不能在此描线")
    pad = max(8.0, float(max(hi - lo)) * 0.09)
    x0, y0 = np.maximum(np.floor(lo - pad), 0).astype(int)
    x1, y1 = np.minimum(np.ceil(hi + pad), dims).astype(int)
    if (x1 - x0) * (y1 - y0) > 20000000:
        raise ValueError("请缩小所选面岛或拆分图集")
    im = Image.fromarray(tex[y0:y1, x0:x1])
    stream = io.BytesIO()
    im.save(stream, "PNG")
    token = digest(np.ascontiguousarray(tex).tobytes())
    c = s.cfg()
    q = dict(
        schema="mfw.trace/1",
        pixels=dims,
        source=m.get("mfw_texture", m.name),
        texture_sha=token,
        material=m.get("mfw_mat", i),
        width_mm=max(0.03, float(c.nozzle) * 1.1),
        rim_mm=c.edge_inset,
        paths=[],
    )
    issue = ""
    if prior:
        r = core.read_json(prior)
        if (
            r.get("schema") == "mfw.trace/1"
            and r.get("pixels") == dims
            and r.get("texture_sha", token) == token
            and r.get("source", q["source"]) == q["source"]
        ):
            q.update({k: r[k] for k in ("width_mm", "rim_mm", "paths") if k in r})
        else:
            issue = "当前线稿与此贴图不匹配，已打开空白画布"
    param = dict(
        doc=q,
        notice=issue,
        crop=[int(x0), int(y0), int(x1), int(y1)],
        title=c.title_part,
        credit=c.credit,
        tri=tri.round(5).tolist(),
        image="data:image/png;base64," + base64.b64encode(stream.getvalue()).decode("ascii"),
    )
    return rf.html(where or s.step("07 原图描线") / "原图描线.html", param, "trace.html")

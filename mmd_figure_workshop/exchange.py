# SPDX-License-Identifier: GPL-3.0-or-later
"""Binary STL and 3MF Core, geometry in assembly coordinates. No printer commands or profiles."""

from pathlib import Path
import ctypes, io, struct, zipfile, os
import numpy as np
import lib3mf as lib
from .core import (
    norm,
    unit,
    valid,
    save,
    safe_name,
    sub,
    table,
    digest,
    write,
    hexcolor,
    rgb,
    srgb,
    linear,
    read_json,
    folder,
)
from . import solid as so

TRI = np.dtype([("n", "<f4", (3,)), ("v", "<f4", (3, 3)), ("tag", "<u2")])


def canonical(a):
    xyz = np.array(a, dtype="<f4", order="C").reshape(-1, 3)
    xyz[xyz == 0] = 0.0
    _, ids, f = np.unique(xyz.view("V12").ravel(), return_index=True, return_inverse=True)
    return xyz[ids].astype(float), f.reshape(-1, 3).astype(np.int32)


def stl_read(p):
    p = Path(p)
    if p.stat().st_size > 1200000000:
        raise ValueError("STL 较大，请先单独处理")
    with p.open("rb") as f:
        header = f.read(84)
        if len(header) < 84:
            raise ValueError("STL 文件长度异常")
        count = struct.unpack("<I", header[80:])[0]
        if 84 + count * 50 == p.stat().st_size and count:
            xyz = valid(np.fromfile(f, dtype=TRI, count=count)["v"])
        elif header.lstrip().lower().startswith(b"solid"):
            f.seek(0)
            xyz = valid(
                np.array(
                    [[float(x) for x in line.split()[1:4]] for line in f if line.lstrip().startswith(b"vertex ")],
                    float,
                )
            )
            if not len(xyz):
                raise ValueError("STL 中没有顶点")
        else:
            raise ValueError("无法识别或损坏的 STL")
    return canonical(xyz)


def stl_write(p, v, f):
    f = np.asarray(f, int)
    v = np.array(v, "f")
    raw = np.zeros(len(f), dtype=TRI)
    raw["v"] = valid(v[f])
    t = raw["v"].astype(float)
    raw["n"] = unit(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]))
    return write(
        p,
        b"MMD Figure Workshop | mm | inspect before printing".ljust(80, b" ")
        + struct.pack("<I", len(f))
        + raw.tobytes(),
    )


def _read(m, fn, n, dtype, k, kind):
    # Bulk copies through lib3mf's C ABI avoid creating millions of Python ctypes objects.
    if n < 0 or n > 12000000:
        raise ValueError("3MF 单件数据超限")
    out = np.empty((n, k), dtype)
    if not n:
        return out
    if out.nbytes != ctypes.sizeof(kind) * n:
        raise RuntimeError("lib3mf 结构布局不兼容")
    dest = out.ctypes.data_as(ctypes.POINTER(kind))
    count = ctypes.c_uint64(0)
    m._wrapper.checkError(m, fn(m._handle, ctypes.c_uint64(n), count, dest))
    if count.value != n:
        raise ValueError("3MF 记录数不一致")
    return out


def _set(m, v, f):
    vv = np.array(v, dtype=np.float32, order="C")
    ff = np.array(f, dtype=np.uint32, order="C")
    if vv.ndim != 2 or vv.shape[1] != 3 or ff.ndim != 2 or ff.shape[1] != 3:
        raise ValueError("需要三角网格")
    if not len(ff) or ff.max() >= len(vv):
        raise ValueError("三角索引无效")
    vp = valid(vv).ctypes.data_as(ctypes.POINTER(lib.Position))
    fp = ff.ctypes.data_as(ctypes.POINTER(lib.Triangle))
    res = m._wrapper.lib.lib3mf_meshobject_setgeometry(
        m._handle, ctypes.c_uint64(len(vv)), vp, ctypes.c_uint64(len(ff)), fp
    )
    m._wrapper.checkError(m, res)


def _set_props(m, g, ids):
    a = np.empty((len(ids), 4), np.uint32)
    a[:, 0] = g
    a[:, 1:] = np.asarray(ids).reshape(-1, 1)
    m._wrapper.checkError(
        m,
        m._wrapper.lib.lib3mf_meshobject_setalltriangleproperties(
            m._handle, ctypes.c_uint64(len(a)), a.ctypes.data_as(ctypes.POINTER(lib.TriangleProperties))
        ),
    )


def _ct(m):
    x = np.eye(4)
    x[:3] = np.array(m.Fields, dtype=float).reshape(4, 3).T
    return x


def _list(iterator):
    while iterator.MoveNext():
        yield iterator.GetCurrent()


def _groups(model):
    table = {}
    for groups in (model.GetBaseMaterialGroups(), model.GetColorGroups()):
        while groups.MoveNext():
            typ = "base" if hasattr(groups, "GetCurrentBaseMaterialGroup") else "color"
            g = groups.GetCurrentBaseMaterialGroup() if typ == "base" else groups.GetCurrentColorGroup()
            ids = g.GetAllPropertyIDs()
            entries = {}
            for i in ids:
                color = g.GetDisplayColor(i) if typ == "base" else g.GetColor(i)
                code = "#%02X%02X%02X" % (color.Red, color.Green, color.Blue)
                name = g.GetName(i) if typ == "base" else code
                entries[i] = (code, name)
            table[g.GetUniqueResourceID()] = entries
    return table


def iter3mf(p, fast=False, strict=False, info=None):
    """Apply build/component transforms, handling BaseMaterials and flat ColorGroup facets."""
    p = Path(p)
    with zipfile.ZipFile(p) as z:
        if len(z.infolist()) > 15000 or sum(i.file_size for i in z.infolist()) > 4500000000:
            raise ValueError("3MF 体积超限")
    w = lib.get_wrapper()
    model = w.CreateModel()
    reader = model.QueryReader("3mf")
    reader.SetStrictModeActive(strict)
    reader.ReadFromFile(str(p))
    scale = (0.001, 1.0, 10.0, 25.4, 304.8, 1000.0)[int(model.GetUnit().value)]
    g = _groups(model)
    if info is not None:
        info.update(
            warnings=[str(reader.GetWarning(i)) for i in range(min(80, reader.GetWarningCount()))],
            unit_mm=scale,
            lib3mf=list(w.GetLibraryVersion()),
            tables=len(g),
        )
    seen = [0]

    def mesh(obj, xf, depth=0):
        if depth > 32:
            raise ValueError("3MF 嵌套过深")
        rid = obj.GetUniqueResourceID()
        if obj.IsComponentsObject():
            q = model.GetComponentsObjectByID(rid)
            for i in range(q.GetComponentCount()):
                c = q.GetComponent(i)
                yield from mesh(c.GetObjectResource(), xf @ _ct(c.GetTransform()), depth + 1)
            return
        if not obj.IsMeshObject():
            raise ValueError("仅支持 3MF 三角网格与装配")
        m = model.GetMeshObjectByID(rid)
        seen[0] += 1
        if seen[0] > 16000:
            raise ValueError("组件过多")
        fn = m._wrapper.lib
        v = _read(m, fn.lib3mf_meshobject_getvertices, m.GetVertexCount(), np.float32, 3, lib.Position)
        f = _read(m, fn.lib3mf_meshobject_gettriangleindices, m.GetTriangleCount(), np.uint32, 3, lib.Triangle)
        if not len(f) or f.max() >= len(v):
            raise ValueError("3MF 三角索引异常")
        v = valid((v @ xf[:3, :3].T + xf[:3, 3]) * scale)
        f = f.astype("i")
        if np.linalg.det(xf[:3, :3]) < 0:
            f = f[:, ::-1].copy()
        gid, pid, has = m.GetObjectLevelProperty()
        colors = [g.get(gid, {}).get(pid, ("#CBD4DA", "未分色"))]
        ids = np.zeros(len(f), "i")
        if not fast and g:
            try:
                props = _read(
                    m, fn.lib3mf_meshobject_getalltriangleproperties, len(f), np.uint32, 4, lib.TriangleProperties
                )
                groups = props[:, 0].astype(np.uint64) * 2**32 + props[:, 1]
                replace = props[:, 0] == 0
                groups[replace] = gid * 2**32 + pid
                indices, inv = np.unique(groups, return_inverse=True)
                colors = [g.get(int(x) >> 32, {}).get(int(x) & 0xFFFFFFFF, colors[0]) for x in indices]
                ids = inv.ravel().astype("i")
                if info is not None and np.any(props[:, 1:] != props[:, 1:2]):
                    info["vertex_colors_approximated"] = True
            except Exception as exc:
                if strict:
                    raise
                if info is not None:
                    info["facet_warning"] = str(exc)
        meta = {"name": m.GetName() or "件 %03d" % seen[0], "v": v, "f": f, "ids": ids, "colors": colors}
        if strict:
            meta["valid_library"] = m.IsValid() and m.IsManifoldAndOriented()
        yield meta

    it = model.GetBuildItems()
    while it.MoveNext():
        b = it.GetCurrent()
        yield from mesh(b.GetObjectResource(), _ct(b.GetObjectTransform()))


def write3mf(dest, items, credit="", title="MMD 手办工坊", modeler="", grouped=False):
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    w = lib.get_wrapper()
    model = w.CreateModel()
    model.SetUnit(lib.ModelUnit.MilliMeter)
    model.SetLanguage("zh-CN")
    info = model.GetMetaDataGroup()
    for k, val in [
        ("Title", title),
        ("Designer", modeler),
        ("Copyright", credit),
        ("Application", "MMD Figure Workshop"),
    ]:
        if val:
            info.AddMetaData("", k, str(val), "xs:string", True)
    palette = model.AddBaseMaterialGroup()
    index = {}
    assembly = model.AddComponentsObject() if grouped else None
    if assembly:
        assembly.SetName(title)
    report = []
    for entry in items:
        v, f = entry["v"], entry["f"]
        ids = np.array(entry.get("ids", np.zeros(len(f), "i")), int)
        colors = entry.get("colors", [("#F3F2F0", "原色")])
        if not colors or len(f) != len(ids) or ids.min() < 0 or ids.max() >= len(colors):
            raise ValueError("面与材料表不匹配")
        remap = []
        for hexcode, name in colors:
            hexcode = hexcode.upper()
            if hexcode not in index:
                color = lib.Color(*bytes.fromhex(hexcode[1:]), 255)
                index[hexcode] = palette.AddMaterial(name + " " + hexcode, color)
            remap.append(index[hexcode])
        col = np.array(remap, np.uint32)[ids]
        mesh = model.AddMeshObject()
        mesh.SetName(entry["name"])
        _set(mesh, v, f)
        gid = palette.GetUniqueResourceID()
        first = int(np.bincount(col).argmax())
        mesh.SetObjectLevelProperty(gid, first)
        if not np.all(col == first):
            _set_props(mesh, gid, col)
        if not mesh.IsManifoldAndOriented():
            raise ValueError(entry["name"] + " · 3MF 拒绝非流形件")
        if assembly:
            assembly.AddComponent(mesh, w.GetIdentityTransform())
        else:
            model.AddBuildItem(mesh, w.GetIdentityTransform())
        report.append(dict(name=entry["name"], v=len(v), f=len(f), colors=len(np.unique(col))))
    if not report:
        raise ValueError("无可写入件")
    if assembly:
        model.AddBuildItem(assembly, w.GetIdentityTransform())
    writer = model.QueryWriter("3mf")
    writer.WriteToFile(str(dest))
    return report


def from_object(o):
    from . import studio as s

    d = s.meshdata(o)
    if d["mats"]:
        ids, rev = np.unique(d["ids"], return_inverse=True)
        rows = []
        for j in ids:
            m = d["mats"][j] if j < len(d["mats"]) else None
            rows.append(
                (hexcolor(srgb(np.asarray(m.diffuse_color[:3]))), m.get("mfw_color_label", m.name))
                if m
                else ("#DDE4EA", "未分色")
            )
        d.update(ids=rev.reshape(-1).astype("i"), colors=rows)
    else:
        d.update(ids=np.zeros(len(d["f"]), int), colors=[(hexcolor(srgb(np.array(o.color[:3]))), "未分色")])
    d["name"] = o.name
    return d


def read_parts(file, group="55 零件导入", fast=False, predicate=None, show=True):
    from . import studio as s

    file = Path(file)
    if file.suffix.lower() == ".stl":
        v, f = stl_read(file)
        iterator = [dict(name=file.stem, v=v, f=f, ids=None, colors=[])]
    elif file.suffix.lower() == ".3mf":
        iterator = iter3mf(file, fast)
    else:
        raise ValueError("选择 STL 或 3MF")
    out = []
    for item in iterator:
        if predicate is not None and not predicate(item["name"]):
            continue
        mats = [s.material(name, code) for code, name in item["colors"]]
        o = s.mesh_object(item["name"], "IMPORTED", group, mats=mats, ids=item["ids"], v=item["v"], f=item["f"])
        o["mfw_origin_file"] = str(file)
        o["mfw_label"] = item["name"]
        if not show:
            s.show(o, False)
        out.append(o)
    if out and show:
        s.select(*out)
    return out


def compare_raw(v, f, orig, eps=0.00008):
    """Exact binary round-trip in oriented triangle space; a format may reorder vertices."""
    if len(f) != len(orig["f"]):
        raise ValueError("回读后面数发生变化")
    x = np.asarray(v)[f]
    y = orig["v"][orig["f"]]
    err = float(np.abs(x - y).max())
    if err > eps:
        # Same orientation with cyclic reorder. Sorting by all corner coordinates avoids tied centroids.
        def keys(tris):
            a = np.rint(tris / eps).astype(np.int64)
            h = np.lexsort((a[:, :, 2], a[:, :, 1], a[:, :, 0]), axis=1)[:, 0]
            z = a[np.arange(len(a))[:, None], (h[:, None] + np.arange(3)) % 3].reshape(-1, 9)
            return z[np.lexsort(z.T[::-1])]

        if not np.array_equal(keys(x), keys(y)):
            raise ValueError("回读后几何位置或三角绕向发生变化")
        err = eps
    return err


def exported(
    entries,
    dest,
    fmt="BOTH",
    limit=0.8,
    samples=4500,
    grouped=False,
    title="工坊",
    credit="",
    designer="",
    allow_overlap=False,
):
    """Preflight evaluated arrays, then independently re-read and verify the files written."""
    from . import checks

    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    report = {
        "schema": "mfw.delivery/1",
        "unit": "mm",
        "title": title,
        "models": {},
        "pairs": [],
        "files": {},
        "mode": fmt,
        "grouped": bool(grouped),
        "limit": limit,
        "printed": False,
        "scope": "几何及容器核验。保留装配坐标。以三角面质心法向射线检查薄点，未切片，未测试实物。",
        "credit": credit,
        "designer": designer,
        "status": "待复核",
    }
    solids = {}
    colors = {}
    if not entries or fmt not in ("STL", "3MF", "BOTH"):
        raise ValueError("没有可输出的零件或格式无效")
    try:
        for i, item in enumerate(entries):
            name = item["name"]
            if name in solids:
                raise ValueError("存在同名零件 " + name)
            v, f = np.asarray(item["v"], np.float32).astype(float), np.asarray(item["f"], np.int32)
            qc, _, _ = checks.verify(v, f, limit, samples)
            report["models"][name] = {"before": qc}
            if not qc["exportable"]:
                raise ValueError(name + " 未通过网格检查 · " + checks.notice(qc))
            if qc.get("solids") != 1:
                raise ValueError(name + " 含多个独立体，请按相连块分件")
            solids[name] = so.build(v, f, fix=False)
            for j, (code, label) in enumerate(item.get("colors", [("#F3F2F0", "原色")])):
                if "ids" in item and not np.any(item["ids"] == j):
                    continue
                colors.setdefault(code, dict(label=label, parts=[]))["parts"].append(name)
        report["pairs"] = checks.pairs(solids, max(0.3, limit * 0.5), full=False)
        bad = [p for p in report["pairs"] if p["conflict"]]
        if bad and not allow_overlap:
            raise ValueError("零件相交，首对 " + bad[0]["a"] + " / " + bad[0]["b"] + "，请先处理定位或合并")
        if fmt in ("STL", "BOTH"):
            for i, item in enumerate(entries):
                name = item["name"]
                p = stl_write(sub(dest, "STL", f"{i + 1:03d}_" + safe_name(name, 55) + ".stl"), item["v"], item["f"])
                v, f = stl_read(p)
                delta = compare_raw(v, f, item)
                rep = checks.verify(v, f, limit, samples=0)[0]
                report["models"][name]["stl"] = dict(rep, delta_mm=delta)
                if not rep["exportable"] or rep.get("solids") != 1:
                    raise ValueError("STL 回读发现网格异常 " + name)
                report["files"][p.relative_to(dest).as_posix()] = digest(p)
        if fmt in ("3MF", "BOTH"):
            name = safe_name(title, 52) + ".3mf"
            p = sub(dest, name)
            if p.exists():
                raise ValueError("目标已存在，另选输出子目录")
            write3mf(p, entries, credit, title, designer, grouped)
            info = {}
            count = 0
            for j, d in enumerate(iter3mf(p, strict=True, info=info)):
                item = entries[j]
                k = d["name"]
                count += 1
                if item["name"] != k:
                    raise ValueError("回读件名顺序与输入不一致")
                delta = compare_raw(d["v"], d["f"], item)
                here = np.array([c[0] for c in d["colors"]])[d["ids"]]
                exp = np.array([r[0].upper() for r in item.get("colors", [("#F3F2F0", "原色")])])[item.get("ids", 0)]
                mismatch = int((here != exp).sum())
                rep = checks.verify(d["v"], d["f"], limit, samples=0)[0]
                report["models"][k]["3mf"] = dict(
                    rep, delta_mm=delta, facet_color_errors=mismatch, library=d["valid_library"]
                )
                if not d["valid_library"] or not rep["exportable"] or mismatch:
                    raise ValueError(k + " 的 3MF 网格或颜色回读异常")
            if count != len(entries) or info["warnings"]:
                raise ValueError("3MF 实际件数或容器校验异常")
            report["files"][name] = digest(p)
            report["3mf"] = info
        report["status"] = (
            "结构回读通过，需核对薄壁"
            if any(x["before"]["review"] for x in report["models"].values())
            else "结构回读通过"
        )
        if bad:
            report["status"] = "仅供预览，存在交体"
        table(
            dest / "材料表.csv",
            [["编号", "颜色名", "原始 HEX", "零件", "替换 HEX", "自有耗材名"]]
            + [
                [j + 1, x["label"], code, " | ".join(x["parts"]), "", ""]
                for j, (code, x) in enumerate(colors.items())
            ],
        )
        table(
            dest / "检查表.csv",
            [["件名", "三角面", "尺寸 mm", "体积 mm³", "短射线", "开放边", "自交对", "3MF 色差面", "STL 坐标差 mm", "发射数", "无有效对面", "对向短射线", "锐边或斜交"]]
            + [
                [
                    k,
                    x["before"]["triangles"],
                    " × ".join("%.3f" % n for n in x["before"]["mm"]),
                    round(x["before"]["signed_mm3"], 3),
                    x["before"].get("walls", {}).get("thin", "未查"),
                    x["before"]["open_edges"],
                    x["before"]["self_pairs"],
                    x.get("3mf", {}).get("facet_color_errors", ""),
                    x.get("stl", {}).get("delta_mm", ""),
                    *(x["before"].get("walls", {}).get(field, "未查")
                      for field in ("rays", "missed", "thin_opposite", "sharp_edge")),
                ]
                for k, x in report["models"].items()
            ],
        )
        return report
    except Exception as exc:
        report["status"] = "已拦截 · " + str(exc)
        raise
    finally:
        save(dest / "模型复核.json", report)


def export_scene(objects=None, folder_path=None, fmt=None, title=None, grouped=False):
    from . import studio as s

    c = s.cfg()
    s.object_mode()
    obs = (
        list(objects)
        if objects is not None
        else [o for o in s.C.selected_objects if o.type == "MESH" and o.visible_get()]
    )
    if not obs:
        raise ValueError("先选择需要输出的独立网格")
    from . import assembly

    assembly.precheck(obs)
    for o in obs:
        s.ensure_print(o)
        s.require_active(o)
        if o.get("mfw_reference_only"):
            raise ValueError(o.name + " 是尺寸参考，不能混入打印件")
    title = title or c.title
    dest = Path(folder_path) if folder_path else s.step("09 " + title)
    items = [from_object(o) for o in obs]
    info = exported(
        items,
        dest,
        fmt=fmt or c.format,
        title=title,
        limit=c.limit,
        grouped=grouped,
        credit=c.credit or "Personal study. Check the original model terms.",
        designer=c.designer,
    )
    src = {
        "source": c.src,
        "member": c.member,
        "sha": c.source_sha,
        "credit": c.credit,
        "designer": c.designer,
        "nozzle_mm": c.nozzle,
    }
    save(dest / "原始来源.json", src)
    if len(obs) > 1:
        confirmed = {}
        try:
            if info["mode"] in ("STL", "BOTH"):
                files = sorted(
                    [dest / name for name in info["files"] if name.lower().endswith(".stl")],
                    key=lambda f: int(f.stem.split("_", 1)[0]),
                )
                if len(files) != len(obs):
                    raise ValueError("STL 交付件数量不对")
                chunks = {o.name: so.build(*stl_read(p), fix=False) for o, p in zip(obs, files)}
                confirmed["STL"] = assembly.audit_files(obs, chunks)
                del chunks
            if info["mode"] in ("3MF", "BOTH"):
                p = next(dest / name for name in info["files"] if name.lower().endswith(".3mf"))
                chunks = {d["name"]: so.build(d["v"], d["f"], fix=False) for d in iter3mf(p, strict=True)}
                confirmed["3MF"] = assembly.audit_files(obs, chunks)
                del chunks
            if not all(v["clear"] for v in confirmed.values()):
                raise ValueError("回读后装配有干涉，检查实际件的退出路径与运动区间")
            info["positions"] = {
                k: dict(
                    scope=r["scope"],
                    passed=r["clear"],
                    steps=len(r.get("steps_mm", [])),
                    knee_samples=r.get("knees", {}).get("count", 0),
                )
                for k, r in confirmed.items()
            }
            info["status"] += " · 回读复核 " + (
                "装配位与退出" if any("sequence" in r for r in confirmed.values()) else "装配位"
            )
        except Exception as exc:
            info["status"] = "已拦截 · " + str(exc)
            raise
        finally:
            save(dest / "位置与路径回读.json", confirmed)
            save(dest / "模型复核.json", info)
    if c.web_view:
        try:
            from . import bench

            viewer = bench.create(dest, info, obs)
            if viewer:
                info["viewer"] = viewer.name
                info["viewer_sha256"] = digest(viewer)
            else:
                info["viewer_notice"] = "检视页已跳过，超过 140 万三角面，请按较小的子装配输出"
        except Exception as exc:
            import traceback

            traceback.print_exc()
            info["viewer_notice"] = "检视页未生成 · " + str(exc)
        save(dest / "模型复核.json", info)
    s.record(
        "输出实体",
        f"{len(obs)} 件 · " + info["status"] + (" · " + info["viewer_notice"] if "viewer_notice" in info else ""),
        [dest],
    )
    return info

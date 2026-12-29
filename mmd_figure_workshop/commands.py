# SPDX-License-Identifier: GPL-3.0-or-later
"""The same operations are called by the N panel, repeatable JSON jobs, and validation harness."""

import bpy, os, json, math
from pathlib import Path
import numpy as np
from mathutils import Vector, Matrix
from . import studio as s, source, projects, pose, reference as rf, ingest, core, assembly as aa
from .core import VIEWS, LABELS, save, encode, table, sub, folder, safe_name, unit


def finish(msg, *files):
    return s.record("工坊", msg, list(files))


def launch(file, folder_only=False):
    f = Path(file).resolve(strict=True)
    if folder_only and not f.is_dir():
        f = f.parent
    if not f.is_dir() and f.suffix.lower() not in (".html", ".png", ".jpg", ".pdf", ".mp4", ".txt", ".svg"):
        f = f.parent
    if not bpy.app.background:
        bpy.ops.wm.path_open(filepath=str(f))
    return f


def overlay(which, active=True):
    if s.C.screen:
        for area in s.C.screen.areas:
            if area.type != "VIEW_3D":
                continue
            sp = area.spaces.active
            sp.overlay.show_overlays = True
            if which == "BONE":
                sp.overlay.show_bones = active
            if which == "SEL":
                sp.overlay.show_outline_selected = active
            if which == "CURSOR":
                sp.overlay.show_cursor = active
            area.tag_redraw()


def set_bone():
    c = s.cfg()
    a = pose.select_rig()
    if c.active_bone:
        p = a.pose.bones.get(c.active_bone)
        if not p:
            raise ValueError("没有该骨 " + c.active_bone)
        bpy.ops.pose.select_all(action="DESELECT")
        p.select = True
        a.data.bones.active = p.bone
    overlay("BONE")
    return a


def bone_location():
    c = s.cfg()
    a = s.rig()
    from . import mechanism

    name = c.active_bone or (a.data.bones.active.name if a.data.bones.active else "")
    return mechanism.at_bone(a, name)


def select_material(o):
    from . import parts

    d = parts.patch(o)
    if d["poly"].max() >= len(o.data.polygons):
        raise ValueError("修改器改变了拓扑，请先定格")
    s.select(o)
    for data in (o.data.vertices, o.data.edges, o.data.polygons):
        s.assign(data, "select", np.zeros(len(data), bool), bool)
    flags = np.zeros(len(o.data.polygons), bool)
    flags[d["poly"]] = True
    s.assign(o.data.polygons, "select", flags, bool)
    s.C.scene.tool_settings.mesh_select_mode = (False, False, True)
    bpy.ops.object.mode_set(mode="EDIT")
    overlay("SEL")
    return finish(f"选中 {int(flags.sum())} 个面")


def isolate(o):
    if getattr(o, "mode", "OBJECT") != "OBJECT":
        s.object_mode()
    return aa.only([o], "TEXTURE" if o.data.uv_layers else "MATERIAL")


def show_original():
    o = s.model()
    obs = [x for x in s.members("SOURCE") if x.type == "MESH"] if o.get("mfw_role") == "SOURCE" else [o]
    if o not in obs:
        obs.insert(0, o)
    aa.only(obs, "TEXTURE")
    s.select(o)
    return finish("已返回源模型 · 已有派生件保留在集合中")


def handle(key, arg=""):
    cf = projects.configure()
    if key == "SCAN":
        return projects.scan()
    if key == "NEW":
        return projects.blank(cf.title)
    if key == "ADOPT":
        return projects.adopt()
    if key == "IMPORT":
        return projects.import_model(allow_blend=True)
    if key == "ASSET":
        return projects.import_parts()
    if key == "INDEX":
        return projects.inventory()
    if key == "EXTRACT":
        p, info = ingest.extract_only(s.path(cf.src), cf.member, s.root())
        return finish("原纹理与 UV 已提取 · 缺图 " + str(len(info["texture_errors"])), p)
    if key == "RESTORE_LAYER":
        o = ingest.reopen_layers(cf.hidden)
        return finish("已还原为独立对照层 · 不覆盖原始模型")
    if key == "RECIPE":
        from . import workflow

        return workflow.execute(s.path(cf.file_in))
    if key == "LOCAL":
        from . import workflow

        return workflow.local(arg)
    if key == "HELP":
        from .lessons import link

        page = link(s.home(), arg)
        if page.is_file():
            return launch(page)
        if not arg:
            return handle("MANUAL")
        from .lessons import KEYS
        if arg not in KEYS:
            raise ValueError("找不到指定章节")
        url = "https://github.com/STAR-FALL-00/mmd-figure-workshop/blob/main/docs/tutorial.md#" + arg
        if not bpy.app.background:
            bpy.ops.wm.url_open(url=url)
        return url
    if key == "PROJECT":
        s.project().mkdir(exist_ok=True, parents=True)
        return launch(s.project(), True)
    if key == "FIND":
        return launch(s.path(cf.last), True)
    if key == "SAVE":
        dest = s.save_project()
        return finish("已保存可编辑工程", dest)
    if key == "MANUAL":
        from . import handbook

        p = handbook.create(s.root()) if cf.output else Path(handbook.__file__).with_name("handbook.html")
        finish("操作手册 · 已就绪", p)
        return launch(p)
    if key == "BENCH":
        return launch(s.path(cf.last) / "实体检视.html")
    if key == "OPEN":
        return launch(s.path(cf.last))
    if key == "SIM_BACK":
        from . import bullet

        bullet.back()
        return finish("已返回 · 刚体场景仍可切回")
    if key in ("SIM_BAKE", "SIM_END"):
        from . import bullet

        report = bullet.bake(key == "SIM_BAKE")
        return finish(
            "已回写独立副本 · %d 帧 · %d 骨" % (report["frames"], report["bones"]),
            save(s.step("03 刚体") / "回写.json", report),
        )
    if not cf.uid:
        raise ValueError("先导入 PMX、接入场景，或建立空白工程")
    if key == "FOCUS":
        obs = [o for o in s.C.selected_objects if o.type == "MESH"] or s.visible_meshes()
        if not obs:
            raise ValueError("没有可见网格")
        s.shading(s.C.scene.display.shading.color_type, obs)
        return
    if key == "TEXTURE" or key in ("MATERIAL", "SINGLE"):
        s.shading(key)
        return finish({"TEXTURE": "贴图", "MATERIAL": "材质色", "SINGLE": "白模"}[key] + "显示 · 保留原始材质")
    if key == "ORIGINAL":
        return show_original()
    if key == "FREEZE":
        s.freeze(s.active())
        overlay("BONE", False)
        return finish("已定格副本 · 原骨架和贴图保留")
    if key == "SELECT_SOURCE":
        s.show(s.model(), True)
        s.select(s.model())
        overlay("SEL")
        return
    if key == "ISOLATE":
        return isolate(s.active())
    if key == "REVEAL":
        for o in s.members():
            if (
                o.type == "MESH"
                and not o.get("mfw_superseded")
                and not o.get("mfw_reference_only")
                and o.get("mfw_role") not in ("SOURCE", "LAYER", "FROZEN", "COLOR", "SIM")
            ):
                s.show(o, True)
        return finish("显示已制分件 · 不含标为已替换的备份")
    if key == "BONES":
        set_bone()
        return finish("已进入姿势模式 · 侧栏「随骨」可精调")
    if key == "STOP_POSE":
        s.object_mode()
        overlay("BONE", False)
        s.select(s.model())
        return
    if key == "AIM":
        overlay("CURSOR")
        overlay("SEL")
        return finish("Shift + 右键放置游标，也可用 Shift + S 吸附")
    if key == "GO_CAM":
        k = arg or cf.view
        cam = rf.set_view(k)
        for bg in cam.data.background_images:
            bg.alpha = cf.alpha
        return
    if key == "CAMERAS":
        rf.mount(fit_height=True)
        return finish("已设置相机 · 侧别以角色为准")
    if key == "ADJUST":
        rf.adjust(cf.view, cf.alpha, cf.zoom, cf.offset)
        return finish("已更新当前视角叠图")
    if key == "MARK":
        p = rf.editor(s.step("03 对位") / "标记关节点.html")
        finish("标记后保存 JSON，在此选文件并拟合", p)
        return launch(p)
    if key == "DETECT":
        from . import candidates

        return candidates.generate()
    if key == "FIT":
        return rf.fit(s.path(cf.marks), cf.factor)
    if key == "NATURAL":
        pose.natural(cf.natural)
        overlay("BONE", False)
        s.shading("TEXTURE", s.model())
        return finish("自然站姿为初始值 · 继续校准重心与手势")
    if key == "RESET":
        pose.reset()
        if cf.model and cf.model.data.shape_keys:
            for sk in cf.model.data.shape_keys.key_blocks[1:]:
                sk.value = 0
        return finish("已复位骨姿和表情")
    if key == "HAND":
        pose.hand(arg or "SOFT", cf.hand, cf.curl)
        overlay("BONE", False)
        return finish("手指已分级屈曲 · 请复核两侧剪影")
    if key == "FINGERS":
        r = pose.hand_report()
        overlay("BONE", False)
        info = "腕角 " + " / ".join(str(q) + "°" for q in r["wrist_deg"].values()) + " · 交叠 " + str(r["pairs"])
        return finish(info, save(s.step("03 手部") / "双手检查.json", r))
    if key == "SAVE_POSE":
        p = pose.export_pose(s.step("02 姿势") / "姿势.json")
        cf.pose_file = str(p)
        return finish("姿势已存 · 同源骨架与顶点序才能复用", p)
    if key == "LOAD_POSE":
        p = pose.apply_pose(s.path(cf.pose_file))
        s.show(s.model(), True)
        if p.get("calibration") and rf.refs():
            rf.mount(p["calibration"])
        return finish("已载入匹配姿势")
    if key == "BIND":
        pose.configure(cf.selected_only, cf.include_fixed)
        n = sum(b.spring_proxy.enabled for b in cf.rig.pose.bones)
        return finish(f"主代理 {n} 根骨 · 细调请打开「随骨」")
    if key == "PROXY":
        n = pose.assign(True, cf.proxy)
        return finish(f"更新选中骨骼 {n} 根")
    if key == "TOGGLE_PHYS":
        a = pose.select_rig()
        a.pose_spring.draw = not a.pose_spring.draw
        overlay("BONE", False)
        return
    if key == "DROP":
        policy = arg == "RETARGET"
        q = pose.settle(cf.seconds, policy)
        return finish(
            "移动 %d 骨 · 骨尾最大变化 %.3f mm" % (q["moved"], q["max_tip_mm"]),
            save(s.step("03 沉降") / "重力.json", q),
        )
    if key == "NATIVE":
        from . import bullet

        q = bullet.create(cf.selected_only, arg == "PMX", cf.include_fixed, cf.phys_count)
        return finish("原生刚体场景 · %d 代理 · %d 移动" % (q["objects"], q["moving"]))
    if key == "PREVIEW":
        from . import review

        obs = s.visible_meshes() if arg != "SOURCE" else [s.model()]
        if not obs:
            raise ValueError("请先显示要检查的对象")
        modes = ("TEXTURE" if arg != "PARTS" else "MATERIAL", "SINGLE")
        dest = review.capture(obs, modes=modes, reset=arg == "PARTS")
        return launch(dest)
    if key == "FOUR":
        from . import review

        obs = aa.selected()
        return review.capture(obs, reset=True, modes=("MATERIAL", "SINGLE"))
    if key == "BANK":
        from . import workflow

        return workflow.sample(arg)
    if key == "EXAMPLE":
        from . import workflow

        return workflow.template(arg)
    return create(key, arg, cf)


def create(key, arg, c):
    from . import pattern as pat, detail as dt, paint, mechanism as mech, parts, checks, exchange

    overlay("SEL", True)
    if key == "RESET_VIEW":
        aa.view_rest()
        return finish("已回到组装位置")
    if key == "SEQUENCE":
        return aa.audit_phase(aa.selected())
    if key == "PHASE":
        now, total = aa.phase(aa.selected(), c.stage_ratio)
        return finish(f"拆装第 {now} / {total} 步 · 展开 {c.stage_ratio:.1f}%")
    if key == "PATH_RECORD":
        return aa.record_translation(arg == "UNDO")
    if key == "EXPLODE":
        obs = aa.selected(2)
        aa.explode(obs, c.distance)
        s.shading("MATERIAL", obs)
        return finish("分解预览 · 回装配位后可导出")
    if key == "MOTION":
        moving = aa.rotate(aa.selected(), c.motion)
        return finish(f"{len(moving)} 个活动件 · {c.motion:g}°")
    if key == "SET_PIVOT":
        if c.position == "BONE":
            p, n, u = bone_location()
        else:
            p, n = parts.boundary_axis("CURSOR")
        cnt = aa.pivot(aa.selected(), p, n)
        return finish(f"{cnt} 件已指定转轴")
    if key == "JOINT" or key == "EMBED":
        aa.precheck(s.C.selected_objects)
        if c.joint == "POST":
            if key == "EMBED":
                raise ValueError("实装功能用于铰链，腰托请单独生成")
            p, n = parts.boundary_axis("Z")
            u = None
        elif c.position == "BONE":
            p, n, u = bone_location()
        else:
            p, n = parts.boundary_axis("CURSOR")
            u = np.asarray(s.C.scene.cursor.matrix)[:3, 0]
        if key == "EMBED":
            if c.joint != "HINGE":
                raise ValueError("直接实装仅支持铰链。球窝需要设计接合面")
            r = mech.embed_object(s.active(), p, n, u, label=c.title_part)
        else:
            r = mech.create(c.joint, p, n, u)
        s.shading("MATERIAL", r[0])
        return r
    if key == "SECTIONS":
        return parts.skin_from_sections(s.path(c.file_in))
    if key == "SLIDE":
        return aa.trajectory(False)
    if key == "TURN":
        return aa.trajectory(True)
    if key == "QC":
        s.object_mode()
        obs = aa.selected()
        records = [checks.mesh_qc(o, c.limit) for o in obs]
        file = save(s.step("08 网格检查") / "验收.json", records)
        return finish(
            checks.notice(records[0])
            if len(obs) == 1
            else f"{len(obs)} 件 · 闭合且未查到自交 {sum(bool(q['exportable']) for q in records)} · 需复核 {sum(bool(q['review']) for q in records)}",
            file,
        )
    if key == "BAD":
        n = checks.select_errors(s.active(), arg or c.issue.removeprefix("MFW_"))
        overlay("SEL")
        return finish("已选中 %d 个面" % n)
    if key == "INTER":
        obs = aa.selected(2)
        p = checks.pairs({o.name: parts.solid(o) for o in obs}, max(0.3, c.fit * 2))
        hits = [q for q in p if q["conflict"]]
        if hits:
            bad = {q[k] for q in hits for k in ("a", "b")}
            s.select(*[o for o in obs if o.name in bad])
        return finish(f"{len(obs)} 件 · {len(hits)} 对干涉", save(s.step("08 干涉") / "件间间隙.json", p))
    if key == "EXPORT":
        return exchange.export_scene(aa.selected())
    if key == "REPLACE":
        n = paint.replace(aa.selected(), s.path(c.palette))
        s.shading("MATERIAL")
        return finish(f"已替换 {n} 项色卡，原 HEX 保留")
    if key == "UNION":
        obs = aa.selected(2)
        aa.precheck(obs)
        return parts.join_selected(obs)
    if key == "ROUTE":
        out = [o for o in s.members() if o.get("mfw_comparison") and o.get("mfw_route") == arg]
        if not out:
            raise ValueError("请先生成对照路线")
        c.route = arg
        return aa.only(out, "MATERIAL")
    if key == "DECALS":
        a = s.members("DECAL")
        if not a:
            raise ValueError("先生成带原位定位层的水贴")
        v = not any(o.visible_get() for o in a)
        for o in a:
            s.show(o, v)
        return finish("显示原位定位层" if v else "已隐藏定位层")
    o = s.active()
    aa.precheck([o])
    if key == "ISLANDS":
        return finish("面岛明细已生成", parts.islands(o))
    if key == "HIGHLIGHT":
        return select_material(o)
    if key == "TAKE":
        return parts.part(o)
    if key == "FOLD":
        obs = parts.fold(o, c.angle_fold)
        return finish(f"拆出 {len(obs)} 块 · 保留 UV")
    if key == "REPAIR":
        obj = parts.repair(o, c.seam, fill=arg == "CAP")
        return finish(f"修复副本 · {len(obj.data.polygons)} 面")
    if key == "BRIDGE":
        return parts.bridge(o)
    if key in ("PAD", "LINK", "ONTO", "PUFF"):
        from . import mounted

        if key == "PUFF":
            return mounted.puff()
        if key == "ONTO":
            return mounted.make_decal(o)
        if key == "PAD":
            return mounted.padded(o, parts.patch(o), c.thickness, parts.boundary_axis()[1] if arg == "AXIS" else None)
        p, n = parts.boundary_axis()
        return mounted.apply_connector(c.part, o, p, n)
    if key == "SHELL":
        return parts.make_shell(o, directional=arg == "DIRECTION")
    if key == "BASE":
        obj = parts.base(o, c.base_d, c.base_h, c.base_shape)
        return finish("底座顶面 %.3f mm · 未自动粘合" % obj["mfw_top_mm"])
    if key == "SKIN":
        return parts.skin(o, c.clearance, max(8, c.round_steps), axis=parts.boundary_axis()[1])
    sx = (1.0, 0.0, 0.0) if c.coat_axis == "X" else (0.0, 1.0, 0.0)
    if key == "OPEN_SHELL":
        return parts.guide_cut(o, c.part, axis=sx, kerf=c.kerf)
    if key == "VOLUME":
        obj, q = parts.fill_volume(o)
        return finish("实体副本 · " + checks.notice(q))
    if key == "COMPARE":
        d = parts.patch(o)
        s.object_mode()
        g, q = parts.create_compare(
            o,
            d,
            c.trim,
            axis=sx,
            wall=c.thickness,
            play=c.clearance,
            rows=max(12, c.round_steps),
            extra=c.extra,
            tol=c.seam,
            kerf=c.kerf,
            label=c.title_part,
        )
        s.shading("MATERIAL", g["A"])
        return g, q
    if key == "CUT":
        p, n = parts.boundary_axis()
        a, b = parts.cut(o, p, n, c.connector, c.pin_d, c.pin_h, c.fit, c.axial, max(0.35, c.limit * 0.65))
        s.shading("MATERIAL")
        return finish(c.connector + " · 两个独立实体，请检查配合间隙")
    if key == "DYE":
        from . import dye

        return launch(dye.export(o))
    if key == "LIMIT":
        return paint.colorize(o, c.colors, s.path(c.palette) if c.palette and arg != "AUTO" else None)
    if key == "PROJECT_UV":
        out, r = paint.project_texture(s.model(), o)
        return finish(
            "已回投 %.2f%% 面积，另查未匹配面" % r["area_percent"], save(s.step("07 回投") / "匹配.json", r)
        )
    if key == "TRACE":
        prior = s.path(c.ink) if c.mask_type == "TRACE" and c.ink else None
        p = dt.trace_board(parts.patch(o), prior)
        c.mask_type = "TRACE"
        finish("在原图描线后下载 JSON，选为线稿", p)
        return launch(p)
    if key == "TRIM":
        return dt.selected_strip(o, c.sculpt_width, c.sculpt_height)
    if key in ("UV", "DECAL", "FILM", "RELIEF", "ENGRAVE"):
        d = parts.patch(o)
        s.object_mode()
        if key == "DECAL":
            r, dest = pat.develop(o, d, c.flatten, c.auto_cut, c.dpi, c.bleed, c.split_limit, c.show_guide)
            return r
        q = pat.flatten(d, c.flatten, c.seam, c.split_limit)
        if key == "UV":
            out = pat.uv_copy(q, c.title_part)
            s.show(o, False)
            s.show(out, True)
            s.select(out)
            s.shading("TEXTURE", out)
            stats = q["stats"]
            return finish(
                "最大伸缩 %.2f%% · 翻面 %d · 重叠 %.3f mm²"
                % (stats["max_pct"], stats["flipped"], stats["overlap_mm2"]),
                save(s.step("07 展开") / "度量.json", stats),
            )
        if not q["stats"]["ok"]:
            raise ValueError("UV 拉伸超限、重叠或翻转。请先进行等比展开并重新选区")
        if key == "FILM":
            result = dt.make_film(q, thickness=c.film, cnt=c.colors, feature=max(c.nozzle * 1.05, 0.16))
            s.show(o, False)
            return result
        doc = s.path(c.ink) if c.mask_type == "TRACE" else None
        out = dt.apply(
            d,
            q,
            doc,
            label=c.title_part,
            inset=key == "ENGRAVE",
            carrier_obj=c.part if arg == "OTHER" else None,
            source=c.mask_type,
            file=s.path(c.ink) if c.mask_type == "MASK" else None,
            level=c.ink_contrast if c.mask_type in ("LINES", "DETAIL") else c.ink_level,
            invert=c.ink_invert,
            color=list(c.ink_color),
            tol=c.ink_tol,
            dpi=c.dpi,
            broaden=c.broaden,
            edge=c.edge_inset,
        )
        s.show(o, False)
        if arg == "OTHER" and c.part:
            s.show(c.part, False)
        s.shading("SINGLE", out[0])
        return out
    if key == "FLAT":
        if o.get("mfw_role") != "PATTERN":
            raise ValueError("先选一个等比展开副本")
        kb = o.data.shape_keys.key_blocks["等比平铺"]
        kb.value = 0.0 if kb.value > 0.5 else 1.0
        s.C.view_layer.update()
        s.shading("TEXTURE", o)
        if kb.value > 0.5 and s.C.screen:
            from mathutils import Quaternion

            for ar in s.C.screen.areas:
                if ar.type == "VIEW_3D":
                    ar.spaces.active.region_3d.view_rotation = Quaternion()
        return finish("平面纸样" if kb.value > 0.5 else "回到曲面")
    raise ValueError("未知操作 " + key)

# SPDX-License-Identifier: GPL-3.0-or-later
"""Declarative workshop actions and local case loaders. No script, URLs or shell in recipes."""

import os, json, sys, math, time, re, bpy
from pathlib import Path
import numpy as np
from . import (
    studio as s,
    projects,
    commands as cmd,
    core,
    assembly as aa,
    reference as rf,
    pose,
    parts,
    exchange,
    checks,
)
from .core import safe_name, stamp, digest, sub, read_json, write, save, table, unit, norm


def meta():
    p = s.home() / "配方" / "本机.json"
    if not p.exists():
        raise ValueError("请设置工坊目录。公开插件不包含角色原件或本机资料")
    data = read_json(p)
    if data.get("schema") != "mfw.local/1":
        raise ValueError("本机索引文件不匹配")
    return data


def verify(path, sha):
    p = Path(path)
    if not p.is_file():
        raise ValueError("找不到 " + str(p))
    if digest(p) != sha:
        raise ValueError("来源文件已变更，请检查版本 " + str(p.name))
    return p


def asset(key):
    return sub(s.home() / "配方", meta()["recipes"][key])


def load_pose():
    if s.cfg().source_sha != core.WHITE:
        raise ValueError("需要先从本机原包导入白装模型")
    c = s.cfg()
    data = meta()
    for k, spec in zip(core.VIEWS, data["refs"]):
        p = verify(sub(s.home().parent, spec["file"]), spec["sha"])
        setattr(c, k.lower(), str(p))
    c.pose_file = str(asset("pose"))
    q = pose.apply_pose(c.pose_file)
    c.view = "FRONT"
    c.alpha = 0.0
    c.zoom = 1.0
    c.offset = (0.0, 0.0)
    rf.mount(q["calibration"])
    c.tab = "LAB"
    c.lab_page = "QUICK"
    c.palette = str(asset("colors"))
    c.ink = str(asset("trace"))
    c.mask_type = "TRACE"
    c.title = "蕾米埃尔 · 白装"
    c.credit = "《绝区零》© miHoYo  ·  个人研究，禁止二次配布"
    c.designer = "模之屋「绝区零」 · 杏子酱Kyouko"
    s.C.view_layer.update()
    c.model["mfw_pose_at_load"] = digest(np.round(s.vertices(c.model), 4).tobytes())
    s.record("校准", "四视姿势已载入 · 参考叠图初始为 0%", [s.project()])
    s.object_mode()
    s.select(c.model)
    return c.model


def local(key):
    m = meta()
    c = projects.configure()
    if key == "start":
        f = verify(m["archive"], m["sha"])
        c.hidden = "AUTO"
        c.model_mm = 10.0
        c.morphs = True
        c.pack = True
        c.uv = True
        c.src = str(f)
        c.member = m["member"]
        projects.scan()
        o, a, q = projects.import_model(f, c.member)
        return load_pose()
    if key == "apply":
        return load_pose()
    if key == "puff":
        return execute(s.home() / "配方" / "泡泡五件与转印.json")
    if key in m["viewers"]:
        p = sub(s.home().parent, m["viewers"][key])
        if p.suffix.lower() != ".html":
            raise ValueError("检视器需为本地 HTML")
        return cmd.launch(p)
    if key not in m["kits"]:
        raise ValueError("没有此本机套件")
    spec = m["kits"][key]
    p = verify(sub(s.home().parent, spec["file"]), spec["sha"])
    with projects.isolated(p.stem, force=True):
        dest = s.new_project(p.stem)
        c = s.cfg()
        c.title = p.stem
        c.src = str(p)
        c.source_sha = spec["sha"]
        c.member = ""
        c.credit = "《绝区零》© miHoYo · 原有装配 · 仅个人研究"
        c.designer = "杏子酱Kyouko · 本地改造"
        obs = exchange.read_parts(p, fast=True)
        if len(obs) != spec["count"]:
            raise ValueError("原装配内容与件数不符")
        names = []
        for o in obs:
            label = o["mfw_label"]
            identifier = label.split("_", 1)[0]
            no_print = identifier in spec["excluded"] or label in spec["excluded"]
            o["mfw_kit_id"] = identifier
            o["mfw_kit"] = key
            o["mfw_reference_only"] = no_print
            if no_print:
                o["mfw_no_print"] = True
                names.append(label)
        if len(names) != len(spec["excluded"]):
            for o in obs:
                o["mfw_no_print"] = True
            raise ValueError("软参考件标记异常，装配暂时限制输出")
        c.model = max(obs, key=lambda o: len(o.data.vertices))
        c.tab = "LAB"
        c.lab_page = "KIT"
        s.shading("MATERIAL", obs)
        s.select(*[o for o in obs if not o.get("mfw_reference_only")])
        save(
            dest / "原装配.json",
            dict(key=key, path=str(p), sha=spec["sha"], parts=[o["mfw_label"] for o in obs], reference_only=names),
        )
        s.record("接入装配", f"{len(obs)} 件 · 其中 {len(names)} 件仅供参考", [dest])
        return obs


def examples(key):
    return [o for o in s.members() if o.get("mfw_view_set") == key]


def select_ribbons():
    a = pose.select_rig()
    obs = [
        pb
        for pb in a.pose.bones
        if pb.spring_proxy.enabled and pb.spring_proxy.role == "SWING" and "飘带" in pb.spring_proxy.slot
    ]
    if not obs:
        raise ValueError("当前骨架没有已绑定的飘带")
    bpy.ops.pose.select_all(action="DESELECT")
    for p in obs[:6]:
        p.select = True
    a.data.bones.active = obs[0].bone
    a.pose_spring.draw = True
    s.cfg().selected_only = True
    s.cfg().active_bone = ""
    s.cfg().tab = "PHYS"
    cmd.overlay("BONE", False)
    s.record("选骨", f"已选 {min(6, len(obs))} 根飘带骨 · 可进入原生刚体试算")
    return obs[:6]


def route_demo():
    c = s.cfg()
    m = s.model()
    s.ensure_print(m)
    rows = meta()["legs"]
    result = {"A": [], "B": []}
    reports = []
    if examples("A") or examples("B"):
        raise ValueError("当前工程已有演练，请从原包新建再试")
    s.object_mode()
    c.selection = "ISLAND"
    c.material_ids = "23"
    c.island = 1
    c.trim = rows[0]["z"]
    c.title_part = "右腿"
    c.extra = 0.08
    c.round_steps = 74
    c.thickness = 0.84
    c.clearance = 0.22
    c.kerf = 0.05
    c.coat_axis = "X"
    c.seam = 0.003
    c.coat_page = "COMPARE"
    for j, d in enumerate(rows):
        f = parts.patch(m, "ISLAND", 23, d["island"], 0.003)
        g, r = parts.create_compare(
            m, f, d["z"], wall=0.84, play=0.22, rows=74, extra=d["extra"], kerf=0.05, label=d["title"]
        )
        for key, items in g.items():
            for item in items:
                item["mfw_side"] = d["key"]
            aa.tag(items, key)
            result[key].extend(items)
        reports.append(r)
    stage = s.step("06 双腿装配")
    for k, obs in result.items():
        right = [o for o in obs if o["mfw_side"] == "R"]
        left = [o for o in obs if o["mfw_side"] == "L"]
        r = aa.test_path(left, right, [1, 0, 0], 42.0, 21)
        r["preceding"] = "先将各侧半壳围合在各自内体，再将左腿总成自角色左侧沿 -X 装入。"
        r["pairs"] = checks.pairs({o.name: parts.solid(o) for o in obs}, 0.5)
        save(stage / (k + "_整腿装入.json"), r)
        sections = [{o: np.array([21.0 if o in left else -21.0, 0.0, 0.0]) for o in obs}]
        if k == "A":
            # Separate the complete legs first, leaving enough clearance between the inner halves.
            for label, sign in [("正半壳", 1), ("负半壳", -1)]:
                sections.append({o: sign * np.array([16.0, 0.0, 0.0]) for o in obs if o["mfw_component"] == label})
        aa.route_keys(obs, sections)
    save(stage / "内体与衣壳.json", reports)
    aa.viewer("A")
    s.record("双腿", "A 六件 · B 两件 · 保留原姿态，未修改外轮廓顶点", [stage])
    return result


def knees(grid_step=1):
    from . import mechanism as mech

    c = s.cfg()
    if not examples("B"):
        route_demo()
    grouped = aa.viewer("B")
    aa.view_rest(grouped)
    cfg = meta()["legs"]
    obs = []
    records = []
    base = []
    c.joint = "HINGE"
    c.angle = 60.0
    c.samples = 60
    c.pin_d = 2.65
    c.fit = 0.2
    c.axial = 0.28
    c.limit = 0.8
    for d in cfg:
        o = next(x for x in grouped if x["mfw_side"] == d["key"])
        p = pose.jointmap(s.rig())[d["key"] + "knee"]
        center, n, u = mech.at_bone(s.rig(), p.name)
        corrected = unit([1.0, d["yaw_slope"], n[2]])
        group, r = mech.embed_object(
            o, center, corrected, u, label=d["title"] + "膝", d=d["diameter"], pin=2.65, angle=60, steps=60
        )
        for item in group:
            item["mfw_side"] = d["key"]
        aa.tag(group, "D")
        obs.append(group)
        records.append(r)
        base.append(dict(bone=p.name, center=center, bone_normal=n, mechanical_axis=corrected))
    pair = aa.test_path(obs[1], obs[0], [1, 0, 0], 42.0, 21)
    groups = [aa.mechanism_steps(g, r["design"]) for g, r in zip(obs, records)]
    first = {o: np.array([28.0 * sign, 0.0, 0.0]) for sign, group in zip((-1, 1), obs) for o in group}
    aa.route_keys(obs[0] + obs[1], [first] + [a | b for a, b in zip(*groups)])
    independent = aa.grid(*obs, angle=60, step=grid_step, ceiling=1.25)
    dest = s.step("08 双膝校准")
    save(
        dest / "双膝联动.json",
        dict(
            inputs=base,
            tests=records,
            assembly=pair,
            independent=independent,
            note="机械轴作水平校准，沿用 PMX 的中心和倾角分量。关节替换带是新设计。运动为离散抽查，未实打。",
        ),
    )
    success = (
        independent["clear"]
        and all(r["valid"] and r["motion"] for r in records)
        and pair["clear_samples"]
        and not pair["sweep_warning"]
    )
    aa.viewer("D")
    s.record("联动", f"双膝 {independent['count']} 组角度 · " + ("样点通过" if success else "存在干涉"), [dest])
    return obs


def print_decal_pack():
    from . import pattern as pat, page

    c = s.cfg()
    m = s.model()
    s.ensure_print(m)
    dest = s.step("07 白装定位水贴")
    items = []
    measures = []
    skips = []
    guides = []
    for mode, mat, j in meta()["artwork"]:
        d = parts.patch(m, mode, mat, j, tol=0.003, angle=37.0)
        a = pat.flatten(d, kind="RELAX", tol=0.003, limit=4.0)
        tag = f"M{mat:02d}-{j:02d}"
        if not a["stats"]["ok"]:
            skips.append(dict(tag=tag, stats=a["stats"]))
            continue
        r = pat.export_patch(a, dest / "分片", tag, c.dpi, c.bleed)
        r["file"] = dest / "分片" / (tag + "_净.png")
        items.append((tag, a, r))
        measures.append(dict(id=tag, selection=mode, material=mat, number=j, stats=a["stats"]))
        if c.show_guide:
            g = pat.bake_guide(a, r, tag)
            guides.append(g)
            s.show(g, False)
    if not items:
        raise ValueError("请使用校准姿态重新展开")
    aa.tag(guides, "C")
    page.packet(dest, items, c.credit, c.copies, c.mirror)
    save(dest / "纸样复核.json", dict(dpi=c.dpi, bleed=c.bleed, mirror=c.mirror, accepted=measures, omitted=skips))
    s.record("水贴", f"原位纸样 {len(items)} 片 · 另有 {len(skips)} 片未通过", [dest])
    return dest


def sample(key):
    if key.startswith("show_"):
        aa.view_rest()
        return aa.viewer(key[5:])
    c = s.cfg()
    if c.source_sha != core.WHITE or not c.model:
        raise ValueError("请先从白装原包复现四视姿势")
    if abs(c.model_mm - 10.0) > 1.0e-5:
        raise ValueError("本机示范按每单位 10 mm 标定")
    group = {"legs": "A", "knees": "D", "ribbon": "H", "colors": "P", "film": "F", "engrave": "G", "uv": "U"}.get(key)
    aa.view_rest()
    if group and examples(group):
        obs = aa.viewer(group)
        if group == "U":
            s.shading("TEXTURE", obs)
        if group in ("H", "G"):
            s.shading("SINGLE", obs)
        return s.record("演练", "已切至当前工程的演练组 " + group + " · 新建演练可重算")
    if key == "legs":
        return route_demo()
    if key == "knees":
        return knees()
    cmd.show_original()
    if key == "ribbons":
        return select_ribbons()
    if key == "decals":
        return print_decal_pack()
    if key == "colors":
        from . import paint

        obj, r = paint.colorize(c.model, 6, asset("colors"))
        aa.tag([obj], "P")
        s.shading("MATERIAL", obj)
        return obj
    if key in ("ribbon", "film", "uv", "engrave"):
        c.selection = "RIDGE"
        c.material_ids = "26"
        c.island = 2
        c.angle_fold = 37.0
        c.title_part = "后发带"
        c.thickness = 0.84
        c.sculpt_height = 0.32
        c.mask_type = "TRACE"
        c.ink = str(asset("trace"))
        c.flatten = "RELAX"
        c.seam = 0.003
        c.split_limit = 4.0
        c.reserve = key == "engrave"
        if key == "film":
            c.colors = 4
            c.film = 0.24
        out = cmd.handle({"ribbon": "RELIEF", "film": "FILM", "uv": "UV", "engrave": "ENGRAVE"}[key])
        if group:
            aa.tag([s.active() if key == "uv" else out[0]], group)
        return out
    raise ValueError("没有这个演练项目")


# Externally supplied files are data only. Public recipes may not open URLs or run external processes.
ALLOWED = set(
    """ORIGINAL FREEZE ISOLATE REVEAL SELECT_SOURCE TEXTURE MATERIAL SINGLE SETTINGS
 CAMERAS ADJUST FIT NATURAL RESET HAND FINGERS SAVE_POSE LOAD_POSE BIND PROXY DROP
 NATIVE SIM_END SIM_BAKE SIM_BACK STOP_POSE RENDER LANDMARKS
 ISLANDS TAKE FOLD REPAIR PUFF PAD LINK ONTO SHELL BASE SKIN OPEN_SHELL VOLUME COMPARE CUT LIMIT DYE PROJECT_UV
 UV DECAL FILM RELIEF ENGRAVE SECTIONS UNION ROUTE QC INTER SLIDE TURN JOINT EMBED
 SET_PIVOT REPLACE EXPORT SAVE EXPORT_AS ASSEMBLY BANK MEASURE""".split()
)
CERTIFIED = {
    "legs",
    "knees",
    "colors",
    "decals",
    "ribbon",
    "film",
    "uv",
    "ribbons",
    "show_A",
    "show_B",
    "show_D",
    "show_P",
    "show_H",
    "show_F",
    "show_G",
    "show_U",
    "engrave",
}
INPUTS = "front right back left marks pose_file ink palette file_in".split()
PARAMS = set(
    (
        """model_mm hidden morphs uv pack tab view zoom alpha offset factor hand curl natural seconds phys_count
    selected_only include_fixed proxy selection material_ids island title_part purpose route thickness clearance
    offset_mode round_steps seam sculpt_height sculpt_width ink_level ink_invert mask_type ink_color ink_tol
    auto_cut copies mirror dpi film bleed flatten split_limit colors plane_axis connector pin_d pin_h fit axial
    base_d base_h base_shape waist angle_fold kerf trim stand_h post_d size joint ball_angle angle nozzle limit
    path_dir distance samples format position active_bone ink_contrast broaden edge_inset extra coat_axis resolution
    show_guide reserve web_view credit designer pose_page texture_page coat_page physics_page lab_page"""
    ).split()
    + INPUTS
)


def resolvefile(v, work):
    if not isinstance(v, str) or not v.strip():
        raise ValueError("配方文件路径无效")
    if v.startswith("@hub/"):
        return sub(s.home(), v[5:])
    if v.startswith("@here/"):
        return sub(work, v[6:])
    if v.startswith("\\\\") or v.startswith("//") or "://" in v:
        raise ValueError("配方请用本机路径")
    return (Path(work) / v).resolve()


def config(values, directory, apply=True):
    c = s.cfg()
    if not isinstance(values, dict):
        raise ValueError("参数应当为 JSON 对象")
    for k, v in values.items():
        if k not in PARAMS:
            raise ValueError("未知参数或只读字段 " + k)
        prop = c.bl_rna.properties[k]
        if k in INPUTS and v:
            f = resolvefile(v, directory)
            if not f.is_file():
                raise ValueError(f"找不到 {k} · {f}")
            v = str(f)
        if prop.type in ("FLOAT", "INT"):
            nums = v if getattr(prop, "is_array", False) else [v]
            if len(nums) != (getattr(prop, "array_length", 0) or 1):
                raise ValueError("参数分量数错误 " + k)
            for x in nums:
                core.bound(x, prop.hard_min, prop.hard_max, k)
        if prop.type == "BOOLEAN" and type(v) != bool:
            raise ValueError(k + " 应为布尔值")
        if prop.type == "ENUM" and v not in prop.enum_items.keys():
            raise ValueError(k + " 应为 " + "、".join(prop.enum_items.keys()))
        if prop.type == "STRING" and (not isinstance(v, str) or len(v) > 4096):
            raise ValueError(k + " 字符串无效")
        if apply:
            setattr(c, k, v)


def plan(file):
    file = Path(file).resolve(strict=True)
    d = read_json(file)
    if d.get("schema") != "mfw.job/1":
        raise ValueError("需要 mfw.job/1 配方")
    if set(d) - set("schema title note input settings steps".split()):
        raise ValueError(
            "不支持的配方字段 " + str(set(d) - set("schema title note input settings".split()) - {"steps"})
        )
    first = d["input"]
    kind = first["kind"]
    if kind not in ("PMX", "PARTS", "EMPTY", "LOCAL"):
        raise ValueError("输入类型需为 PMX、PARTS、EMPTY 或 LOCAL")
    if kind in ("PMX", "PARTS"):
        src = resolvefile(first["file"], file.parent)
        if not src.is_file():
            raise ValueError("未找到源文件 " + str(src))
        if first.get("sha256"):
            verify(src, first["sha256"])
        if kind == "PMX":
            sf = projects.source.Source(src)
            sf.choose(first.get("member", ""))
        elif src.suffix.lower() not in (".3mf", ".stl"):
            raise ValueError("零件仅支持 3MF 和 STL")
    if kind == "LOCAL":
        r = meta()
        if first.get("key") not in ["start", *list(r["kits"])]:
            raise ValueError("未识别的本机配方")
    if not isinstance(d.get("steps"), list) or not 1 <= len(d["steps"]) <= 128:
        raise ValueError("配方需要 1 至 128 步")
    config(d.get("settings", {}), file.parent, False)
    for i, r in enumerate(d["steps"]):
        if not isinstance(r, dict) or r.get("action") not in ALLOWED:
            raise ValueError("不支持第 %d 步" % int(i + 1))
        if set(r) - set("action arg set use keep other cursor_mm bones name if note".split()):
            raise ValueError("不支持的步骤参数 " + str(r.keys()))
        if r["action"] == "BANK" and r.get("arg") not in CERTIFIED:
            raise ValueError("未知演练动作")
        if r["action"] == "NATIVE":
            if i + 1 >= len(d["steps"]) or d["steps"][i + 1]["action"] not in ("SIM_BAKE", "SIM_BACK", "SIM_END"):
                raise ValueError("原生试算下一步需回写或返回")
        if "cursor_mm" in r:
            core.valid(np.asarray(r["cursor_mm"], float).reshape(3))
        config(r.get("set", {}), file.parent, False)
    return d


def execute(file, out=None, save_copy=True):
    p = Path(file).resolve(strict=True)
    d = plan(p)
    first = d["input"]
    kind = first["kind"]
    c = projects.configure()
    if out:
        c.output = str(Path(out).resolve())
    s.root()
    t0 = time.monotonic()
    if kind == "LOCAL":
        local(first["key"])
    elif kind == "EMPTY":
        projects.blank(d.get("title", "结构设计"))
    else:
        src = resolvefile(first["file"], p.parent)
        if kind == "PMX":
            for setting, default in [
                ("hidden", "AUTO"),
                ("model_mm", 10.0),
                ("pack", True),
                ("uv", True),
                ("morphs", True),
            ]:
                setattr(c, setting, d.get("settings", {}).get(setting, default))
            projects.import_model(src, first.get("member", ""))
        else:
            projects.import_parts(src, True)
    scene = s.C.scene
    outdir = s.project()
    c = s.cfg()
    if kind != "LOCAL":
        keep = {
            "output",
            "uid",
            "src",
            "member",
            "options",
            "project_dir",
            "source_sha",
            "title",
            "credit",
            "designer",
            "display_only",
            "status",
            "last",
            "hub",
        }
        for attr in PARAMS - keep:
            if attr in ("model_mm", "hidden", "pack", "uv", "morphs") and kind == "PMX":
                continue
            c.property_unset(attr)
    config(d.get("settings", {}), p.parent)
    if d.get("title"):
        c.title = safe_name(d["title"], 48)
    store = {"original": [c.model] if c.model else [], "all": list(s.visible_meshes())}
    report = dict(
        schema="mfw.run/1",
        file=str(p),
        sha=digest(p),
        model=c.source_sha,
        source=c.src,
        member=c.member,
        blender=bpy.app.version_string,
        version=core.VERSION,
        started=stamp(),
        steps=[],
        ok=False,
    )
    log = outdir / "运行报告.json"
    save(outdir / "执行配方.json", d)

    def selected(names):
        items = []
        for name in [names] if isinstance(names, str) else names:
            if name in store:
                arr = store[name]
            elif name.startswith("kit:"):
                arr = examples(name.split(":", 1)[1])
            elif name == "visible":
                arr = s.visible_meshes()
            else:
                arr = [o for o in s.members() if o.name == name]
                if not arr:
                    arr = [o for o in s.members() if o.get("mfw_label") == name or o.get("mfw_recipe_name") == name]
                if len(arr) > 1:
                    raise ValueError("同名对象不唯一，请用「keep」绑定别名或按完整名称选取 " + name)
            if not arr:
                raise ValueError("当前工程没有该对象或别名 " + name)
            items.extend(arr)
        return list(dict.fromkeys(items))

    for i, st in enumerate(d["steps"]):
        action = st["action"]
        arg = st.get("arg", "")
        t = time.monotonic()
        row = dict(index=i + 1, action=action, label=st.get("name", arg), ok=False)
        report["steps"].append(row)
        try:
            c = s.cfg()
            if st.get("if") == "rig" and not c.rig:
                row.update(ok=True, note="无骨架，跳过")
                continue
            config(st.get("set", {}), p.parent)
            if "use" in st:
                obs = selected(st["use"])
                if any(o.type != "MESH" for o in obs):
                    raise ValueError("请用 bones 列指定骨骼")
                for o in obs:
                    s.show(o, True)
                s.select(*obs)
            if "other" in st:
                c.part = selected(st["other"])[0]
            if "cursor_mm" in st:
                s.C.scene.cursor.location = np.asarray(st["cursor_mm"], float) / s.mm()
            if st.get("bones"):
                a = pose.select_rig()
                bpy.ops.pose.select_all(action="DESELECT")
                for j, k in enumerate(st["bones"]):
                    bone = a.pose.bones.get(k)
                    if not bone:
                        raise ValueError("无对应骨骼 " + k)
                    bone.select = True
                    if not j:
                        a.data.bones.active = bone.bone
            before = c.last if c else ""
            if action == "SAVE":
                x = s.save_project(copy=save_copy)
                row["output"] = str(x)
            elif action == "LANDMARKS":
                dest = rf.editor(s.step("03 关节点") / "标记.html")
                row["output"] = str(dest)
            elif action == "RENDER":
                from . import review

                obs = aa.selected() if st.get("use") else s.visible_meshes()
                modes = ("MATERIAL", "SINGLE") if arg == "PARTS" else ("TEXTURE", "SINGLE")
                dest = review.capture(obs, modes=modes, reset=arg == "PARTS")
                row["output"] = str(dest)
            elif action == "EXPORT_AS":
                r = exchange.export_scene(aa.selected(), title=safe_name(arg or c.title))
                row["review"] = r["status"]
            elif action == "MEASURE":
                obs = aa.selected()
                low, high = s.box(obs)
                row.update(bounds_mm=[low, high], size_mm=high - low)
            elif action == "ASSEMBLY":
                aa.only(selected(st["use"]), "MATERIAL")
            elif action == "SETTINGS":
                pass
            else:
                cmd.handle(action, arg)
            if st.get("keep"):
                store[st["keep"]] = list(s.C.selected_objects)
            c = s.cfg()
            if before != c.last and c.last:
                row.setdefault("output", c.last)
            row.update(
                ok=True,
                status=c.status,
                selected=[o.name for o in s.C.selected_objects][:150],
                seconds=round(time.monotonic() - t, 4),
            )
            print("MFW step", i + 1, action, row["seconds"], flush=True)
        except Exception as e:
            row.update(error=str(e))
            if s.C.scene.get("mfw_native_uid"):
                s.C.window.scene = scene
            raise ValueError(f"第 {i + 1} 步 {action} · {str(e)}") from e
        finally:
            save(log, report)
    report.update(ok=True, ended=stamp(), elapsed=round(time.monotonic() - t0, 3))
    save(log, report)
    s.record("配方", f"{len(d['steps'])} 步已执行 · 请查验收记录", [log])
    return report


def template(key="current"):
    c = s.cfg()
    if not c.model or not c.src or not c.member.lower().endswith(".pmx"):
        raise ValueError("选择源自 PMX 的工程")
    d = s.step("02 复用配方")
    vals = {
        k: getattr(c, k)
        for k in [
            "hidden",
            "model_mm",
            "morphs",
            "title_part",
            "purpose",
            "selection",
            "material_ids",
            "island",
            "angle_fold",
            "thickness",
            "seam",
            "colors",
            "nozzle",
            "limit",
        ]
    }
    steps = []
    if c.rig:
        pose.export_pose(d / "姿势.json")
        vals.update(pose_file="姿势.json")
        steps.append(dict(action="LOAD_POSE"))
    for k in core.VIEWS:
        if v := getattr(c, k.lower()):
            vals[k.lower()] = str(s.path(v))
    if any(k.lower() in vals for k in core.VIEWS):
        steps.append(dict(action="CAMERAS"))
    steps += [dict(action="RENDER"), dict(action="SAVE")]
    obj = {
        "schema": "mfw.job/1",
        "title": c.title,
        "input": {"kind": "PMX", "file": str(s.path(c.src)), "member": c.member, "sha256": digest(s.path(c.src))},
        "settings": vals,
        "steps": steps,
        "note": "保存初始姿势、原始输入和取面参数。可添加造型动作。当前编辑选择与临时物体不在配方内。",
    }
    p = save(d / "复用.json", obj)
    s.record("保存配方", "已保存输入、姿势和取面参数", [p])
    return p

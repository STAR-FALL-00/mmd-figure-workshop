# SPDX-License-Identifier: GPL-3.0-or-later
"""Project and archive transactions. Work on new scenes without discarding current work."""

from contextlib import contextmanager
from pathlib import Path
import bpy, os, json, zipfile
from . import studio as s, ingest, source, exchange, core
from .core import save, write, sub, safe_name, table, folder, digest, encode


def members(path):
    src = source.Source(path)
    return src.pmx + [k for k in src.models if k.lower().endswith(".blend")]


def scan():
    cf = s.cfg()
    f = s.path(cf.src)
    names = members(f)
    cf.src = str(f)
    cf.options = encode(names)
    if cf.member not in names:
        cf.member = names[0] if len(names) == 1 else ""
    if not names:
        raise ValueError("没有 PMX 或 Blender 工程，PMD 请先转为 PMX")
    s.record("查包", f"已识别 {len(names)} 个模型" + ("，请选择包内版本" if not cf.member else ""))
    return names


def inventory(base=None, deep=True):
    cf = s.cfg()
    src = Path(base) if base else s.path(cf.batch_dir)
    if not src.is_dir() or len(src.parts) < 2:
        raise ValueError("请选择模型文件夹")
    paths = sorted(p for p in src.rglob("*") if p.is_file() and p.suffix.lower() in source.SOURCES)
    if not paths:
        raise ValueError("目录下没有模型或压缩包")
    rows = source.inventory(paths, deep)
    dest = folder(s.root(), "模型库索引")
    save(dest / "清单.json", rows)
    table(
        dest / "清单.csv",
        [["归档", "格式", "模型路径", "顶点", "三角面", "骨骼", "刚体", "材质数", "贴图未匹配", "范围", "异常"]]
        + [
            [
                r["file"],
                r.get("kind", ""),
                m.get("member", " / ".join(r["models"])),
                m.get("vertices", ""),
                m.get("triangles", ""),
                m.get("bones", ""),
                m.get("rigids", ""),
                m.get("materials", ""),
                len(m.get("unresolved", [])),
                "仅数字" if m.get("review_only") else r.get("note", "需核对原规约"),
                " / ".join(r["errors"]),
            ]
            for r in rows
            for m in r.get("pmx", []) or [{}]
        ],
    )
    s.record(
        "清点",
        f"{len(rows)} 个文件 · {sum(len(r.get('pmx', [])) for r in rows)} 份 PMX · {sum(len(r['errors']) for r in rows)} 项异常",
        [dest],
    )
    return rows


def configure():
    c = s.cfg()
    if (not c.output) and (os.getenv("MFW_HOME") or c.hub):
        c.output = str(s.home() / "我的工程")
    return c


@contextmanager
def isolated(title="手办", force=False):
    c = configure()
    s.object_mode()
    output = s.root()
    original = s.C.scene
    fresh = force or c.uid or (c.isolation and len(original.objects) > 0)
    if not fresh:
        yield c
        return
    target = bpy.data.scenes.new(s.abbr("工坊 · " + title))
    for att in c.bl_rna.properties:
        if att.type in ("POINTER", "COLLECTION") or att.identifier in (
            "uid",
            "status",
            "last",
            "title",
            "project_dir",
            "source_sha",
            "display_only",
            "credit",
            "designer",
            "active_bone",
        ):
            continue
        key = att.identifier
        try:
            val = getattr(c, key)
            if att.subtype in ("FILE_PATH", "DIR_PATH") and val:
                val = str(s.path(val))
            setattr(target.mfw, key, val)
        except (ValueError, AttributeError, TypeError, KeyError):
            pass
    target.mfw.output = str(output)
    s.C.window.scene = target
    try:
        yield s.cfg()
        target.name = s.abbr("工坊 · " + target.mfw.title)
    except Exception:
        s.C.window.scene = original
        if len(target.objects) == 0:
            bpy.data.scenes.remove(target, do_unlink=True)
        else:
            target.name = s.abbr("待查 · " + title)
        raise


def blank(name="新手办"):
    with isolated(name):
        dest = s.new_project(name)
        s.cfg().credit = "个人设计 · 核对素材来源"
        s.record("建项", name + " · 可添加机构或导入零件", [dest])
    return dest


def adopt():
    c = configure()
    s.object_mode()
    if c.uid:
        raise ValueError("已有工程，请在新场景接入其他网格")
    m = s.C.active_object
    if not m or m.type != "MESH":
        raise ValueError("请先选择已有网格")
    if m.get("mfw_uid"):
        raise ValueError("该物体已有工程，请切回原场景")
    obs = [o for o in s.C.selected_objects if o.type == "MESH" and not o.get("mfw_uid")]
    a = m.find_armature()
    dest = s.new_project(c.title if c.title != "新手办" else m.name)
    c.display_only = bool(any(o.get("mfw_no_print") for o in obs))
    for o in obs:
        s.tag(o, "SOURCE" if o == m else "IMPORTED")
    if a and not a.get("mfw_uid"):
        s.tag(a, "RIG")
    c.model = m
    c.rig = a
    c.credit = "接入现有场景 · 请填写原作者与用途"
    c.source_sha = digest(s.vertices(m).tobytes() + s.values(m.data.loops, "vertex_index", 1, "i").tobytes())
    s.record("接入", f"{len(obs)} 个网格 · {s.mm():g} mm / Blender 单位", [dest])
    return m, a


def blend(file, member):
    # No opening a .blend as the current file or appending text blocks, scenes or workspaces.
    if bpy.context.preferences.filepaths.use_scripts_auto_execute:
        raise ValueError("导入 .blend 请关闭自动执行脚本，或使用工坊安全启动器")
    src = source.Source(file)
    if member not in src.models or not member.lower().endswith(".blend"):
        raise ValueError("请选择包内 .blend 文件")
    data = src.read(member)
    cf = s.cfg()
    dest = s.new_project(Path(member).stem)
    library = src.path if src.loose else write(dest / "01 原件" / safe_name(Path(member).stem) / "model.blend", data)
    cf.src = str(file)
    cf.source_sha = digest(data)
    cf.member = member
    cf.display_only = cf.source_sha in core.NO_PRINT or digest(file) in core.NO_PRINT
    cf.credit = "原文件 " + str(member) + " · 请核对包内原作和配布范围"
    before = set(bpy.data.images)
    with bpy.data.libraries.load(str(library), link=False) as (a, b):
        b.objects = list(a.objects)
    objs = [o for o in b.objects if o and o.type in ("MESH", "ARMATURE", "EMPTY")]
    if not objs:
        raise ValueError("该工程没有可用网格")
    for o in objs:
        s.add(o, "RIG" if o.type == "ARMATURE" else "SOURCE" if o.type == "MESH" else "NODE", "10 原始模型")
        if o.type == "ARMATURE":
            o.hide_render = True
    missing = []
    packed = 0
    for im in set(bpy.data.images) - before:
        if im.source != "FILE":
            continue
        if not im.packed_file:
            refs = [Path(im.filepath).name, im.name, im.name.removeprefix("11t_")]
            tex = next((t for ref in refs if (t := src.texture(member, ref))), None)
            if not tex:
                print("MFW unresolved", refs)
            if tex:
                try:
                    path = write(
                        (dest / "01 原件" / "贴图" / f"{packed + 1:04d}_{safe_name(Path(tex).name)}"), src.read(tex)
                    )
                    im.filepath = str(path)
                    im.reload()
                    if cf.pack:
                        im.pack()
                except Exception:
                    missing.append(str(im.name))
                    continue
            else:
                missing.append(str(im.name))
                continue
        packed += 1
    s.C.view_layer.update()
    meshes = [o for o in objs if o.type == "MESH" and o.data.polygons]
    if not meshes:
        raise ValueError("没有可读三角网格")
    m = max(meshes, key=lambda o: len(o.data.polygons))
    a = m.find_armature() or next((o for o in objs if o.type == "ARMATURE"), None)
    cf.model = m
    cf.rig = a
    s.select(m)
    s.shading("TEXTURE", meshes)
    info = dict(
        member=member,
        meshes=len(meshes),
        rig=a.name if a else None,
        images=packed,
        unresolved=missing,
        sha=cf.source_sha,
        note="仅接入模型数据。原工程的场景、单位、图层隐藏、约束与驱动不保证一致，先校准实际尺寸和可见层。",
    )
    save(dest / "项目.json", info)
    s.record("接入工程", f"{len(meshes)} 个网格 · 最大网格为工作源 · 需核对尺寸", [dest])
    return m, a, info


def import_model(path=None, member=None, allow_blend=False):
    c = configure()
    source_path = s.path(path or c.src)
    name = c.member if member is None else member
    if not name:
        entries = members(source_path)
        if len(entries) != 1:
            raise ValueError("请先扫包并选中唯一版本")
        name = entries[0]
    with isolated(Path(name).stem) as cf:
        if name.lower().endswith(".blend"):
            if not allow_blend:
                raise ValueError("工程文件只允许手动确认接入")
            return blend(source_path, name)
        return ingest.import_pmx(source_path, name, cf.model_mm, cf.hidden, cf.morphs, cf.uv, cf.pack)


def import_parts(path=None, separate=False):
    c = configure()
    f = s.path(path or c.file_in)
    if f.suffix.lower() not in (".3mf", ".stl"):
        raise ValueError("请选择 .stl 或 .3mf")
    if not c.uid or separate:
        with isolated(f.stem):
            s.new_project(f.stem)
            c = s.cfg()
            c.src = str(f)
            c.source_sha = digest(f)
            obs = exchange.read_parts(f)
            if obs:
                c.model = obs[0]
    else:
        obs = exchange.read_parts(f)
    if not obs:
        raise ValueError("未读到三角网格")
    s.shading("MATERIAL", obs)
    s.record("接入分件", f"{len(obs)} 件 · 按毫米读入", [f])
    return obs

# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender scene transactions, model identities, units and mesh interchange."""

import bpy, bmesh, os, re, uuid, json, math
import numpy as np
from mathutils import Matrix, Vector
from pathlib import Path
from .core import (
    valid,
    bound,
    sub,
    safe_name,
    write,
    folder,
    encode,
    stamp,
    linear,
    hexcolor,
    save,
    srgb,
    digest,
    read_json,
    DEFAULT_MM,
    norm,
)


class _LiveContext:
    # Blender uses a restricted context during extension registration.
    def __getattr__(self, key):
        return getattr(bpy.context, key)


C = _LiveContext()


def cfg():
    return C.scene.mfw


def mm():
    return (
        C.scene.unit_settings.scale_length * 1000
        if C.scene.unit_settings.system != "NONE"
        else float(C.scene.get("mfw_mm", DEFAULT_MM))
    )


def path(s):
    if not str(s).strip():
        raise ValueError("请先填写文件或文件夹路径")
    if str(s).startswith("//") and not bpy.data.filepath:
        raise ValueError("先保存工程，或填写绝对路径")
    return Path(bpy.path.abspath(str(s))).expanduser().resolve()


def root():
    d = path(cfg().output)
    if len(d.parts) < 2:
        raise ValueError("请选择工作子目录")
    return d


def project():
    if not cfg().project_dir:
        raise ValueError("请先导入模型或建立项目")
    return path(cfg().project_dir)


def step(name):
    d = project()
    return folder(d, name)


def home():
    value = os.getenv("MFW_HOME", "")
    if value and Path(value).is_dir():
        return Path(value).resolve()
    if hasattr(C.scene, "mfw") and cfg().hub and path(cfg().hub).is_dir():
        return path(cfg().hub)
    return Path(__file__).resolve().parents[1]


def record(op, info, files=None):
    d = {"at": stamp(), "op": op, "summary": str(info), "files": [str(p) for p in (files or [])]}
    if hasattr(C.scene, "mfw"):
        cfg().status = str(info)
        if files:
            cfg().last = str(files[0])
        if cfg().project_dir:
            try:
                dest = project()
                dest.mkdir(parents=True, exist_ok=True)
                with sub(dest, "操作记录.jsonl").open("a", encoding="utf8") as f:
                    f.write(json.dumps(d, ensure_ascii=False) + "\n")
            except OSError as e:
                print("MFW log", e)
    print("MFW", op, info, flush=True)
    return d


def object_mode():
    if C.object and C.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")


def select(*objects, active=None, mode=None):
    object_mode()
    for o in list(C.selected_objects):
        o.select_set(False)
    for o in objects:
        o.hide_set(False)
        o.select_set(True)
    if objects:
        C.view_layer.objects.active = active or objects[0]
        if mode and mode != "OBJECT":
            bpy.ops.object.mode_set(mode=mode)


def scene_setup(prepare=False):
    sc = C.scene
    if prepare or len(sc.objects) == 0:
        sc.unit_settings.system = "METRIC"
        sc.unit_settings.scale_length = 0.1
        sc.unit_settings.length_unit = "MILLIMETERS"
        sc.view_settings.view_transform = "Standard"
        sc.render.engine = "BLENDER_WORKBENCH"
        sc.render.fps = 30
        sc.frame_end = 120
        sc.tool_settings.use_keyframe_insert_auto = False
        if not sc.world:
            sc.world = bpy.data.worlds.new("青墨")
        sc.world.color = (0.019, 0.028, 0.045)
        sc.render.resolution_percentage = 100
    return sc


def new_project(name, scale=None):
    sc = scene_setup()
    if scale is not None and not len(sc.objects):
        sc.unit_settings.system = "METRIC"
        sc.unit_settings.scale_length = scale * 0.001
    output = folder(root(), name)
    cfg().project_dir = str(output)
    cfg().uid = uuid.uuid4().hex[:12]
    cfg().title = safe_name(name, 50)
    cfg().display_only = False
    cfg().rig = None
    cfg().model = None
    cfg().source_sha = ""
    cfg().part = None
    sc["mfw_mm"] = mm()
    col = bpy.data.collections.new("工坊 · " + cfg().title)
    col["mfw_uid"] = cfg().uid
    sc.collection.children.link(col)
    cfg().collection = col
    return output


def collection(kind):
    cf = cfg()
    parent = cf.collection
    if parent is None or parent.name not in bpy.data.collections:
        raise ValueError("当前场景没有活动项目，请导入或建项")
    col = next((g for g in parent.children if g.get("mfw_kind") == kind), None)
    if not col:
        col = bpy.data.collections.new(kind + " ／ " + cf.title[:8])
        col["mfw_kind"] = kind
        col["mfw_uid"] = cf.uid
        parent.children.link(col)
    return col


def tag(o, role, **opts):
    o["mfw_uid"] = cfg().uid
    o["mfw_role"] = role
    o["mfw_no_print"] = bool(cfg().display_only)
    if cfg().source_sha:
        o["mfw_sha"] = cfg().source_sha
    for k, v in opts.items():
        o["mfw_" + k] = v
    return o


def add(o, role, group="30 结构", **opts):
    tag(o, role, **opts)
    collection(group).objects.link(o)
    return o


def members(*roles):
    return [
        o
        for o in C.scene.objects
        if cfg().uid and o.get("mfw_uid") == cfg().uid and (not roles or o.get("mfw_role") in roles)
    ]


def ensure_print(*obs):
    if cfg().display_only or any(o is not None and o.get("mfw_no_print") for o in obs):
        raise ValueError("本项目规约仅允许数字展示，已停用实体输出")


def require_active(o):
    if not o:
        raise ValueError("没有活动对象")
    if (other := o.get("mfw_uid")) and other != cfg().uid:
        raise ValueError("当前模型来自另一项目，请先切回所属场景")
    return o


def rig():
    o = cfg().rig
    if not o or o.type != "ARMATURE":
        raise ValueError("请先导入 PMX 或指定工作骨架")
    return require_active(o)


def model():
    o = cfg().model
    if not o or o.type != "MESH":
        raise ValueError("请先指定源模型网格")
    return require_active(o)


def active():
    o = C.active_object
    if o and o.type == "MESH":
        return require_active(o)
    return model()


def show(o, state):
    o.hide_set(not state)
    o.hide_render = not state


def stash(obs):
    for o in obs:
        o["mfw_superseded"] = True
        show(o, False)


def visible_meshes(objects=None):
    return [
        o
        for o in (objects if objects is not None else members())
        if o.type == "MESH" and o.visible_get() and not o.hide_render
    ]


def abbr(s, n=58):
    return str(s).encode("utf8")[:n].decode("utf8", errors="ignore")


def material(name, hexcode):
    from .core import rgb

    key = "工坊 " + hexcode.upper() + " " + name[:15]
    m = bpy.data.materials.get(key)
    if not m:
        m = bpy.data.materials.new(key)
        m.diffuse_color = (*linear(rgb(hexcode)), 1.0)
        if not m.node_tree:
            m.use_nodes = True
        bs = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if bs:
            bs.inputs["Base Color"].default_value = m.diffuse_color
            bs.inputs["Roughness"].default_value = 0.53
    return m


def values(data, prop, n=1, dtype=np.float32):
    val = np.empty(len(data) * n, dtype)
    if len(val):
        data.foreach_get(prop, val)
    return val.reshape(-1, n) if n > 1 else val


def assign(data, prop, a, dtype=np.float32):
    if len(data):
        data.foreach_set(prop, np.ascontiguousarray(a, dtype=dtype).ravel())


def transform(v, mat):
    mat = np.asarray(mat, float)
    return np.asarray(v, float) @ mat[:3, :3].T + mat[:3, 3]


def vertices(o, world=True, scale=True):
    obj = o.evaluated_get(C.evaluated_depsgraph_get())
    a = values(obj.data.vertices, "co", 3)
    if world:
        a = transform(a, obj.matrix_world)
    return a * (mm() if scale else 1.0)


def box(obs):
    if not obs:
        raise ValueError("找不到可见网格")
    q = np.vstack([vertices(o) for o in obs])
    if len(q) < 1:
        raise ValueError("空网格")
    return q.min(0), q.max(0)


def meshdata(o, **kw):
    """Triangulated evaluated copy in mm, face numbers map to original polygons if topology unchanged."""
    if o.mode == "EDIT":
        o.update_from_editmode()
    C.view_layer.update()
    obj = o.evaluated_get(C.evaluated_depsgraph_get())
    me = obj.data
    if len(me.polygons) < 1:
        raise ValueError(o.name + " 没有可用面")
    me.calc_loop_triangles()
    v = transform(values(me.vertices, "co", 3), obj.matrix_world) * mm()
    f = values(me.loop_triangles, "vertices", 3, "i")
    loops = values(me.loop_triangles, "loops", 3, "i")
    poly = values(me.loop_triangles, "polygon_index", 1, "i")
    if obj.matrix_world.to_3x3().determinant() < 0:
        f = f[:, ::-1].copy()
        loops = loops[:, ::-1].copy()
    ids = values(me.polygons, "material_index", 1, "i")[poly]
    uv = values(me.uv_layers.active.data, "uv", 2)[loops] if me.uv_layers.active else None
    out = dict(v=v, f=f, uv=uv, ids=ids, poly=poly, mats=[m.material for m in o.material_slots])
    if kw.get("normals", False):
        out["vn"] = values(me.vertices, "normal", 3) @ np.linalg.inv(np.asarray(obj.matrix_world)[:3, :3])
    return out


def compact(data, idx):
    idx = np.asarray(idx)
    a = data["f"][idx]
    if len(a) == 0:
        raise ValueError("选择为空，请检查材质或面号")
    uniq, rev = np.unique(a.reshape(-1), return_inverse=True)
    return dict(
        v=data["v"][uniq],
        f=rev.reshape(-1, 3),
        uv=data["uv"][idx] if data.get("uv") is not None else None,
        ids=data["ids"][idx],
        poly=data["poly"][idx],
        mats=data["mats"],
        origin=uniq,
        **({"carrier_xy": data["carrier_xy"][uniq]} if "carrier_xy" in data else {}),
    )


def new_mesh(name, v, f, uv=None, mats=None, ids=None, smooth=False, **ignored):
    v = valid(np.asarray(v, float)).reshape(-1, 3)
    f = np.ascontiguousarray(f, "i").reshape(-1, 3)
    if len(f) == 0 or f.min() < 0 or f.max() >= len(v):
        raise ValueError("几何为空或三角面索引错误")
    if uv is not None and np.asarray(uv).size != len(f) * 6:
        raise ValueError("UV 与面数不匹配")
    me = bpy.data.meshes.new(abbr(name))
    # foreach_set avoids Python lists for million-face meshes.
    me.vertices.add(len(v))
    assign(me.vertices, "co", v / mm())
    me.loops.add(3 * len(f))
    assign(me.loops, "vertex_index", f, "i")
    me.polygons.add(len(f))
    assign(me.polygons, "loop_start", np.arange(len(f)) * 3, "i")
    me.update(calc_edges=True)
    if mats:
        for m in mats:
            me.materials.append(m)
    if uv is not None:
        layer = me.uv_layers.new(name="PMX_UV")
        assign(layer.data, "uv", uv)
    if ids is not None:
        assign(me.polygons, "material_index", ids, "i")
    if smooth:
        assign(me.polygons, "use_smooth", np.ones(len(f), bool), bool)
    me.update()
    return me


def mesh_object(name, role, group="30 结构", color="#DCE3EE", **data):
    if not data.get("mats"):
        data.update(mats=[material(role, color)], ids=None)
    o = bpy.data.objects.new(abbr(name), new_mesh(name, **data))
    add(o, role, group)
    # Blender uniquifies labels across *all* scenes in a session (e.g. .001).
    # Store the intended name so recipes can address this particular project's objects.
    o["mfw_recipe_name"] = str(name)
    o.color = (*linear_from(color), 1.0)
    return o


def linear_from(code):
    from .core import rgb

    return linear(rgb(code))


def freeze(o=None, title=None, hide=True, group="20 姿态定格"):
    object_mode()
    o = o or model()
    q = meshdata(o)
    name = title or "定格 · " + cfg().title
    a = mesh_object(name, "FROZEN", group, smooth=True, **q)
    a["mfw_origin"] = o.name
    if hide:
        show(o, False)
    select(a)
    return a


def shading(mode="TEXTURE", focus=None):
    """Workbench inspection with no material changes or destruction of UV data."""
    color_preview = (
        mode == "MATERIAL"
        and C.view_layer.objects.active is not None
        and C.view_layer.objects.active.get("mfw_role") == "COLOR"
    )

    def apply(space):
        space.light = "STUDIO"
        space.color_type = mode
        space.single_color = (0.76, 0.73, 0.68)
        space.show_shadows = False
        space.show_cavity = True
        try:
            space.studio_light = "paint.sl" if mode == "TEXTURE" or color_preview else "outdoor.sl"
        except TypeError:
            pass
        space.cavity_type = "WORLD" if mode == "TEXTURE" else "BOTH"
        space.curvature_ridge_factor = 0.58
        space.curvature_valley_factor = 0.69
        space.cavity_ridge_factor = 0.22
        space.cavity_valley_factor = 0.42 if mode == "TEXTURE" else 0.78
        space.show_specular_highlight = False
        space.show_object_outline = False
        space.background_type = "WORLD"

    apply(C.scene.display.shading)
    if not C.screen:
        return
    for area in C.screen.areas:
        if area.type != "VIEW_3D":
            continue
        sp = area.spaces.active
        sp.shading.type = "SOLID"
        apply(sp.shading)
        if focus is not None:
            from mathutils import Quaternion

            shown = focus if isinstance(focus, (list, tuple)) else [focus]
            a, b = box(shown)
            r = sp.region_3d
            r.view_rotation = Quaternion((0.70710678, 0.70710678, 0, 0))
            if len(shown) == 1:
                ob = shown[0]
                if ob.get("mfw_front") == "-Z":
                    r.view_rotation = Quaternion((0.0, 1.0, 0.0, 0.0))
                elif ob.get("mfw_view_normal") is not None:
                    from mathutils import Vector

                    r.view_rotation = Vector(ob["mfw_view_normal"]).to_track_quat("Z", "Y")
            r.view_location = (a + b) / mm() * 0.5
            r.view_distance = float(max(b - a) / mm()) * 1.5
            r.view_perspective = "ORTHO"
            sp.overlay.show_floor = False
            sp.overlay.show_axis_x = False
            sp.overlay.show_axis_y = False
            sp.overlay.show_bones = False
            sp.overlay.show_outline_selected = False
            sp.overlay.show_relationship_lines = False
            sp.overlay.show_cursor = False
            sp.overlay.show_extras = False
        area.tag_redraw()


def save_project(dest=None, copy=False):
    object_mode()
    p = Path(dest) if dest else project() / (safe_name(cfg().title) + ".blend")
    p.parent.mkdir(parents=True, exist_ok=True)
    old = C.preferences.filepaths.save_version
    try:
        if not p.exists() or Path(bpy.data.filepath).resolve() == p.resolve():
            pass
        else:
            if dest:
                raise ValueError("目标工程已存在，请另存新目录")
            p = step("另存") / p.name
        if not p.exists():
            C.preferences.filepaths.save_version = 0
        status = bpy.ops.wm.save_as_mainfile(filepath=str(p), compress=True, copy=copy, relative_remap=True)
        if "FINISHED" not in status:
            raise ValueError("保存未完成")
    finally:
        C.preferences.filepaths.save_version = old
    return p

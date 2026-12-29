# SPDX-License-Identifier: GPL-3.0-or-later
"""PMX to a Blender armature, texture stack, weights, morphs and collider records."""

import bpy, json, os, unicodedata
from pathlib import Path
import numpy as np
from . import source
from .studio import (
    C,
    cfg,
    path,
    project,
    new_project,
    tag,
    add,
    select,
    object_mode,
    mesh_object,
    shading,
    scene_setup,
    mm,
    material,
    abbr,
    assign,
    record,
    show,
    collection,
    vertices,
    model,
    rig,
)
from .core import (
    save,
    sub,
    ranges,
    digest,
    safe_name,
    valid,
    bound,
    norm,
    unit,
    WHITE,
    read_json,
    write,
    NO_PRINT,
    encode,
)


def image(file, pmx_ref="", pack=True):
    im = bpy.data.images.load(str(file), check_existing=False)
    if not im or not im.size[0]:
        raise ValueError("贴图解码失败 " + str(file))
    im["mfw_tag"] = pmx_ref
    if not im.packed_file and pack:
        im.pack()
    return im


def texture(idx, m, im=None):
    mat = bpy.data.materials.new(abbr("%02d · %s" % (idx, m["name"])))
    mat["mfw_mat"] = idx
    mat["mfw_texture"] = m["tex"]
    mat["mfw_label"] = m["name"]
    mat["mfw_flags"] = m["flags"]
    c = np.clip(np.array(m["color"]), 0, 1)
    mat.diffuse_color = tuple(c)
    if not mat.node_tree:
        mat.use_nodes = True
    tree = mat.node_tree
    tree.nodes.clear()
    bs = tree.nodes.new("ShaderNodeBsdfPrincipled")
    bs.location = (20, 50)
    bs.inputs["Base Color"].default_value = c
    bs.inputs["Alpha"].default_value = float(c[3])
    bs.inputs["Roughness"].default_value = 0.62
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    output.location = (365, 55)
    tree.links.new(bs.outputs[0], output.inputs["Surface"])
    if im:
        tex = tree.nodes.new("ShaderNodeTexImage")
        tex.location = (-380, 60)
        tex.label = "PMX · " + m["tex"]
        tex.image = im
        tex.interpolation = "Linear"
        tree.links.new(tex.outputs["Color"], bs.inputs["Base Color"])
        if c[3] > 0.999:
            tree.links.new(tex.outputs["Alpha"], bs.inputs["Alpha"])
        else:
            mul = tree.nodes.new("ShaderNodeMath")
            mul.operation = "MULTIPLY"
            mul.location = (-156, -212)
            mul.inputs[1].default_value = c[3]
            tree.links.new(tex.outputs["Alpha"], mul.inputs[0])
            tree.links.new(mul.outputs[0], bs.inputs["Alpha"])
        tree.nodes.active = tex
        mat.diffuse_color = (0.8, 0.79, 0.76, 1)
    return mat


def skeleton(p, scale):
    joints = p.bones
    n = len(joints)
    if n == 0:
        return None, []
    rest = valid(np.array([b["pos"] for b in joints], float))[:, [0, 2, 1]]
    names = {unicodedata.normalize("NFKC", b["name"]): i for i, b in enumerate(joints)}
    parents = np.array([b["parent"] for b in joints])
    children = {}
    for i, j in enumerate(parents):
        if j < 0:
            continue
        if j >= n:
            raise ValueError("骨骼父项越界")
        if norm(rest[j] - rest[i]) > 0.02 and not joints[i]["name"].endswith("+"):
            children.setdefault(j, []).append(i)
    visited = set()
    for idx in range(n):
        chain = set()
        i = idx
        while i >= 0 and i not in visited:
            if i in chain:
                raise ValueError("骨骼父子循环")
            chain.add(i)
            i = int(parents[i])
        visited.update(chain)
    tails = []
    for i, b in enumerate(joints):
        end = b.get("end", -1)
        a = rest[i]
        tail = rest[end] if 0 <= end < n else a + np.array(b.get("tip", (0, 0, 0)))[[0, 2, 1]]
        if b["name"].endswith("手首"):
            mid = names.get(b["name"][:1] + "中指1")
            if mid is not None:
                tail = rest[mid]
        if norm(tail - a) < 0.025:
            child = children.get(i, [])
            if child and norm(rest[child[0]] - a) < 1.8:
                tail = rest[child[0]]
            else:
                dr = a - rest[parents[i]] if 0 <= parents[i] < n else np.zeros(3)
                tail = a + (unit(dr) * 0.18 if norm(dr) > 0.02 else np.array([0.0, 0.0, 0.15]))
        tails.append(tail)
    tails = valid(np.array(tails))
    arm = bpy.data.armatures.new(abbr(p.name + " · PMX"))
    o = add(bpy.data.objects.new(abbr("骨架 · " + p.name), arm), "RIG", "10 原始模型")
    o["mfw_scale"] = float(scale)
    arm.display_type = "STICK"
    arm.show_names = False
    o.show_in_front = False
    select(o, mode="EDIT")
    actual = []
    try:
        for i, b in enumerate(joints):
            eb = arm.edit_bones.new(abbr(b["name"] or "Bone_%d" % i))
            eb.head = rest[i] * scale
            eb.tail = tails[i] * scale
            actual.append(eb.name)
        for i, j in enumerate(parents):
            if j >= 0:
                arm.edit_bones[actual[i]].parent = arm.edit_bones[actual[j]]
    finally:
        object_mode()
    for i, k in enumerate(actual):
        bone = arm.bones.get(k)
        if not bone:
            raise ValueError("骨骼太短或单位异常 " + str(i))
        bone["mmd_name"] = joints[i]["name"]
        bone["mmd_name_en"] = joints[i]["en"]
        bone["mfw_id"] = i
        o.pose.bones[k].rotation_mode = "QUATERNION"
    return o, actual


def weights(o, p, uniq, arm, names):
    if not arm:
        return
    w = p.w[uniq].astype(float)
    ids = p.j[uniq]
    w[(ids < 0) | (ids >= len(names))] = 0
    w = np.clip(w, 0, 1)
    w /= np.maximum(w.sum(1)[:, None], 1.0e-7)
    ii, jj = np.nonzero(w > 1.0e-7)
    groups = {}
    for i, j in zip(ii, jj):
        groups.setdefault(int(ids[i, j]), {}).setdefault(round(float(w[i, j]), 7), []).append(int(i))
    for k, by in sorted(groups.items()):
        g = o.vertex_groups.new(name=names[k])
        for val, a in by.items():
            g.add(a, val, "ADD")
    o.parent = arm
    mod = o.modifiers.new("PMX · 骨骼变形", "ARMATURE")
    mod.object = arm
    mod.use_deform_preserve_volume = False
    mod.use_vertex_groups = True


def shape(o, p, uniq, scale, wanted, limit=9000000):
    if not wanted:
        return []
    rev = np.full(len(p.v), -1, np.int32)
    rev[uniq] = np.arange(len(uniq))
    used = []
    base = p.v[uniq][:, [0, 2, 1]] * scale
    for k, a in p.morphs.items():
        if wanted not in (True, "*") and k not in wanted:
            continue
        if (len(used) + 1) * len(base) > limit:
            break
        if len(a) and a["idx"].max() >= len(rev):
            continue
        idx = rev[a["idx"]]
        sel = idx >= 0
        if not np.any(sel):
            continue
        if not o.data.shape_keys:
            o.shape_key_add(name="PMX · 初始")
        q = base.copy()
        q[idx[sel]] += a["vec"][sel][:, [0, 2, 1]] * scale
        if not np.isfinite(q).all():
            continue
        key = o.shape_key_add(name=abbr("表情 · " + k), from_mix=False)
        assign(key.data, "co", q)
        # Blender may leave an added key fully applied. PMX morphs are controls, not a pose.
        key.value = 0.0
        used.append(k)
    if o.data.shape_keys:
        for k in o.data.shape_keys.key_blocks[1:]:
            k.value = 0.0
        o.active_shape_key_index = 0
    return used


def arrays(p, mask, scale_mm):
    ids = source.mat_ids(p)
    keep = ~np.isin(ids, mask)
    tri = p.f[keep][:, [0, 2, 1]]
    if len(tri) == 0:
        raise ValueError("所有材质都被过滤了")
    used, f = np.unique(tri.ravel(), return_inverse=True)
    f = f.reshape(-1, 3)
    xyz = p.v[used][:, [0, 2, 1]].astype(float) * scale_mm
    uv = p.uv[used][f].copy()
    uv[:, :, 1] = 1.0 - uv[:, :, 1]
    return dict(v=xyz, f=f, ids=ids[keep], uv=uv), used, np.flatnonzero(keep)


def rig_data(o=None):
    o = o or rig()
    if o.get("mfw_physics_text", "") in bpy.data.texts:
        return json.loads(bpy.data.texts[o["mfw_physics_text"]].as_string())
    raise ValueError("非工坊骨架，请在「随骨」页指定 PMX 匹配")


def import_pmx(file, member="", scale_mm=10.0, hide="AUTO", morphs=True, uv=True, pack=True, extras=True):
    object_mode()
    p = source.read_model(path(file), member)
    if not p.mats or len(p.mats) > 32760:
        raise ValueError("材质数量超出可用范围")
    bound(scale_mm, 0.05, 1000.0, "PMX 单位毫米")
    if hide not in ("AUTO", None):
        p.mask = ranges(hide, len(p.mats))
    data, uniq, faceid = arrays(p, p.mask, scale_mm)
    dest = new_project(p.name or Path(p.member).stem)
    cf = cfg()
    cf.source_sha = p.sha
    cf.display_only = p.no_print
    cf.designer = "杏子酱Kyouko" if p.sha == WHITE else (p.name or Path(p.member).stem)
    cf.credit = (
        "《绝区零》© miHoYo · 个人研究，禁止再配布" if p.sha == WHITE else "原文件 " + p.member + " · 请核对包内规约"
    )
    cf.src = str(p.source.path)
    cf.member = p.member
    cf.model_mm = scale_mm
    mapping, info = source.extracts(p, dest / "01 原件", uv=uv, include_extras=extras)
    scale = scale_mm / mm()
    arm, names = skeleton(p, scale)
    ims = {}
    mats = []
    for i, m in enumerate(p.mats):
        bmp = mapping.get(m["tex"])
        if bmp and bmp not in ims:
            try:
                ims[bmp] = image(bmp, m["tex"], pack)
            except Exception as ex:
                info.setdefault("load_errors", []).append(str(ex))
        mats.append(texture(i, m, ims.get(bmp)))
    obj = mesh_object("原件 · " + cf.title, "SOURCE", "10 原始模型", mats=mats, smooth=True, **data)
    obj["mfw_hide"] = ",".join(map(str, p.mask))
    obj["mfw_scale_mm"] = float(scale_mm)
    obj["mfw_pmx_member"] = p.member
    attr = obj.data.attributes.new("pmx_vertex", "INT", "POINT")
    assign(attr.data, "value", uniq, "i")
    attr = obj.data.attributes.new("pmx_face", "INT", "FACE")
    assign(attr.data, "value", faceid, "i")
    weights(obj, p, uniq, arm, names)
    ks = shape(obj, p, uniq, scale, morphs)
    cf.model = obj
    cf.rig = arm
    if arm:
        text = bpy.data.texts.new("骨骼与刚体 · " + cf.title[:12] + ".json")
        text.write(encode(dict(sha=p.sha, bones=p.bones, rigids=p.rigids, links=p.links, names=names)))
        arm["mfw_physics_text"] = text.name
        text.use_fake_user = True
        if hasattr(arm, "pose_spring"):
            arm.pose_spring.draw = False
    txt = bpy.data.texts.new("来源规约 · " + cf.title[:12] + ".txt")
    txt.write(
        "\n".join(
            [cf.title, p.member, str(p.source.path), p.sha, p.info.replace("\r", ""), p.info_en.replace("\r", "")]
        )
    )
    txt.use_fake_user = True
    if arm:
        arm.hide_render = True
    select(obj)
    C.view_layer.update()
    shading("TEXTURE", obj)
    brief = source.summary(p)
    brief.update(
        uid=cf.uid,
        scale_mm=scale_mm,
        mm_per_unit=mm(),
        visible_vertices=len(uniq),
        visible_faces=len(faceid),
        created_keys=ks,
        missing=info["texture_errors"],
        loaded_images=len(ims),
        packed=pack,
        note="保留 PMX 骨架和线性权重。SDEF 与 QDEF 按线性混合近似。IK、材质变形、软体不自动启用。",
    )
    save(dest / "项目.json", brief)
    record("导入", f"{cf.title} · {len(names)} 骨 / {len(ims)} 图 / {len(info['texture_errors'])} 项贴图待查", [dest])
    return obj, arm, brief


def reopen_layers(hidden=""):
    old = model()
    a = rig()
    file = cfg().src
    p = source.read_model(file, cfg().member)
    if p.sha != cfg().source_sha:
        raise ValueError("原包已变化，不能同步材质")
    rd = rig_data(a)
    mask = p.mask if hidden == "AUTO" else ranges(hidden, len(p.mats))
    data, uniq, faceid = arrays(p, mask, float(old.get("mfw_scale_mm", cfg().model_mm)))
    o = mesh_object(
        "对照层 · " + cfg().title, "LAYER", "10 原始模型", mats=list(old.data.materials), smooth=True, **data
    )
    attr = o.data.attributes.new("pmx_vertex", "INT", "POINT")
    assign(attr.data, "value", uniq, "i")
    attr = o.data.attributes.new("pmx_face", "INT", "FACE")
    assign(attr.data, "value", faceid, "i")
    weights(o, p, uniq, a, rd["names"])
    o["mfw_hide"] = ",".join(map(str, mask))
    show(old, False)
    select(o)
    return o


def extract_only(file, member, base):
    from .core import folder

    p = source.read_model(file, member)
    dest = folder(base, p.name + " · 贴图")
    _, q = source.extracts(p, dest)
    return dest, q

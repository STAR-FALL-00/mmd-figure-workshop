# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender-only native solver adapter. No workshop-specific code or external wheel required."""

import json, uuid, bpy
from types import SimpleNamespace
import numpy as np
from mathutils import Vector


class Context:
    def __getattr__(self, key):
        return getattr(bpy.context, key)


C = Context()


def abbr(s, n=58):
    return str(s).encode("utf8")[:n].decode("utf8", errors="ignore")


def cfg():
    sc = C.scene
    if not sc.get("ps_source_uid"):
        sc["ps_source_uid"] = uuid.uuid4().hex
    return SimpleNamespace(title=sc.name, uid=sc["ps_source_uid"])


def rig():
    obj = C.object
    if not obj or obj.type != "ARMATURE":
        raise ValueError("请选中活动骨架")
    return obj


def meshes(arm):
    return [
        x
        for x in C.scene.objects
        if x.type == "MESH"
        and x.visible_get()
        and (
            x.parent == arm or any(m.type == "ARMATURE" and m.object == arm and m.show_viewport for m in x.modifiers)
        )
    ]


def model():
    candidates = meshes(rig())
    return max(candidates, key=lambda x: len(x.data.vertices), default=None)


def object_mode():
    if C.mode != "OBJECT" and bpy.ops.object.mode_set.poll():
        bpy.ops.object.mode_set(mode="OBJECT")


def select(*obs, mode=None):
    object_mode()
    for ob in list(C.selected_objects):
        ob.select_set(False)
    for ob in obs:
        ob.hide_set(False)
        ob.select_set(True)
    if obs:
        C.view_layer.objects.active = obs[0]
        if mode and mode != "OBJECT":
            bpy.ops.object.mode_set(mode=mode)


def shading(key, obs):
    if C.screen:
        for ar in C.screen.areas:
            if ar.type == "VIEW_3D":
                sp = ar.spaces.active
                sp.shading.type = "SOLID"
                sp.shading.color_type = key
                sp.region_3d.view_perspective = "ORTHO"


def mm():
    u = C.scene.unit_settings
    return u.scale_length * 1000.0 if u.system != "NONE" else 1000.0


def box(obs):
    a = np.array([(ob.matrix_world @ Vector(p))[:] for ob in obs for p in ob.bound_box]) * mm()
    return a.min(0), a.max(0)


def material(name, label):
    name = "随骨 · " + name
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.diffuse_color = (0.08, 0.62, 0.46, 1.0) if label.startswith("#57") else (0.9, 0.29, 0.10, 1.0)
    return m


def add(ob, role, group):
    sc = C.scene
    key = "随骨 · 原生试算副本"
    coll = sc.collection.children.get(key)
    if not coll:
        coll = bpy.data.collections.new(key)
        sc.collection.children.link(coll)
    coll.objects.link(ob)
    ob["ps_role"] = role
    if ob.get("mfw_uid"):
        ob["mfw_role"] = role
        ob["mfw_reference_only"] = True
    return ob


def show(ob, state):
    ob.hide_set(not state)
    ob.hide_render = not state


def restore_source():
    sc = C.scene
    if not sc.get("ps_last_copy"):
        raise ValueError("没有可切回的副本")
    q = json.loads(sc["ps_last_copy"])
    arm = sc.objects.get(q["source"])
    if not arm or arm.type != "ARMATURE":
        raise ValueError("原骨架处于其他场景或已改名")
    object_mode()
    for key in q["new"]:
        ob = sc.objects.get(key)
        if ob and ob.get("ps_role") in ("SIM", "SIM_RIG"):
            show(ob, False)
    for key, hide, rhide in q["visible"]:
        ob = sc.objects.get(key)
        if ob:
            ob.hide_set(hide)
            ob.hide_render = rhide
    select(arm, mode="POSE")
    del sc["ps_last_copy"]

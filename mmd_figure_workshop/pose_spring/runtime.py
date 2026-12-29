# SPDX-License-Identifier: GPL-3.0-or-later
"""Live preview, reversible static settle and non-destructive action bake."""

import bpy
from mathutils import Matrix
from bpy.app.handlers import persistent
import time
import traceback
from .engine import System, snapshot, restore

_live = None
_last = 0.0
_inside = False
_saved = None
message = ""


def live():
    return _live


def redraw():
    wm = getattr(bpy.context, "window_manager", None)
    if wm:
        for w in wm.windows:
            for area in w.screen.areas:
                if area.type == "VIEW_3D":
                    area.tag_redraw()


def mark(obj, state):
    global _saved
    _saved = (obj, state)


def forget():
    global _saved
    _saved = None


def previous(obj):
    return _saved is not None and _saved[0] == obj


def rollback(obj):
    global _saved
    if not previous(obj):
        return False
    restore(obj, _saved[1])
    _saved = None
    return True


def halt(keep=False, from_timer=False):
    global _live, _inside
    sim = _live
    _live = None
    _inside = False
    if not from_timer and bpy.app.timers.is_registered(tick):
        bpy.app.timers.unregister(tick)
    if sim:
        try:
            if keep:
                mark(sim.arm, sim.start)
            else:
                restore(sim.arm, sim.base if sim.scene.frame_current != sim.first_frame else sim.start)
        except (ReferenceError, RuntimeError, KeyError):
            pass
    redraw()


def tick():
    global _last, message
    sim = _live
    if not sim:
        return None
    try:
        if (
            sim.scene != bpy.context.scene
            or bpy.context.object != sim.arm
            or sim.arm.mode != "POSE"
            or sim.arm.name not in bpy.data.objects
        ):
            halt(from_timer=True)
            return None
        t = time.perf_counter()
        if not _inside and not (bpy.context.screen and bpy.context.screen.is_animation_playing):
            sim.advance(min(0.066, max(0.001, t - _last)))
            redraw()
        _last = t
        return 0.016
    except Exception as err:
        message = "已暂停预览 · " + str(err)
        traceback.print_exc()
        halt(from_timer=True)
        return None


def play(arm, scene):
    global _live, _last, message
    halt()
    _live = System(arm, scene)
    _live.first_frame = scene.frame_current
    _last = time.perf_counter()
    message = "已跳过 %d 根已有约束的骨骼" % len(_live.omitted) if _live.omitted else ""
    bpy.app.timers.register(tick, first_interval=0.016)
    return _live


def settle(arm, scene, seconds=None, system=None):
    sim = system or System(arm, scene)
    mark(arm, sim.start)
    t = arm.pose_spring.seconds if seconds is None else seconds
    hz = arm.pose_spring.hz
    n = round(t * hz)
    for i in range(0, max(1, n), 8):
        sim.advance(max(1, min(8, n - i)) / hz)
    return sim


@persistent
def pre(scene, *args):
    global _inside
    if _live and not _inside and scene == _live.scene:
        _inside = True
        restore(_live.arm, _live.base)


@persistent
def post(scene, *args):
    global _inside
    sim = _live
    if sim and _inside and scene == sim.scene:
        try:
            sim.read_frame()
            delta = scene.frame_current - sim.last_frame
            if delta < 0 or delta > 6:
                sim.reset()
            else:
                sim.advance(max(1, delta) * scene.render.fps_base / scene.render.fps)
            sim.last_frame = scene.frame_current
        except Exception:
            traceback.print_exc()
            halt()
        finally:
            _inside = False


@persistent
def cleanup(*args):
    from . import fingercheck

    fingercheck.clear()
    global _live, _saved, _inside, message
    if _live:
        halt()
    _live = None
    _saved = None
    _inside = False
    message = ""


def set_action(obj, act, key):
    ad = obj.animation_data_create()
    ad.action = act
    if act and key and hasattr(act, "slots"):
        slot = next((s for s in act.slots if s.identifier == key), None)
        if slot and hasattr(ad, "action_slot"):
            ad.action_slot = slot


def write_state(pb, mat):
    pb.spring_proxy.original = tuple(v for row in mat for v in row)
    pb.spring_proxy.baked = True


def recover(arm, scene):
    cfg = arm.pose_spring
    if not cfg.saved_bake:
        raise ValueError("未保存上一次烘焙的源动作")
    if not arm.animation_data or arm.animation_data.action != cfg.baked_action:
        raise ValueError("当前动作已切换，请先选回随骨烘焙动作")
    set_action(arm, cfg.saved_action, cfg.previous_slot)
    for pb in arm.pose.bones:
        if pb.spring_proxy.baked:
            pb.matrix_basis = Matrix([pb.spring_proxy.original[r : r + 4] for r in range(0, 16, 4)])
            pb.spring_proxy.baked = False
    cfg.baked_action = None
    cfg.saved_action = None
    cfg.saved_bake = False
    cfg.previous_slot = ""
    scene.frame_set(scene.frame_current)


def bake(arm, scene, wm=None):
    """First solve from the untouched input, then write rotations to a duplicate."""
    global _inside
    halt()
    cfg = arm.pose_spring
    if cfg.saved_bake:
        raise ValueError("已有烘焙记录。请先还原源动作，或另存工程")
    lo, hi = cfg.bake_first, cfg.bake_last
    if hi < lo:
        raise ValueError("末帧必须在首帧之后")
    sim = System(arm, scene)
    keys = sim.keys
    old = scene.frame_current
    ad = arm.animation_data
    if ad and ad.use_nla and any(not t.mute and t.strips for t in ad.nla_tracks):
        raise ValueError("请在副本里先禁用 NLA 叠层，再烘焙当前动作")
    src = ad.action if ad else None
    sl = getattr(getattr(ad, "action_slot", None), "identifier", "")
    data = []
    initial = snapshot(arm, keys)
    out = None
    _inside = True
    if wm:
        wm.progress_begin(0, (hi - lo + 1) * 2)
    try:
        try:
            for frame in range(lo, hi + 1):
                restore(arm, initial)
                scene.frame_set(frame)
                if frame == lo:
                    sim = System(arm, scene)
                else:
                    sim.read_frame()
                    sim.advance(scene.render.fps_base / scene.render.fps)
                data.append(snapshot(arm, keys))
                if wm:
                    wm.progress_update(frame - lo + 1)
        finally:
            restore(arm, initial)
            scene.frame_set(old)
        out = src.copy() if src else bpy.data.actions.new("Pose Spring")
        out.name = (src.name if src else arm.name) + " · 随骨"
        out.use_fake_user = True
        set_action(arm, out, sl)
        for name in keys:
            write_state(arm.pose.bones[name], initial[name])
        for idx, state in enumerate(data):
            for name in keys:
                pb = arm.pose.bones[name]
                quat = state[name].to_quaternion()
                if pb.rotation_mode == "QUATERNION":
                    if quat.dot(pb.rotation_quaternion) < 0:
                        quat.negate()
                    pb.rotation_quaternion = quat
                    channel = "rotation_quaternion"
                elif pb.rotation_mode == "AXIS_ANGLE":
                    axis, angle = quat.to_axis_angle()
                    pb.rotation_axis_angle = (angle, *axis)
                    channel = "rotation_axis_angle"
                else:
                    pb.rotation_euler = quat.to_euler(pb.rotation_mode, pb.rotation_euler)
                    channel = "rotation_euler"
                if not pb.keyframe_insert(channel, frame=lo + idx, group=name):
                    raise ValueError("无法给 " + name + " 写入旋转键")
            if wm:
                wm.progress_update(len(data) + idx + 1)
        cfg.saved_action = src
        cfg.baked_action = out
        cfg.previous_slot = sl
        cfg.saved_bake = True
    except Exception:
        if out:
            set_action(arm, src, sl)
            bpy.data.actions.remove(out)
        restore(arm, initial)
        for k in keys:
            arm.pose.bones[k].spring_proxy.baked = False
        raise
    finally:
        if wm:
            wm.progress_end()
        _inside = False
        scene.frame_set(old)
    return out, len(data), len(keys)


HOOKS = (
    ("frame_change_pre", pre),
    ("frame_change_post", post),
    ("load_pre", cleanup),
    ("undo_pre", cleanup),
    ("redo_pre", cleanup),
)

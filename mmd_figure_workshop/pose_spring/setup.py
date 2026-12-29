# SPDX-License-Identifier: GPL-3.0-or-later
import bpy, math
from mathutils import Vector, Matrix, Quaternion, Euler
from bpy.props import (
    BoolProperty as Bool,
    BoolVectorProperty as Flags,
    FloatProperty as Float,
    FloatVectorProperty as Vec,
    EnumProperty as Enum,
    StringProperty as Str,
    IntProperty as Int,
    CollectionProperty as ListOf,
    PointerProperty as Pointer,
)
from bpy.types import PropertyGroup
from .engine import profile

ROLES = [("SWING", "摆动", "随父骨和惯性摆动"), ("FIXED", "碰撞体", "跟随原动作，只推开接收该组的骨骼")]
SHAPES = [
    ("CAPSULE", "胶囊", "沿局部 Y 轴"),
    ("SPHERE", "球", "使用 X 半径"),
    ("BOX", "盒", "半边长，沿代理局部坐标"),
]
REFERENCES = [
    ("CAPTURE", "已记录造型", "将记录的局部姿势作为回弹目标，未记录时跟随输入"),
    ("INPUT", "逐帧原动作", "跟随当前原动作"),
    ("START", "启动姿势", "以按开始时的姿态为准"),
    ("REST", "静置姿势", "回到骨架的静置方向"),
]
PRESETS = {
    "HAIR": ("发束", 2.8, 7.0, 0.70, 38.0, 1.0, 0.16),
    "TAPE": ("飘带", 1.8, 5.8, 0.35, 56.0, 1.0, 0.12),
    "SKIRT": ("裙摆", 4.5, 10.0, 0.82, 26.0, 1.5, 0.06),
    "WING": ("羽饰", 5.2, 11.0, 0.92, 18.0, 1.25, 0.05),
    "BODY": ("身体碰撞", 4.0, 8.0, 1.0, 30.0, 1.0, 0.45),
    "POSE": ("保留姿态", 6.5, 15.0, 1.0, 17.0, 1.0, 0.115),
}


class PS_SettingsSlot(PropertyGroup):
    name: Str(name="组名", default="发束")
    reference: Enum(name="回弹目标", items=REFERENCES, default="CAPTURE")
    frequency: Float(name="回弹频率", default=2.8, min=0.0, max=40.0, subtype="FREQUENCY")
    drag: Float(name="阻尼", min=0.0, max=50.0, default=7.0)
    mass: Float(name="惯性权重", default=1.0, min=0.05, max=12.0)
    compensation: Float(name="重力补偿", default=0.70, min=0.0, max=1.0, subtype="FACTOR")
    gravity: Float(name="重力倍率", default=1.0, min=-3, max=4)
    wind: Float(name="风力倍率", default=1.0, min=0, max=10.0)
    limit: Float(name="摆角上限", subtype="ANGLE", min=0.0, max=math.pi, default=0.68)
    radius: Float(name="初始半径比例", min=0.01, max=3.0, default=0.16)
    send: Flags(name="发出组", size=16, default=(True,) + (False,) * 15)
    receive: Flags(name="接收组", size=16, default=(True,) * 16)


class PS_BoneProxy(PropertyGroup):
    enabled: Bool(name="参与", default=False)
    role: Enum(name="功能", items=ROLES)
    shape: Enum(name="体积", items=SHAPES)
    slot: Str(name="参数组")
    offset: Vec(name="中心 · 骨长", size=3, default=(0, 0.5, 0), precision=3)
    size: Vec(name="半尺寸 · 骨长", size=3, min=0.002, max=100.0, default=(0.16, 0.5, 0.16), precision=3)
    rotation: Vec(name="转向", size=3, subtype="EULER")
    saved: Bool(default=False)
    target: Vec(size=4, subtype="QUATERNION", default=(1, 0, 0, 0))
    marked: Bool(default=False)
    bookmark: Vec(size=16)
    baked: Bool(default=False)
    original: Vec(size=16)


def toggle_draw(self, context):
    from . import overlay

    overlay.ensure(context)


class PS_Data(PropertyGroup):
    slots: ListOf(type=PS_SettingsSlot)
    overlay_selected: Bool(name="只画已选代理", default=False)
    selected: Int(min=0, default=0)
    reach: Int(name="向上节数", description="从活动骨向上追溯同一参数组，包含活动骨自己", min=1, max=16, default=6)
    hz: Int(name="求解频率", default=90, min=24, max=360)
    iterations: Int(name="碰撞迭代", default=3, min=1, max=14)
    self_contact: Bool(name="链之间相互检测", default=False)
    contacts: Bool(name="碰撞", default=True)
    wind: Vec(name="恒定风", default=(0, 0, 0), size=3, subtype="VELOCITY")
    use_fields: Bool(name="读入场景风、力与涡流", default=False)
    field_gain: Float(name="场强倍率", default=0.25, min=0, max=25)
    seconds: Float(name="求稳时长", default=1.2, min=0.05, max=6.0, subtype="TIME_ABSOLUTE")
    draw: Bool(name="显示代理", default=True, update=toggle_draw)
    edit: Bool(name="编辑代理", default=False, options={"SKIP_SAVE"}, update=toggle_draw)
    overlay_xray: Bool(name="透视线框", default=True)
    bake_first: Int(name="首帧", default=1, min=-100000, max=100000)
    bake_last: Int(name="末帧", default=48, min=-100000, max=100000)
    baked_action: Pointer(type=bpy.types.Action)
    saved_action: Pointer(type=bpy.types.Action)
    previous_slot: Str()
    saved_bake: Bool(default=False)
    has_bookmark: Bool(default=False)
    native_frames: Int(name="帧数", default=42, min=4, max=500)
    native_fixed: Bool(name="带入固定碰撞体", default=False)
    native_selected: Bool(name="仅选中的动态骨", default=True)
    left_hand: Bool(name="角色左手", default=True)
    right_hand: Bool(name="角色右手", default=True)
    curl: Float(name="弯曲量", default=0.88, min=0, max=2.0)
    opening: Float(name="指距", default=0.5, min=0, max=2)
    wrist_limit: Float(name="腕偏上限", default=math.radians(35), min=0, max=math.radians(80), subtype="ANGLE")


def slot_for(rig, kind="HAIR", label=None):
    cfg = rig.pose_spring
    name, freq, drag, comp, degree, mass, radius = PRESETS[kind]
    name = label or name
    slot = cfg.slots.get(name)
    if not slot:
        slot = cfg.slots.add()
        slot.name = name
        slot.frequency, slot.drag, slot.compensation = freq, drag, comp
        slot.limit, slot.mass, slot.radius = math.radians(degree), mass, radius
        slot.send = tuple(i == (1 if kind == "BODY" else 0) for i in range(16))
        slot.receive = tuple(i == 1 and kind != "BODY" for i in range(16))
    cfg.selected = cfg.slots.find(name)
    return slot


def selected_slot(rig):
    cfg = rig.pose_spring
    return cfg.slots[min(cfg.selected, len(cfg.slots) - 1)] if cfg.slots else slot_for(rig)


def assign(pb, slot, role="SWING", shape="CAPSULE", radius=None, reset=True):
    e = pb.spring_proxy
    if reset or not e.enabled:
        r = slot.radius if radius is None else radius
        e.size = (r, max(0.5, r) if shape != "SPHERE" else r, r)
        e.offset = (0.0, 0.5, 0.0)
        e.rotation = (0.0, 0.0, 0.0)
        e.shape = shape
    e.slot = slot.name
    e.role = role
    e.enabled = True
    if not e.saved and role == "SWING":
        e.target = pb.matrix_basis.to_quaternion()
        e.saved = True
    return e


def ready(context):
    rig = context.object
    return rig is not None and rig.type == "ARMATURE" and context.mode == "POSE"


def targets(context):
    return list(context.selected_pose_bones or []) if ready(context) else []


def capture(rig, bones):
    count = 0
    for pb in bones:
        e = pb.spring_proxy
        if e.enabled and e.role == "SWING":
            e.target = pb.matrix_basis.to_quaternion()
            e.saved = True
            profile(rig, pb).reference = "CAPTURE"
            count += 1
    return count


CLASSES = (PS_SettingsSlot, PS_BoneProxy, PS_Data)

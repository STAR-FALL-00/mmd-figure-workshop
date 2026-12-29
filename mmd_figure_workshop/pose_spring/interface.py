# SPDX-License-Identifier: GPL-3.0-or-later
import bpy, os
from pathlib import Path
from . import setup, runtime, fingercheck


def command(row, what, label, icon="NONE", depress=False):
    row.operator("pose_spring.change", text=label, icon=icon, depress=depress).what = what


class PS_UL_sets(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index=0, flt_flag=0):
        layout.label(text=item.name, icon="GROUP_BONE")


class PS_OT_enter(bpy.types.Operator):
    bl_idname = "pose_spring.enter"
    bl_label = "进入姿势模式"
    bl_description = "让当前可见的活动骨架进入姿势模式"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, c):
        ob = c.object
        return bool(
            ob
            and c.mode == "OBJECT"
            and ob.type == "ARMATURE"
            and ob.visible_get()
            and ob.is_editable
            and bpy.ops.object.mode_set.poll()
        )

    def execute(self, c):
        c.object.select_set(True)
        return bpy.ops.object.mode_set(mode="POSE")


class PS_OT_native(bpy.types.Operator):
    bl_idname = "pose_spring.native"
    bl_label = "随骨原生刚体"
    bl_description = "独立试算，固定链根。可在时间轴观察刚体，回写到副本保留原骨架"
    bl_options = {"REGISTER"}
    action: bpy.props.StringProperty(default="BUILD")

    def execute(self, c):
        from . import native, standalone

        if runtime.live():
            self.report({"WARNING"}, "请先保留或撤回预览")
            return {"CANCELLED"}
        try:
            if self.action == "BUILD":
                if c.mode != "POSE":
                    raise ValueError("请先进入姿势模式")
                arm = c.object
                cfg = arm.pose_spring
                if cfg.edit:
                    raise ValueError("先退出代理编辑")
                r = native.create(cfg.native_selected, False, cfg.native_fixed, cfg.native_frames)
                text = f"{r['moving']} 个活动体 · {r['links']} 项连接"
            elif self.action == "RETURN":
                native.back()
                text = "已返回原骨架场景"
            elif self.action == "SOURCE":
                standalone.restore_source()
                text = "已切回原骨架 · 副本保留"
            elif self.action in ("BAKE", "END"):
                r = native.bake(self.action == "BAKE")
                text = f"已写入副本 · {r['bones']} 骨 / {r['frames']} 帧 / {r['mesh_count']} 个网格"
            else:
                raise ValueError("未知操作")
            self.report({"INFO"}, text)
            runtime.message = text
            return {"FINISHED"}
        except Exception as exc:
            self.report({"WARNING"}, str(exc))
            return {"CANCELLED"}


def original(l, c):
    if c.scene.get("ps_last_copy"):
        l.operator("pose_spring.native", text="切回源骨架 · 保留副本", icon="LOOP_BACK").action = "SOURCE"


def local_video():
    root = os.getenv("MFW_HOME")
    if not root:
        return None
    target = Path(root) / "演示" / "01_随骨.mp4"
    return target if target.is_file() else None


class PS_OT_watch(bpy.types.Operator):
    bl_idname = "pose_spring.watch"
    bl_label = "观看随骨实操演示"
    bl_description = "打开本地视频，或在浏览器打开 GitHub 中文教程，包含手指退让、发束拖动与原生刚体烘焙"

    def execute(self, c):
        target = local_video()
        if not target:
            if not bpy.app.background:
                bpy.ops.wm.url_open(url="https://github.com/STAR-FALL-00/mmd-figure-workshop/blob/main/docs/tutorial.md#s01")
            return {"FINISHED"}
        if not bpy.app.background:
            bpy.ops.wm.path_open(filepath=str(target))
        return {"FINISHED"}


class PS_PT_main(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "随骨"
    bl_label = "随骨  /  Pose Spring"
    bl_idname = "PS_PT_main"

    def draw_header_preset(self, c):
        self.layout.operator("pose_spring.watch", text="", icon="PLAY")

    def draw(self, c):
        layout = self.layout
        if c.scene.get("ps_input_uid"):
            layout.label(text="独立刚体试算", icon="PHYSICS")
            layout.prop(c.scene, "frame_current", text="试算帧")
            layout.operator("pose_spring.native", text="逐帧烘焙到副本", icon="ACTION").action = "BAKE"
            layout.operator("pose_spring.native", text="仅保留末帧姿势").action = "END"
            layout.operator("pose_spring.native", text="返回源场景", icon="LOOP_BACK").action = "RETURN"
            return
        original(layout, c)
        if not setup.ready(c):
            layout.label(text="选中骨架，进入姿势模式", icon="ARMATURE_DATA")
            if c.object and c.object.type == "ARMATURE" and c.mode == "OBJECT":
                layout.operator("pose_spring.enter", text="进入姿势模式", icon="POSE_HLT")
            return
        o = c.object
        cfg = o.pose_spring
        sim = runtime.live()
        if sim and sim.arm != o:
            layout.label(text="另一个骨架正在预览")
            command(layout, "STOP", "撤回预览")
            return
        if sim:
            line = layout.row(align=True)
            command(line, "KEEP", "保留姿势", "CHECKMARK")
            command(line, "STOP", "撤回", "LOOP_BACK")
            layout.operator("pose_spring.drag", text="拉动活动骨 · 松手回弹", icon="ORIENTATION_LOCAL").mode = "TIP"
            layout.label(text="%d 摆动  /  %d 固定  /  %d 修正" % (len(sim.keys), len(sim.fixed), sim.contacts))
        elif cfg.slots:
            line = layout.row(align=True)
            line.scale_y = 1.3
            command(line, "START", "实时预览", "PLAY")
            command(line, "STEP", "静态求稳", "PHYSICS")
            if runtime.previous(o):
                command(layout, "RESTORE", "还原求稳前姿势", "LOOP_BACK")
        if cfg.slots:
            line = layout.row(align=True)
            line.menu("POSE_SPRING_MT_tips", text="选末端", icon="BONE_DATA")
            if not sim and not cfg.edit:
                line.operator("pose_spring.drag", text="拖动骨链", icon="HAND").mode = "FORM"
            elif sim:
                line.label(text="松手后回弹", icon="PLAY")
        if cfg.slots:
            command(layout, "CAP", "记录造型为回弹目标", "KEY_HLT")
        if not sim:
            row = layout.row(align=True)
            row.operator("pose_spring.checkpoint", text="存全身姿势", icon="BOOKMARKS").save = True
            if cfg.has_bookmark:
                row.operator("pose_spring.checkpoint", text="读全身姿势", icon="LOOP_BACK").save = False
        if cfg.slots:
            layout.operator("pose_spring.freeze", text="复制当前变形网格", icon="DUPLICATE")
        if runtime.message:
            layout.label(text=runtime.message, icon="INFO")
        row = layout.row(align=True)
        row.prop(c.space_data.overlay, "show_bones", text="骨骼", toggle=True)
        row.prop(cfg, "draw", text="代理", toggle=True, icon="HIDE_OFF" if cfg.draw else "HIDE_ON")
        row.prop(cfg, "overlay_selected", text="只看选中", toggle=True)
        row.prop(cfg, "overlay_xray", text="透视", toggle=True)
        if not sim:
            command(
                layout,
                "TOGGLE",
                "退出代理编辑  ·  Tab" if cfg.edit else "编辑代理  ·  G / S / R",
                "MODIFIER",
                cfg.edit,
            )
            if cfg.edit:
                layout.label(text="Shift A 添加，X 移除，Alt G 重置")
            tools = layout.column(align=True)
            modes = (
                ("HAIR", "发束"),
                ("SKIRT", "裙摆"),
                ("TAPE", "飘带"),
                ("WING", "羽饰"),
                ("POSE", "保姿"),
                ("BODY", "碰撞体"),
            )
            for r in (modes[:3], modes[3:]):
                row = tools.row(align=True)
                for k, title in r:
                    op = row.operator("pose_spring.assign", text=title)
                    op.preset = k
                    op.role = "FIXED" if k == "BODY" else "SWING"
            row = layout.row(align=True)
            row.menu("POSE_SPRING_MT_add", text="自选形状", icon="ADD")
            command(row, "OFF", "移除选中", "X")
            layout.operator("pose_spring.read_pmx", text="匹配 PMX 刚体", icon="FILE_FOLDER")


class Child:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "随骨"
    bl_parent_id = "PS_PT_main"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, c):
        return setup.ready(c)


class PS_PT_native(Child, bpy.types.Panel):
    bl_label = "原生刚体  /  Bullet"

    def draw(self, c):
        lay = self.layout
        lay.enabled = not runtime.live() and not c.object.pose_spring.edit
        cfg = c.object.pose_spring
        lay.prop(cfg, "native_selected")
        lay.prop(cfg, "native_fixed")
        lay.prop(cfg, "native_frames")
        lay.operator("pose_spring.native", text="建立独立试算场景", icon="RIGID_BODY").action = "BUILD"
        lay.label(text="静态起姿 · 默认固定链根", icon="INFO")


class PS_PT_hands(Child, bpy.types.Panel):
    bl_label = "MMD  /  手臂与手指"
    bl_options = set()

    def draw(self, c):
        cfg = c.object.pose_spring
        layout = self.layout
        row = layout.row(align=True)
        for side in "左右":
            row.operator("pose_spring.drag", text="拖动" + side + "腕", icon="HAND").mode = side
        layout.separator()
        area = layout.column()
        area.enabled = not runtime.live()
        row = area.row(align=True)
        row.prop(cfg, "left_hand", toggle=True)
        row.prop(cfg, "right_hand", toggle=True)
        area.prop(cfg, "wrist_limit", slider=True)
        row = area.row(align=True)
        row.prop(cfg, "curl", slider=True)
        row.prop(cfg, "opening", slider=True)
        row = area.row(align=True)
        for k, label in (("SOFT", "垂手"), ("NEAR", "近肩"), ("OPEN", "微张")):
            row.operator("pose_spring.hands", text=label).style = k
        area.operator("pose_spring.hands", text="只收腕偏 · 保留手指").style = "WRIST"
        area.label(text="按角色自身左右 · 日文骨名", icon="INFO")
        row = area.row(align=True)
        row.operator("pose_spring.inspect_fingers", text="检查手指", icon="VIEWZOOM").action = "CHECK"
        back = row.row(align=True)
        back.enabled = bool(fingercheck.prior(c.object))
        back.operator("pose_spring.inspect_fingers", text="拖腕退让", icon="LOOP_BACK").action = "BACK"
        res = fingercheck.current(c.object)
        if res:
            box = area.box()
            part = lambda s: s + "手 " + (str(res.stats[s]) if res.count[s] else "未匹配")
            box.label(text=part("左") + "   /   " + part("右"), icon="ERROR" if res.pairs else "CHECKMARK")
            if res.pairs:
                box.label(text="相交面片对　红指面 / 黄邻面")
                for (label, other), count in res.contacts.most_common(3):
                    box.label(text="%s · %s  %d" % (label, other[:10], count))
            else:
                box.label(text="本帧未检出指面相交")
            box.operator("pose_spring.inspect_fingers", text="清除检查标记", icon="X").action = "CLEAR"


class PS_PT_volume(Child, bpy.types.Panel):
    bl_label = "活动骨  /  代理尺寸"

    def draw(self, c):
        b = c.active_pose_bone
        layout = self.layout
        if not b or not b.spring_proxy.enabled:
            layout.label(text="请选择已经建立代理的骨骼")
            return
        e = b.spring_proxy
        layout.label(text=b.name, icon="BONE_DATA")
        layout.enabled = not runtime.live()
        layout.prop(e, "role", expand=True)
        layout.prop(e, "shape", expand=True)
        layout.prop(e, "offset", text="中心")
        if e.shape == "SPHERE":
            layout.prop(e, "size", index=0, text="半径")
        elif e.shape == "CAPSULE":
            row = layout.row(align=True)
            row.prop(e, "size", index=0, text="半径")
            row.prop(e, "size", index=1, text="半长")
        else:
            layout.prop(e, "size", text="半尺寸")
        if e.shape != "SPHERE":
            layout.prop(e, "rotation", text="转向")
        layout.label(text="尺寸与中心以当前骨长为单位")
        line = layout.row(align=True)
        command(line, "RESET", "重置所选")
        command(line, "SINGLE", "定位所属组")


class PS_PT_sets(Child, bpy.types.Panel):
    bl_label = "参数组  /  回弹与碰撞"
    bl_options = set()

    def draw(self, c):
        cfg = c.object.pose_spring
        layout = self.layout
        if not cfg.slots:
            layout.label(text="选骨后点击上方预设以开始")
            return
        layout.template_list("PS_UL_sets", "", cfg, "slots", cfg, "selected", rows=2, maxrows=5)
        sl = cfg.slots[min(cfg.selected, len(cfg.slots) - 1)]
        line = layout.row(align=True)
        command(line, "SEL", "选成员")
        command(line, "MEMBER", "加入")
        command(line, "COPY", "复制")
        command(line, "DROP", "", "TRASH")
        layout.prop(sl, "reference", text="回弹")
        for k in ["frequency", "drag", "compensation", "limit"]:
            layout.prop(sl, k, slider=True)
        row = layout.row(align=True)
        row.prop(sl, "gravity", text="重力")
        row.prop(sl, "wind", text="风")
        layout.prop(sl, "mass")
        for tag, title in [("send", "发出"), ("receive", "接收")]:
            layout.label(text=title + "组")
            group = layout.column(align=True)
            for first in (0, 8):
                row = group.row(align=True)
                for j in range(first, first + 8):
                    row.prop(sl, tag, text=str(j + 1), index=j, toggle=True)


class PS_PT_world(Child, bpy.types.Panel):
    bl_label = "求解  /  风与力场"

    def draw(self, c):
        cfg = c.object.pose_spring
        layout = self.layout
        layout.prop(cfg, "reach", text="手动拖动最多节数")
        layout.prop(cfg, "seconds")
        row = layout.row(align=True)
        row.prop(cfg, "hz", text="Hz")
        row.prop(cfg, "iterations", text="迭代")
        row = layout.row(align=True)
        row.prop(cfg, "contacts")
        row.prop(cfg, "self_contact")
        layout.prop(cfg, "wind")
        layout.prop(cfg, "use_fields")
        if cfg.use_fields:
            layout.prop(cfg, "field_gain")


class PS_PT_bake(Child, bpy.types.Panel):
    bl_label = "动作  /  非破坏烘焙"

    def draw(self, c):
        cfg = c.object.pose_spring
        layout = self.layout
        layout.enabled = not runtime.live()
        if cfg.saved_bake:
            if cfg.baked_action:
                layout.label(text=cfg.baked_action.name)
            command(layout, "UNBAKE", "切回源动作", "LOOP_BACK")
        else:
            row = layout.row(align=True)
            row.prop(cfg, "bake_first")
            row.prop(cfg, "bake_last")
            command(row, "RANGE", "", "PREVIEW_RANGE")
            command(layout, "BAKE", "烘焙到新动作", "ACTION")
            layout.label(text="仅给摆动骨写旋转关键帧")


CLASSES = (
    PS_OT_watch,
    PS_UL_sets,
    PS_OT_enter,
    PS_OT_native,
    PS_PT_main,
    PS_PT_hands,
    PS_PT_volume,
    PS_PT_native,
    PS_PT_sets,
    PS_PT_world,
    PS_PT_bake,
)

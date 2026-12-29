# SPDX-License-Identifier: GPL-3.0-or-later
import bpy, math
from bpy_extras.io_utils import ImportHelper
from bpy_extras import view3d_utils
from bpy.props import EnumProperty as Enum, BoolProperty as Bool, StringProperty as Str, FloatProperty as Float
from bpy.types import Operator, Menu
from mathutils import Vector, Quaternion
from . import runtime, overlay, setup, hands, mapping, engine, sculpt, fingercheck


class InPose:
    @classmethod
    def poll(cls, c):
        return setup.ready(c)


def select(pb, flag):
    if hasattr(pb, "select"):
        pb.select = flag
    else:
        pb.bone.select = flag


def only_bones(arm, predicate):
    first = None
    for pb in arm.pose.bones:
        yes = bool(predicate(pb))
        select(pb, yes)
        if not first and yes:
            first = pb
    if first:
        arm.data.bones.active = first.bone
    return first


def finish(c):
    overlay.ensure(c)
    runtime.redraw()
    return {"FINISHED"}


class PS_OT_proxy(InPose, Operator):
    bl_idname = "pose_spring.assign"
    bl_label = "建立或更新选中骨骼的代理"
    bl_options = {"REGISTER", "UNDO"}
    role: Enum(name="用途", items=setup.ROLES)
    shape: Enum(name="体积", items=setup.SHAPES)
    preset: Str(name="预设", default="")

    @classmethod
    def description(cls, c, p):
        return "建立姿势的从属代理，保留骨架层级和权重。已有代理的形状会被重置"

    def execute(self, c):
        obj = c.object
        if runtime.live():
            self.report({"WARNING"}, "请先结束预览")
            return {"CANCELLED"}
        bones = setup.targets(c)
        if not bones:
            self.report({"WARNING"}, "请先选择姿势骨骼")
            return {"CANCELLED"}
        if self.preset not in setup.PRESETS and self.preset:
            return {"CANCELLED"}
        if self.preset:
            slot = setup.slot_for(obj, self.preset)
        elif self.role == "FIXED":
            slot = setup.slot_for(obj, "BODY")
        else:
            slot = setup.selected_slot(obj)
            if slot.name == "身体碰撞":
                slot = setup.slot_for(obj, "HAIR")
        used = 0
        for p in bones:
            if self.role == "SWING" and not engine.accepts(p):
                continue
            setup.assign(p, slot, self.role, self.shape)
            used += 1
        obj.pose_spring.draw = True
        self.report({"INFO"}, "已设置 %d 根，跳过 %d 根" % (used, len(bones) - used))
        return finish(c)


class PS_OT_edit(InPose, Operator):
    bl_idname = "pose_spring.change"
    bl_label = "随骨操作"
    bl_options = {"REGISTER", "UNDO"}
    what: Str(options={"SKIP_SAVE"})

    @classmethod
    def description(cls, c, p):
        return {
            "OFF": "移除选中骨的代理，保留原骨骼和动画",
            "RESET": "按所属参数组重置选中代理的尺寸、中心和方向",
            "TOGGLE": "只在编辑代理时接管姿势模式下的快捷键",
            "SEL": "选中当前参数组的所有成员",
            "MEMBER": "让选中的已有代理使用当前参数组",
            "CAP": "以选中摆动骨当前姿势为回弹目标。没有选择时记录全部摆动骨",
            "SINGLE": "面板切到活动骨骼所属的参数组",
            "START": "实时预览。可继续移动父骨，帧范围请用烘焙另存",
            "KEEP": "保留当前预览姿势，不自动写入关键帧",
            "STOP": "恢复开始预览前的摆动骨姿势",
            "STEP": "按设定时长模拟，保留最后的静态姿势",
            "RESTORE": "恢复上一次求稳或保留预览前的摆动骨姿势",
            "BAKE": "复制当前动作，只在副本给摆动骨逐帧写旋转关键帧",
            "UNBAKE": "重新绑定原动作，已生成的副本保留在工程中",
            "RANGE": "使用当前场景的帧范围",
            "DROP": "移除没有成员的参数组",
            "COPY": "复制参数，改选的已有代理到新组，其他成员不受影响",
            "CLEAR": "取消选择所有姿势骨",
        }.get(p.what, "随骨姿势工具")

    def execute(self, c):
        o = c.object
        cfg = o.pose_spring
        op = self.what
        bones = setup.targets(c)
        if runtime.live() and op not in ("KEEP", "STOP", "CAP", "SEL", "SINGLE", "CLEAR"):
            self.report({"WARNING"}, "请先保留或撤回实时预览")
            return {"CANCELLED"}
        try:
            if op == "START":
                cfg.edit = False
                runtime.play(o, c.scene)
            elif op in ("KEEP", "STOP"):
                runtime.halt(keep=op == "KEEP")
            elif op == "STEP":
                cfg.edit = False
                sim = runtime.settle(o, c.scene)
                self.report({"INFO"}, "已求稳 %d 根，受约束跳过 %d 根" % (len(sim.keys), len(sim.omitted)))
            elif op == "RESTORE":
                if not runtime.rollback(o):
                    raise ValueError("没有可撤回的姿态")
            elif op == "RANGE":
                cfg.bake_first = c.scene.frame_start
                cfg.bake_last = c.scene.frame_end
            elif op == "BAKE":
                result, n, k = runtime.bake(o, c.scene, c.window_manager)
                self.report({"INFO"}, "%s ｜ %d 帧，%d 根" % (result.name, n, k))
            elif op == "UNBAKE":
                runtime.recover(o, c.scene)
            elif op == "TOGGLE":
                cfg.edit = not cfg.edit
                cfg.draw = True
            elif op == "CLEAR":
                only_bones(o, lambda pb: False)
            elif op == "SEL":
                name = setup.selected_slot(o).name
                if not only_bones(o, lambda pb: pb.spring_proxy.enabled and pb.spring_proxy.slot == name):
                    raise ValueError("这一组还没有成员")
            elif op == "SINGLE":
                pb = c.active_pose_bone
                if pb and pb.spring_proxy.enabled:
                    cfg.selected = max(0, cfg.slots.find(pb.spring_proxy.slot))
            elif op == "CAP":
                amount = setup.capture(o, bones or o.pose.bones)
                if not amount:
                    raise ValueError("没有选中可记录的摆动代理")
                self.report({"INFO"}, "已记录 %d 根的回弹姿势" % amount)
            elif op == "OFF":
                for pb in bones:
                    pb.spring_proxy.enabled = False
                    pb.spring_proxy.saved = False
            elif op == "DROP":
                sl = setup.selected_slot(o)
                if any(p.spring_proxy.enabled and p.spring_proxy.slot == sl.name for p in o.pose.bones):
                    raise ValueError("参数组仍在使用，请先移除或改派组内代理")
                cfg.slots.remove(cfg.slots.find(sl.name))
                cfg.selected = max(0, cfg.selected - 1)
            elif op in ("COPY", "MEMBER", "RESET"):
                sl = setup.selected_slot(o)
                if op == "COPY":
                    i = 2
                    name = sl.name.split(" · 副本")[0]
                    while cfg.slots.get(name + " · 副本 " + str(i)):
                        i += 1
                    target = setup.slot_for(o, "HAIR", name + " · 副本 " + str(i))
                    for prop in setup.PS_SettingsSlot.__annotations__.keys():
                        if prop != "name":
                            value = getattr(sl, prop)
                            setattr(target, prop, tuple(value) if prop in ("send", "receive") else value)
                    sl = target
                for pb in bones:
                    e = pb.spring_proxy
                    if e.enabled:
                        if op == "RESET":
                            setup.assign(pb, engine.profile(o, pb), e.role, e.shape)
                        else:
                            e.slot = sl.name
            else:
                raise ValueError("未知的操作")
        except (ValueError, KeyError, RuntimeError) as err:
            self.report({"WARNING"}, str(err))
            return {"CANCELLED"}
        return finish(c)


_items = []


def pmx_options(self, context):
    return _items or [("0", "PMX", "")]


class PS_OT_import(InPose, Operator, ImportHelper):
    bl_idname = "pose_spring.read_pmx"
    bl_label = "从 PMX 匹配刚体"
    bl_description = "仅读取 PMX 代理，按日文骨名匹配已导入的骨架。每根骨最多保留一个主代理"
    bl_options = {"UNDO"}
    filename_ext = ""
    check_extension = None
    filter_glob: Str(default="*.pmx;*.zip", options={"HIDDEN"})
    model_choice: Enum(name="包内模型", items=pmx_options, options={"SKIP_SAVE"})
    member: Str(name="包内路径", options={"HIDDEN", "SKIP_SAVE"})
    choosing: Bool(default=False, options={"HIDDEN", "SKIP_SAVE"})

    def draw(self, c):
        box = self.layout.column()
        if self.choosing:
            box.label(text="按骨名匹配排序，请核对服装和版本", icon="ARMATURE_DATA")
            box.prop(self, "model_choice")
        else:
            box.label(text="PMX 或包含 PMX 的 ZIP")
        for k in ("selected_only", "helpers", "replace", "body", "scale"):
            box.prop(self, k)

    selected_only: Bool(name="仅匹配所选骨骼", default=True)
    helpers: Bool(name="包含名称以 + 结尾的辅助骨", default=False)
    replace: Bool(name="替换已有代理", default=False)
    body: Bool(name="包括固定碰撞体", default=True)
    scale: Float(name="缩放，0 为自动识别", default=0, min=0, max=10000, precision=5)

    def execute(self, c):
        try:
            if runtime.live():
                raise ValueError("请先结束实时预览")
            selection = set(p.name for p in setup.targets(c)) if self.selected_only else None
            if self.selected_only and not selection:
                raise ValueError("仅匹配选中骨骼时需要先选择骨骼")
            if self.filepath.lower().endswith(".zip") and not self.member:
                paths = mapping.member_names(self.filepath)
                if len(paths) > 1:
                    if not self.choosing:
                        _items[:] = mapping.choices(c.object, self.filepath, paths)
                        self.choosing = True
                        self.model_choice = _items[0][0]
                        return c.window_manager.invoke_props_dialog(self, width=570)
                    self.member = paths[int(self.model_choice)]
            bones, recs = mapping.load_pmx(self.filepath, self.member)
            info = mapping.assign_pmx(
                c.object, bones, recs, selection, self.scale, self.helpers, self.replace, self.body
            )
        except Exception as e:
            self.report({"WARNING"}, "PMX 无法匹配 · " + str(e))
            return {"CANCELLED"}
        self.report({"INFO"}, "摆动 {swing}，固定 {static}，略过 {skipped}，比例 {scale:.5g}".format(**info))
        c.object.pose_spring.draw = True
        return finish(c)


class PS_OT_hands(InPose, Operator):
    bl_idname = "pose_spring.hands"
    bl_label = "MMD 手势"
    bl_description = "从手掌的局部坐标计算每指弯曲，限制腕偏。覆盖所选侧的手指旋转，支持撤销"
    bl_options = {"REGISTER", "UNDO"}
    style: Enum(
        name="手势",
        items=[("SOFT", "放松", ""), ("NEAR", "近肩", ""), ("OPEN", "微张", ""), ("WRIST", "只收手腕", "")],
    )

    def execute(self, c):
        try:
            if runtime.live():
                raise ValueError("请先结束实时预览")
            result = hands.hand_pose(c, self.style)
        except ValueError as err:
            self.report({"WARNING"}, str(err))
            return {"CANCELLED"}
        self.report({"INFO"}, result)
        return finish(c)


class PS_OT_fingers(InPose, Operator):
    bl_label = "手指相交检查"
    bl_idname = "pose_spring.inspect_fingers"
    bl_options = {"UNDO"}
    action: Enum(items=[("CHECK", "检查手指", ""), ("CLEAR", "清除标注", ""), ("BACK", "拖腕退让", "")])

    @classmethod
    def description(cls, c, p):
        if p.action == "BACK":
            return "仅在上次拖腕后可用。沿上次位移回退试算并复核，保留一个未检出指面穿插的位置。可撤销"
        if p.action == "CLEAR":
            return "清除上一次检查的临时红黄线框"
        return "检查已变形的可见网格。标出与其他表面相交的指面。依赖日文骨名和蒙皮权重，不检查掌根和打印间隙"

    def execute(self, c):
        if runtime.live() or (c.screen and c.screen.is_animation_playing):
            self.report({"WARNING"}, "先暂停时间轴并退出预览，再检查单帧")
            return {"CANCELLED"}
        try:
            if self.action == "CLEAR":
                fingercheck.clear_report()
                return finish(c)
            c.view_layer.update()
            prefix = ""
            if self.action == "BACK":
                side, t, hit = fingercheck.retreat(c)
                prefix = side + "腕保留 %.1f%% 位移　" % (100 * t)
            else:
                hit = fingercheck.inspect(c)
            self.report(
                {"INFO"}, prefix + "相交指面 · %d 对，已检查 %d 个手指三角面" % (hit.pairs, sum(hit.count.values()))
            )
        except (ValueError, RuntimeError) as err:
            self.report({"WARNING"}, str(err))
            return {"CANCELLED"}
        return finish(c)


class PS_OT_checkpoint(InPose, Operator):
    bl_idname = "pose_spring.checkpoint"
    bl_label = "全身姿势书签"
    bl_options = {"UNDO"}
    bl_description = "在当前工程里保存或恢复所有姿势骨的局部变换，包含手部和躯干。不会写入关键帧"
    save: Bool(default=True)

    def execute(self, c):
        if runtime.live():
            self.report({"WARNING"}, "请先保留或撤回预览")
            return {"CANCELLED"}
        o = c.object
        if self.save:
            for p in o.pose.bones:
                p.spring_proxy.bookmark = tuple(v for row in p.matrix_basis for v in row)
                p.spring_proxy.marked = True
            o.pose_spring.has_bookmark = True
        else:
            from mathutils import Matrix

            for p in o.pose.bones:
                e = p.spring_proxy
                if e.marked:
                    p.matrix_basis = Matrix([e.bookmark[j : j + 4] for j in range(0, 16, 4)])
            runtime.forget()
        c.view_layer.update()
        return finish(c)


class PS_OT_freeze(InPose, Operator):
    bl_label = "复制当前变形网格"
    bl_idname = "pose_spring.freeze"
    bl_description = "将此骨架的可见变形网格复制到一个隐藏集合，保留现有骨架、材质和 UV。副本未处理封口或分件"
    bl_options = {"UNDO"}

    def execute(self, c):
        o = c.object
        meshes = [
            x
            for x in c.scene.objects
            if x.type == "MESH"
            and x.visible_get()
            and (
                x.parent == o or any(m.type == "ARMATURE" and m.object == o and m.show_viewport for m in x.modifiers)
            )
        ]
        if not meshes:
            self.report({"WARNING"}, "没有找到绑定到这个骨架的可见网格")
            return {"CANCELLED"}
        deps = c.evaluated_depsgraph_get()
        group = bpy.data.collections.new("随骨 · 静态网格")
        c.scene.collection.children.link(group)
        group.hide_render = True
        try:
            for src in meshes:
                evaluated = src.evaluated_get(deps)
                data = bpy.data.meshes.new_from_object(evaluated, preserve_all_data_layers=True, depsgraph=deps)
                copy = bpy.data.objects.new(src.name + " · 定格", data)
                copy.matrix_world = evaluated.matrix_world.copy()
                copy["source_object"] = src.name
                copy["source_frame"] = c.scene.frame_current
                group.objects.link(copy)
            c.view_layer.update()
            layer = c.view_layer.layer_collection.children.get(group.name)
            if layer:
                layer.hide_viewport = True
            else:
                group.hide_viewport = True
        except Exception as exc:
            for obj in list(group.objects):
                md = obj.data
                bpy.data.objects.remove(obj, do_unlink=True)
                if md and not md.users:
                    bpy.data.meshes.remove(md)
            bpy.data.collections.remove(group)
            self.report({"ERROR"}, "复制失败 · " + str(exc))
            return {"CANCELLED"}
        self.report({"INFO"}, "已复制 %d 件到隐藏集合「%s」" % (len(meshes), group.name))
        return finish(c)


class EditingOnly:
    @classmethod
    def poll(cls, c):
        return setup.ready(c) and c.object.pose_spring.edit and not runtime.live()


class PS_MT_add(Menu):
    bl_idname = "POSE_SPRING_MT_add"
    bl_label = "随骨 · 新增代理"

    def draw(self, c):
        layout = self.layout
        for key, title, desc in setup.ROLES:
            layout.label(text=title)
            group = layout.row()
            for kind, name, hint in setup.SHAPES:
                op = group.operator("pose_spring.assign", text=name)
                op.role = key
                op.shape = kind


class PS_OT_key(EditingOnly, Operator):
    bl_label = "随骨快捷键"
    bl_idname = "pose_spring.key"
    what: Str()

    def invoke(self, c, event):
        # A nested modal operator owns its handler. End the shortcut dispatcher immediately.
        if self.what == "ADD":
            result = bpy.ops.wm.call_menu(name="POSE_SPRING_MT_add")
        elif self.what in ("G", "R", "S"):
            result = bpy.ops.pose_spring.transform("INVOKE_DEFAULT", what=self.what)
        else:
            result = bpy.ops.pose_spring.change(what=self.what)
        return {"CANCELLED"} if "CANCELLED" in result else {"FINISHED"}


def projected(c, x, y, at):
    return view3d_utils.region_2d_to_location_3d(c.region, c.region_data, (x, y), at)


class PS_OT_transform(EditingOnly, Operator):
    bl_idname = "pose_spring.transform"
    bl_label = "编辑代理变换"
    bl_options = {"UNDO", "BLOCKING"}
    what: Str()

    def invoke(self, c, event):
        if not c.region_data:
            return {"CANCELLED"}
        self.obj = c.object
        self.readings = []
        for pb in setup.targets(c):
            e = pb.spring_proxy
            if e.enabled:
                mw = c.object.matrix_world @ pb.matrix
                self.readings.append((pb, mw, Vector(e.offset), e.rotation.copy(), Vector(e.size)))
        if not self.readings:
            self.report({"WARNING"}, "请选择已有代理的骨骼")
            return {"CANCELLED"}
        self.axis = ""
        self.x = event.mouse_region_x
        self.y = event.mouse_region_y
        c.window_manager.modal_handler_add(self)
        c.area.header_text_set("代理 · X / Y / Z 锁定局部轴    Shift 微调    左键确认    Esc 撤销")
        return {"RUNNING_MODAL"}

    def cancel(self, c):
        for pb, mw, o, r, s in self.readings:
            e = pb.spring_proxy
            e.offset = o
            e.rotation = r
            e.size = s
        c.area.header_text_set(None)
        runtime.redraw()

    def modal(self, c, ev):
        if ev.type in {"RIGHTMOUSE", "ESC"}:
            self.cancel(c)
            return {"CANCELLED"}
        if ev.type in {"LEFTMOUSE", "RET", "NUMPAD_ENTER"} and ev.value == "PRESS":
            c.area.header_text_set(None)
            return finish(c)
        if ev.type in ("X", "Y", "Z") and ev.value == "PRESS":
            self.axis = "" if ev.type == self.axis else ev.type
        if ev.type not in ("X", "Y", "Z", "MOUSEMOVE", "LEFT_SHIFT", "RIGHT_SHIFT"):
            return {"RUNNING_MODAL"}
        x, y = ev.mouse_region_x, ev.mouse_region_y
        factor = 0.15 if ev.shift else 1.0
        amount = (x - self.x + (y - self.y) * 0.36) * 0.009 * factor
        index = "XYZ".index(self.axis) if self.axis else -1
        for pb, mw, o, r, s in self.readings:
            e = pb.spring_proxy
            ln = max(pb.bone.length, 1.0e-6)
            if self.what == "G":
                at = mw @ (o * ln)
                diff = (projected(c, x, y, at) - projected(c, self.x, self.y, at)) * factor
                delta = mw.to_3x3().inverted_safe() @ diff / ln
                if index >= 0:
                    axis = Vector(tuple(int(i == index) for i in range(3)))
                    delta = axis * axis.dot(delta)
                e.offset = o + delta
            elif self.what == "R":
                axis = (
                    Vector(tuple(int(i == index) for i in range(3)))
                    if index >= 0
                    else mw.to_quaternion().inverted() @ (c.region_data.view_rotation @ engine.Z)
                )
                e.rotation = (Quaternion(axis, amount) @ r.to_quaternion()).to_euler()
            else:
                e.size = tuple(
                    v * math.exp(max(-6, min(6, amount))) if index < 0 or i == index else v for i, v in enumerate(s)
                )
        runtime.redraw()
        return {"RUNNING_MODAL"}


def set_chain(o, ps):
    names = {p.name for p in ps}
    only_bones(o, lambda p: p.name in names)
    o.data.bones.active = ps[-1].bone
    o.pose_spring.selected = max(0, o.pose_spring.slots.find(ps[-1].spring_proxy.slot))


class PS_OT_choose_tip(InPose, Operator):
    bl_label = "选择一条摆动骨链"
    bl_idname = "pose_spring.choose_tip"
    bl_options = {"UNDO"}
    key: Str()

    def execute(self, c):
        o = c.object
        seq = sculpt.chain(o.pose.bones.get(self.key), o.pose_spring.reach)
        if not seq:
            return {"CANCELLED"}
        if any(getattr(p.bone, "hide", False) or not getattr(p.bone, "visible", True) for p in seq):
            self.report({"WARNING"}, "部分骨骼可能被隐藏，请确认相应骨骼集合可见")
        set_chain(o, seq)
        return finish(c)


class PS_MT_tips(Menu):
    bl_idname = "POSE_SPRING_MT_tips"
    bl_label = "摆动骨链末端"

    def draw(self, c):
        tips = sculpt.ends(c.object)
        if not tips:
            self.layout.label(text="先在选中的骨骼上建立摆动代理")
            return
        line = self.layout.row()
        last = None
        for i, t in enumerate(tips):
            if i % 18 == 0:
                col = line.column()
                last = None
            name = t.spring_proxy.slot
            if name != last:
                col.label(text=name, icon="GROUP_BONE")
                last = name
            n = len(sculpt.chain(t, c.object.pose_spring.reach))
            k = col.operator(
                "pose_spring.choose_tip",
                text="%s  ·  %d 节" % (t.name, n),
                icon="RADIOBUT_ON" if t == c.active_pose_bone else "RADIOBUT_OFF",
            )
            k.key = t.name


class PS_OT_drag(InPose, Operator):
    bl_idname = "pose_spring.drag"
    bl_label = "拖动骨骼"
    bl_options = {"UNDO", "BLOCKING"}
    bl_description = "在视窗内单击开始拖动。滚轮调整深度，左键释放，Esc 恢复"
    mode: Str(default="TIP")

    @classmethod
    def description(cls, c, p):
        if p.mode == "FORM":
            return "从活动骨向同组父级分配弯曲。左键拖动，松手保留，Esc 还原。满意后可记录为回弹目标"
        if p.mode == "TIP":
            return "拖动当前摆动骨末端，松手回弹。实时预览可保留或撤回"
        return "左键拖动手腕，自动调整手肘，松手确认。滚轮调深度，Shift 微调，Esc 取消"

    def invoke(self, c, ev):
        if c.area.type != "VIEW_3D":
            return {"CANCELLED"}
        self.arm = c.object
        self.wnd = c.area
        self.region = next(r for r in c.area.regions if r.type == "WINDOW")
        self.rv = c.space_data.region_3d
        self.sim = runtime.live()
        if self.mode == "FORM":
            if self.sim or self.arm.pose_spring.edit:
                self.report({"WARNING"}, "请先结束预览或退出代理编辑")
                return {"CANCELLED"}
            try:
                self.stroke = sculpt.Stroke(c, c.active_pose_bone)
            except (ValueError, RuntimeError) as err:
                self.report({"WARNING"}, str(err))
                return {"CANCELLED"}
            self.at = self.stroke.at
            self.delta = self.stroke.span * 0.028
        elif self.mode == "TIP":
            pb = c.active_pose_bone
            if not self.sim or not pb or pb.name not in self.sim.keys:
                self.report({"WARNING"}, "预览时请选择一根摆动骨作为活动骨骼")
                return {"CANCELLED"}
            self.key = pb.name
            self.at = self.sim.pos[self.key].copy()
            self.delta = max(0.0001, pb.bone.length * self.arm.matrix_world.to_scale().x * 0.1)
        else:
            try:
                self.reach = hands.ArmReach(c, self.mode)
            except ValueError as err:
                self.report({"WARNING"}, str(err))
                return {"CANCELLED"}
            self.before = engine.snapshot(self.arm, self.reach.names)
            self.at = self.arm.matrix_world @ self.reach.start[-1]
            self.delta = max(0.0001, self.reach.len2 * self.arm.matrix_world.to_scale().x * 0.04)
        self.depth = 0.0
        self.mouse = None
        self.travel = Vector((0.0, 0.0))
        c.window_manager.modal_handler_add(self)
        self.wnd.header_text_set("在视图按下左键并拖动 · 滚轮调前后 · Shift 微调 · 松开确认 · Esc 撤回")
        if self.mode == "FORM":
            overlay.stroke_arm = self.arm
            overlay.goal = self.at.copy()
            overlay.stroke_keys = self.stroke.names
            runtime.redraw()
        return {"RUNNING_MODAL"}

    def clear(self):
        if self.mode == "FORM":
            overlay.stroke_arm = None
            overlay.goal = None
            overlay.stroke_keys = ()
        if self.mode == "TIP":
            self.sim.pinned.pop(self.key, None)
        self.wnd.header_text_set(None)

    def cancel(self, c):
        self.clear()
        if self.mode == "FORM":
            self.stroke.restore()
        elif self.mode != "TIP":
            engine.restore(self.arm, self.before)
        runtime.redraw()

    def modal(self, c, ev):
        if (
            ev.type in ("RIGHTMOUSE", "ESC")
            or c.object != self.arm
            or (self.mode == "TIP" and runtime.live() != self.sim)
        ):
            self.cancel(c)
            return {"CANCELLED"}
        p = (ev.mouse_x - self.region.x, ev.mouse_y - self.region.y)
        if self.mouse is None:
            if (
                ev.type == "LEFTMOUSE"
                and ev.value == "PRESS"
                and 0 <= p[0] <= self.region.width
                and 0 <= p[1] <= self.region.height
            ):
                self.mouse = p
            return {"RUNNING_MODAL"}
        if ev.type == "LEFTMOUSE" and ev.value == "RELEASE" or ev.type in ("RET", "NUMPAD_ENTER"):
            self.clear()
            if (
                self.mode in ("左", "右")
                and not self.sim
                and self.mouse is not None
                and self.travel.length + 0.001 * abs(self.depth) > 0
            ):
                fingercheck.record(self.arm, self.mode, self.before)
            if self.mode == "FORM" and self.stroke.moved:
                set_chain(self.arm, self.stroke.bones)
                self.report({"INFO"}, "已调整 %d 节。需要随动时可记录造型为回弹目标" % len(self.stroke.names))
            return finish(c)
        if ev.type in ("WHEELUPMOUSE", "WHEELDOWNMOUSE", "MOUSEMOVE"):
            pace = 0.20 if ev.shift else 1.0
            if ev.type != "MOUSEMOVE":
                self.depth += (1 if ev.type == "WHEELUPMOUSE" else -1) * self.delta * pace
            self.travel += (Vector(p) - Vector(self.mouse)) * pace
            self.mouse = p
            origin = self.at + (self.rv.view_rotation @ engine.Z) * self.depth
            loc = lambda v: view3d_utils.region_2d_to_location_3d(self.region, self.rv, v, origin)
            world = origin + loc(p) - loc(Vector(p) - self.travel)
            if self.mode == "FORM":
                self.stroke.place(world)
                overlay.goal = world.copy()
                self.wnd.header_text_set(
                    "拖动骨链   %d 节  ·  目标偏差 %.1f%% 链长  ·  滚轮调深度  ·  松手保留  ·  Esc 撤回"
                    % (len(self.stroke.bones), self.stroke.error * 100 / self.stroke.span)
                )
            elif self.mode == "TIP":
                self.sim.pinned[self.key] = world
            else:
                engine.restore(self.arm, self.before)
                c.view_layer.update()
                self.reach.place(self.arm.matrix_world.inverted_safe() @ world)
            runtime.redraw()
        return {"RUNNING_MODAL"}


CLASSES = (
    PS_OT_fingers,
    PS_OT_choose_tip,
    PS_MT_tips,
    PS_MT_add,
    PS_OT_checkpoint,
    PS_OT_freeze,
    PS_OT_proxy,
    PS_OT_edit,
    PS_OT_key,
    PS_OT_transform,
    PS_OT_import,
    PS_OT_hands,
    PS_OT_drag,
)
keys = []


def make_keys():
    kc = bpy.context.window_manager.keyconfigs.addon
    if not kc:
        return
    km = kc.keymaps.new(name="Pose", space_type="EMPTY")
    for action, key, kwargs in [
        ("ADD", "A", dict(shift=True)),
        ("G", "G", {}),
        ("S", "S", {}),
        ("R", "R", {}),
        ("OFF", "X", {}),
        ("RESET", "G", dict(alt=True)),
        ("TOGGLE", "TAB", {}),
    ]:
        it = km.keymap_items.new("pose_spring.key", key, "PRESS", head=True, **kwargs)
        it.properties.what = action
        keys.append((km, it))


def remove_keys():
    for km, it in keys:
        km.keymap_items.remove(it)
    keys.clear()

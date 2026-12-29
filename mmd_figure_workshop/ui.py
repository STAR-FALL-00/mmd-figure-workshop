# SPDX-License-Identifier: GPL-3.0-or-later
"""MMD 手办工坊 · Chinese sidebar and named actions."""

from pathlib import Path
import bpy, os, json, traceback, textwrap
from bpy.props import StringProperty, PointerProperty, EnumProperty
from . import studio as s, core, options, pose_spring, commands

HELP = {
    "NEW": "建立新的结构工程，可直接制作连接件、支架或接入零件",
    "SCAN": "只读列出归档内的 PMX 和 .blend，多个版本需明确选择",
    "EXTRACT": "提取原贴图、材质对应表和含图 UV 线框，保留透明度",
    "IMPORT": "在独立工作目录建立模型、骨架、顶点表情、UV 和物理记录",
    "ADOPT": "使用当前选中网格和活动绑定，不清空当前文件",
    "INDEX": "逐包读取并记录压缩格式、模型版本、面数和缺图，库较大时需要等待",
    "RESTORE_LAYER": "重新读取指定材质范围，创建独立对照层，不覆盖绑定",
    "ORIGINAL": "只显示原始模型并保留派生对象。不会重置姿势",
    "CAMERAS": "创建或重新校准正、右、背、左相机。左右以角色自身为准",
    "MARK": "在默认浏览器打开本地标记页。保存标记 JSON 后回到这里选择文件",
    "FIT": "根据标记计算三维目标并拟合身体与四肢，保存拟合前后姿势和像素误差",
    "NATURAL": "从静止姿态重新摆出可调的重心、屈肘和手指，覆盖当前骨姿",
    "FINGERS": "检查手指表面的交叠，报告左右腕角，不代替对动作自然度的目视判断",
    "SAVE_POSE": "存当前模型的姿势、表情和随骨设置，同源顶点修正跟随 JSON 保存",
    "FREEZE": "复制可见姿态和 UV 为独立网格，保留原绑定",
    "BIND": "按包内 PMX 刚体建立每骨主代理，局部可用「随骨」侧栏进一步调整",
    "NATIVE": "建立单独的 Blender 原生 Bullet 场景。选骨时只处理所选代理和关联碰撞体",
    "DROP": "按受力、阻尼、角度限制与碰撞组静态求稳，保留结果在当前姿势",
    "SIM_BAKE": "按帧采样刚体姿态，写入独立的骨架与动作，原骨架保留",
    "SIM_END": "将试算末帧的旋转写入独立副本，用于制作静态手办",
    "PREVIEW": "对可见网格离屏渲染四视图，生成可缩放划屏比对网页。已有参考相机将保留",
    "SHELL": "沿法线补厚。锁定外层可保留棱线，转角和窄带仍需验壳",
    "COMPARE": "针对单个近似筒状面岛，从截面起点以上生成连续内体、两半壳及局部一体件，并检查路径",
    "SKIN": "基于衣壳的内腔生成连续截面，保留手动修形空间。不推断缺失的人体细节",
    "DECAL": "等比展平后回采原 UV，输出等尺寸透明底彩稿、裁线和白墨版 A4，默认不镜像",
    "UV": "新建含原始 UV、物理比例 UV 和平铺形态键的副本，输出伸缩与重叠报告",
    "RELIEF": "按原网格三角形裁剪矢量边界，生成有侧壁和平顶的实体凸纹",
    "FILM": "生成实际尺寸的彩色薄片，图案面朝下。逐面颜色仅供预览，不绑定料槽",
    "DYE": "选择刚生成的限色副本，和原图同步试色、锁定材质、导出色卡。文件包含模型，请勿外传",
    "LIMIT": "按面多点采样原图并限色。另存可替换 HEX 色卡，保留原件",
    "CUT": "沿三维游标或活动骨平面切开闭合件，填加公母配合或保留胶接平面",
    "BASE": "按当前网格最低点附近接触面放置底座，检查支撑和粘接面积后再使用",
    "EMBED": "在已封闭的肢体上替换关节段，自动做轴孔和独立销，逐角检查",
    "INTER": "检查所选闭合件之间的交体积和间隙，不能代替装配路径检查",
    "SLIDE": "从装配位向指定方向平移选中组，对其余可见参与件做连续三角形扫掠",
    "TURN": "用活动件所属机构的转轴，依照角度采样测试与其余可见件的交体积",
    "EXPORT": "仅输出所选闭合件，重新读取导出文件，复核网格、尺寸和 3MF 面色。不会切片",
    "SAVE": "保存当前工作场景及文件中已有的其他场景。原始 PMX 和压缩包不被写入",
    "ASSET": "读入 STL 或工坊使用的 3MF 实体，可保留逐面颜色",
    "RECIPE": "执行限定动作的 JSON 工作流，不接受自定义脚本",
    "MANUAL": "在指定输出文件夹生成离线操作手册",
    "MOTION": "转动选中机构的活动件；只改变预览位置，关闭前请回装配位",
    "HIGHLIGHT": "将当前取面条件写成可见的面选择，进入编辑模式检查",
}


class MFW_OT_run(bpy.types.Operator):
    bl_idname = "mfw.run"
    bl_label = "手办工坊"
    bl_options = {"UNDO"}
    task: StringProperty(options={"SKIP_SAVE"})
    arg: StringProperty(options={"SKIP_SAVE"})
    hint: StringProperty(options={"SKIP_SAVE"})

    @classmethod
    def description(cls, context, p):
        if p.task == "HELP":
            return "播放本地视频或在浏览器中查看 GitHub 教程索引" if p.arg else "在浏览器中查看本地操作手册"
        return HELP.get(p.task, p.hint or "执行手办工坊操作")

    def invoke(self, context, event):
        if self.task == "IMPORT" and (s.cfg().member or s.cfg().src).lower().endswith(".blend"):
            return context.window_manager.invoke_confirm(
                self, event, title="仅导入可信的 .blend", message="将接入网格和绑定。请确认来源可信。"
            )
        return self.execute(context)

    def execute(self, context):
        task = self.task
        key = self.arg
        hint = self.hint
        window = context.window
        if window:
            window.cursor_modal_set("WAIT")
        try:
            before = (s.cfg().uid, s.cfg().status)
            commands.handle(task, key)
            cf = s.cfg()
            if (cf.uid, cf.status) == before and hint and task not in ("OPEN", "PROJECT", "FIND", "HELP", "FOCUS"):
                cf.status = hint + " · 完成"
            if cf.status and task not in (
                "GO_CAM",
                "FOCUS",
                "MOTION",
                "OPEN",
                "PROJECT",
                "FIND",
                "TEXTURE",
                "SINGLE",
                "MATERIAL",
            ):
                self.report({"INFO"}, cf.status[:180])
        except Exception as e:
            if not isinstance(e, (ValueError, FileNotFoundError)):
                traceback.print_exc()
            t = str(e).split("\n")[0].strip() or type(e).__name__
            s.cfg().status = "待处理 · " + t[:230]
            self.report({"ERROR"}, t[:220])
            return {"CANCELLED"}
        finally:
            if window:
                window.cursor_modal_restore()
        return {"FINISHED"}


class MFW_OT_choose(bpy.types.Operator):
    bl_idname = "mfw.choose"
    bl_label = "选择模型版本"
    bl_description = "按包内完整路径选择要使用的文件"
    value: StringProperty()

    def execute(self, context):
        cf = s.cfg()
        cf.member = self.value
        cf.status = "已选 " + Path(self.value).name
        return {"FINISHED"}


class MFW_MT_versions(bpy.types.Menu):
    bl_idname = "MFW_MT_versions"
    bl_label = "包内版本"

    def draw(self, context):
        opts = json.loads(s.cfg().options)
        for n, v in enumerate(opts):
            self.layout.operator(
                "mfw.choose",
                text=f"{n + 1:02d}  {v}",
                icon="ARMATURE_DATA" if v.lower().endswith(".pmx") else "FILE_BLEND",
            ).value = v


class MFW_OT_pick(bpy.types.Operator):
    bl_idname = "mfw.pick"
    bl_label = "选择材质编号"
    bl_description = "查看原 PMX 序号、材质名和贴图名"
    value: StringProperty()

    def execute(self, context):
        s.cfg().material_ids = self.value
        s.cfg().island = 1
        return {"FINISHED"}


class MFW_MT_mats(bpy.types.Menu):
    bl_idname = "MFW_MT_mats"
    bl_label = "按原材质选择"

    def draw(self, context):
        try:
            o = s.active()
        except ValueError:
            return
        for i, slot in enumerate(o.material_slots):
            m = slot.material
            lab = m.get("mfw_label", m.name) if m else "无"
            if i > 0 and i % 32 == 0:
                self.layout.separator()
            self.layout.operator(
                "mfw.pick", text=f"{i:02}   {lab}   ·   " + (Path(m.get("mfw_texture", "")).name if m else "")
            ).value = str(i)


def act(row, code, label, icon="NONE", arg="", pressed=False):
    p = row.operator("mfw.run", text=label, icon=icon, depress=pressed)
    p.task = code
    p.arg = arg
    p.hint = label
    return p


def duo(layout, *items):
    row = layout.row(align=True)
    for t in items:
        if isinstance(t, str):
            row.prop(s.cfg(), t)
        else:
            act(row, *t)
    return row


def head(box, text, icon="NONE"):
    row = box.row()
    row.label(text=text, icon=icon)
    return row


def box(layout, title, icon="NONE"):
    a = layout.box()
    head(a, title, icon)
    return a


def line(block, *names):
    for n in names:
        block.prop(s.cfg(), n)


def tip(layout, message):
    import unicodedata

    width = (
        max(22, int(bpy.context.region.width / max(9, 8.2 * bpy.context.preferences.system.ui_scale)) - 5)
        if bpy.context.region
        else 38
    )
    buf = ""
    n = 0
    for t in message[:240]:
        n += 2 if unicodedata.east_asian_width(t) in ("F", "W", "A") else 1
        if n > width or t == "\n":
            layout.label(text=buf)
            buf = ""
            n = 0
        if t != "\n":
            buf += t
    if buf:
        layout.label(text=buf)


def page(layout, c, prop):
    row = layout.row(align=True)
    row.scale_y = 1.12
    row.prop(c, prop, expand=True)


def leader(layout, key, label, icon="NONE", arg=""):
    row = layout.row()
    row.scale_y = 1.24
    act(row, key, label, icon, arg)


def section(layout, title, key, closed=True):
    row, col = layout.panel("MFW_S_" + key, default_closed=closed)
    row.label(text=title)
    return col


def source_panel(l, c):
    a = box(l, "工作目录", "FILE_FOLDER")
    a.prop(c, "output", text="")
    if not c.output and os.environ.get("MFW_HOME"):
        tip(a, "默认在工坊的「我的工程」下新建工作目录。")
    b = box(l, "模型包或原始文件", "PACKAGE")
    b.prop(c, "src", text="")
    row = b.row(align=True)
    act(row, "SCAN", "扫包", "VIEWZOOM")
    row.menu("MFW_MT_versions", text=Path(c.member).name or "选择包内模型", icon="DOWNARROW_HLT")
    if not c.member and len(c.options) > 2:
        tip(b, "同包多个版本，请明确选择。")
    line(b, "model_mm")
    leader(b, "IMPORT", "导入所选版本", "IMPORT")
    duo(b, ("EXTRACT", "只提取贴图与 UV"), ("ADOPT", "接入当前网格"))
    a = section(l, "显示层、表情和贴图", "src_detail")
    if a is not None:
        line(a, "member", "hidden", "morphs", "uv", "pack", "isolation")
        act(a, "RESTORE_LAYER", "另建材质对照层")
    a = section(l, "空工程与模型库", "src_files")
    if a is not None:
        line(a, "title")
        act(a, "NEW", "新建结构工程", "ADD")
        line(a, "batch_dir")
        act(a, "INDEX", "清点库与贴图引用")
    if c.uid:
        a = section(l, "对象与原作信息", "src_credits")
        if a is not None:
            line(a, "model", "rig", "credit", "designer")


def cams(l, c):
    row = l.row(align=True)
    for k, name in zip(core.VIEWS, ("正", "右", "背", "左")):
        act(row, "GO_CAM", name, "NONE", k, k == c.view)
    row = l.row(align=True)
    row.prop(c, "alpha", text="叠图")
    act(row, "ADJUST", "应用")


def posing(l, c):
    page(l, c, "pose_page")
    if c.pose_page == "ALIGN":
        b = box(l, "参考图  ·  以角色左右为准", "IMAGE_DATA")
        for k in core.VIEWS:
            b.prop(c, k.lower())
        act(b, "CAMERAS", "建立或重设四视相机", "CAMERA_DATA")
        cams(b, c)
        a = section(l, "裁切与视图微调", "pose_camera")
        if a is not None:
            line(a, "zoom", "offset")
            act(a, "ADJUST", "更新当前视角")
        b = box(l, "按图对位", "TRACKING")
        from . import candidates

        if candidates.runtime():
            duo(b, ("MARK", "手工标记", "URL"), ("DETECT", "本地识别候选", "TRACKER"))
        else:
            act(b, "MARK", "打开关节点标记页", "URL")
        line(b, "marks", "factor")
        act(b, "FIT", "应用标记并比较误差")
    elif c.pose_page == "FINGERS":
        b = box(l, "站姿起点", "ARMATURE_DATA")
        line(b, "natural")
        duo(b, ("NATURAL", "生成站姿"), ("RESET", "回到静止姿势"))
        b = box(l, "手腕与手指", "HAND")
        page(b, c, "hand")
        line(b, "curl")
        duo(b, ("HAND", "放松", "NONE", "SOFT"), ("HAND", "轻拢", "NONE", "NEAR"), ("HAND", "微张", "NONE", "OPEN"))
        duo(b, ("HAND", "调腕", "NONE", "WRIST"), ("FINGERS", "手指交叠检查"))
        if bpy.context.mode == "POSE" and bpy.context.object == c.rig:
            b.operator("pose_spring.inspect_fingers", text="拖腕退让").action = "BACK"
        cams(l, c)
    else:
        b = box(l, "同源姿势", "POSE_HLT")
        line(b, "pose_file")
        duo(b, ("LOAD_POSE", "读入姿势"), ("SAVE_POSE", "另存姿势"))
        tip(b, "姿势绑定原 PMX、骨名和可见顶点序。跨角色请使用图片标记。")
        cams(l, c)
    duo(l, ("BONES", "选骨架", "BONE_DATA"), ("STOP_POSE", "看模型", "MESH_DATA"), ("FREEZE", "定格", "DUPLICATE"))
    act(l, "PREVIEW", "生成贴图与白模检视页", "RENDER_STILL")


def physics(l, c):
    if bpy.context.scene.get("mfw_native_uid"):
        a = box(l, "独立刚体试算", "PHYSICS")
        a.prop(bpy.context.scene, "frame_current", text="试算帧")
        leader(a, "SIM_BAKE", "逐帧烘焙到副本", "ACTION")
        act(a, "SIM_END", "仅保留末帧姿势")
        act(a, "SIM_BACK", "回到原场景", "LOOP_BACK")
        tip(a, "源骨架不会被覆盖。可在场景菜单切回此处。")
        return
    page(l, c, "physics_page")
    b = box(l, "指定骨骼链", "BONE_DATA")
    if c.rig:
        b.prop_search(c, "active_bone", c.rig.pose, "bones")
    duo(b, ("BONES", "进入姿势"), ("STOP_POSE", "看网格"))
    line(b, "selected_only", "include_fixed")
    if c.physics_page == "SPRING":
        act(b, "BIND", "从原始 PMX 匹配代理", "PHYSICS")
        a = box(l, "重力与回弹", "FORCE_FORCE")
        row = a.row(align=True)
        row.prop(c, "proxy", text="")
        act(row, "PROXY", "赋给选骨")
        line(a, "seconds")
        leader(a, "DROP", "沉降至静态姿势", "PLAY")
        duo(a, ("TOGGLE_PHYS", "显示代理"), ("DROP", "当前为目标", "NONE", "RETARGET"))
        if c.rig and bpy.context.mode == "POSE" and bpy.context.object == c.rig:
            r = a.row(align=True)
            r.operator("pose_spring.checkpoint", text="姿势书签").save = True
            r.operator("pose_spring.checkpoint", text="还原书签").save = False
        tip(l, "需要手动调碰撞形状、风场或实时预览时，切到「随骨」标签。")
    else:
        a = box(l, "Blender 原生刚体", "PHYSICS")
        line(a, "phys_count")
        leader(a, "NATIVE", "把选中代理转为刚体", "RIGID_BODY", "CHAIN")
        act(a, "NATIVE", "按 PMX 记录建立试算", "NONE", "PMX")
        tip(l, "新建独立场景。建议先选一条发束或飘带，测试后再增加碰撞对象。")


def select_block(l, c):
    a = box(l, "局部取面", "FACESEL")
    line(a, "selection")
    if c.selection in ("ISLAND", "MATERIAL", "RIDGE"):
        r = a.row(align=True)
        r.prop(c, "material_ids", text="编号")
        r.menu("MFW_MT_mats", text="", icon="DOWNARROW_HLT")
        if c.selection != "MATERIAL":
            r = a.row(align=True)
            r.prop(c, "island")
            act(r, "ISLANDS", "出清单")
        if c.selection == "RIDGE":
            line(a, "angle_fold")
    elif c.selection == "SELECT":
        tip(a, "在编辑模式中手动选择衣片。")
    r = a.row(align=True)
    r.prop(c, "title_part", text="名称")
    act(r, "HIGHLIGHT", "选面")
    return a


def form(l, c):
    page(l, c, "coat_page")
    a = select_block(l, c)
    if c.coat_page != "COMPARE":
        line(a, "purpose")
    if c.coat_page == "PATCH":
        duo(a, ("TAKE", "复制成单件"), ("FOLD", "按折角拆面"))
        b = box(l, "边界与补形", "MOD_TRIANGULATE")
        line(b, "seam")
        if c.selection != "RIDGE":
            line(b, "angle_fold")
        duo(b, ("REPAIR", "焊缝校正"), ("REPAIR", "补孔副本", "NONE", "CAP"))
        duo(b, ("BRIDGE", "桥接两环"), ("VOLUME", "闭合成实体"))
        tip(l, "修复作用于活动件全体。补孔前先检查袖口、领口等需要保留的开口。")
    elif c.coat_page == "SHELL":
        a = box(l, "锁形补厚", "MOD_SOLIDIFY")
        line(a, "offset_mode", "thickness", "seam")
        duo(a, ("SHELL", "沿法线建壳"), ("SHELL", "沿切面法向", "NONE", "DIRECTION"))
        a = box(l, "闭合薄件加固", "MOD_SOLIDIFY")
        line(a, "plane_axis")
        duo(a, ("PAD", "自动方向"), ("PAD", "沿切面法向", "NONE", "AXIS"))
        tip(a, "仅用于已闭合的薄件。按上方厚度增加总厚，保留投影外缘。")
        b = box(l, "连续素体", "MOD_SKIN")
        line(b, "plane_axis", "clearance", "round_steps")
        act(b, "SKIN", "从闭合壳内腔补形")
        line(b, "part", "coat_axis", "kerf")
        act(b, "OPEN_SHELL", "沿内体的截面开合")
    else:
        b = box(l, "单段衣壳与一体件", "MOD_SOLIDIFY")
        duo(b, "thickness", "clearance")
        duo(b, "extra", "kerf")
        line(b, "trim", "round_steps", "coat_axis")
        leader(b, "COMPARE", "同一面岛生成两条路线")
        duo(l, ("ROUTE", "A  素体与外壳", "NONE", "A"), ("ROUTE", "B  一体件", "NONE", "B"))
        tip(l, "适合大致竖直的筒状部位。截面起点为装配坐标 Z 值。")


def skin(l, c):
    page(l, c, "texture_page")
    if c.texture_page != "PRINT":
        select_block(l, c)
    if c.texture_page == "UV":
        b = box(l, "毫米纸样", "UV")
        line(b, "flatten", "split_limit")
        duo(b, ("UV", "等比展开副本"), ("FLAT", "平铺 / 曲面"))
        b = box(l, "水贴与定位", "IMAGE_DATA")
        duo(b, "dpi", "bleed")
        line(b, "copies")
        duo(b, "auto_cut", "mirror")
        line(b, "show_guide")
        leader(b, "DECAL", "输出 A4 三份印稿", "FILE_IMAGE")
        act(b, "DECALS", "切换试贴定位层")
        g = section(l, "投到最终承载面", "onto")
        if g is not None:
            line(g, "part", "plane_axis", "distance")
            act(g, "ONTO", "按承载面裁叠并展开")
            tip(g, "选中原图案，另一件指定为闭合承载体。轴指向承载件。距离用作最大容许偏差。")
    elif c.texture_page == "SCULPT":
        b = box(l, "硬边纹样", "MOD_BEVEL")
        line(b, "mask_type")
        act(b, "TRACE", "打开原图描线板", "GREASEPENCIL")
        if c.mask_type in ("MASK", "TRACE"):
            line(b, "ink")
        if c.mask_type == "COLOR":
            line(b, "ink_color", "ink_tol")
        if c.mask_type in ("MASK", "ALPHA"):
            line(b, "ink_level")
        if c.mask_type in ("LINES", "DETAIL"):
            line(b, "ink_contrast")
        if c.mask_type != "TRACE":
            duo(b, "broaden", "edge_inset")
            line(b, "ink_invert")
        duo(b, "thickness", "sculpt_height")
        line(b, "detail_select")
        if c.detail_select:
            line(b, "part")
        p = "OTHER" if c.detail_select else ""
        duo(b, ("RELIEF", "平顶凸纹", "NONE", p), ("ENGRAVE", "凹刻", "NONE", p))
        if not c.detail_select:
            line(b, "reserve")
            backed = c.thickness + (c.sculpt_height if c.reserve else 0.0)
            tip(b, "凹刻 · 总底厚 %.2f，刻后名义余厚 %.2f mm。请核对曲面背衬。" % (backed, backed - c.sculpt_height))
        a = section(l, "选边制作棱线", "stripe")
        if a is not None:
            line(a, "sculpt_width")
            act(a, "TRIM", "从编辑模式单条边链生成")
    else:
        a = box(l, "有限色与替换", "COLOR")
        line(a, "colors")
        act(a, "LIMIT", "自动提色并生成色卡", "EYEDROPPER", "AUTO")
        line(a, "palette")
        duo(a, ("LIMIT", "按色卡分类"), ("REPLACE", "替换已选件"))
        act(a, "DYE", "打开试色台 · 导出离线页", "COLOR")
        act(a, "PROJECT_UV", "从源模型回投到承载件")
        a = section(l, "实体薄片  ·  图面朝下", "film", False)
        if a is not None:
            line(a, "selection", "material_ids", "island", "film")
            act(a, "FILM", "制作多色薄片")
        tip(l, "3MF 逐面颜色用于预览。打印前需在切片器确认走线和耗材分配。")


def printing(l, c):
    a = box(l, "切割与连接", "MOD_BOOLEAN")
    act(a, "AIM", "显示游标与选中轮廓", "PIVOT_CURSOR")
    line(a, "plane_axis", "connector")
    if c.connector != "GLUE":
        duo(a, "pin_d", "pin_h")
        duo(a, "fit", "axial")
    leader(a, "CUT", "分割闭合件", "MOD_BOOLEAN")
    if c.connector != "GLUE":
        att = section(l, "跨间隙挂件", "attach")
        if att is not None:
            line(att, "part", "distance")
            act(att, "LINK", "挂件加销，主体开孔")
            tip(att, "选中挂件为活动件，另一件为承孔主体。游标放在挂件根部内，切面法向指向主体。")
    duo(a, ("UNION", "合并相交实体"), ("RESET_VIEW", "回装配位"))
    b = box(l, "底座", "MESH_CYLINDER")
    line(b, "base_shape")
    duo(b, "base_d", "base_h")
    act(b, "BASE", "放在所选件最低点")
    b = box(l, "零件文件", "FILE_3D")
    line(b, "file_in")
    act(b, "ASSET", "接入 STL / 3MF")
    line(b, "format")
    act(b, "EXPORT", "检查并输出选中件", "EXPORT")


def joint(l, c):
    a = box(l, "运动中心", "ORIENTATION_GIMBAL")
    line(a, "joint")
    if c.joint != "POST":
        page(a, c, "position")
        if c.position == "BONE" and c.rig:
            a.prop_search(c, "active_bone", c.rig.pose, "bones")
        else:
            act(a, "AIM", "显示三维游标")
        duo(a, "size", "fit")
        if c.joint == "HINGE":
            duo(a, "pin_d", "axial")
            line(a, "angle")
        else:
            line(a, "ball_angle")
    else:
        duo(a, "base_d", "base_h")
        duo(a, "stand_h", "post_d")
        duo(a, "waist", "fit")
    line(a, "samples")
    leader(a, "JOINT", "生成结构并试装", "PHYSICS")
    if c.joint == "HINGE":
        line(a, "title_part")
        act(a, "EMBED", "在当前闭合件实装铰链")
    b = box(l, "机构预览", "DRIVER_ROTATIONAL_DIFFERENCE")
    line(b, "motion")
    duo(b, ("MOTION", "转到此角度"), ("RESET_VIEW", "回装配位"))
    act(b, "SET_PIVOT", "给已选活动件指定转轴")
    act(b, "TURN", "复核与其余可见件的运动")


def check(l, c):
    a = box(l, "网格与壁厚", "MESH_DATA")
    duo(a, "nozzle", "limit")
    leader(a, "QC", "检查所选网格", "VIEWZOOM")
    duo(a, ("BAD", "定位薄壁", "NONE", "薄壁"), ("BAD", "定位自交", "NONE", "自交"))
    b = box(l, "装配与干涉", "MOD_BOOLEAN")
    act(b, "INTER", "检查所有选中件的交叠")
    line(b, "path_dir")
    duo(b, "distance", "samples")
    act(b, "SLIDE", "把选中组沿方向退出")
    duo(b, ("EXPLODE", "分解预览"), ("RESET_VIEW", "回装配位"))
    a = section(l, "按顺序拆装", "timeline")
    if a is not None:
        duo(a, ("PATH_RECORD", "录入退出"), ("PATH_RECORD", "撤末步", "NONE", "UNDO"))
        line(a, "stage_ratio")
        duo(a, ("PHASE", "按进度查看"), ("SEQUENCE", "整套复核"))
        tip(a, "以可见件为一套，选择要退出的一组，以上方方向和距离从前一步终点验算。0% 为装回，100% 为全部展开。")
    b = box(l, "交付与回读", "CHECKMARK")
    line(b, "resolution")
    duo(b, ("PREVIEW", "原视角"), ("FOUR", "所选分件四视"))
    line(b, "format")
    line(b, "web_view")
    leader(b, "EXPORT", "输出所选件并回读", "EXPORT")
    tip(l, "按约定毫米输出。薄壁为射线抽样，旋转为角度抽样。请保留切片与实配复核。")


def lab(l, c):
    page(l, c, "lab_page")
    if c.lab_page == "QUICK":
        a = box(l, "从自己的模型开始", "FILE_3D")
        line(a, "output", "src")
        row = a.row(align=True)
        act(row, "SCAN", "扫包")
        row.menu("MFW_MT_versions", text=Path(c.member).name or "选择版本")
        act(a, "IMPORT", "导入为可编辑工程", "IMPORT")
        if (s.home() / "配方" / "本机.json").exists():
            a = box(l, "蕾米埃尔  ·  白装", "BOOKMARKS")
            leader(a, "LOCAL", "从原包复现四视摆姿", "ARMATURE_DATA", "start")
            a = a.column(align=False)
            a.enabled = c.source_sha == core.WHITE
            duo(a, ("BANK", "双腿 A / B", "NONE", "legs"), ("BANK", "膝铰链", "NONE", "knees"))
            duo(a, ("BANK", "后发带雕刻", "NONE", "ribbon"), ("BANK", "水贴印稿", "NONE", "decals"))
            duo(a, ("BANK", "六色预览", "NONE", "colors"), ("BANK", "平面薄片", "NONE", "film"))
            act(a, "BANK", "选择飘带骨链", "BONE_DATA", "ribbons")
            if c.uid and c.source_sha == core.WHITE:
                r = a.row(align=True)
                for k, t in [("A", "A"), ("B", "B"), ("D", "双膝"), ("H", "发带")]:
                    switch = r.row(align=True)
                    switch.enabled = any(o.get("mfw_view_set") == k for o in s.members())
                    act(switch, "BANK", t, "NONE", "show_" + k)
            tip(l, "演练使用本机白装原包与四视校准。双腿为关节和穿衣结构段。")
            a = box(l, "泡泡  ·  五件完整示例", "MOD_BUILD")
            leader(a, "LOCAL", "原包到五件与双眼转印", "PLAY", "puff")
            tip(a, "读千夏包。重建、回读、验装、输出图稿并另存示范。稍等片刻。")
            if c.source_sha == core.WHITE:
                a = box(l, "白装  ·  查看更多工艺", "MOD_BEVEL")
                duo(a, ("BANK", "发带凹刻", "NONE", "engrave"), ("BANK", "带原 UV 的纸样", "NONE", "uv"))
                duo(a, ("FLAT", "平铺 / 曲面"), ("DECALS", "试贴开关"))
            if c.uid and any(o.get("mfw_view_set") == "PP" for o in s.members()):
                a = box(l, "泡泡  ·  重看分件", "MOD_BUILD")
                duo(a, ("BANK", "回到五件", "NONE", "show_PP"), ("DECALS", "试贴开关"))
        else:
            tip(l, "不含角色素材。可在「配方」载入自己的工作流。")
        b = box(l, "操作指南", "HELP")
        act(b, "HELP", "按章节看实操视频", "PLAY", "m01")
        act(b, "MANUAL", "导出离线手册")
    elif c.lab_page == "KIT":
        if not (s.home() / "配方" / "本机.json").is_file():
            a = box(l, "自己的套件", "OUTLINER_COLLECTION")
            line(a, "output", "file_in")
            act(a, "ASSET", "接入 STL / 3MF", "IMPORT")
            tip(a, "在干净工程中导入自己的分件，再到「验收」检查并导出。")
            b = box(l, "从配方生成", "FILE_SCRIPT")
            act(b, "RECIPE", "执行当前 JSON 配方", "PLAY")
            tip(b, "可使用源码 examples 中的铰链、球窝、底座和切割练习。")
            return
        a = box(l, "已完成的本机工程", "OUTLINER_COLLECTION")
        for code, label in [
            ("A", "独立衣壳  ·  51 件"),
            ("B", "局部一体  ·  35 件"),
            ("DA", "水贴版  ·  51 件"),
            ("DB", "水贴版  ·  35 件"),
            ("D", "可动件  ·  94 硬 + 25 软参考"),
            ("E", "贴肩低档  ·  89 硬件"),
        ]:
            act(a, "LOCAL", label, "IMPORT", code)
        tip(a, "导入历史装配的原文件。它们和新四视姿势不同，不能混用。")
        b = box(l, "本地检视器", "URL")
        for a, d in [
            (("开合截面", "section"), ("装配定位", "build")),
            (("可动范围", "motion"), ("逐片水贴", "decal")),
            (("全模型库", "library"), ("全部分件", "catalog")),
        ]:
            duo(b, *[("LOCAL", name, "NONE", v) for name, v in (a, d)])
    else:
        a = box(l, "工作流  ·  JSON", "FILE_SCRIPT")
        line(a, "hub", "output", "file_in")
        leader(a, "RECIPE", "执行配方", "PLAY")
        if c.uid:
            act(a, "EXAMPLE", "另存当前模型与取面参数", "FILE_TICK", "current")
        b = box(l, "使用说明", "HELP")
        act(b, "MANUAL", "导出离线手册")
        if (s.home() / "先看这里.html").is_file():
            act(b, "HELP", "打开本地验收与演示页")
        tip(b, "配方只执行工坊的白名单动作。运行前先确认模型来源和输出目录。")


PAGES = {
    "SOURCE": source_panel,
    "POSE": posing,
    "PHYS": physics,
    "FORM": form,
    "SKIN": skin,
    "PRINT": printing,
    "JOINT": joint,
    "CHECK": check,
    "LAB": lab,
}


class MFW_PT_workshop(bpy.types.Panel):
    bl_label = "MMD 手办工坊"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "手办工坊"
    bl_idname = "MFW_PT_workshop"

    def draw_header_preset(self, context):
        if context.scene and hasattr(context.scene, "mfw"):
            from .lessons import chapter

            key = chapter(context.scene.mfw, context.scene.get("mfw_native_uid"), context.active_object)
            row = self.layout.row(align=True)
            act(row, "HELP", "", "PLAY", key)
            act(row, "HELP", "", "HELP")

    def draw(self, context):
        l = self.layout
        c = context.scene.mfw
        l.use_property_split = False
        l.use_property_decorate = False
        if context.scene.get("mfw_native_uid"):
            physics(l, c)
            return
        if c.uid:
            row = l.row(align=True)
            row.label(text=c.title[:22], icon="OUTLINER_OB_ARMATURE" if c.rig else "MESH_DATA")
            act(row, "PROJECT", "", "FILE_FOLDER")
            act(row, "SAVE", "", "FILE_TICK")
            if c.display_only:
                row = l.row()
                row.alert = True
                row.label(text="原规约限制 · 仅数字展示", icon="LOCKED")
        nav = l.column(align=True)
        for j in range(3):
            r = nav.row(align=True)
            r.scale_y = 1.23
            for i in range(3):
                k = list(PAGES)[3 * j + i]
                r.prop_enum(
                    c, "tab", k, text=("%02d  " % (3 * j + i + 1)) + c.bl_rna.properties["tab"].enum_items[k].name
                )
        if c.uid:
            duo(
                l,
                ("ORIGINAL", "原件"),
                ("TEXTURE", "贴图"),
                ("SINGLE", "白模"),
                ("MATERIAL", "分色"),
                ("FOCUS", "聚焦"),
            )
        if c.status:
            line0 = l.box()
            line0.scale_y = 0.85
            line0.alert = c.status.startswith("待处理")
            tip(line0, c.status)
            if c.last:
                row = line0.row(align=True)
                act(row, "OPEN", "最近结果", "FILE_TICK")
                act(row, "FIND", "所在目录", "FILE_FOLDER")
                if c.last and (Path(bpy.path.abspath(c.last)) / "实体检视.html").is_file():
                    act(line0, "BENCH", "浏览回读实体与装配路径", "URL")
        PAGES[c.tab](l, c)
        if c.uid and c.tab in ("FORM", "SKIN", "PRINT", "CHECK", "JOINT"):
            duo(l, ("ISOLATE", "单看当前件"), ("REVEAL", "显示分件"))
        if c.uid and c.tab != "LAB":
            a = section(l, "工程信息与保存", "files")
            if a is not None:
                line(a, "project_dir", "credit", "designer")
                duo(a, ("SAVE", "保存工程"), ("PROJECT", "工作目录"))


classes = (
    options.MFW_Settings,
    MFW_OT_run,
    MFW_OT_choose,
    MFW_MT_versions,
    MFW_OT_pick,
    MFW_MT_mats,
    MFW_PT_workshop,
)


def install():
    pose_spring.register()
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.mfw = PointerProperty(type=options.MFW_Settings)


def remove():
    if hasattr(bpy.types.Scene, "mfw"):
        del bpy.types.Scene.mfw
    for cls in classes[::-1]:
        bpy.utils.unregister_class(cls)
    pose_spring.unregister()

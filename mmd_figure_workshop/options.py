# SPDX-License-Identifier: GPL-3.0-or-later
"""Persistent project settings. Each Blender scene keeps independent references."""

import bpy
from bpy.props import (
    PointerProperty as Ptr,
    StringProperty as Text,
    IntProperty as Int,
    FloatProperty as Float,
    FloatVectorProperty as Vec,
    EnumProperty as Enum,
    BoolProperty as Bool,
)
from .core import VIEWS, LABELS


def choices(s):
    return [(v.split("=")[0], v.split("=")[1], "") for v in s.split("|")]


def mesh(s, x):
    return x.type == "MESH"


def arm(s, x):
    return x.type == "ARMATURE"


def file(name):
    return Text(name=name, subtype="FILE_PATH", maxlen=4096)


def directory(name):
    return Text(name=name, subtype="DIR_PATH", maxlen=4096)


class MFW_Settings(bpy.types.PropertyGroup):
    src: file("原始模型")
    member: Text(name="包内 PMX", description="多模型压缩包需要选择具体版本")
    options: Text(default="[]")
    hidden: Text(
        name="隐藏材质",
        default="AUTO",
        description="填写 AUTO 使用预览规则。用 3,22,34-40 排除指定材质，留空保留全部",
    )
    output: directory("输出根目录")
    project_dir: directory("工作目录")
    hub: directory("工坊目录")
    title: Text(name="项目名", default="新手办")
    uid: Text()
    source_sha: Text()
    credit: Text(name="原作与版权")
    designer: Text(name="模型编辑 / 来源")
    collection: Ptr(type=bpy.types.Collection)
    rig: Ptr(type=bpy.types.Object, name="骨架", poll=arm)
    model: Ptr(type=bpy.types.Object, name="源网格", poll=mesh)
    part: Ptr(type=bpy.types.Object, name="另一件", poll=mesh)
    display_only: Bool(name="仅数字展示", default=False)
    model_mm: Float(name="每 PMX 单位对应毫米", default=10, min=0.05, max=1000, precision=3)
    morphs: Bool(name="导入顶点表情", default=True)
    uv: Bool(name="导出 UV 线框", default=True)
    pack: Bool(name="内嵌贴图", default=True)
    status: Text(name="操作", default="先选 PMX 或 ZIP，也可接入当前场景。")
    last: Text(name="最近输出")
    tab: Enum(
        name="步骤",
        items=choices(
            "SOURCE=导入|POSE=摆姿|PHYS=随骨|FORM=衣装|SKIN=纹样|PRINT=分件|JOINT=可动|CHECK=验收|LAB=配方"
        ),
    )
    front: file("正面")
    right: file("角色右侧")
    back: file("背面")
    left: file("角色左侧")
    view: Enum(name="视角", items=[(k, v, "") for k, v in zip(VIEWS, LABELS)])
    alpha: Float(name="叠图透明度", default=0.38, min=0, max=1)
    zoom: Float(name="图像倍率", default=1, min=0.01, max=20)
    offset: Vec(name="图移", size=2, default=(0.0, 0.0), min=-5, max=5)
    marks: file("比对点 JSON")
    pose_file: file("姿势 JSON")
    factor: Float(name="拟合力度", default=0.85, min=0.0, max=1)
    hand: Enum(name="手别", items=choices("ALL=双手|RIGHT=右手|LEFT=左手"))
    curl: Float(name="屈曲", min=0, max=2, default=0.84)
    natural: Enum(name="重心", items=choices("RIGHT=右腿承重|LEFT=左腿承重|CENTER=双脚承重"))
    seconds: Float(name="沉降秒数", min=0.04, max=12, default=1.5)
    phys_count: Int(name="试算帧数", min=4, max=450, default=42)
    selected_only: Bool(name="只取选中骨骼链", default=True)
    include_fixed: Bool(name="保留身体碰撞体", default=True)
    proxy: Enum(name="类型", items=choices("HAIR=头发|SKIRT=衣裙|TAPE=飘带|WING=翅膀|BODY=身体碰撞"))
    selection: Enum(
        name="取面方式",
        items=choices("MATERIAL=材质编号|SELECT=编辑选面|OBJECT=整个网格|ISLAND=相连岛|RIDGE=折面对开"),
    )
    material_ids: Text(name="材质编号", default="0", description="可填 2,5,7-9。* 为所有，编号从 0 开始")
    island: Int(name="岛序号", description="在所选材质里按面积从大到小排序，首块为 1", default=1, min=1)
    title_part: Text(name="件名", default="衣片")
    purpose: Enum(
        name="用途",
        items=choices("GARMENT=外衣|BODY=身体|HAIR=头发|ORNAMENT=装饰|SOCK=袜套|HAND=手|FACE=面部|OTHER=其他"),
    )
    route: Enum(
        name="路线", items=choices("A=A 完整身体与独立壳|B=B 局部衣身一体|C=C 平面装饰|D=D 可动骨架|E=静态整件")
    )
    thickness: Float(name="壁厚 mm", min=0.01, max=12, default=0.84, precision=3)
    clearance: Float(name="衣身间隙 mm", min=0, max=8, default=0.22, precision=3)
    offset_mode: Enum(name="保形方式", items=choices("IN=锁外形，内补厚|OUT=锁里层，外补厚|CENTER=等距两侧"))
    round_steps: Int(name="补形截面", min=1, max=96, default=12)
    seam: Float(name="焊接容差 mm", min=0, max=1, default=0.003, precision=4)
    sculpt_height: Float(name="凸纹高度 mm", default=0.32, min=0.03, max=4)
    sculpt_width: Float(name="镶边宽度 mm", default=0.68, min=0.05, max=5)
    ink: file("图案遮罩")
    ink_level: Float(name="阈值", default=0.48, min=0, max=1)
    ink_invert: Bool(name="取深色区域", default=False)
    mask_type: Enum(
        name="图案来源",
        items=choices(
            "LINES=细线提取|DETAIL=局部明暗|TRACE=像素描线 JSON|MASK=黑白图|COLOR=贴图取色|ALPHA=贴图透明度"
        ),
    )
    ink_contrast: Float(name="细节阈值", default=0.025, min=0.001, max=0.95, precision=3)
    broaden: Float(name="扩线 mm", default=0.12, min=-2, max=3, precision=3)
    edge_inset: Float(name="退边 mm", default=0.1, min=0, max=5, precision=3)
    extra: Float(name="内缩余量 mm", default=0.08, min=0, max=3, precision=3)
    coat_axis: Enum(name="开合轴", items=choices("X=左右|Y=前后"))
    resolution: Int(name="预览比例 %", default=100, min=25, max=200)
    show_guide: Bool(name="保留原位定位层", default=True)
    material_search: Text(name="搜索材质")
    catalog_path: file("本地索引")
    batch_dir: directory("模型库")
    position: Enum(name="放置依据", items=choices("BONE=活动骨骼|CURSOR=三维游标"))
    active_bone: Text(name="目标骨轴")
    motion: Float(name="预览角度 °", default=0, min=-175, max=175)
    issue: Enum(name="标记", items=choices("MFW_薄壁=薄壁|MFW_自交=自交"))
    isolation: Bool(name="独立场景", default=True, description="导入时在独立场景中工作，保留已有对象")
    ink_color: Vec(name="目标色", size=3, subtype="COLOR_GAMMA", min=0, max=1, default=(0.4, 0.52, 0.86))
    ink_tol: Float(name="颜色容差", default=0.11, min=0.001, max=1)
    auto_cut: Bool(name="超限自动拆片", default=False)
    copies: Int(name="每片份数", default=1, min=1, max=12)
    mirror: Bool(name="镜像输出印稿", default=False)
    dpi: Int(name="印刷 DPI", min=150, max=1800, default=600)
    film: Float(name="薄片厚度 mm", min=0.06, max=3, default=0.24, precision=2)
    bleed: Float(name="出血 mm", min=0, max=3, default=0.24)
    flatten: Enum(name="展开", items=choices("RELAX=三维边长优化|UV=原 UV 等比定标|PLANE=最佳拟合平面"))
    split_limit: Float(name="伸缩警戒 %", default=4.0, min=0.01, max=100)
    colors: Int(name="用色数", default=6, min=2, max=16)
    palette: file("色卡 CSV")
    plane_axis: Enum(name="切面法向", items=choices("Z=Z 横切|Y=Y 前后|X=X 左右|CURSOR=游标局部 Z|BONE=活动骨轴"))
    connector: Enum(name="连接", items=choices("D=D 形销|ROUND=圆销|GLUE=平切胶接"))
    pin_d: Float(name="销径 mm", default=3.2, min=0.35, max=35, precision=2)
    pin_h: Float(name="入孔 mm", default=3.6, min=0.15, max=45)
    fit: Float(name="单边间隙 mm", default=0.2, min=0.01, max=3, precision=3)
    axial: Float(name="轴向留量 mm", default=0.28, min=0, max=4, precision=3)
    base_d: Float(name="底座直径 mm", default=74, min=6, max=400)
    base_h: Float(name="底座厚 mm", default=5, min=1, max=50)
    base_shape: Enum(name="底座", items=choices("ROUND=圆台|OVAL=椭圆|BEVEL=双阶圆台"))
    waist: Float(name="腰托内径 mm", min=5, max=100, default=27)
    angle_fold: Float(name="硬折角 °", default=37, min=1, max=180)
    kerf: Float(name="对开缝 mm", default=0.05, min=0, max=2, precision=3)
    trim: Float(name="截面起点 mm", default=20, min=-1000, max=1000)
    stand_h: Float(name="撑杆高度 mm", default=94, min=12, max=400)
    post_d: Float(name="撑杆直径 mm", default=5, min=2, max=14)
    size: Float(name="关节直径 mm", default=8, min=2, max=45)
    joint: Enum(name="机构", items=choices("HINGE=铰链与独立轴|BALL=分体球窝|POST=腰托与固定支架"))
    ball_angle: Float(name="球窝测试 °", min=0, max=90, default=36)
    angle: Float(name="摆动角 °", min=-180, max=180, default=55)
    nozzle: Float(name="喷嘴 mm", min=0.1, max=1.5, default=0.4, precision=2)
    limit: Float(name="薄壁提示 mm", min=0.05, max=5, default=0.8, precision=2)
    path_dir: Vec(name="装入前方向", default=(0.0, 0.0, 1.0), size=3)
    stage_ratio: Float(name="展开进度 %", default=100.0, min=0.0, max=100.0, precision=1)
    distance: Float(name="退出距离 mm", default=12, min=0.1, max=550)
    samples: Int(name="采样数", default=22, min=3, max=500)
    web_view: Bool(name="随件生成三维检视页", default=True)
    format: Enum(name="输出", items=choices("BOTH=STL 和 3MF|STL=独立 STL|3MF=彩色 3MF"))
    file_in: file("分件 / 配方")
    recipe: Text(name="本机配方", default="remi_pose")
    pose_page: Enum(name="面板", items=choices("ALIGN=参考对位|FINGERS=站姿与手|SAVE=读写"))
    texture_page: Enum(name="面板", items=choices("UV=展开水贴|SCULPT=硬边雕刻|PRINT=限色薄片"))
    coat_page: Enum(name="面板", items=choices("PATCH=分层|SHELL=做衣壳|COMPARE=双方案"))
    lab_page: Enum(name="面板", items=choices("QUICK=快速上手|KIT=完整套件|JOBS=配方"))
    physics_page: Enum(name="面板", items=choices("SPRING=随骨解算|BULLET=原生刚体"))
    reserve: Bool(name="凹刻时向背面预留槽深", default=False)
    detail_select: Bool(name="合并到另一件", default=False)
    show_more: Bool(name="展开设置", default=False)
    debug: Bool(name="显示高级选项", default=False)

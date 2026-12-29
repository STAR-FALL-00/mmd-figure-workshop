# 运行与排查

本技能使用 [GitHub 上的 MMD 手办工坊](https://github.com/STAR-FALL-00/mmd-figure-workshop)。分发的 Skill ZIP 和 Blender ZIP 分别安装。在代码仓库中运行命令时，将工作目录切到有 `tools` 与 `examples` 的根目录。

## 识别入口

1. 核对 Blender 版本和输出位置。完整扩展的安装包面向 Windows x64、Blender 5.3、内置 Python 3.13。只做姿势可安装独立随骨，无需完整工坊。不要把仓库打包的源代码 ZIP 当作扩展。
2. 在 Blender 中「编辑 → 偏好设置 → 获取扩展 → 右上角菜单 → 从磁盘安装」。装好后进入三维视图按 N。完整工坊有「手办工坊」和「随骨」两栏，随骨单独安装时只显示后一栏。不要用注册成功代替实际导入测试。
3. 设定新输出目录。角色从「导入」扫包并明确选择 PMX，已有实体从「配方 → 完整套件」接入。ZIP 内多版本时逐个核对相对路径。缺素材不从非授权镜像抓取。对现有 Blender 工程另存副本。

## 命令行

```powershell
$blender = (Get-Command blender.exe).Source
$out = Join-Path (Get-Location) 'my-work'
& $blender -b --offline-mode --disable-autoexec --python-exit-code 1 -P tools/run_job.py -- examples/D形销切割.json --check
& $blender -b --offline-mode --disable-autoexec --python-exit-code 1 -P tools/run_job.py -- examples/D形销切割.json --out $out
python skill/mmd-figure-workshop/scripts/audit.py $out --json
```

若软件未加到 PATH，使用本机已存在的可执行文件绝对路径。Skill 单独安装时，`scripts/audit.py` 与技能说明同级目录相对解析。批处理默认使用已安装并启用扩展的配置。`--check` 做配方与输入预检。其通过不保证能生成合格几何。`--strict` 在文件错误时返回 1，在仍需人工复核时返回 2。

## 用户模型

- 复制 `examples/自己的PMX_模板.json` 到工作区。`input.file` 支持相对配方路径，`member` 是包内完整文件名。按实际骨架调整 `NATURAL`、`FINGERS`。该模板产出姿势核对和可编辑工程。要输出零件仍需要做选区与补形。
- 「摆姿」放入正、角色右侧、背、角色左侧图，调整视角与缩放后导出关节点页。按图逐项改腕、肩、膝、踝和被遮挡点。在原项目中载入标记再对照。缺少自动识别环境可手工完成。仅当已有可信的独立 RTMW 环境时才指定 `MFW_RTM`，其下应有 `python_env/Scripts/python.exe` 与 `rtmw_pose.onnx`。
- 「纹样 → 限色薄片」选原图网格自动提色，在所得副本上打开试色台。网页拖动旋转，单击查色。`锁定材质编号` 是按色卡分类时强制的原材质编号，`底色材质编号` 是试色台衣料模式的规则。只换色用「替换已选件」，改归类用原件的「按色卡分类」。`examples/白装六色.csv` 只对演示版本验证过。
- 「验收」导出并回读后，在输出目录打开 `实体检视.html`。用查看短射线区分薄点与锐边，再审查整体路径。浏览页含模型及可能的原图，不能随源码对外分发。

## 常见分流

遇到无效 UV、混合衣片、体表缺面或轴位碰撞，退回单个分件标记和补形。遇到颜色错位先核对同姿势、面顺序、UV、材质和透明度。角色专属参数只能用于来源一致的输入。视频中的演示启动器和本地资料库不属于公开安装包。

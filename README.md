# MMD 手办工坊

把自己的 PMX 导入 Blender，对照参考图摆姿，拆出有厚度的零件，最后回读 STL 和 3MF，检查装配和颜色。也可以只用随骨调整手指、发束和飘带。

**[在 B 站观看四集教程](https://www.bilibili.com/video/BV1Pd2gzBEKQ/) · [下载安装包](https://github.com/STAR-FALL-00/mmd-figure-workshop/releases/latest) · [四支实操视频与分章索引](docs/tutorial.md) · [从第一份配方开始](docs/start.md) · [构建与验证](docs/build.md)**

| 我想做什么 | 应该下载什么 |
| --- | --- |
| 从 PMX 开始，摆姿、做衣壳、纹样、分件和关节 | [手办工坊 1.1.0](https://github.com/STAR-FALL-00/mmd-figure-workshop/releases/download/v1.1.0/mmd_figure_workshop-1.1.0.zip)，已包含随骨和两种离线检视页 |
| 只在已有骨架上摆姿和烘焙刚体 | [独立随骨 1.1.1](https://github.com/STAR-FALL-00/mmd-figure-workshop/releases/download/v1.1.0/pose_spring-1.1.1.zip) |
| 运行机械练习或改写配方 | [工作流与示例](https://github.com/STAR-FALL-00/mmd-figure-workshop/releases/download/v1.1.0/workflows-1.1.0.zip)，解压后从「配方」使用 |
| 让 Codex 按同一流程组织工程、复核文件 | [配套 Skill](https://github.com/STAR-FALL-00/mmd-figure-workshop/releases/download/v1.1.0/mmd-figure-workshop-skill-1.1.0.zip)，可选，独立于两个 Blender ZIP |

## 视频导航

| 分 P | 从这里开始 | 常用片段 |
| --- | --- | --- |
| 01 | [随骨与手势](https://www.bilibili.com/video/BV1Pd2gzBEKQ/?p=1) | [分别摆好两只手](https://www.bilibili.com/video/BV1Pd2gzBEKQ/?p=1&t=85) · [原生刚体试算](https://www.bilibili.com/video/BV1Pd2gzBEKQ/?p=1&t=134) |
| 02 | [PMX 到分件](https://www.bilibili.com/video/BV1Pd2gzBEKQ/?p=2) | [衣片补厚](https://www.bilibili.com/video/BV1Pd2gzBEKQ/?p=2&t=141) · [等比水贴](https://www.bilibili.com/video/BV1Pd2gzBEKQ/?p=2&t=207) · [可动关节](https://www.bilibili.com/video/BV1Pd2gzBEKQ/?p=2&t=272) |
| 03 | [实体检视](https://www.bilibili.com/video/BV1Pd2gzBEKQ/?p=3) | [薄点还是锐边](https://www.bilibili.com/video/BV1Pd2gzBEKQ/?p=3&t=46) · [双膝运动](https://www.bilibili.com/video/BV1Pd2gzBEKQ/?p=3&t=82) |
| 04 | [六色试色台](https://www.bilibili.com/video/BV1Pd2gzBEKQ/?p=4) | [消除衣料杂色](https://www.bilibili.com/video/BV1Pd2gzBEKQ/?p=4&t=34) · [把色卡带回 Blender](https://www.bilibili.com/video/BV1Pd2gzBEKQ/?p=4&t=46) |

## 五分钟练习

1. 完整版用 Windows x64、Blender 5.3 和内置 Python 3.13。实测版本为 Blender 5.3.1。两种扩展选一种即可。到「编辑 → 偏好设置 → 获取扩展」右上角菜单选「从磁盘安装」，直接选上表中的扩展 ZIP。GitHub 自动生成的 Source code 用于开发。
2. 进入三维视图按 **N**，打开「手办工坊 → 配方 → 配方」，指定新工作目录。打开 [D 形销切割](examples/D形销切割.json)，点击「执行配方」。练习用程序生成的底座，不用角色模型。
3. 打开输出目录里的 `实体检视.html`，点「下一步」检查退出方向，拖动看侧面。换成 [铰链](examples/铰链.json) 可以观察带帽轴、活动舌与叉耳的拆装顺序。

![从实际导出的三件 3MF 回读，依次退出带帽轴和活动舌](docs/bench.jpg)

## 带自己的模型进来

- **导入和摆姿**　扫包选中正确的 PMX，保留骨架、形态键、贴图与 UV。把参考按正、角色右、背、角色左排序。核对关节点和遮挡，拟合后单独调整腕部、手指和重心。[随骨使用说明](mmd_figure_workshop/pose_spring/README.md) 包含代理、拖动、求稳和原生刚体回写。
- **衣装和纹样**　分辨原网格与画在贴图里的细节。选取材质或面岛，比较独立内体和外壳、局部合体两种拆法。可生成平顶凸纹、凹刻、等比展开的彩稿与白墨层，或做多色薄片。自动补形只覆盖适合的局部区域。
- **分件和机构**　支持胶接平面、圆销、D 形销、铰链、球窝、支架。骨轴适合提供初值，实际机械轴需要检查转动干涉和插入路径。
- **检视**　导出后按实际文件回读，检查闭合、自交、薄点、颜色和装配。视图里的剖切、运动和换色用于检查，不修改已经导出的实体。
- **试色**　选「纹样 → 限色薄片 → 自动提色并生成色卡」，保持新副本活动，点「打开试色台」。左右共享姿势和 UV，点部位查色，点色块替换。浏览器导出的 CSV 可带回 Blender。自动提色支持 2 至 16 色，实际颜色数取决于输入。下图是七块无贴图测试面归成六色后，修改其中一个色号的实测页面。

![试色台的同步对照和材质规则](docs/dye.jpg)

## 能验证到哪一步

[测试记录](docs/build.md) 区分了几何检查、文件回读和实物验证。默认按 0.4 mm 喷嘴、0.8 mm 薄壁提示值起步。程序不生成 G-code，不指定耗材料槽。通过闭合检查后，还要核对薄点与锐边、实际走线、公差和装配。按骨架摆好姿势也不会自动得到全身可动机构。

本仓库含两份扩展的源码、离线页面模板、配方、色卡、技能和测试。视频里的角色原包、贴图、参考图、专属姿势数据、历史工程和打印件均需自备。视频使用的本机启动器可用上面的标准安装入口替代。用自己的模型生成的试色页、实体检视页及工程可能内含完整几何和贴图，请保存在本地。

## 许可与致谢

代码按 [GPL-3.0-or-later](LICENSE) 发布。第三方依赖及素材各有独立许可，详见[来源和分发边界](NOTICE.md)。

视频使用《绝区零》© miHoYo 的 [蕾米埃尔](https://www.aplaybox.com/details/model/RnQfAOj9GWJ2) 白色款，模型编辑杏子酱Kyouko，以及 [千夏模型包](https://www.aplaybox.com/details/model/ZPzwNRjXq42Z) 中的泡泡，模型制作观海子。感谢[荒芜星谷的 Auto Physics 公开演示](https://www.bilibili.com/video/BV1BuSnzhETv/)提供交互参考。随骨为独立实现。

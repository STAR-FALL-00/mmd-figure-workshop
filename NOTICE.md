# 来源与分发边界

工坊、随骨、配套脚本和页面模板由 STAR-FALL-00 发布，采用 [GPL-3.0-or-later](LICENSE)。仓库里的铰链和色板界面截图来自自建练习。提交问题时请使用可公开的最小例子。不要上传带有第三方数据的工程、角色包、预览 HTML、导出网格或含本机路径的报告。

## 视频素材

- 《绝区零》及对应角色版权归 miHoYo 等原权利人。模型来源为[模之屋「绝区零」](https://www.aplaybox.com/u/352588796/model)。
- [蕾米埃尔](https://www.aplaybox.com/details/model/RnQfAOj9GWJ2) 3.1 白色款，使用 `蕾米埃尔-白.pmx`，模型编辑杏子酱Kyouko。
- [千夏](https://www.aplaybox.com/details/model/ZPzwNRjXq42Z) 包内 `泡泡.pmx`，模型制作观海子。
- 随骨的交互参考了[荒芜星谷公开的 Auto Physics 演示](https://www.bilibili.com/video/BV1BuSnzhETv/)。随骨独立编写，未使用原插件源码或安装包。两个工程的数据格式不同。
- 视频为个人非商业技术演示，使用 Blender 和浏览器实操录制，配有合成旁白。视频、角色、模型、图像、模型衍生文件及声音素材均不在本仓库代码许可内。演示所用两份模型原包均注明禁止二次配布和商业用途。使用者请自行取得原包并阅读各自的最新条款。

## 完整扩展中的依赖

发布 ZIP 保留了 PyPI 上游的原始 wheel 及其中的许可证、版权声明和附带组件说明。代码仓库采用 SHA-256 锁定下载，独立随骨不包含这些 wheel。

| 分发文件 | 许可和来源 |
| --- | --- |
| [lib3mf 2.5.0](https://pypi.org/project/lib3mf/2.5.0/) | BSD-3-Clause，3MF Consortium，[源码](https://github.com/3MFConsortium/lib3mf) |
| [manifold3d 4.0.0](https://pypi.org/project/manifold3d/4.0.0/) | Apache-2.0，Manifold contributors，[源码](https://github.com/elalish/manifold) |
| [Pillow 13.0.0](https://pypi.org/project/pillow/13.0.0/) | MIT-CMU，Pillow contributors，[源码](https://github.com/python-pillow/Pillow) |
| [Shapely 2.2.0](https://pypi.org/project/shapely/2.2.0/) | BSD-3-Clause，Shapely contributors，[源码](https://github.com/shapely/shapely) |

Shapely 的 Windows 包包含单独的 GEOS 3.14.1 动态库。[GEOS 3.14.1 对应源码](https://download.osgeo.org/geos/geos-3.14.1.tar.bz2) 和 [GEOS 项目](https://libgeos.org/) 可公开获取。其许可见 wheel 中的 LICENSE_GEOS，Windows 运行库见 LICENSE_win32。未改写 DLL。可在独立 Python 环境或自行构建的包中替换兼容动态库。各上游许可分别适用。

Blender、系统浏览器及可选的 RTMW 运行时、模型权重均不随扩展分发。

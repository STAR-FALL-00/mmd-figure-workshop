# 构建与验证

## 构建扩展

从源码根目录执行，使用 Python 3.11 以上、Blender 5.3 和 Windows x64。构建程序把源码复制到新目录，下载锁定的四个上游 wheel，逐个检查 SHA-256，再调用 Blender 的扩展验证和打包命令。安装包内的四个依赖均无需首次运行时安装。

```powershell
$blender = (Get-Command blender.exe).Source
python tools/build.py --blender $blender --out dist
```

没有把 Blender 加到 PATH 时，可将 `$blender` 设成可执行文件的绝对路径。构建器检测到同名输出会停止。下次换空的输出目录。已有缓存时可加 `--offline --cache .cache/wheels`。仅构建随骨用 `--pose-only`，无第三方 wheel。依赖版本、原始文件 URL 与哈希见 `wheels.lock.json`。压缩文件的时间戳可能不同，核对具体发布包请用发布页的 SHA256SUMS.txt。

## 实际使用

安装并启用扩展，关闭 Blender 以保存偏好设置。下列测试用干净的后台进程，不自动执行工程里的脚本。`--check` 预检输入和步骤，不执行建模。不要加 `--factory-startup`，它会跳过已启用的扩展。

```powershell
$blender = (Get-Command blender.exe).Source
$out = Join-Path (Get-Location) 'my-work'
& $blender -b --offline-mode --disable-autoexec --python-exit-code 1 -P tools/run_job.py -- examples/D形销切割.json --check
& $blender -b --offline-mode --disable-autoexec --python-exit-code 1 -P tools/run_job.py -- examples/D形销切割.json --out $out
python skill/mmd-figure-workshop/scripts/audit.py $out --json
```

`audit.py` 核对已有报告和实际文件。返回 0 表示文件一致，1 表示有错误，`--strict` 还会在存在需复核项时返回 2。该脚本不重新计算几何，修改实体后请重新读入、测量和导出。

```powershell
& $blender -b --offline-mode --disable-autoexec --python-exit-code 1 -P tests/pose_spring.py
& $blender -b --offline-mode --disable-autoexec --python-exit-code 1 -P tests/colors.py -- $out
```

第一项可用任一扩展。第二项需要完整版。开发者同时安装并启用两种扩展后，可在一次性偏好环境中运行 `tests/both_extensions.py`，检查启停顺序和事件钩子。

## 发布版实测

运行环境为 Windows x64、Blender 5.3.1，浏览页用 Edge。独立版清单最低版本为 4.3，其余平台和版本待验证。

| 输入 | 核验结果 |
| --- | --- |
| 新建三节飘带 | 原生刚体试算 14 帧，3 根动态骨，回写副本，源网格顶点未改。两种扩展启停顺序的 14 个状态已复核 |
| 六个无角色机械练习 | 14 件，14 个 STL 和 6 个 3MF。两种格式的退出步数相符。分体球窝中两件触发薄点或锐边提示 |
| 七块无贴图测试面 | 2、6、7 色三种离线试色页均可加载。移动副本后拒绝错位导出 |
| 蕾米白装，自备原包和专用校准 | 56,709 面，衣料分类改变 7,783 面。在网页换色，导出 CSV 并重新按原包分类，逐面色号摘要与演示一致。发带硬边输出回读成功，薄点和锐边仍需核对 |
| 千夏包中的泡泡 | 五件，STL 和 3MF 各有四步拆装回读。三件仍有薄点或锐边提示 |

角色验证使用的原包、工程及输出不随代码分发。这些检查都在数字模型上进行，不覆盖切片路径、材料收缩、承重、关节阻尼、纸样贴合或实物装配。

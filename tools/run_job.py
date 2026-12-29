# SPDX-License-Identifier: GPL-3.0-or-later
"""Run a reviewed local recipe in Blender, with the public workshop installed and enabled."""
import argparse
import sys
from pathlib import Path
import bpy

if not bpy.app.background:
    raise RuntimeError("此入口只能在 Blender 后台运行。交互操作请用侧栏。")
cli = argparse.ArgumentParser(description=__doc__)
cli.add_argument('recipe', type=Path)
cli.add_argument('--check', action='store_true', help="仅检查输入及配方字段")
cli.add_argument('--out', type=Path)
args = cli.parse_args(sys.argv[sys.argv.index('--') + 1:])
if not args.check and not args.out:
    cli.error("请用 --out 指定输出目录")
if not hasattr(bpy.types.Scene, "mfw"):
    cli.error("先安装并启用完整的 MMD 手办工坊扩展")
module = next((name for name in bpy.context.preferences.addons.keys() if name.endswith('.mmd_figure_workshop')), None)
if not module:
    cli.error("找不到启用的扩展")
from importlib import import_module
workflow = import_module(module+'.workflow')
studio = import_module(module+'.studio')
path = args.recipe.expanduser().resolve(strict=True)
plan = workflow.plan(path)
print('MFW_PLAN',plan.get('title',path.name),[x['action'] for x in plan['steps']],flush=True)
if not args.check:
    target = args.out.expanduser().resolve()
    target.mkdir(parents=True,exist_ok=True)
    report = workflow.execute(path,target)
    if not report['ok']:
        raise RuntimeError("运行报告未通过")
    print('MFW_OUTPUT', studio.project(), flush=True)

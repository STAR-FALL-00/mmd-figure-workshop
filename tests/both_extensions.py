# SPDX-License-Identifier: GPL-3.0-or-later
"""Enable and disable both entry points in either order and count hooks each time."""
from pathlib import Path
import os,sys,bpy,addon_utils,json

primary='bl_ext.user_default.mmd_figure_workshop'
secondary='bl_ext.user_default.pose_spring'
log=[]
def probe(*active):
    x=getattr(bpy,'_mfw_spring_shared',None)
    actual=x['owners'] if x else set()
    print('ACTIVE',sorted(actual),flush=True)
    expected={v if v==secondary else v+'.pose_spring' for v in active}
    assert actual==expected
    assert hasattr(bpy.types.Scene,'mfw')==(primary in active)
    assert hasattr(bpy.types.PoseBone,'spring_proxy')==bool(expected)
    assert hasattr(bpy.types,'PS_PT_main')==bool(expected)
    h=[]
    for key in ['frame_change_pre','frame_change_post','load_pre','undo_pre','redo_pre']:
        hooks=[a for a in getattr(bpy.app.handlers,key) if str(getattr(a,'__module__','')).endswith('pose_spring.runtime')]
        h.append(len(hooks))
    assert h==[int(bool(expected))]*5,h
    if primary in active:
        from bl_ext.user_default.mmd_figure_workshop import pose
        assert pose.spring().runtime is x['runtime']
    log.append(dict(active=sorted(expected),runtime=x['module'].__name__ if x else '',hooks=h))
def disable(name):addon_utils.disable(name,default_set=False)
def enable(name):assert addon_utils.enable(name,default_set=False) is not None
probe(primary,secondary)
disable(secondary);probe(primary);disable(primary);probe()
for a,b in [(primary,secondary),(secondary,primary)]:
    enable(a);probe(a);enable(b);probe(a,b)
    arm=bpy.ops.object.armature_add()
    assert arm=={'FINISHED'}
    rig=bpy.context.object
    q=rig.pose.bones[0].spring_proxy
    q.enabled=True
    assert q.enabled
    assert bpy.ops.pose_spring.watch()=={'FINISHED'}
    disable(a);probe(b)
    assert rig.pose.bones[0].spring_proxy.enabled
    enable(a);probe(a,b);disable(a);disable(b);probe()
enable(primary);enable(secondary);probe(primary,secondary)

print('PASS both orders',len(log))

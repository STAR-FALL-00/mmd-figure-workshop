# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender background smoke test with three bones and a tiny strip, no character input."""
import bpy
from importlib import import_module
from mathutils import Vector

c = bpy.context
module = next((k for k in c.preferences.addons.keys() if k.endswith('.pose_spring')), None)
if module is None:
    module = next(k for k in c.preferences.addons.keys() if k.endswith('.mmd_figure_workshop')) + '.pose_spring'
setup = import_module(module+'.setup')
native = import_module(module+'.native')
assert hasattr(bpy.types.PoseBone, 'spring_proxy')
bpy.ops.object.armature_add(enter_editmode=True)
arm = c.object
bones = arm.data.edit_bones
anchor = bones[0]
anchor.head=(0,0,0.12)
anchor.tail=(0,0,0.10)
anchor.name='Fixed'
for i in range(3):
    part = bones.new('Ribbon'+str(i))
    part.head = anchor.tail
    part.tail = part.head+Vector((.027,0.,-.012))
    part.parent = anchor
    part.use_connect=True
    anchor = part
bpy.ops.object.mode_set(mode='OBJECT')
mesh = bpy.data.meshes.new('Strip')
points=[(i*.027,side*.004,.10-i*.012) for i in range(4) for side in (-1,1)]
mesh.from_pydata(points,[],[(j,j+1,j+3,j+2) for j in (0,2,4)])
mesh.update()
obj = bpy.data.objects.new('Strip',mesh)
c.collection.objects.link(obj)
obj.modifiers.new('Bend','ARMATURE').object=arm
obj.parent = arm
for i in range(3):
    obj.vertex_groups.new(name='Ribbon'+str(i)).add([2*i,2*i+1]+([6,7] if i==2 else []),1.,'REPLACE')
c.view_layer.objects.active=arm
bpy.ops.object.mode_set(mode='POSE')
slot=setup.slot_for(arm,'TAPE')
for i in range(3):
    setup.assign(arm.pose.bones['Ribbon'+str(i)],slot)
setup.capture(arm, list(arm.pose.bones)[1:])
source=c.scene
before=[tuple(v.co) for v in obj.data.vertices]
specs=native.create(selected=False,frames=14)
assert c.scene!=source
result=native.bake(all_frames=True)
assert c.scene==source and result['rig']!=arm.name and result['copy']!=obj.name
assert result['frames']==14 and result['bones']==3 and result['max_body_mm']>0
assert [tuple(v.co) for v in obj.data.vertices]==before
print('MFW_SPRING_OK',result)

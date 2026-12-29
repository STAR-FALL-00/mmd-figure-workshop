# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise UV-free and variable colour-count paths in a clean Blender, without a character file."""
import bpy
from pathlib import Path
import sys
from importlib import import_module
import numpy as np

prefix=next(k for k in bpy.context.preferences.addons.keys() if k.endswith('.mmd_figure_workshop'))
studio=import_module(prefix+'.studio')
projects=import_module(prefix+'.projects')
dye=import_module(prefix+'.dye')
paint=import_module(prefix+'.paint')
out=Path(sys.argv[sys.argv.index('--')+1]).resolve()
out.mkdir(parents=True,exist_ok=True)
studio.cfg().output=str(out)
projects.blank("Colour tool")
mats=[studio.material(str(i), v) for i,v in enumerate(['#FF956E','#E4CCFE','#85C4FF','#79E1CD','#FFE29C','#CE5F78','#5493AB'])]
v=[];f=[];ids=[]
for j in range(7):
    k=len(v)
    x=(j-3)*9
    v.extend([(x-4,0,-11),(x+4,0,-11),(x+4,0,9-abs(j-3)),(x-4,0,9-abs(j-3)),(x,-2,0)])
    for i in range(4):
        f.append([k+i,k+(i+1)%4,k+4])
        ids.append(j)
model=studio.mesh_object('Strips','SOURCE',v=np.array(v),f=np.array(f),ids=np.array(ids),mats=mats)
for n in (2,6,7):
    studio.show(model,True)
    studio.select(model)
    studio.cfg().colors=n
    assert bpy.ops.mfw.run(task="LIMIT",arg="AUTO")=={'FINISHED'}
    assert bpy.ops.mfw.run(task="DYE")=={'FINISHED'}
    copy=bpy.context.active_object
    file=Path(studio.cfg().last)
    assert len(copy.material_slots)==n
    assert file.is_file() and '/*PAYLOAD*/' not in file.read_text('utf8')
    print('MFW_DYE_OK',n,file)
copy.location.x+=1
try:
    dye.export(copy)
except ValueError as e:
    assert "拓扑" in str(e)
else:
    raise AssertionError('Out-of-register view should not be exported')

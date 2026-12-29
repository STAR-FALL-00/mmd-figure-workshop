# SPDX-License-Identifier: GPL-3.0-or-later
"""Make an offline, model-specific preview. Never distribute the generated HTML without rights."""
from pathlib import Path
import base64
import io
import json
import numpy as np
from PIL import Image
from . import core, solid, paint


def encode(b):
    return base64.b64encode(b).decode("ascii")


def maps(src, visible):
    """A WebGL array uses the same dimensions for every layer. Preserve normalized UVs."""
    index, layers, slots = {}, [], []
    for number in visible:
        mat = src['mats'][number] if number < len(src['mats']) else None
        img = paint.image_of(mat) if src['uv'] is not None else None
        key = ('map', img.as_pointer()) if img else ('solid', core.hexcolor(paint.color_slot(mat)))
        if key not in index:
            index[key] = len(layers)
            layers.append((mat, img))
        slots.append(index[key])
    if len(layers) > 256:
        raise ValueError("单个预览最多 256 张贴图或纯色，先选取局部再限色")
    side = 1024 if len(layers) <= 16 else 512 if len(layers) <= 64 else 256
    if all(not image for _, image in layers):
        side = 4
    urls = []
    for mat, image in layers:
        if image:
            im = Image.fromarray(paint.bitmap(mat)).convert("RGB").resize((side, side), Image.Resampling.LANCZOS)
        else:
            im = Image.new("RGB", (side, side), core.hexcolor(paint.color_slot(mat)))
        with io.BytesIO() as buf:
            im.save(buf, "WEBP", quality=94, method=3)
            urls.append("data:image/webp;base64," + encode(buf.getvalue()))
    return slots, urls


def pack(src, labels, codes, names, applied, rules, preset=()):
    ids = np.asarray(labels, dtype=np.int32)
    v, f, mids = src["v"], src["f"], src["ids"]
    if not (1 <= len(codes) <= 32 and len(codes) == len(applied) == len(names) and
            len(set(codes)) == len(codes) and len(ids) == len(f) and 0 <= ids.min() <= ids.max() < len(codes)):
        raise ValueError("限色副本的材质槽发生改变，请重新生成")
    if not 1 <= len(f) <= 2000000:
        raise ValueError("单个试色页需 1 至 200 万个三角面，请选局部试色")
    used, inv = np.unique(mids, return_inverse=True)
    inv = inv.reshape(-1)
    if len(used) > 65535:
        raise ValueError("材质数量过多")
    tex, urls = maps(src, used)
    known = {}
    for code, pattern in rules:
        if code in codes:
            for k in core.ranges(pattern, len(src["mats"])):
                known[k] = codes.index(code)
    preferred = {}
    for code, pattern in preset:
        if code not in codes:
            raise ValueError("底色材质编号所在行的颜色已被去重，请检查色卡")
        for k in core.ranges(pattern, len(src["mats"])):
            if k in preferred:
                raise ValueError("同一材质指定了多种底色，请检查色卡")
            preferred[k] = codes.index(code)
    area = solid.area(v, f)
    if not np.isfinite(area).all() or area.sum() <= 0:
        raise ValueError("模型面积无效")
    weights = np.bincount(inv * len(codes) + ids, area, minlength=len(used)*len(codes)).reshape(-1,len(codes))
    count = np.bincount(inv * len(codes) + ids, minlength=len(used)*len(codes)).reshape(-1,len(codes))
    groups = []
    for i, mid in enumerate(used):
        mat = src['mats'][mid] if mid < len(src['mats']) else None
        groups.append(dict(id=int(mid),label=mat.name if mat else "默认材质",lock=known.get(int(mid),-1),
                           dominant=int(preferred.get(int(mid), known.get(int(mid), weights[i].argmax()))),count=count[i].tolist(),area=weights[i].tolist()))
    low, high = v[f.reshape(-1)].min(axis=0), v[f.reshape(-1)].max(axis=0)
    extent = max(float(np.max(high-low)), 1.e-9)
    pos = (v-(low+high)*.5)/extent
    normals = np.asarray(src['vn'],dtype=float)
    normals = normals/np.maximum(np.linalg.norm(normals,axis=1)[:,None],1.e-10)
    if not np.isfinite(pos).all() or not np.isfinite(normals).all() or (src["uv"] is not None and not np.isfinite(src["uv"]).all()):
        raise ValueError("位置、法线或 UV 不可用")
    # Slot and material remain per-corner data. No material IDs are inferred from pixel colours.
    records = np.zeros(f.size,dtype=[('p','<f4',3),('n','i1',3),('slot','u1'),('uv','<f4',2),('map','<u2'),('group','<u2')])
    records['p']=pos[f.reshape(-1)]
    records['n']=np.rint(np.clip(normals[f.reshape(-1)],-1.,1.)*127).astype('i1')
    records['slot']=np.repeat(ids,3)
    if src['uv'] is not None:
        records['uv']=src['uv'].reshape(-1,2)
    records['map']=np.repeat(np.asarray(tex)[inv],3)
    records['group']=np.repeat(inv,3)
    unique, indices=np.unique(records,return_inverse=True)
    indices=indices.reshape(-1).astype("<u2" if len(unique)<=65536 else "<u4")
    assert unique.itemsize==28 and np.array_equal(unique[indices],records)
    return dict(points=encode(unique.tobytes()),indices=encode(indices.tobytes()),index=indices.itemsize,
                faces=len(f),extent=((high-low)/extent).tolist(),textures=urls,groups=groups,
                codes=codes,names=names,applied=applied)


def export(obj):
    import bpy
    from . import studio as s

    if not obj.get('mfw_base_codes') or not obj.get('mfw_from'):
        raise ValueError("请先生成限色副本，并将副本设为活动对象")
    origin=bpy.context.scene.objects.get(obj['mfw_from'])
    if not origin or origin==obj:
        raise ValueError("找不到同场景的原件，重新从贴图网格限色")
    s.require_active(origin)
    src=s.meshdata(origin,normals=True)
    reduced=s.meshdata(obj)
    if (not np.array_equal(src['f'],reduced['f']) or src['v'].shape!=reduced['v'].shape or
        not np.allclose(src['v'],reduced['v'],atol=0.002,rtol=1.e-6) or
        (src['uv'] is None)!=(reduced['uv'] is None) or
        (src['uv'] is not None and not np.allclose(src['uv'],reduced['uv'],atol=1.e-6,rtol=0))):
        raise ValueError("原件与副本的姿势、拓扑或 UV 已变化，重新限色后再对照")
    codes=obj["mfw_base_codes"].split(",")
    names=json.loads(obj.get("mfw_dye_names","[]")) or ["颜色 %02d"%(i+1) for i in range(len(codes))]
    applied=[core.hexcolor(paint.color_slot(m)) for m in reduced["mats"]]
    data=pack(src,reduced['ids'],codes,names,applied,json.loads(obj.get("mfw_dye_rules","[]")),
              json.loads(obj.get("mfw_dye_preset","[]")))
    # All model-dependent text is inert JSON. Never embed an input path or evaluate model metadata.
    payload=json.dumps(data,ensure_ascii=True,separators=(',',':'),allow_nan=False).replace("<","\\u003c").replace(">","\\u003e").replace("&","\\u0026")
    path=Path(__file__)
    html=path.with_name('dye.html').read_text(encoding='utf8').replace('/*JS*/',path.with_name('dye.js').read_text(encoding='utf8'))
    dst=s.step('07 试色台')/'试色台.html'
    core.write(dst,html.replace('/*PAYLOAD*/',payload))
    s.record("试色台",f"{len(codes)} 色 · {data['faces']:,} 面 · 页面包含模型和贴图，请勿外传",[dst])
    return dst

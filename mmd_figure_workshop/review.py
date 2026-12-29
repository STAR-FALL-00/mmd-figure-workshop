# SPDX-License-Identifier: GPL-3.0-or-later
"""Repeatable Workbench inspection of the actual evaluated meshes, four matched cameras."""

from pathlib import Path
from contextlib import contextmanager
from PIL import Image, ImageFont, ImageDraw
import os, io, base64, bpy, numpy as np
from . import reference as rf, studio as s
from .core import VIEWS, LABELS, safe_name, save, digest, folder, encode


def font(size, b=False):
    for loc in ("msyhbd.ttc" if b else "msyh.ttc", "simhei.ttf", "simsun.ttc", "NotoSansCJK-Regular.ttc"):
        f = Path(os.getenv("WINDIR", "C:/Windows")) / "Fonts" / loc
        if f.exists():
            return ImageFont.truetype(str(f), size)
    return ImageFont.load_default(size=size)


def label(im, x, y, t, z=20, c="#ECF1FB", b=False, anchor="lt", lim=None):
    dr = ImageDraw.Draw(im)
    face = font(z, b)
    if lim:
        while len(t) > 1 and dr.textlength(t, font=face) > lim:
            t = t[:-2] + "…"
    dr.text((x, y), t, font=face, fill=c, anchor=anchor)


def tile(im, pic, rect):
    x, y, w, h = rect
    pic = pic.convert("RGBA")
    z = min(w / pic.width, h / pic.height)
    img = pic.resize((max(1, int(z * pic.width)), max(1, int(z * pic.height))), Image.Resampling.LANCZOS)
    im.paste(img, (x + (w - img.width) // 2, y + (h - img.height) // 2), img)


def board(thumbs, title, credit, path, heading="原贴图", note="Blender  ·  同一模型，四台相机"):
    w = 560
    h = 1062
    gap = 14
    margin = 46
    out = Image.new("RGB", (margin * 2 + w * len(thumbs) + gap * (len(thumbs) - 1), h + 212), "#101721")
    g = ImageDraw.Draw(out)
    label(out, margin, 36, heading, 32, "#85D5CE", True)
    label(out, margin, 85, title, 32, "#F2F5FA", True, lim=out.width - 600)
    label(out, out.width - margin, 87, note, 23, "#B3C4D6", False, "rt")
    for j, (text, im) in enumerate(thumbs):
        x = margin + j * (w + gap)
        y = 143
        g.rounded_rectangle((x, y, x + w - 1, y + h), 16, "#212C3C")
        g.rounded_rectangle((x + 20, y + 17, x + 61, y + 52), 8, "#35475C")
        label(out, x + 40, y + 34, f"{j + 1:02}", 18, "#A6F0E0", True, "mm")
        label(out, x + 78, y + 34, text, 22, "#DFE9F4", False, "lm")
        tile(out, im, (x + 6, y + 65, w - 12, h - 80))
    label(out, margin, h + 168, credit, 20, "#A9BCCE", lim=out.width - 2 * margin)
    out.save(path, quality=95, subsampling=0)
    return path


def uri(im):
    b = io.BytesIO()
    im.save(b, format="PNG", compress_level=4)
    return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode("ascii")


@contextmanager
def stage(objects):
    """Use temporary scene/link only the requested subjects. Do not alter existing render settings."""
    objects = list(dict.fromkeys(objects))
    if not objects:
        raise ValueError("没有可见的网格")
    if not (w := s.C.window):
        raise RuntimeError("需要 Blender 可用场景")
    original = s.C.scene
    pf = bpy.data.scenes.new("工坊 · 离屏检视")
    pf.unit_settings.system = "METRIC"
    pf.unit_settings.scale_length = s.mm() / 1000.0
    pf.view_settings.view_transform = "Standard"
    for o in objects:
        pf.collection.objects.link(o)
    cams = rf.cameras()
    for c in cams.values():
        pf.collection.objects.link(c)
    hidden = [o for o in objects if o.hide_render]
    try:
        for o in hidden:
            o.hide_render = False
        pf.world = original.world
        pf.render.engine = "BLENDER_WORKBENCH"
        pf.display.render_aa = "16"
        pf.render.film_transparent = True
        pf.render.resolution_percentage = 100
        pf.render.image_settings.file_format = "PNG"
        pf.render.image_settings.color_mode = "RGBA"
        pf.render.image_settings.color_depth = "8"
        pf.render.image_settings.compression = 25
        pf.render.use_file_extension = True
        pf.render.fps = original.render.fps
        pf.frame_set(original.frame_current)
        yield pf
    finally:
        if s.C.scene != original:
            w.scene = original
        for o in hidden:
            o.hide_render = True
        bpy.data.scenes.remove(pf, do_unlink=True)


def frame(pf, path, cam, mode="TEXTURE", z=100, aa="16"):
    pf.camera = cam
    pf.render.resolution_x, pf.render.resolution_y = cam["mfw_resolution"]
    pf.render.resolution_percentage = int(z)
    pf.display.render_aa = aa
    sh = pf.display.shading
    sh.color_type = mode
    sh.light = "STUDIO"
    sh.studio_light = "paint.sl" if mode == "TEXTURE" else "outdoor.sl"
    sh.single_color = (0.86, 0.81, 0.75)
    sh.show_shadows = False
    sh.show_object_outline = False
    sh.show_specular_highlight = False
    sh.show_cavity = True
    sh.cavity_type = "WORLD" if mode == "TEXTURE" else "BOTH"
    sh.curvature_ridge_factor = 0.52
    sh.curvature_valley_factor = 0.69
    sh.cavity_ridge_factor = 0.22
    sh.cavity_valley_factor = 0.48 if mode == "TEXTURE" else 0.76
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    pf.render.filepath = str(path)
    ok = bpy.ops.render.render(write_still=True, scene=pf.name)
    if "FINISHED" not in ok:
        raise RuntimeError("渲染取消")
    with Image.open(path) as im:
        pic = im.convert("RGBA")
    if not pic.getbbox():
        raise ValueError("相机内没有可见物体")
    return pic


def capture(objects=None, where=None, reset=False, modes=("TEXTURE", "SINGLE"), z=None):
    cf = s.cfg()
    s.object_mode()
    objects = objects or s.visible_meshes() or [s.model()]
    s.C.view_layer.update()
    cm = rf.cameras()
    if reset or len(cm) != 4:
        cm = rf.mount(objects=objects)
    dest = Path(where) if where else s.step("03 四视核对")
    dest.mkdir(parents=True, exist_ok=True)
    title = cf.title
    credit = "  ·  ".join([v for v in (cf.credit, cf.designer) if v])
    bundle = dict(title=title, credit=credit, modes=[], views={})
    meta = dict(source=cf.source_sha, mm=s.mm(), objects=[o.name for o in objects], camera={}, files={})
    labels = dict(TEXTURE="原贴图", SINGLE="白模", MATERIAL="分件色", OBJECT="对象色", VERTEX="顶点色")
    for k, label in zip(VIEWS, LABELS):
        im = rf.ref_image(cm[k])
        w, h = cm[k]["mfw_resolution"]
        bundle["views"][k] = {"label": label, "w": w, "h": h, "ref": rf.uri(im, 94) if im else ""}
        meta["camera"][k] = {"P": rf.matrix(cm[k]), "w": w, "h": h}
    with stage(objects) as sc:
        for m in modes:
            bundle["modes"].append([m, labels[m]])
            group = []
            for j, k in enumerate(VIEWS):
                p = dest / (f"{j + 1:02d}_{LABELS[j]}_" + labels[m] + ".png")
                pic = frame(sc, p, cm[k], m, z or cf.resolution)
                group.append((LABELS[j], pic))
                bundle["views"][k][m] = uri(pic)
                meta["files"][p.name] = dict(pixels=pic.size, sha256=digest(p))
                box = pic.getbbox()
                edge = min(box[0], box[1], pic.width - box[2], pic.height - box[3])
                meta["files"][p.name]["margin_px"] = edge
            board(group, title, credit, dest / (labels[m] + "四视.jpg"), labels[m] + "    /    四视比对")
    out = rf.html(dest / "四视检视.html", bundle, "wipe.html")
    save(dest / "渲染与相机.json", meta)
    s.record("四视", f"{len(modes) * 4} 张视图 · 拖动分界线比对", [out])
    return out

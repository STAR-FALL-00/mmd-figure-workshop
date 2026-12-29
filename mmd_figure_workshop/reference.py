# SPDX-License-Identifier: GPL-3.0-or-later
"""Multi-view cameras, 2D landmarks, triangulation and an offline interactive comparison."""

from pathlib import Path
import numpy as np
from mathutils import Matrix, Vector
from PIL import Image
import base64, bpy, io, json
from . import studio as s, pose
from .core import VIEWS, LABELS, axes, valid, bound, norm, write, read_json, save, digest, encode


def cameras():
    return {o.get("mfw_view"): o for o in s.members("CAMERA") if o.type == "CAMERA"}


def refs():
    return {k: s.path(t) for k in VIEWS if (t := getattr(s.cfg(), k.lower()))}


def connect(cam, path):
    data = cam.data
    old = list(data.background_images)
    for q in old:
        data.background_images.remove(q)
    if not path:
        data.show_background_images = False
        return (900, 1550)
    im = bpy.data.images.load(str(path), check_existing=True)
    if not im.size[0] or not im.size[1]:
        raise ValueError("无效的参考图 " + str(path))
    if not im.packed_file:
        im.pack()
    data.show_background_images = True
    bg = data.background_images.new()
    bg.image = im
    bg.frame_method = "FIT"
    bg.display_depth = "FRONT"
    bg.alpha = s.cfg().alpha
    return tuple(im.size)


def mount(calibration=None, objects=None, fit_height=False):
    s.object_mode()
    cams = cameras()
    items = objects if objects is not None else [s.model()]
    low, high = s.box(items)
    center = (low + high) / 2
    extent = high - low
    rf = refs()
    for i, k in enumerate(VIEWS):
        cam = cams.get(k)
        if not cam:
            label = "比对 %d · %s" % (i + 1, LABELS[i])
            cam = s.add(bpy.data.objects.new(label, bpy.data.cameras.new(label)), "CAMERA", "12 四视比对", view=k)
        cam.hide_set(True)
        data = cam.data
        w, h = connect(cam, rf.get(k))
        cam["mfw_resolution"] = [int(w), int(h)]
        data.display_size = 0.05
        data.clip_end = max(500.0, float(norm(extent)) * 40 / s.mm())
        data.clip_start = 0.001
        data.sensor_fit = "VERTICAL"
        data.sensor_height = 36.0
        data.passepartout_alpha = 0.9
        ratio = float(s.cfg().model_mm) / 10.0
        mat = np.eye(4)
        if calibration and k in rf:
            # Exact crop and projection of the local marked screenshots.
            spec = calibration
            R = valid(np.asarray(spec["R"][i], float)).copy()
            R[1] *= -1
            d = ratio / float(spec["inv"])
            x, y = spec["offset"][i]
            data.type = "PERSP"
            data.lens = 36.0 * float(spec["scale"][i]) * d / (h * ratio)
            data.shift_x = (w * 0.5 - x) / h
            data.shift_y = (y - h * 0.5) / h
            mat[:3, :3] = R.T
            mat[:3, 3] = (np.array([0, 0, 104.0]) * ratio + R[2] * d) / s.mm()
        else:
            R = axes(k)
            mat[:3, :3] = R.T
            mat[:3, 3] = (center + R[2] * max(100.0, max(extent) * 3)) / s.mm()
            width = abs(np.dot(extent, R[0]))
            pack = 1.035 * extent[2] if (fit_height and k in rf) else max(extent[2], width * h / w) * 1.08
            data.type = "ORTHO"
            data.ortho_scale = max(0.01, pack / s.mm())
            data.shift_x = data.shift_y = 0.0
        cam.matrix_world = Matrix(mat.tolist())
        cam["mfw_camera0"] = [float(data.ortho_scale), float(data.shift_x), float(data.shift_y), float(data.lens)]
    s.C.view_layer.update()
    set_view(s.cfg().view)
    return cameras()


def set_view(k, focus=True):
    cam = cameras().get(k)
    if not cam:
        raise ValueError("请先建立相机")
    # Blender 5 suppresses the entire image overlay when the active camera is hidden.
    # Hide camera wireframes via show_extras, keep the data object visible in the view layer.
    for other in cameras().values():
        other.hide_set(other != cam)
    s.cfg().view = k
    sc = s.C.scene
    sc.camera = cam
    sc.render.resolution_x, sc.render.resolution_y = cam["mfw_resolution"]
    sc.render.pixel_aspect_x = sc.render.pixel_aspect_y = 1.0
    if focus and s.C.screen:
        for area in s.C.screen.areas:
            if area.type != "VIEW_3D":
                continue
            sp = area.spaces.active
            sp.camera = cam
            sp.region_3d.view_perspective = "CAMERA"
            sp.region_3d.view_camera_zoom = 23.5
            sp.region_3d.view_camera_offset = (0.078 if sp.show_region_ui else 0.0, 0.0)
            sp.overlay.show_overlays = True
            sp.overlay.show_bones = False
            sp.overlay.show_extras = False
            sp.overlay.show_floor = False
            sp.overlay.show_axis_x = False
            sp.overlay.show_axis_y = False
            sp.overlay.show_cursor = False
            sp.overlay.show_outline_selected = False
            area.tag_redraw()
    return cam


def adjust(k, alpha, zoom, offset):
    cam = set_view(k)
    orig = cam["mfw_camera0"]
    d = cam.data
    if d.type == "ORTHO":
        d.ortho_scale = orig[0] / zoom
    else:
        d.lens = orig[3] * zoom
    d.shift_x = orig[1] - offset[0]
    d.shift_y = orig[2] + offset[1]
    for bg in d.background_images:
        bg.alpha = alpha
    s.C.view_layer.update()
    return cam


def matrix(cam, arm=None):
    """Exact arm-local millimetres to full-resolution top-left-origin pixels."""
    w, h = cam["mfw_resolution"]
    deps = s.C.evaluated_depsgraph_get()
    mat = cam.calc_matrix_camera(deps, x=w, y=h, scale_x=1, scale_y=1)
    A = np.array(mat @ cam.matrix_world.inverted(), float)
    if arm is not None:
        A = A @ np.asarray(arm.matrix_world)
    A[:, :3] /= s.mm()
    return np.array([[w / 2, 0, 0, w / 2], [0, -h / 2, 0, h / 2], [0, 0, 0, 1.0]]) @ A


def project(P, v):
    q = np.asarray(v, float) @ P[:, :3].T + P[:, 3]
    return q[..., :2] / np.maximum(1.0e-12, q[..., 2:])


def ref_image(cam):
    bg = next(iter(cam.data.background_images), None)
    if bg and bg.image:
        im = bg.image
        if im.packed_file:
            with Image.open(io.BytesIO(im.packed_file.data)) as img:
                return img.convert("RGB")
        if im.filepath:
            with Image.open(s.path(im.filepath)) as img:
                return img.convert("RGB")
    return None


def landmark_data():
    a = s.rig()
    points = pose.point_set(a)
    b = cameras()
    if not b:
        mount(fit_height=True)
        b = cameras()
    cams = {}
    for k, cam in b.items():
        p = matrix(cam, a)
        cams[k] = dict(
            w=cam["mfw_resolution"][0],
            h=cam["mfw_resolution"][1],
            P=p,
            initial={j: project(p, v).round(2) for j, v in points.items()},
        )
    return dict(
        schema="mfw.landmarks/1",
        source=s.cfg().source_sha,
        title=s.cfg().title,
        views=cams,
        labels=dict(zip(pose.JOINTS, pose.CN)),
        links=pose.LINKS,
        points=points,
        marked={},
    )


def editor(dest):
    bundle = landmark_data()
    refs = {}
    for k, cam in cameras().items():
        im = ref_image(cam)
        if im:
            refs[k] = uri(im, 94)
    if not refs:
        raise ValueError("请添加一张或多张参考图再建立相机")
    bundle["images"] = refs
    return html(dest, bundle, "markers.html")


def uri(pic, q=88):
    b = io.BytesIO()
    pic.convert("RGB").save(b, "JPEG", quality=q, subsampling=0)
    return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode("ascii")


def html(dest, bundle, name):
    p = Path(__file__).with_name(name)
    data = (
        json.dumps(
            bundle,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
            default=lambda q: q.tolist() if hasattr(q, "tolist") else str(q),
        )
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
    )
    return write(dest, p.read_text("utf8").replace("/*MFW_DATA*/", data))


def solve(q, prior):
    # Linear least squares of all available rays with an exact null-space prior on single views.
    mats = {k: valid(np.asarray(c["P"], float)).reshape(3, 4) for k, c in q["views"].items() if k in VIEWS}
    targets = {}
    details = {}
    for key, v0 in prior.items():
        aa = []
        rhs = []
        for k, P in mats.items():
            xy = q["marked"].get(k, {}).get(key)
            if xy is None:
                continue
            q0 = valid(np.asarray(xy, float)).reshape(2)
            A = P[:2] - q0[:, None] * P[2:3]
            A = A / np.maximum(norm(A[:, :3])[:, None], 1.0e-12)
            aa.extend(A[:, :3])
            rhs.extend(-A[:, 3])
        if not aa:
            continue
        A = np.array(aa)
        rhs = np.array(rhs)
        target = v0 + np.linalg.lstsq(A, rhs - A @ v0, rcond=0.15)[0]
        if not np.isfinite(target).all() or norm(target - v0) > 10000:
            raise ValueError("标记位置异常 " + key)
        targets[key] = target
        details[key] = dict(
            views=len(aa) // 2,
            axis_rank=int(np.linalg.matrix_rank(A, tol=0.15)),
            ray_rms_mm=float(np.mean((A @ target - rhs) ** 2) ** 0.5),
        )
    return targets, details


def pixel_score(q, points):
    out = {}
    for key, vals in q["marked"].items():
        if key not in q["views"] or key not in VIEWS:
            continue
        P = np.array(q["views"][key]["P"])
        for b, xy in vals.items():
            if b in points:
                out[key + "/" + b] = float(norm(np.asarray(xy) - project(P, points[b])))
    if not out:
        raise ValueError("找不到与骨架相符的标记点")
    return dict(n=len(out), rms_px=float(np.mean(np.array(list(out.values())) ** 2) ** 0.5), errors_px=out)


def fit(q, blend=0.92, store=True):
    if isinstance(q, (str, Path)):
        q = read_json(q)
    if q.get("schema") != "mfw.landmarks/1" or q["source"] != s.cfg().source_sha:
        raise ValueError("请用当前模型生成标记页")
    if q.get("engine") and not q.get("reviewed"):
        raise ValueError("请在审核页检查候选并下载正式标记")
    v0 = pose.point_set()
    t, rec = solve(q, v0)
    before = pixel_score(q, v0)
    if store:
        d = s.step("03 姿势拟合")
        pose.export_pose(d / "拟合前.json")
    raw = pose.apply_points(t, blend)
    after = pixel_score(q, pose.point_set())
    r = {
        "before": before,
        "after": after,
        "samples": rec,
        "fit": raw,
        "points": t,
        "improved": after["rms_px"] < before["rms_px"],
    }
    if store:
        save(d / "标记.json", {k: v for k, v in q.items() if k != "images"})
        save(d / "拟合误差.json", r)
        pose.export_pose(d / "拟合后.json")
        s.record(
            "姿势拟合", "重投影 RMS %.2f → %.2f px，%d 处" % (before["rms_px"], after["rms_px"], after["n"]), [d]
        )
    return r

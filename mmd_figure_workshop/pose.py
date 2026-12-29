# SPDX-License-Identifier: GPL-3.0-or-later
"""Pose transfer in armature-local rest space. Optional fit keys stay outside distributable source."""

from pathlib import Path
import json, math, os, sys, zipfile
import bpy, numpy as np
from mathutils import Vector, Quaternion, Matrix
from . import pose_spring as embedded
from .pose_spring import hands, mapping, fingercheck, runtime, setup
from . import studio as s
from .core import (
    write,
    digest,
    safe_name,
    encode,
    read_json,
    save,
    stamp,
    valid,
    norm,
    unit,
    sub,
    DEFAULT_MM,
    bound,
    VIEWS,
    LABELS,
    axes,
)
from .ingest import rig_data


def spring():
    # Coexist with the previously installed standalone Pose Spring.
    shared = getattr(bpy, "_mfw_spring_shared", None)
    if shared and "module" in shared:
        return shared["module"]
    for k, v in list(sys.modules.items()):
        if k.endswith("pose_spring") and hasattr(v, "runtime") and v is not embedded:
            if getattr(v, "setup", None) and getattr(bpy.types, "PS_Data", None) is v.setup.PS_Data:
                return v
    return embedded


def props(o, fields):
    def val(k):
        v = getattr(o, k)
        if isinstance(v, (str, bool, float, int)):
            return v
        return list(v)

    return {k: val(k) for k in fields.split() if hasattr(o, k)}


def phys(a):
    cf = a.pose_spring
    data = props(cf, "hz iterations self_contact contacts wind use_fields field_gain seconds")
    data["slots"] = [
        props(p, "name reference frequency drag mass compensation gravity wind limit radius send receive")
        for p in cf.slots
    ]
    data["proxies"] = {
        b.name: props(b.spring_proxy, "enabled role shape slot offset size rotation saved target")
        for b in a.pose.bones
        if b.spring_proxy.enabled
    }
    return data


def restore_phys(a, data):
    cf = a.pose_spring
    if cf.saved_bake:
        raise ValueError("请先恢复随骨烘焙")
    cf.draw = False
    cf.slots.clear()

    def apply(ob, ref, keys):
        for field in keys.split():
            if field in ref:
                setattr(ob, field, ref[field])

    apply(cf, data, "hz iterations self_contact contacts wind use_fields field_gain seconds")
    for r in data["slots"]:
        p = cf.slots.add()
        apply(p, r, "name reference frequency drag mass compensation gravity wind limit radius send receive")
    for b in a.pose.bones:
        ob = b.spring_proxy
        ob.enabled = False
        spec = data["proxies"].get(b.name)
        if spec:
            apply(ob, spec, "role shape slot offset size rotation saved target enabled")
    cf.selected = 0


def pose_dict(a, mo, scale_mm=None, sha=None, mm=None, include_physics=True):
    s.C.view_layer.update()
    mm = mm or s.mm()
    delta = {}
    for pb in a.pose.bones:
        # Deformation in armature space is stable under changes in bone roll.
        mat = np.array(pb.matrix @ pb.bone.matrix_local.inverted_safe())
        mat[:3, 3] *= mm
        delta[pb.name] = mat[:3, :].round(9).tolist()
    keylist = mo.data.shape_keys.key_blocks if mo.data.shape_keys else []
    keys = {b.name: float(b.value) for b in keylist[1:] if b.value}
    return dict(
        schema="mfw.pose/1",
        sha=sha or a.get("mfw_sha", ""),
        unit=float(scale_mm or mo.get("mfw_scale_mm", 10)),
        bones=delta,
        shapes=keys,
        physics=phys(a) if include_physics and hasattr(a, "pose_spring") else {},
    )


def export_pose(dest):
    a = s.rig()
    o = s.model()
    q = pose_dict(a, o)
    keylist = o.data.shape_keys.key_blocks if o.data.shape_keys else []
    # Custom corrections are local deltas on the exact source, never substituted with an STL.
    extra = [k.name for k in keylist[1:] if k.value and not k.name.startswith("表情 · ")]
    if extra:
        save_corrective(q, o, dest, s.mm(), extra)
    q.update(vertex_order=order(o))
    return save(dest, q)


def order(o):
    if "pmx_vertex" not in o.data.attributes:
        return ""
    return digest(s.values(o.data.attributes["pmx_vertex"].data, "value", 1, "i").tobytes())


def save_corrective(q, o, path, mm, extra):
    base = o.data.shape_keys.key_blocks[0]
    v = s.values(base.data, "co", 3)
    dat = {}
    lst = {}
    for name in extra:
        k = o.data.shape_keys.key_blocks.get(name)
        if not k:
            continue
        key = "k%d" % len(dat)
        dat[key] = np.array((s.values(k.data, "co", 3) - v) * mm, dtype="<f4")
        lst[key] = name
    if dat:
        p = Path(path).with_suffix(".npz")
        np.savez_compressed(p, **dat)
        q["correction"] = {"file": p.name, "keys": lst, "sha": digest(p)}


def apply_transforms(a, target):
    par = {}
    for pb in a.pose.bones:
        if pb.name in target:
            continue
        par[pb.name] = pb.matrix.copy()
    par.update(target)
    for pb in a.pose.bones:
        if pb.name not in target:
            continue
        kw = {}
        if pb.parent:
            kw = dict(parent_matrix=par[pb.parent.name], parent_matrix_local=pb.parent.bone.matrix_local)
        pb.matrix_basis = pb.bone.convert_local_to_pose(target[pb.name], pb.bone.matrix_local, invert=True, **kw)
    s.C.view_layer.update()


def apply_pose(path, physics=True):
    path = Path(path)
    q = read_json(path)
    a = s.rig()
    o = s.model()
    if q.get("schema") != "mfw.pose/1":
        raise ValueError("不是工坊姿势文件")
    if q["sha"] != s.cfg().source_sha:
        raise ValueError("该姿势对应另一原件，请改用关节点拟合")
    if q.get("vertex_order") and q["vertex_order"] != order(o):
        raise ValueError("可见层或顶点序有变化，请恢复保存时的材质排除项")
    if set(q["bones"]) != set(a.pose.bones.keys()):
        raise ValueError("骨名表不匹配")
    ratio = float(o.get("mfw_scale_mm", 10)) / float(q["unit"]) / s.mm()
    target = {}
    for name, tr in q["bones"].items():
        pb = a.pose.bones[name]
        m = valid(np.asarray(tr, float)).reshape(3, 4)
        m[:, 3] *= ratio
        target[name] = Matrix(m.tolist() + [[0.0, 0.0, 0.0, 1.0]]) @ pb.bone.matrix_local
    if "correction" in q:
        spec = q["correction"]
        p = sub(path.parent, spec["file"])
        if p.suffix != ".npz" or digest(p) != spec["sha"]:
            raise ValueError("形态校正数据缺失或发生变化")
        with zipfile.ZipFile(p) as z:
            if sum(x.file_size for x in z.infolist()) > 268435456:
                raise ValueError("校正数据太大")
        if not o.data.shape_keys:
            o.shape_key_add(name="PMX · 初始")
        keys = o.data.shape_keys.key_blocks
        base = s.values(keys[0].data, "co", 3)
        with np.load(p, allow_pickle=False) as src:
            for id, name in spec["keys"].items():
                delta = valid(src[id])
                if delta.shape != base.shape:
                    raise ValueError("源面数量变化，已中止校正")
                k = keys.get(name) or o.shape_key_add(name=s.abbr(name), from_mix=False)
                s.assign(k.data, "co", base + delta * ratio)
    if o.data.shape_keys:
        for k in o.data.shape_keys.key_blocks[1:]:
            k.value = float(q["shapes"].get(k.name, 0.0))
    if physics and q.get("physics"):
        restore_phys(a, q["physics"])
    apply_transforms(a, target)
    o.data.update()
    s.C.view_layer.update()
    missing = [k for k in q["shapes"] if not o.data.shape_keys or k not in o.data.shape_keys.key_blocks]
    s.record(
        "套用姿势",
        f"应用 {len(target)} 根骨 / {len(q['shapes']) - len(missing)} 个形态键"
        + (" · 未匹配 " + ",".join(missing) if missing else ""),
    )
    return q


def select_rig():
    a = s.rig()
    s.select(a, mode="POSE")
    return a


def reset(a=None):
    a = a or s.rig()
    if a.animation_data and a.animation_data.action:
        raise ValueError("当前骨架由动作驱动，请先保存并切至无动作副本")
    for pb in a.pose.bones:
        if not pb.constraints:
            pb.matrix_basis = Matrix.Identity(4)
    s.C.view_layer.update()


def hand(style="SOFT", which="ALL", curl=0.84):
    a = select_rig()
    cfg = a.pose_spring
    cfg.left_hand = which in ("ALL", "LEFT")
    cfg.right_hand = which in ("ALL", "RIGHT")
    cfg.curl = curl
    res = spring().hands.hand_pose(s.C, style)
    s.C.view_layer.update()
    return res


def hand_report():
    a = select_rig()
    s.show(s.model(), True)
    res = spring().fingercheck.scan(s.C)
    b = mapping.names(a)
    angles = {}
    for side in ["左", "右"]:
        w = b.get(side + "手首")
        e = b.get(side + "ひじ") or b.get(side + "肘")
        m = b.get(side + "中指1")
        if w and m and e:
            angles[side] = round(math.degrees((m.head - w.head).angle(w.head - e.head, 0)), 3)
    return dict(
        wrist_deg=angles,
        triangles=dict(res.count),
        pairs=res.pairs,
        contacts={str(k): v for k, v in res.contacts.items()},
    )


def configure(selected=True, body=True):
    a = select_rig()
    q = rig_data(a)
    sel = {p.name for p in (s.C.selected_pose_bones or [])} if selected else None
    if selected and not sel:
        raise ValueError("先选要试算的骨骼，或取消「只取选中骨骼链」")
    records = [r for r in q["rigids"] if r["mode"] or body]
    if sel and body:
        sel |= {q["names"][r["bone"]] for r in records if r["mode"] == 0 and 0 <= r["bone"] < len(q["names"])}
    a.pose_spring.draw = False
    r = mapping.assign_pmx(a, q["bones"], records, selection=sel, replace=True, scale=a.get("mfw_scale", 0.0))
    setup.capture(a, list(a.pose.bones))
    return r


def assign(selected, preset):
    a = select_rig()
    st = setup.slot_for(a, preset)
    if selected:
        obs = list(s.C.selected_pose_bones or [])
    else:
        obs = [p for p in a.pose.bones if mapping.selector(p.name) == preset]
    if not obs:
        raise ValueError("请先选择骨骼")
    for pb in obs:
        setup.assign(pb, st, "FIXED" if preset == "BODY" else "SWING", "CAPSULE")
    setup.capture(a, obs)
    return len(obs)


def settle(seconds=1.5, retarget=False):
    a = select_rig()
    p = [b for b in a.pose.bones if b.spring_proxy.enabled and b.spring_proxy.role == "SWING"]
    if not p:
        raise ValueError("先绑定至少一条摆动链")
    if retarget:
        setup.capture(a, p)
    s.C.scene.use_gravity = True
    before = np.array([b.tail[:] for b in p])
    sim = spring().runtime.settle(a, s.C.scene, seconds=bound(seconds, 0.03, 20.0))
    s.C.view_layer.update()
    d = norm(np.array([b.tail[:] for b in p]) - before) * s.mm()
    return dict(
        swing=len(sim.keys),
        seconds=seconds,
        fixed=sim.fixed,
        contacts=sim.contacts,
        skipped=sim.omitted,
        max_tip_mm=float(d.max()),
        moved=int(np.sum(d > 0.001)),
    )


# Anatomical mapping. Work in armature space; positive X is the character's left.
JOINTS = [
    "neck",
    "head",
    "Rshoulder",
    "Relbow",
    "Rwrist",
    "Rmid",
    "Lshoulder",
    "Lelbow",
    "Lwrist",
    "Lmid",
    "Rhip",
    "Rknee",
    "Rankle",
    "Rtoe",
    "Lhip",
    "Lknee",
    "Lankle",
    "Ltoe",
    "spine",
    "hips",
]
CN = [
    "颈根",
    "头骨根",
    "右肩",
    "右肘",
    "右腕",
    "右中指根",
    "左肩",
    "左肘",
    "左腕",
    "左中指根",
    "右髋",
    "右膝",
    "右踝",
    "右脚尖",
    "左髋",
    "左膝",
    "左踝",
    "左脚尖",
    "胸椎",
    "腰",
]
LINKS = [("hips", "spine"), ("spine", "neck"), ("neck", "head")]
for side in "RL":
    for chain in (
        ["neck", side + "shoulder", side + "elbow", side + "wrist", side + "mid"],
        ["hips", side + "hip", side + "knee", side + "ankle", side + "toe"],
    ):
        LINKS.extend(zip(chain, chain[1:]))


def jointmap(a=None, prefer_d=True):
    a = a or s.rig()
    b = mapping.names(a)

    def get(*tags):
        return next((b[n] for n in tags if n in b), None)

    out = {
        "head": get("頭", "头", "head", "Head"),
        "neck": get("首", "颈", "neck", "Neck"),
        "hips": get("下半身", "Hips", "hips", "腰"),
        "spine": get("上半身2", "上半身1", "上半身", "spine", "Spine"),
    }
    for side, cn in (("L", "左"), ("R", "右")):
        use_d = prefer_d and all(cn + k + "D" in b for k in ("足", "ひざ", "足首"))
        d = "D" if use_d else ""
        for k, terms in {
            "shoulder": ["腕", "上臂"],
            "elbow": ["ひじ", "肘", "臂"],
            "wrist": ["手首", "手腕"],
            "mid": ["中指1"],
            "hip": ["足" + d, "足", "大腿"],
            "knee": ["ひざ" + d, "膝", "ひざ", "小腿"],
            "ankle": ["足首" + d, "足首", "脚踝"],
            "toe": (["足先EX", "つま先", "爪先"] if use_d else ["つま先", "足先EX", "爪先"]),
        }.items():
            out[side + k] = get(*(cn + n for n in terms))
    return {k: v for k, v in out.items() if v}


def point_set(a=None):
    return {k: np.array(p.head[:]) * s.mm() for k, p in jointmap(a).items()}


def point_aim(a, b, vec, blend=1.0, cap=175):
    if not a or not b or norm(vec) < 0.00001 or (b.head - a.head).length < 1.0e-6:
        return
    if a.constraints:
        return
    q = (b.head - a.head).rotation_difference(Vector(vec))
    w = min(blend, math.radians(cap) / max(1.0e-8, q.angle))
    hands.turn(a, Quaternion().slerp(q, w))
    s.C.view_layer.update()


def rotate_world(p, axis, angle):
    if p:
        hands.turn(p, Quaternion(Vector(axis), math.radians(angle)))
        s.C.view_layer.update()


def two_bones(a, b, c, goal, orient, blend=1):
    # Both lever lengths are invariant, including reach clamping near a singular elbow.
    if not all((a, b, c)):
        return
    ctr = np.array(a.head[:])
    u = np.array(b.head[:])
    v = np.array(c.head[:])
    l = norm(u - ctr)
    r = norm(v - u)
    if min(l, r) < 1e-6:
        return
    reach = np.array(goal) - ctr
    if norm(reach) < 0.000001:
        return
    d = np.clip(norm(reach), abs(l - r) + min(l, r) * 0.04, (l + r) * 0.9993)
    axis = unit(reach)
    pole = orient - ctr
    pole -= axis * np.dot(pole, axis)
    if norm(pole) < 1e-6:
        pole = np.cross(axis, [1.0, 0.0, 0.0])
        if norm(pole) < 1e-6:
            pole = np.cross(axis, [0.0, 1.0, 0.0])
    along = (d * d + l * l - r * r) / (2 * d)
    bend = ctr + axis * along + unit(pole) * math.sqrt(max(0, l * l - along * along))
    point_aim(a, b, bend - ctr, blend)
    point_aim(b, c, ctr + axis * d - bend, blend)


def orient_frame(pivot, b, target, center, targets, blend=1.0, cap=20.0):
    if not pivot or pivot.constraints:
        return
    a = np.array([np.array(b[k].head[:]) - np.array(b[center].head[:]) for k in targets])
    v = np.array([target[k] - target[center] for k in targets])
    if np.linalg.matrix_rank(a) < 2 or np.linalg.matrix_rank(v) < 2:
        return
    u, _, vt = np.linalg.svd(v.T @ a)
    R = u @ np.diag([1.0, 1.0, np.sign(np.linalg.det(u @ vt))]) @ vt
    q = Matrix(R.tolist()).to_quaternion()
    hands.turn(pivot, Quaternion().slerp(q, min(blend, math.radians(cap) / max(1.0e-8, q.angle))))
    s.C.view_layer.update()


def apply_points(points, blend=0.96, soften=True):
    a = select_rig()
    b = jointmap(a)
    normal = jointmap(a, False)
    with_blend = bound(blend, 0.0, 1.0)
    data = {k: np.asarray(v, float) for k, v in points.items() if k in b}
    if len(data) < 2:
        raise ValueError("最少标出一节骨的两端")
    start = point_set(a)
    changes = []

    def aim(A, B, cap=160, bones=None):
        bm = bones or b
        if A in bm and B in bm and A in data and B in data:
            point_aim(bm[A], bm[B], data[B] - data[A], with_blend, cap)
            changes.append(A)

    raw = mapping.names(a)
    if "hips" in data:
        mover = raw.get("センター") or raw.get("全ての親")
        if mover is not None and not mover.constraints:
            mt = mover.matrix.copy()
            shift = (data["hips"] - start["hips"]) / s.mm()
            limit = max(0.06, 2.0 * (b["neck"].head - b["hips"].head).length) if "neck" in b else 0.8
            mt.translation += Vector(unit(shift) * min(norm(shift), limit) * blend)
            mover.matrix = mt
            s.C.view_layer.update()
            changes.append("center")
    if "hips" in data and "neck" in data and "上半身" in raw:
        point_aim(raw["上半身"], b["neck"], data["neck"] - data["hips"], blend, 26)
        changes.append("spine")
    for code, pivot, limit in [("hip", b.get("hips"), 14), ("shoulder", b.get("spine"), 22)]:
        k1 = "R" + code
        k2 = "L" + code
        if k1 not in data or k2 not in data or not pivot:
            continue
        q = (b[k1].head - b[k2].head).rotation_difference(Vector(data[k1] - data[k2]))
        hands.turn(pivot, Quaternion().slerp(q, min(blend, math.radians(limit) / max(q.angle, 1.0e-7))))
        changes.append(code)
        s.C.view_layer.update()
    aim("neck", "head", 32)
    if all(q in data for q in ["Lhip", "Rhip", "hips"]):
        orient_frame(b["hips"], b, data, "hips", ["Lhip", "Rhip"], blend, 17)
    if all(q in data for q in ["Lshoulder", "Rshoulder", "spine", "neck"]):
        if "上半身" in raw and "hips" in data:
            point_aim(raw["上半身"], b["spine"], data["spine"] - data["hips"], blend, 20)
        orient_frame(b["spine"], b, data, "spine", ["Lshoulder", "Rshoulder", "neck"], blend, 28)
        aim("neck", "head", 25)
    for c in "LR":
        top = c + "shoulder"
        clav = raw.get(("左" if c == "L" else "右") + "肩")
        if clav and top in data:
            point_aim(clav, b[top], data[top] / s.mm() - np.asarray(clav.head[:]), blend, 20)
        for names in [("shoulder", "elbow", "wrist"), ("hip", "knee", "ankle")]:
            i, j, k = [c + n for n in names]

            def solve(bm):
                if not all(u in bm for u in (i, j, k)):
                    return
                if i in data and k in data:
                    dest = np.asarray(bm[i].head[:]) + (data[k] - data[i]) / s.mm()
                    miss = np.asarray(bm[i].head[:]) - data[i] / s.mm()
                    if norm(miss) < (bm[j].head - bm[i].head).length * 0.26:
                        dest -= miss
                    if j in data:
                        pole = np.asarray(bm[i].head[:]) + (data[j] - data[i]) / s.mm()
                    else:
                        pole = np.asarray(bm[j].head[:]) + np.array([0.0, 0.12 if "wrist" in k else -0.12, 0.0])
                    two_bones(bm[i], bm[j], bm[k], dest, pole, blend)
                    changes.extend((i, j))
                else:
                    aim(i, j, 170, bm)
                    aim(j, k, 170, bm)

            solve(b)
            if i in normal and i in b and b[i] != normal[i]:
                solve(normal)
        aim(c + "ankle", c + "toe", 50)
        aim(c + "wrist", c + "mid", 48)
    if not changes:
        raise ValueError("没有找到具备两端标记的可用骨节")
    notice = ""
    if soften:
        try:
            notice = hand("SOFT", "ALL", 0.79)
        except (RuntimeError, ValueError) as err:
            notice = str(err)
    end = point_set(a)

    def metric(d):
        err = {k: float(norm(v - d[k])) for k, v in data.items() if k in d}
        return dict(errors_mm=err, rms_mm=math.sqrt(float(np.mean(np.array(list(err.values())) ** 2))))

    return dict(changed=sorted(set(changes)), before=metric(start), after=metric(end), hands=notice)


def natural(support="RIGHT"):
    a = select_rig()
    b = jointmap(a)
    bn = jointmap(a, False)
    required = [j + k for j in "LR" for k in ("shoulder", "elbow", "wrist", "hip", "knee", "ankle")]
    if any(k not in b for k in required):
        raise ValueError("自然站姿需要标准 MMD 四肢骨架")
    reset(a)
    w = {"RIGHT": 1.0, "CENTER": 0.0, "LEFT": -1.0}[support]
    raw = mapping.names(a)
    z = (0, 0, 1)
    y = (0, 1, 0)
    rotate_world(b.get("hips"), y, 3.3 * w)
    rotate_world(raw.get("上半身"), y, -3.0 * w)
    rotate_world(b.get("spine"), z, 4 * w)
    rotate_world(b.get("head"), y, 3 * w)
    rotate_world(b.get("head"), z, -7 * w)
    for code, sg in [("L", 1.0), ("R", -1.0)]:
        relaxed = w * sg > 0

        def limb(bm, keys):
            return [bm.get(code + k) for k in keys.split()]

        for bm in [b] + ([bn] if bn.get(code + "hip") != b.get(code + "hip") else []):
            x, k, t = limb(bm, "hip knee ankle")
            if not all((x, k, t)):
                continue
            leg = (k.head - x.head).length + (t.head - k.head).length
            h = np.asarray(x.head[:])
            end = h + leg * np.array(
                [-sg * (0.066 if relaxed else 0.042), 0.087 if relaxed else -0.012, -0.958 if relaxed else -0.996]
            )
            pole = h + leg * np.array([-sg * 0.052, -0.28, -0.44])
            two_bones(x, k, t, end, pole)
            q = t.bone.matrix_local.to_quaternion() @ t.matrix.to_quaternion().inverted()
            hands.turn(t, Quaternion(z, sg * (0.105 if relaxed else 0.058)) @ q)
            s.C.view_layer.update()
        up, e, wr = limb(b, "shoulder elbow wrist")
        h = np.array(up.head[:])
        l = (e.head - up.head).length + (wr.head - e.head).length
        # Gravity and the hip silhouette drive the relaxed hand instead of mirroring the arm.
        goal = h + l * np.array(
            [sg * (0.206 if relaxed else 0.187), -0.245 if relaxed else -0.155, -0.929 if relaxed else -0.961]
        )
        pole = h + l * np.array([sg * 0.25, 0.28, -0.51])
        two_bones(up, e, wr, goal, pole)
        mid = b.get(code + "mid")
        point_aim(wr, mid, np.array([sg * 0.015, -0.14 if relaxed else -0.08, -0.98]), 1.0, 36)
        idx = raw.get(("左" if sg > 0 else "右") + "人指1")
        little = raw.get(("左" if sg > 0 else "右") + "小指1")
        if idx and little and mid:
            axis = (mid.head - wr.head).normalized()
            across = little.head - idx.head
            across -= axis * across.dot(axis)
            want = Vector((sg * 0.18, 0.98, 0.0))
            want -= axis * want.dot(axis)
            if min(want.length, across.length) > 1e-5:
                d = math.atan2(axis.dot(across.cross(want)), across.dot(want))
                rotate_world(wr, axis, np.clip(math.degrees(d), -70, 70))
    report = hand("SOFT", "ALL", 0.77)
    s.C.view_layer.update()
    return report

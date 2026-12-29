# SPDX-License-Identifier: GPL-3.0-or-later
"""Native Blender rigid bodies in an isolated scene. PMX authoring data or selected chains.
Pose Spring is the live solver. This slower, independently inspectable Bullet path bakes to copies.
"""

import bpy, bmesh, math, json, time
import numpy as np
from mathutils import Matrix, Vector, Quaternion
from . import standalone


def encode(data):
    return json.dumps(data, ensure_ascii=False)


def bound(x, a, b, tag):
    if x < a or x > b:
        raise ValueError(f"{tag}需在 {a} 和 {b} 之间")
    return x


def array(mat):
    return list(np.asarray(mat, dtype=float).ravel())


def mat(v):
    return Matrix(np.array(v, dtype=float).reshape(4, 4).tolist())


def MM(v):
    return Vector((v[0], v[2], v[1]))


def local(pb):
    return pb.matrix @ pb.bone.matrix_local.inverted_safe()


def axes_pmx(rot):
    x, y, z = rot
    sw = Matrix([[1, 0, 0], [0, 0, 1], [0, 1, 0]])
    ori = Matrix.Rotation(y, 3, "Y") @ Matrix.Rotation(x, 3, "X") @ Matrix.Rotation(z, 3, "Z")
    return (sw @ ori @ sw).to_4x4()


def origin(M, p):
    A = M.copy()
    A.translation = p
    return A


def params(a, selected=True, import_pmx=False, include_fixed=True, s=standalone, rig_data=None):
    """Prepare only plain specs before touching the scene."""
    names = {b.name for b in (s.C.selected_pose_bones or [])}
    if selected and not names:
        raise ValueError("在姿势模式选择摆动链")
    if not selected and not import_pmx:
        names = {b.name for b in a.pose.bones if b.spring_proxy.enabled and b.spring_proxy.role == "SWING"}
    if not import_pmx and not names:
        raise ValueError("未配置摆动代理，可先选中一串骨骼")
    mat0 = a.matrix_world.copy()
    if max(abs(abs(x) - 1) for x in mat0.to_scale()) > 1e-4:
        raise ValueError("请先在副本应用骨架对象的缩放")
    bodies = []
    links = []
    driver = set()
    index = {}
    warnings = []

    def add(pb, M, shape, size, dynamic, info=None):
        dyn = dynamic and pb and pb.name not in driver
        if dyn:
            driver.add(pb.name)
        i = len(bodies)
        bodies.append(
            dict(
                name=pb.name if pb else "固定点",
                frame=mat0 @ M,
                shape=shape,
                size=list(size),
                drive=bool(dyn),
                bone=pb.name if dyn else "",
                dynamic=bool(dynamic),
                src=info or {},
                basis=pb.matrix.copy() if pb else Matrix.Identity(4),
            )
        )
        if pb:
            index.setdefault(pb.name, i)
        return i

    def tether(key, pb, ang=0.5):
        par = pb.parent
        parent = index.get(par.name, -1) if par else -1
        if parent < 0:
            parent = add(None, origin(Matrix.Identity(4), pb.head), "SPHERE", [0.0015] * 3, False)
            bodies[parent]["anchor"] = True
        links.append(dict(pair=[parent, key], frame=mat0 @ pb.matrix, angle=ang))

    if import_pmx:
        if not rig_data:
            raise ValueError("原生 PMX 关节结构由手办工坊导入。独立版请按选中代理试算")
        data = rig_data(a)
        scale = float(a["mfw_scale"])
        remap = {}
        src = data["rigids"]
        allnames = data["names"]
        for j, r in enumerate(src):
            bone = r["bone"]
            pb = a.pose.bones.get(allnames[bone]) if 0 <= bone < len(allnames) else None
            dyn = bool(r["mode"] in (1, 2) and pb is not None)
            if selected and dyn and pb.name not in names:
                continue
            if not dyn and not include_fixed:
                continue
            if r["shape"] not in (0, 1, 2):
                continue
            q = local(pb) if pb else Matrix.Identity(4)
            M = q @ origin(axes_pmx(r["rotation"]), MM(r["position"]) * scale)
            x, y, z = [abs(v) * scale for v in r["size"]]
            size = ([x, x, x], [x, z, y], [x, x, y * 0.5 + x])[r["shape"]]
            remap[j] = add(pb, M, ["SPHERE", "BOX", "CAPSULE"][r["shape"]], size, dyn, dict(**r, pmx_id=j))
        wired = set()
        for j, r in enumerate(data["links"]):
            ia, ib = r["pair"]
            if ia not in remap or ib not in remap or ia == ib:
                continue
            ia, ib = remap[ia], remap[ib]
            if not bodies[ia]["dynamic"] and not bodies[ib]["dynamic"]:
                continue
            if not 0 <= r["kind"] <= 5:
                continue
            pb = a.pose.bones.get(bodies[ia]["name"])
            child = a.pose.bones.get(bodies[ib]["name"])
            q = local(pb) if pb else Matrix.Identity(4)
            M = mat0 @ q @ origin(axes_pmx(r["rotation"]), MM(r["point"]) * scale)
            if child:
                M.translation = mat0 @ local(child) @ (MM(r["point"]) * scale)
            links.append(dict(pair=[ia, ib], frame=M, pmx=r, scale=scale))
            wired.update([ia, ib])
        # Add a kinematic anchor for every isolated subgraph caused by filtering.
        root = list(range(len(bodies)))

        def find(i):
            while root[i] != i:
                root[i] = root[root[i]]
                i = root[i]
            return i

        for e in links:
            i, j = e["pair"]
            root[find(i)] = find(j)
        groups = {}
        for i, b in enumerate(bodies):
            groups.setdefault(find(i), []).append(i)
        for ids in groups.values():
            if any(not bodies[i]["dynamic"] for i in ids):
                continue
            i = min(ids, key=lambda k: len(a.pose.bones[bodies[k]["name"]].parent_recursive))
            pb = a.pose.bones.get(bodies[i]["name"])
            if pb:
                old = index.pop(pb.parent.name, None) if pb.parent else None
                tether(i, pb)
                if old is not None:
                    index[pb.parent.name] = old
                warnings.append("筛选后补固定端 " + pb.name)
    else:
        for b in a.pose.bones:
            e = b.spring_proxy
            dyn = b.name in names and not (e.enabled and e.role == "FIXED")
            fixed = include_fixed and e.enabled and e.role == "FIXED"
            if not dyn and not fixed:
                continue
            L = max(0.0003, b.bone.length)
            if e.enabled:
                rot = e.rotation.to_matrix().to_4x4() if hasattr(e.rotation, "to_matrix") else Matrix.Identity(4)
                M = b.matrix @ origin(rot, Vector(e.offset) * L)
                M = M @ Matrix.Rotation(-math.pi / 2, 4, "X")
                x, y, z = Vector(e.size) * L
                shape = e.shape
                size = [x, z, y]
            else:
                M = origin(b.matrix @ Matrix.Rotation(math.pi / 2, 4, "X"), (b.head + b.tail) * 0.5)
                shape = "CAPSULE"
                size = [L * 0.135, L * 0.135, L * 0.5]
            add(b, M, shape, size, dyn)
        for j, body in enumerate(list(bodies)):
            if body["dynamic"]:
                pb = a.pose.bones[body["name"]]
                slot = a.pose_spring.slots.get(pb.spring_proxy.slot)
                tether(j, pb, float(slot.limit) if slot else 0.55)
    if not driver:
        raise ValueError("没有可驱动的动态骨，请检查选择。当前模式可以改用选中链")
    return bodies, links, warnings


def shape_mesh(label, kind, size, s=standalone):
    x, y, z = [max(0.0002, float(v)) for v in size]
    me = bpy.data.meshes.new(s.abbr(label))
    bm = bmesh.new()
    try:
        if kind == "BOX":
            bmesh.ops.create_cube(bm, size=2.0)
            for v in bm.verts:
                v.co = Vector([v.co[i] * v0 for i, v0 in enumerate([x, y, z])])
        else:
            bmesh.ops.create_uvsphere(bm, u_segments=12, v_segments=9, radius=x)
            if kind == "CAPSULE":
                for v in bm.verts:
                    v.co.z += (1 if v.co.z >= 0 else -1) * max(0.0, z - x)
        bm.to_mesh(me)
        me.update()
    finally:
        bm.free()
    return me


def make_body(scene, j, r, s=standalone):
    label = ("动 " if r["dynamic"] else "定 ") + "%03d " % j + r["name"]
    me = shape_mesh(label, r["shape"], r["size"], s)
    ob = bpy.data.objects.new(s.abbr(label), me)
    scene.collection.objects.link(ob)
    ob.rotation_mode = "QUATERNION"
    ob.matrix_world = r["frame"]
    ob.color = (0.10, 0.65, 0.5, 1.0) if r["dynamic"] else (0.8, 0.31, 0.15, 1.0)
    ob["mfw_native_role"] = "DRIVER" if r["drive"] else "PROXY"
    if r["drive"]:
        ob["mfw_bone"] = r["bone"]
        ob["mfw_rest"] = array(r["frame"])
        ob["mfw_bind"] = array(r["basis"])
    if "pmx_id" in r["src"]:
        ob["pmx_id"] = r["src"]["pmx_id"]
    me.materials.append(s.material("动力" if r["dynamic"] else "固定", "#57CEB5" if r["dynamic"] else "#EB946B"))
    return ob


def prop(ob, b):
    rb = ob.rigid_body
    r = b["src"]
    rb.type = "ACTIVE" if b["dynamic"] else "PASSIVE"
    rb.collision_shape = b["shape"]
    rb.use_margin = True
    rb.collision_margin = min(0.0005, min(b["size"]) * 0.05)
    mass, lin, ang, bounce, friction = r.get("phys", [0.05, 0.52, 0.73, 0.01, 0.5])
    rb.mass = max(0.005, min(12.0, mass))
    rb.linear_damping = min(0.97, max(0.28, lin))
    rb.angular_damping = min(0.98, max(0.5, ang))
    rb.restitution = min(0.8, max(0.0, bounce))
    rb.friction = max(0.0, min(friction, 1))
    rb.use_deactivation = False
    if b.get("anchor"):
        rb.collision_collections = [i == 19 for i in range(20)]
    elif r:
        # Blender collision collections are symmetric. These slots only approximate PMX directed masks.
        ob["pmx_exclude_mask"] = r.get("exclude", 0)
        ob["pmx_group"] = r.get("group", 0)
        masks = [i < 16 and not (r["exclude"] & (1 << i)) for i in range(20)]
        if any(masks):
            rb.collision_collections = masks


def joint(scene, j, edge, objects, s=standalone):
    ob = bpy.data.objects.new("约束 %03d" % j, None)
    scene.collection.objects.link(ob)
    ob.empty_display_type = "PLAIN_AXES"
    ob.empty_display_size = 0.014
    ob.matrix_world = edge["frame"]
    s.C.view_layer.objects.active = ob
    bpy.ops.rigidbody.constraint_add()
    r = ob.rigid_body_constraint
    r.object1, r.object2 = [objects[k] for k in edge["pair"]]
    r.disable_collisions = True
    r.type = "GENERIC_SPRING"
    pm = edge.get("pmx")
    for i, k in enumerate("xyz"):
        p = (0, 2, 1)[i]
        lo, hi = 0, 0
        ang = edge.get("angle", 0.5) * (0.48 if i == 1 else 1.0)
        a, b = -ang, ang
        kp = 0.0
        ka = 1.1
        if pm:
            lo = pm["posMin"][p] * edge["scale"]
            hi = pm["posMax"][p] * edge["scale"]
            a = -pm["angMax"][p]
            b = -pm["angMin"][p]
            kp = abs(pm["springPos"][p])
            ka = abs(pm["springAng"][p])
        for suffix, m, n in [("lin_", lo, hi), ("ang_", a, b)]:
            setattr(r, "use_limit_" + suffix + k, bool(n >= m))
            setattr(r, "limit_" + suffix + k + "_lower", float(m))
            setattr(r, "limit_" + suffix + k + "_upper", float(n))
        for suffix, spring in [("", kp), ("ang_", ka)]:
            setattr(r, "use_spring_" + suffix + k, bool(spring > 0))
            setattr(r, "spring_stiffness_" + suffix + k, min(600.0, float(spring)))
            setattr(r, "spring_damping_" + suffix + k, 0.68)
    ob["mfw_native_role"] = "JOINT"
    return ob


def _views():
    return [x.spaces.active for x in bpy.context.screen.areas if x.type == "VIEW_3D"] if bpy.context.screen else []


def _remember_views():
    return encode(
        [
            dict(
                color=sp.shading.color_type,
                shading=sp.shading.type,
                persp=sp.region_3d.view_perspective,
                loc=list(sp.region_3d.view_location),
                rot=list(sp.region_3d.view_rotation),
                dist=sp.region_3d.view_distance,
                lines=sp.overlay.show_relationship_lines,
            )
            for sp in _views()
        ]
    )


def back(s=standalone, select_rig=True):
    scene = bpy.context.scene
    orig = home(s)
    a = orig.objects.get(scene["mfw_original_rig"])
    previous = json.loads(scene.get("ps_view_saved", "[]"))
    bpy.context.window.scene = orig
    for sp, old in zip(_views(), previous):
        sp.shading.type = old["shading"]
        sp.shading.color_type = old["color"]
        sp.overlay.show_relationship_lines = old["lines"]
        rv = sp.region_3d
        rv.view_perspective = old["persp"]
        rv.view_location = old["loc"]
        rv.view_rotation = old["rot"]
        rv.view_distance = old["dist"]
    if select_rig and a and a.visible_get():
        s.select(a, mode="POSE")
    return orig


def create(selected=True, raw=False, include_fixed=True, frames=42, s=standalone, rig_data=None):
    a = s.rig()
    mo = s.model()
    sc = s.C.scene
    if s.C.object != a or s.C.mode != "POSE":
        s.select(a, mode="POSE")
    meshes = standalone.meshes(a) if s is standalone else [mo]
    bodies, links, warnings = params(a, selected, raw, include_fixed, s, rig_data)
    frames = int(bound(frames, 4, 500, "帧数"))
    s.object_mode()
    scene = bpy.data.scenes.new(s.abbr("刚体试算 · " + s.cfg().title))
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = sc.unit_settings.scale_length
    scene.frame_start = 1
    scene.frame_end = int(bound(frames, 4, 500, "帧数"))
    scene.render.fps = 30
    scene.gravity = (0, 0, -9.81)
    scene.use_gravity = True
    scene["mfw_original_scene"] = sc.name
    scene["ps_input_uid" if s is standalone else "mfw_native_uid"] = s.cfg().uid
    scene["mfw_original_rig"] = a.name
    scene["mfw_original_mesh"] = mo.name if mo else ""
    scene["ps_mesh_names"] = encode([x.name for x in meshes])
    scene["ps_view_saved"] = _remember_views()
    scene["mfw_space"] = array(a.matrix_world)
    scene["mfw_native_mode"] = "PMX" if raw else "CHAIN"
    scene["mfw_notes"] = encode(warnings)
    if s is not standalone:
        scene.mfw.project_dir = s.cfg().project_dir
        scene.mfw.title = s.cfg().title
        scene.mfw.tab = "PHYS"
    try:
        s.C.window.scene = scene
        bpy.ops.rigidbody.world_add()
        w = scene.rigidbody_world
        w.substeps_per_frame = 15
        w.solver_iterations = 22
        w.use_split_impulse = True
        w.point_cache.frame_start = 1
        w.point_cache.frame_end = scene.frame_end
        objects = [make_body(scene, j, b, s) for j, b in enumerate(bodies)]
        s.C.view_layer.update()
        s.select(*objects)
        bpy.ops.rigidbody.objects_add(type="ACTIVE")
        for ob, b in zip(objects, bodies):
            prop(ob, b)
        s.select()
        for j, e in enumerate(links):
            joint(scene, j, e, objects, s)
        scene.frame_set(1)
        s.select(*[o for o in objects if "mfw_bone" in o])
        s.shading("MATERIAL", objects[0])
        if s.C.screen:
            lo, hi = s.box(objects)
            for area in s.C.screen.areas:
                if area.type == "VIEW_3D":
                    sp = area.spaces.active
                    sp.region_3d.view_location = (lo + hi) / 2.0 / s.mm()
                    sp.region_3d.view_distance = float(max(hi - lo) / s.mm()) * 1.45
                    sp.overlay.show_relationship_lines = False
        result = dict(
            objects=len(objects),
            moving=sum(o.rigid_body.type == "ACTIVE" for o in objects),
            links=len(links),
            driven=sum("mfw_bone" in o for o in objects),
            mode=scene["mfw_native_mode"],
            warnings=warnings,
        )
        scene["mfw_native_info"] = encode(result)
        return result
    except Exception:
        s.C.window.scene = sc
        for obj in list(scene.objects):
            bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.scenes.remove(scene)
        raise


def home(s=standalone):
    sc = s.C.scene
    orig = bpy.data.scenes.get(sc.get("mfw_original_scene", ""))
    if s is standalone:
        if not orig or not sc.get("ps_input_uid") or orig.get("ps_source_uid") != sc["ps_input_uid"]:
            raise ValueError("请检查随骨的原始场景，源场景可能已改名")
    elif not orig or orig.mfw.uid != sc.get("mfw_native_uid"):
        raise ValueError("找不到原始工作场景")
    return orig


def samples(end=None, all_frames=False, s=standalone):
    sc = s.C.scene
    drivers = [o for o in sc.objects if "mfw_bone" in o]
    if not drivers or not sc.rigidbody_world:
        raise ValueError("请先建立原生刚体")
    start = sc.frame_start
    last = min(end or sc.frame_end, sc.frame_end)
    out = []
    for t in range(start, last + 1):
        sc.frame_set(t)
        if all_frames or t == start or t == last:
            dg = s.C.evaluated_depsgraph_get()
            out.append((t, {o["mfw_bone"]: o.evaluated_get(dg).matrix_world.copy() for o in drivers}))
    return out


def bake(all_frames=True, end=None, s=standalone):
    scene = s.C.scene
    orig = home(s)
    a = orig.objects.get(scene["mfw_original_rig"])
    m = orig.objects.get(scene["mfw_original_mesh"])
    meshes = [orig.objects.get(k) for k in json.loads(scene.get("ps_mesh_names", "[]"))] if s is standalone else [m]
    if not a or any(x is None for x in meshes):
        raise ValueError("原骨架或网格已移动，请重新建立试算")
    saved = mat(scene["mfw_space"])
    if np.max(np.abs(np.array(saved) - np.array(a.matrix_world))) > 0.0001:
        raise ValueError("骨架已移动，请重新建模拟")
    drivers = {o["mfw_bone"]: o for o in scene.objects if "mfw_bone" in o}
    frames = samples(end, all_frames, s)
    rotations = {}
    for name, o in drivers.items():
        if name not in a.pose.bones:
            raise ValueError("源骨架已发生变化")
        Q0 = mat(o["mfw_bind"])
        if np.max(np.abs(np.array(Q0) - np.array(a.pose.bones[name].matrix))) > 0.001:
            raise ValueError("源姿态已改变，请重建试算")
        rotations[name] = (Q0.to_quaternion(), mat(o["mfw_rest"]).to_quaternion().inverted())
    max_shift = max((frames[-1][1][k].translation - frames[0][1][k].translation).length for k in drivers) * s.mm()
    if not np.isfinite(max_shift) or max_shift > max(500.0, s.mm() * 4):
        raise ValueError("模拟位移过大，检查刚体穿插或锚点")
    back(s, False)
    b = a.copy()
    b.data = a.data.copy()
    b.animation_data_clear()
    b.name = s.abbr("模拟 · " + a.name)
    s.add(b, "SIM_RIG", "15 刚体烘焙")
    for pb in b.pose.bones:
        pb.spring_proxy.enabled = False
    b.pose_spring.draw = False
    visible = [[x.name, x.hide_get(), x.hide_render] for x in [a, *meshes]]
    copies = []
    for src in meshes:
        old = src.matrix_world.copy()
        item = src.copy()
        item.data = src.data.copy()
        item.name = s.abbr("刚体结果 · " + src.name)
        if src.parent == a:
            item.parent = b
        for mod in item.modifiers:
            if mod.type == "ARMATURE" and mod.object == a:
                mod.object = b
        s.add(item, "SIM", "15 刚体烘焙")
        item.matrix_world = old
        copies.append(item)
    new = copies[meshes.index(m)] if m in meshes else b
    s.C.view_layer.update()
    A = saved.to_quaternion()
    prev = {}
    for t, values in frames if all_frames else frames[-1:]:
        # Apply body rotation only. Translate through the original FK chain so the bone lengths are retained.
        new_matrices = {}
        for pb in b.pose.bones:
            r = pb.bone.matrix_local
            kw = {}
            if pb.parent:
                kw = dict(parent_matrix=new_matrices[pb.parent.name], parent_matrix_local=pb.parent.bone.matrix_local)
            M = pb.bone.convert_local_to_pose(pb.matrix_basis, r, **kw)
            if pb.name in values:
                q0, R = rotations[pb.name]
                q = A.inverted() @ values[pb.name].to_quaternion() @ R @ A @ q0
                T = origin(q.to_matrix().to_4x4(), M.translation)
                B = pb.bone.convert_local_to_pose(T, r, invert=True, **kw)
                quat = B.to_quaternion()
                if pb.name in prev and prev[pb.name].dot(quat) < 0:
                    quat.negate()
                pb.rotation_mode = "QUATERNION"
                pb.rotation_quaternion = quat
                prev[pb.name] = quat.copy()
                M = T
                if all_frames:
                    pb.keyframe_insert(data_path="rotation_quaternion", frame=t, group=pb.name)
            new_matrices[pb.name] = M
    if b.animation_data and b.animation_data.action:
        b.animation_data.action.name = "刚体 · " + a.name
    if s is standalone:
        orig["ps_last_copy"] = encode(dict(source=a.name, new=[o.name for o in [b, *copies]], visible=visible))
    for src in [a, *meshes]:
        s.show(src, False)
    s.select(new)
    s.C.view_layer.update()
    if all_frames:
        orig.frame_set(min(frames[-1][0], orig.frame_end))
    return dict(
        copy=new.name,
        rig=b.name,
        mesh_count=len(copies),
        frames=len(frames) if all_frames else 1,
        max_body_mm=float(max_shift),
        bones=len(drivers),
        driver_scene=scene.name,
    )

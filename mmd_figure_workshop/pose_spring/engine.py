# SPDX-License-Identifier: GPL-3.0-or-later
"""Skeleton-space angular projection solver, evaluated in world space.

Root attachments follow the authored local pose. A segment is rigid in length,
with a cone constraint and damped angular return. No Blender rigid body objects,
drivers, generated scene objects or external Python wheels are required.
"""

import math
from mathutils import Matrix, Quaternion, Vector
from types import SimpleNamespace

X, Y, Z = (Vector(t) for t in ((1, 0, 0), (0, 1, 0), (0, 0, 1)))
ZERO = Vector((0, 0, 0))
EPS = 1e-8


def unit(v, fallback=Y):
    return v.normalized() if v.length_squared > 1e-16 else fallback.copy()


def cap_direction(v, axis, limit):
    v = unit(v, axis)
    co = max(-1.0, min(1.0, v.dot(axis)))
    if co >= math.cos(limit):
        return v
    lateral = unit(v - axis * co, unit(axis.orthogonal()))
    return unit(axis * math.cos(limit) + lateral * math.sin(limit), axis)


def base_matrix(pb, basis, parent=None):
    """Rebuild a bone from an unmodified basis and the solved parent."""
    if pb.parent is None:
        return pb.bone.convert_local_to_pose(basis, pb.bone.matrix_local)
    return pb.bone.convert_local_to_pose(
        basis,
        pb.bone.matrix_local,
        parent_matrix=parent if parent is not None else pb.parent.matrix,
        parent_matrix_local=pb.parent.bone.matrix_local,
    )


def set_pose(pb, pose, parent):
    # Setting matrix directly for every child would require a depsgraph update
    # after each parent. Use the parent solution from this very iteration.
    if pb.parent is not None:
        kwargs = dict(
            parent_matrix=parent if parent is not None else pb.parent.matrix,
            parent_matrix_local=pb.parent.bone.matrix_local,
        )
    else:
        kwargs = {}
    local = pb.bone.convert_local_to_pose(pose, pb.bone.matrix_local, invert=True, **kwargs)
    q = local.to_quaternion()
    if pb.rotation_mode == "QUATERNION":
        if q.dot(pb.rotation_quaternion) < 0:
            q.negate()
        pb.rotation_quaternion = q
    elif pb.rotation_mode == "AXIS_ANGLE":
        axis, angle = q.to_axis_angle()
        pb.rotation_axis_angle = (angle, *axis)
    else:
        pb.rotation_euler = q.to_euler(pb.rotation_mode, pb.rotation_euler)


def profile(arm, pb):
    slots = arm.pose_spring.slots
    key = pb.spring_proxy.slot
    return slots.get(key) if key and slots.get(key) else (slots[0] if slots else None)


def snapshot(rig, names=None):
    bones = rig.pose.bones
    keys = [p.name for p in bones] if names is None else names
    return {k: bones[k].matrix_basis.copy() for k in keys if k in bones}


def restore(rig, state):
    for name, matrix in state.items():
        pb = rig.pose.bones.get(name)
        if pb:
            pb.matrix_basis = matrix


def allowed(a, b):
    return any(receive and send for receive, send in zip(a.receive, b.send))


def mask(bits):
    return sum(1 << idx for idx, val in enumerate(bits) if val)


class Shape:
    """A world-space volume. Capsules follow local Y. Box sizes are half extents."""

    __slots__ = ("key", "kind", "center", "q", "a", "b", "r", "size", "bound", "send", "receive", "dynamic")

    def __init__(self, pb, world, slot, dynamic=False):
        e = pb.spring_proxy
        length = pb.bone.length
        self.key = pb.name
        self.dynamic = dynamic
        self.kind = e.shape
        self.center = world @ (Vector(e.offset) * length)
        self.q = world.to_quaternion() @ e.rotation.to_quaternion()
        scale = tuple(abs(a) * length for a in world.to_scale())
        self.size = Vector(tuple(max(0.000001, h * s) for h, s in zip(e.size, scale)))
        self.r = self.size.x
        half = 0 if e.shape == "SPHERE" else max(0.0, self.size.y - self.r)
        arrow = self.q @ Y * half
        self.a, self.b = self.center - arrow, self.center + arrow
        self.bound = self.size.length if e.shape == "BOX" else half + self.r
        self.send = mask(slot.send)
        self.receive = mask(slot.receive)

    def sphere_contact(self, center, radius):
        p = center - self.center
        if p.length_squared > (self.bound + radius) ** 2:
            return None
        if self.kind == "BOX":
            local = self.q.conjugated() @ p
            nearest = Vector(tuple(min(a, max(-a, b)) for a, b in zip(self.size, local)))
            delta = local - nearest
            if delta.length_squared < 1e-16:
                gap, idx = min((self.size[j] - abs(local[j]), j) for j in range(3))
                delta[idx] = (gap + radius) * (1 if local[idx] >= 0 else -1)
                return self.q @ delta
            if delta.length >= radius:
                return None
            return self.q @ (delta.normalized() * (radius - delta.length))
        edge = self.b - self.a
        t = min(1.0, max(0.0, (center - self.a).dot(edge) / max(EPS * EPS, edge.length_squared)))
        diff = center - (self.a + edge * t)
        gap = radius + self.r - diff.length
        return unit(diff, self.q @ X) * gap if gap > 0 else None

    def samples(self):
        if self.kind == "BOX":
            n = self.size
            r = 0.68 * min(n)
            for x in (-1, 0, 1):
                for y in (-1, 0, 1):
                    for z in (-1, 0, 1):
                        if x or y or z:
                            local = Vector((x * (n.x - r), y * (n.y - r), z * (n.z - r)))
                            yield self.center + self.q @ local, r
        elif self.kind == "SPHERE":
            yield self.center, self.r
        else:
            count = min(20, max(2, math.ceil((self.b - self.a).length / (1.2 * self.r))))
            for i in range(count + 1):
                yield self.a.lerp(self.b, i / count), self.r


def field_acceleration(scene, pt, rig):
    settings = rig.pose_spring
    total = Vector(settings.wind)
    if settings.use_fields:
        for o in scene.objects:
            if o.type != "EMPTY" or not o.field or o.field.type not in {"WIND", "FORCE", "VORTEX"}:
                continue
            field = o.field
            if o.hide_viewport:
                continue
            rel = pt - o.matrix_world.translation
            if field.use_max_distance and rel.length > field.distance_max:
                continue
            scale = field.strength * settings.field_gain
            axis = o.matrix_world.to_quaternion() @ Z
            if field.type == "WIND":
                total += axis * scale
            else:
                dr = unit(rel if field.type == "FORCE" else axis.cross(rel), ZERO)
                total += dr * (scale / (1.0 + rel.length ** max(0.0, field.falloff_power)))
    return total


def accepts(pb):
    return not (
        pb.lock_rotation[:] == (True, True, True)
        or any(
            c.influence > 1e-5 and not c.mute and c.type not in {"LIMIT_SCALE", "LIMIT_LOCATION"}
            for c in pb.constraints
        )
    )


class System:
    """One independent session per armature. Never write to animation data."""

    def __init__(self, obj, scene):
        self.arm, self.scene = obj, scene
        cfg = obj.pose_spring
        if not cfg.slots:
            raise ValueError("请先建立参数组")
        if any(abs(k) < 1e-6 or k < 0 for k in obj.scale):
            raise ValueError("请先应用骨架的负缩放或零缩放")
        scl = obj.matrix_world.to_scale()
        if max(scl) - min(scl) > max(scl) * 0.0005:
            raise ValueError("骨架缩放不一致，请先应用缩放")
        self.fixed, self.keys, self.omitted = [], [], []
        for pb in obj.pose.bones:
            e = pb.spring_proxy
            if not e.enabled:
                continue
            if e.role == "FIXED":
                self.fixed.append(pb.name)
            elif e.role == "SWING" and accepts(pb):
                self.keys.append(pb.name)
            elif e.role == "SWING":
                self.omitted.append(pb.name)
        self.keys.sort(key=lambda k: len(obj.pose.bones[k].parent_recursive))
        if not self.keys:
            raise ValueError("请先给可旋转的骨骼添加摆动代理。受其他旋转约束驱动的骨骼会跳过")
        self.start = snapshot(obj, self.keys)
        self.base = self.start.copy()
        self.pos, self.vel = {}, {}
        self.reset()
        self.last_frame = scene.frame_current
        self.contacts = 0
        self.pinned = {}
        self.done = False

    def reset(self):
        mw = self.arm.matrix_world
        for k in self.keys:
            self.pos[k] = mw @ self.arm.pose.bones[k].tail
            self.vel[k] = ZERO.copy()

    def read_frame(self):
        self.base = snapshot(self.arm, self.keys)

    def _solution(self, pose, line, aim):
        rot = aim.rotation_difference(line).to_matrix().to_4x4()
        mat = rot @ pose
        mat.translation = pose.translation
        return mat

    def _collide(self, pb, pose, aim, head, direction, length, limit, slot, obstacles):
        if not obstacles:
            return direction
        shape = Shape(pb, self._solution(pose, direction, aim), slot, True)
        near = [
            s
            for s in obstacles
            if s.key != pb.name
            and (shape.receive & s.send)
            and (s.center - shape.center).length_squared < (shape.bound + s.bound) ** 2
            and not (
                s.dynamic and ((pb.parent and s.key == pb.parent.name) or self.arm.pose.bones[s.key].parent == pb)
            )
        ]
        if not near:
            return direction
        largest, vector = 0.0, ZERO.copy()
        for point, radius in shape.samples():
            lever = min(1.1, (point - head).dot(direction) / length)
            if lever < 0.075:
                continue
            for ob in near:
                fix = ob.sphere_contact(point, radius)
                if fix is None:
                    continue
                fix -= direction * fix.dot(direction)
                depth = fix.length / max(lever, 0.22)
                if depth > largest:
                    largest = depth
                    vector = fix / max(lever, 0.22)
        if largest:
            direction = cap_direction(direction + vector / length, aim, limit)
            self.contacts += 1
        return direction

    def advance(self, dt):
        arm = self.arm
        settings = arm.pose_spring
        n = max(1, min(16, int(math.ceil(dt * settings.hz - 1e-6))))
        h = min(dt / n, 1.0 / 30)
        if h <= 0:
            return
        poses = arm.pose.bones
        mw = arm.matrix_world.copy()
        inv = mw.inverted_safe()
        gravity = self.scene.gravity.copy() if self.scene.use_gravity else ZERO.copy()
        fixed = [Shape(poses[k], mw @ poses[k].matrix, profile(arm, poses[k])) for k in self.fixed]
        slots = {k: profile(arm, poses[k]) for k in self.keys}
        order = self.keys
        dynamic = {}
        if settings.self_contact:
            dynamic = {k: Shape(poses[k], mw @ poses[k].matrix, slots[k], True) for k in order}
        self.contacts = 0
        for _ in range(n):
            solved = {}
            for k in order:
                pb, s = poses[k], slots[k]
                par = solved.get(pb.parent.name) if pb.parent else None
                if s.reference == "CAPTURE" and pb.spring_proxy.saved:
                    local = self.base[k].copy()
                    ref = Quaternion(tuple(pb.spring_proxy.target))
                    local = Matrix.LocRotScale(local.to_translation(), ref, local.to_scale())
                elif s.reference == "REST":
                    loc = self.base[k]
                    local = Matrix.LocRotScale(loc.translation, Quaternion(), loc.to_scale())
                elif s.reference == "START":
                    local = self.start[k]
                else:
                    local = self.base[k]
                target = mw @ base_matrix(pb, local, par)
                root = target.translation
                seg = target.to_3x3() @ (Y * pb.bone.length)
                length = max(seg.length, 1e-7)
                aim = unit(seg)
                pos = self.pos[k]
                goal = root + seg
                # Inertial Verlet prediction and implicit angular spring projection.
                ext = gravity * (1.0 - s.compensation) * s.gravity + field_acceleration(self.scene, pos, arm) * s.wind
                predicted = pos + self.vel[k] * (h * math.exp(-h * s.drag)) + ext * (h * h)
                strength = (2 * math.pi * s.frequency * h) ** 2 / max(0.01, s.mass)
                next_pt = (predicted + goal * strength) / (1.0 + strength)
                if k in self.pinned:
                    next_pt = self.pinned[k]
                direction = cap_direction(next_pt - root, aim, s.limit)
                obs = fixed + list(dynamic.values()) if dynamic else fixed
                if obs and settings.contacts:
                    for _it in range(settings.iterations):
                        changed = self._collide(pb, target, aim, root, direction, length, s.limit, s, obs)
                        if (changed - direction).length_squared < 1.0e-13:
                            break
                        direction = changed
                new = root + direction * length
                velocity = (new - pos) / h
                vlim = length * 36
                if velocity.length > vlim:
                    velocity = velocity.normalized() * vlim
                self.pos[k] = new
                self.vel[k] = velocity
                world = self._solution(target, direction, aim)
                solved[k] = inv @ world
                if dynamic:
                    dynamic[k] = Shape(pb, world, s, True)
        for k in order:
            pb = poses[k]
            set_pose(pb, solved[k], solved.get(pb.parent.name) if pb.parent else None)
        self.poses = solved

    def revert(self):
        restore(self.arm, self.start)

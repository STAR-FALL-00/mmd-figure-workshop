# SPDX-License-Identifier: GPL-3.0-or-later
"""A local, pose-mode tip manipulator. No IK objects or generated bones.

Use the actual evaluated bone heads and parent transforms. A PMX parent tail
and its child's pivot often do not coincide. A connected-points IK model
would deform these gaps. Restrict updates to swing, preserve twist, and use
a damped 3 x 3 end-effector solve. Each pointer sample starts at invocation.
"""

import math
from mathutils import Vector, Matrix, Quaternion
from . import engine


def swing(pb):
    return pb and pb.spring_proxy.enabled and pb.spring_proxy.role == "SWING" and engine.accepts(pb)


def chain(pb, n):
    seq = []
    if swing(pb):
        slot = pb.spring_proxy.slot
        while len(seq) < n and swing(pb) and pb.spring_proxy.slot == slot:
            seq.append(pb)
            pb = pb.parent
    return list(reversed(seq))


def ends(arm):
    # Single pass, no per-pose-bone .children traversal on large rigs.
    src = [p for p in arm.pose.bones if swing(p)]
    roots = {p.parent.name for p in src if p.parent and p.parent.spring_proxy.slot == p.spring_proxy.slot}
    return sorted((p for p in src if p.name not in roots), key=lambda p: (p.spring_proxy.slot, p.name))


class Stroke:
    def __init__(self, ctx, pb):
        self.ctx = ctx
        self.o = ctx.object
        self.cfg = self.o.pose_spring
        self.bones = chain(pb, self.cfg.reach)
        if not self.bones:
            raise ValueError("从「选末端」选一条骨链，或激活一根可旋转的摆动骨")
        self.sim = engine.System(self.o, ctx.scene)
        self.names = [p.name for p in self.bones]
        self.before = engine.snapshot(self.o, self.names)
        self.mw = self.o.matrix_world.copy()
        self.inv = self.mw.inverted_safe()
        self.at = self.mw @ pb.tail
        self.slots = [engine.profile(self.o, p) for p in self.bones]
        self.limit = [s.limit for s in self.slots]
        self.span = sum((self.mw.to_3x3() @ (p.tail - p.head)).length for p in self.bones)
        if self.span < 0.000001:
            raise ValueError("骨链过短")
        self.obstacles = []
        if self.cfg.contacts:
            for name in self.sim.fixed + (self.sim.keys if self.cfg.self_contact else []):
                if name in self.names:
                    continue
                p = self.o.pose.bones[name]
                if any(x.name in self.names for x in p.parent_recursive):
                    continue
                self.obstacles.append(
                    engine.Shape(p, self.mw @ p.matrix, engine.profile(self.o, p), name in self.sim.keys)
                )
        self.moved = False
        self.tip = self.at.copy()
        self.error = 0.0
        # Favour distributed bends. Larger reach at the root already provides leverage.
        self.weight = [0.53 + 0.47 * (j + 1) / len(self.bones) for j in range(len(self.bones))]

    def restore(self):
        engine.restore(self.o, self.before)
        self.ctx.view_layer.update()
        self.moved = False

    def forward(self, axes):
        """Project angular limits and approximate capsule contacts root to tip."""
        parent = None
        local = []
        worlds = []
        for j, p in enumerate(self.bones):
            base = self.mw @ engine.base_matrix(p, self.before[p.name], parent)
            q = base.to_quaternion()
            root = base.translation
            aim = engine.unit(base.to_3x3() @ engine.Y)
            d = engine.cap_direction(q @ axes[j], aim, self.limit[j])
            if self.obstacles:
                length = max(0.0000001, (base.to_3x3() @ (engine.Y * p.bone.length)).length)
                for _ in range(min(5, self.cfg.iterations)):
                    changed = self.sim._collide(
                        p, base, aim, root, d, length, self.limit[j], self.slots[j], self.obstacles
                    )
                    if (changed - d).length_squared < 1.0e-13:
                        break
                    d = changed
            local.append(q.conjugated() @ d)
            world = self.sim._solution(base, d, aim)
            worlds.append(world)
            parent = self.inv @ world
        return worlds, local, worlds[-1] @ (engine.Y * self.bones[-1].bone.length)

    def place(self, target):
        if (target - self.at).length < self.span * 1e-6:
            self.restore()
            self.tip = self.at.copy()
            self.error = 0.0
            return self.tip
        axes = [engine.Y.copy() for _ in self.bones]
        best = float("inf")
        damp = (self.span * 0.068) ** 2
        for it in range(12):
            mats, axes, tip = self.forward(axes)
            delta = target - tip
            err = delta.length
            if err < best:
                best = err
                output = mats
                if best < self.span * 0.00018:
                    break
            elif it >= 5 and err > best * 1.1:
                break
            # Solve (JJ' + mu I) * force = delta. The columns are endpoint
            # derivatives of a unit rotation about the swing-only axes.
            g = [[damp if i == a else 0.0 for a in range(3)] for i in range(3)]
            cache = []
            for j, m in enumerate(mats):
                r = tip - m.translation
                q = m.to_quaternion()
                for u in (engine.X, engine.Z):
                    ax = q @ u
                    v = ax.cross(r)
                    cache.append((j, ax, v))
                    for a in range(3):
                        for b in range(3):
                            g[a][b] += v[a] * v[b] * self.weight[j]
            force = Matrix(g).inverted_safe() @ delta
            spin = [Vector((0.0, 0.0, 0.0)) for _ in mats]
            for j, ax, v in cache:
                spin[j] += ax * (self.weight[j] * v.dot(force))
            for j, m in enumerate(mats):
                theta = spin[j].length
                if theta < 1e-8:
                    continue
                ori = m.to_quaternion() @ engine.Y.rotation_difference(axes[j]).conjugated()
                bend = Quaternion(spin[j].normalized(), min(0.235, theta * 0.83))
                axes[j] = engine.cap_direction(ori.conjugated() @ (bend @ (ori @ axes[j])), engine.Y, self.limit[j])
        parent = None
        for p, world in zip(self.bones, output):
            mat = self.inv @ world
            engine.set_pose(p, mat, parent)
            parent = mat
        self.ctx.view_layer.update()
        self.tip = self.mw @ self.bones[-1].tail
        self.error = (self.tip - target).length
        self.moved = (self.tip - self.at).length > self.span * 1.0e-5
        return self.tip

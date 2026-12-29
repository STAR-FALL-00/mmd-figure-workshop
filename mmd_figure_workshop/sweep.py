# SPDX-License-Identifier: GPL-3.0-or-later
"""Continuous linear assembly check using separating axes on triangle pairs.
Projection hierarchy is orthogonal to the motion; no swept mesh approximation.
Only translation, never silently used for rotations. Times in displacement millimetres.
"""

import numpy as np
from .solid import frame, extract
from .core import norm, unit


def _intervals(a, b, distance, tol, skip):
    """a translates along local +Z. Surface contact within tol is conservative."""
    e = np.roll(a, -1, axis=1) - a
    f = np.roll(b, -1, axis=1) - b
    n = np.cross(e[:, 0], e[:, 1])
    m = np.cross(f[:, 0], f[:, 1])
    low = np.full(len(a), skip, float)
    high = np.full(len(a), distance, float)

    def constrain(axis):
        length = norm(axis)
        direction = axis / np.maximum(length[:, None], 1.0e-22)
        vel = direction[:, 2]
        pa = np.einsum("ijk,ik->ij", a, direction)
        pb = np.einsum("ijk,ik->ij", b, direction)
        start = pb.min(1) - pa.max(1) - tol
        end = pb.max(1) - pa.min(1) + tol
        fixed = np.abs(vel) < 1.0e-14
        invalid = fixed & ((start > 0) | (end < 0)) & (length > 1.0e-17)
        high[invalid] = -1.0
        r = np.where(fixed, 1.0, vel)
        l = start / r
        u = end / r
        np.maximum(low, np.minimum(l, u), out=low, where=~fixed)
        np.minimum(high, np.maximum(l, u), out=high, where=~fixed)

    constrain(n)
    constrain(m)
    for i in range(3):
        for j in range(3):
            constrain(np.cross(e[:, i], f[:, j]))
    # Extra in-plane separating axes are necessary for coplanar triangles.
    for i in range(3):
        constrain(np.cross(n, e[:, i]))
        constrain(np.cross(m, f[:, i]))
    return low, high


def linear(moving, stationary, axis, distance, tolerance=2e-7, skip=None, budget=6500000):
    import shapely

    if distance < 0:
        axis = -np.asarray(axis)
        distance = -distance
    if distance < 1.0e-6:
        raise ValueError("装入距离太小")
    R = frame(axis)
    a, f = extract(moving)
    b, g = extract(stationary)
    a = (a @ R)[f]
    b = (b @ R)[g]
    skip = min(0.000003, distance * 1e-5) if skip is None else float(skip)
    la = a.min(1)
    ha = a.max(1)
    lb = b.min(1)
    hb = b.max(1)
    boxes = shapely.box(lb[:, 0] - tolerance, lb[:, 1] - tolerance, hb[:, 0] + tolerance, hb[:, 1] + tolerance)
    tree = shapely.STRtree(boxes)
    first = None
    last = None
    sample = None
    cnt = 0
    tested = 0
    complete = True
    for i in range(0, len(a), 256):
        box = shapely.box(
            la[i : i + 256, 0] - tolerance,
            la[i : i + 256, 1] - tolerance,
            ha[i : i + 256, 0] + tolerance,
            ha[i : i + 256, 1] + tolerance,
        )
        x, y = tree.query(box)
        x += i
        keep = (la[x, 2] + skip <= hb[y, 2] + tolerance) & (lb[y, 2] <= ha[x, 2] + distance + tolerance)
        x = x[keep]
        y = y[keep]
        if len(x) + tested > budget:
            complete = False
            break
        tested += len(x)
        for j in range(0, len(x), 16384):
            ka = x[j : j + 16384]
            kb = y[j : j + 16384]
            lo, hi = _intervals(a[ka], b[kb], distance, tolerance, skip)
            hit = lo <= hi
            if not hit.any():
                continue
            idx = np.where(hit, lo, np.inf).argmin()
            cnt += int(hit.sum())
            if first is None or float(lo[idx]) < first:
                sample = [int(ka[idx]), int(kb[idx])]
                first = float(lo[idx])
            last = max(last or 0.0, float(hi[hit].max()))
    return dict(
        method="连续平移 · 三角形分离轴",
        pairs=tested,
        complete=complete,
        contacts=cnt,
        tolerance_mm=tolerance,
        seat_excluded_mm=skip,
        first_mm=first,
        last_mm=last,
        example_pair=sample,
        clear=bool(complete and not cnt),
    )

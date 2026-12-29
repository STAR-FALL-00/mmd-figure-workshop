# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only PMX 2.0 / 2.1 arrays, PMX coordinates and source triangle indices."""

from pathlib import Path
import struct
from types import SimpleNamespace
import numpy as np


def read(path):
    return parse(Path(path).read_bytes(), path)


def parse(data, path=""):
    try:
        return _parse(data, path)
    except (struct.error, IndexError, KeyError, OverflowError, AssertionError) as e:
        raise ValueError("PMX 数据截断或索引无效 " + str(path)) from e


def _parse(data, path):
    if len(data) < 17 or data[8] < 8 or data[9] not in (0, 1) or data[10] > 4 or not set(data[11:17]) <= {1, 2, 4}:
        raise ValueError("PMX 索引头无效")
    if data[:4] != b"PMX ":
        raise ValueError("not PMX " + str(path))
    r = SimpleNamespace(path=Path(path), version=struct.unpack_from("<f", data, 4)[0])
    enc, extra, vi, ti, mi, bi, mo, ri = data[9:17]
    p = 9 + data[8]

    def take(fmt):
        nonlocal p
        a = struct.unpack_from("<" + fmt, data, p)
        p += struct.calcsize("<" + fmt)
        return a[0] if len(a) == 1 else a

    def length(limit=500000):
        n = take("i")
        if n < 0 or n > limit or n > len(data) - p:
            raise ValueError("PMX 记录计数无效")
        return n

    def string():
        nonlocal p
        n = take("i")
        if n < 0 or p + n > len(data):
            raise ValueError((n, p))
        p += n
        return data[p - n : p].decode("utf8" if enc else "utf-16le", errors="replace").strip("\0")

    r.name = string()
    r.en = string()
    r.info = string()
    r.info_en = string()
    bformat = {1: "b", 2: "h", 4: "i"}[bi]
    tf = {1: "b", 2: "h", 4: "i"}[ti]
    nv = take("i")
    if not 0 < nv <= min(4000000, len(data) // 37):
        raise ValueError("PMX 顶点数无效")
    offsets = np.empty(nv, np.int64)
    kind = np.empty(nv, np.uint8)
    ext = 32 + extra * 16
    sz = [bi, 2 * bi + 4, 4 * bi + 16, 2 * bi + 40, 4 * bi + 16]
    for k in range(nv):
        offsets[k] = p
        flag = data[p + ext]
        kind[k] = flag
        p += ext + 5 + sz[flag]

    def get(idx, d, n):
        dt = np.dtype(d)
        return np.lib.stride_tricks.as_strided(
            np.frombuffer(data, dtype=np.uint8),
            shape=(len(data) - n * dt.itemsize + 1, n * dt.itemsize),
            strides=(1, 1),
            writeable=False,
        )[idx].view(dt)

    v = get(offsets, "<f4", 8)
    r.v = v[:, :3].copy()
    r.n = v[:, 3:6].copy()
    r.uv = v[:, 6:8].copy()
    j = r.j = np.full((nv, 4), -1, np.int32)
    w = r.w = np.zeros((nv, 4), np.float32)
    for ks, nb in [([0], 1), ([1, 3], 2), ([2, 4], 4)]:
        select = np.isin(kind, ks)
        start = offsets[select] + ext + 1
        if not len(start):
            continue
        j[select, :nb] = get(start, "<i" + str(bi), nb)
        if nb == 1:
            w[select, 0] = 1
        elif nb == 2:
            w[select, 0] = get(start + 2 * bi, "<f4", 1)[:, 0]
            w[select, 1] = 1 - w[select, 0]
        else:
            w[select] = get(start + 4 * bi, "<f4", 4)
    count = length(36000000)
    if not count or count % 3:
        raise ValueError("PMX 面数无效")
    r.f = np.frombuffer(data, dtype="<u" + str(vi), count=count, offset=p).astype(np.int32).reshape(-1, 3)
    p += vi * count
    if r.f.max() >= nv or r.f.min() < 0:
        raise ValueError("顶点越界")
    r.tex = [string().replace("\\", "/") for _ in range(length())]
    r.mats = []
    start = 0
    for k in range(length()):
        mat = {"name": string(), "en": string(), "color": take("4f")}
        p += 28
        mat["flags"] = take("B")
        p += 20
        idx = take(tf)
        mat["tex"] = r.tex[idx] if 0 <= idx < len(r.tex) else ""
        p += ti + 1
        toon = take("B")
        p += 1 if toon else ti
        note = string()
        nc = take("i")
        if not 0 <= nc <= count or nc % 3:
            raise ValueError("材质面数无效")
        mat.update(note=note, start=start, count=nc // 3)
        start += mat["count"]
        r.mats.append(mat)
    if start != len(r.f):
        raise ValueError("材质面数不符")
    r.bones = []
    for k in range(length()):
        bone = dict(
            name=string(), en=string(), pos=take("3f"), parent=take(bformat), layer=take("i"), flags=take("H")
        )
        r.bones.append(bone)
        flags = bone["flags"]
        if flags & 1:
            bone["end"] = take(bformat)
        else:
            bone["tip"] = take("3f")
        if flags & 0x300:
            p += bi + 4
        if flags & 0x400:
            bone["fixed_axis"] = take("3f")
        if flags & 0x800:
            bone["frame"] = take("6f")
        if flags & 0x2000:
            p += 4
        if flags & 0x20:
            bone["target"] = take(bformat)
            p += 8
            bone["ik"] = []
            for l in range(length()):
                ix = take(bformat)
                bone["ik"].append([ix, take("6f") if take("B") else None])
    r.morph_count = length(100000)
    r.morphs = {}
    r.morph_meta = []
    for k in range(r.morph_count):
        name = string()
        string()
        panel, typ, n = take("BBi")
        if not 0 <= n <= 12000000 or typ > 10:
            raise ValueError("变形记录无效")
        md = dict(name=name, kind=typ, panel=panel, n=n)
        if typ == 2:
            elems = np.frombuffer(
                data,
                dtype=[("idx", "<i" + str(bi)), ("translation", "<f4", 3), ("rotation", "<f4", 4)],
                count=n,
                offset=p,
            )
            md["targets"] = list(map(int, elems["idx"]))
        r.morph_meta.append(md)
        if typ == 1:
            a = np.frombuffer(data, dtype=[("idx", "<u" + str(vi)), ("vec", "<f4", 3)], count=n, offset=p)
            r.morphs[name] = a
        p += (
            n
            * [mo + 4, vi + 12, bi + 28, vi + 16, vi + 16, vi + 16, vi + 16, vi + 16, mi + 113, mo + 4, ri + 25][typ]
        )
    for _ in range(length()):
        string()
        string()
        p += 1
        for k in range(length()):
            p += (mo if take("B") else bi) + 1
    r.rigids = []
    for k in range(length()):
        rec = dict(
            name=string(),
            en=string(),
            bone=take(bformat),
            group=take("B"),
            exclude=take("H"),
            shape=take("B"),
            size=take("3f"),
            position=take("3f"),
            rotation=take("3f"),
            phys=take("5f"),
            mode=take("B"),
        )
        r.rigids.append(rec)
    r.links = []
    for k in range(length()):
        rec = dict(name=string(), en=string(), kind=take("B"), pair=take({1: "2b", 2: "2h", 4: "2i"}[ri]))
        for z in ["point", "rotation", "posMin", "posMax", "angMin", "angMax", "springPos", "springAng"]:
            rec[z] = take("3f")
        r.links.append(rec)
    r.bytes_remaining = len(data) - p
    if p > len(data) or len(r.bones) > 65000:
        raise ValueError("PMX 文件长度或骨数异常")
    if not all(np.isfinite(x).all() for x in (r.v, r.n, r.uv, r.w)):
        raise ValueError("PMX 坐标或权重无效")
    if np.max(np.abs(r.v)) > 1e6:
        raise ValueError("PMX 空间范围异常")
    r.weight_kind = kind
    return r

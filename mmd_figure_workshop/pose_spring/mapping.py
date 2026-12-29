# SPDX-License-Identifier: GPL-3.0-or-later
"""Read PMX bone/collider records without importing scene data or touching texture paths."""

import math, os, struct, statistics, unicodedata
from mathutils import Vector, Matrix
from . import setup
from .engine import accepts


def member_names(filepath):
    import zipfile

    with zipfile.ZipFile(filepath) as src:
        return [
            m.filename
            for m in src.infolist()
            if m.filename.lower().endswith(".pmx") and not m.is_dir() and "__MACOSX/" not in m.filename
        ]


def load_pmx(filepath, member=""):
    limit = 512 * 1024 * 1024
    if str(filepath).lower().endswith(".zip"):
        import zipfile

        items = member_names(filepath)
        if not items:
            raise ValueError("压缩包里没有 PMX")
        if not member and len(items) == 1:
            member = items[0]
        if member not in items:
            raise ValueError("请选择包内模型")
        with zipfile.ZipFile(filepath) as src:
            info = src.getinfo(member)
            if info.file_size > limit:
                raise ValueError("PMX 文件超过 512 MB")
            with src.open(info) as fp:
                data = fp.read(limit + 1)
    else:
        if os.path.getsize(filepath) > limit:
            raise ValueError("PMX 文件超过 512 MB")
        with open(filepath, "rb") as fp:
            data = fp.read(limit + 1)
    if len(data) > limit:
        raise ValueError("PMX 文件超过 512 MB")
    if data[:4] != b"PMX " or len(data) < 17 or data[8] < 8:
        raise ValueError("请输入 PMX 2.x 格式")
    coding, ext, vi, ti, mi, bi, mo, ri = data[9:17]
    if coding > 1 or ext > 4 or any(i not in (1, 2, 4) for i in (vi, ti, mi, bi, mo, ri)):
        raise ValueError("PMX 头部索引不合法")
    pos = 9 + data[8]

    def skip(n):
        nonlocal pos
        if n < 0 or pos + n > len(data):
            raise ValueError("PMX 区块长度错误")
        pos += n

    def read(fmt):
        start = pos
        skip(struct.calcsize("<" + fmt))
        vals = struct.unpack_from("<" + fmt, data, start)
        return vals[0] if len(vals) == 1 else vals

    def count(limit=10_000_000):
        n = read("i")
        if not 0 <= n <= limit:
            raise ValueError("PMX 记录数量超过范围")
        return n

    def string(keep=False):
        length = count(32_000_000)
        skip(length)
        if keep:
            return data[pos - length : pos].decode("utf-8" if coding else "utf-16le", errors="replace").strip("\x00")

    for _ in range(4):
        string()
    sizes = (bi, 2 * bi + 4, 4 * bi + 16, 2 * bi + 40, 4 * bi + 16)
    for _ in range(count()):
        skip(32 + ext * 16)
        skip(sizes[read("B")] + 4)
    skip(vi * count(200_000_000))
    for _ in range(count(100_000)):
        string()
    for _ in range(count(100_000)):
        string()
        string()
        skip(66 + 2 * ti)
        skip(1 if read("B") else ti)
        string()
        skip(4)
    bones = []
    for _ in range(count(100_000)):
        name = string(True)
        en = string(True)
        coord = read("3f")
        parent = read({1: "b", 2: "h", 4: "i"}[bi])
        bones.append(dict(name=name, en=en, pos=coord, parent=parent))
        skip(4)
        flag = read("H")
        skip(bi if flag & 1 else 12)
        if flag & 0x300:
            skip(bi + 4)
        if flag & 0x400:
            skip(12)
        if flag & 0x800:
            skip(24)
        if flag & 0x2000:
            skip(4)
        if flag & 0x20:
            skip(bi + 8)
            for _ in range(count()):
                skip(bi)
                if read("B"):
                    skip(24)
    morph = (mo + 4, vi + 12, bi + 28, vi + 16, vi + 16, vi + 16, vi + 16, vi + 16, mi + 113, mo + 4, ri + 25)
    for _ in range(count(100_000)):
        string()
        string()
        skip(1)
        skip(morph[read("B")] * count())
    for _ in range(count(100_000)):
        string()
        string()
        skip(1)
        for _ in range(count()):
            skip(mo if read("B") else bi)
    records = []
    for _ in range(count(100_000)):
        name = string(True)
        string()
        records.append(
            dict(
                name=name,
                bone=read({1: "b", 2: "h", 4: "i"}[bi]),
                group=read("B"),
                exclude=read("H"),
                shape=read("B"),
                size=read("3f"),
                position=read("3f"),
                rotation=read("3f"),
                phys=read("5f"),
                mode=read("B"),
            )
        )
    return bones, records


def xyz(val):
    return Vector((val[0], val[2], val[1]))


def normalize(key):
    return unicodedata.normalize("NFKC", key.strip())


def names(arm):
    table = {}
    for p in arm.pose.bones:
        for tag in (p.name, p.bone.get("mmd_name", ""), getattr(getattr(p, "mmd_bone", None), "name_j", "")):
            if tag:
                table[normalize(tag)] = p
    return table


def scale_for(bones, joints):
    al = []
    for idx, pb in joints.items():
        parent = bones[idx]["parent"]
        if parent in joints:
            gap = (xyz(bones[idx]["pos"]) - xyz(bones[parent]["pos"])).length
            delta = (pb.bone.head_local - joints[parent].bone.head_local).length
            if gap > 0.06 and delta > 1.0e-6:
                al.append(delta / gap)
    if not al:
        raise ValueError("匹配的骨骼不足，请检查名称或手动输入缩放比例")
    return statistics.median(al)


def selector(name):
    n = name.lower()
    if "wing" in n or "羽" in n:
        return "WING"
    if "skirt" in n or "スカート" in n:
        return "SKIRT"
    if any(k in n for k in ("tie", "ribbon", "sui", "紐", "リボン", "布")):
        return "TAPE"
    return "HAIR"


def apply_record(rec, src, pb, slot, scale):
    shape = ("SPHERE", "BOX", "CAPSULE")[rec["shape"]]
    role = "SWING" if rec["mode"] else "FIXED"
    e = setup.assign(pb, slot, role, shape)
    local = pb.bone.matrix_local.to_quaternion().inverted()
    ratio = scale / max(1.0e-6, pb.bone.length)
    e.offset = (local @ (xyz(rec["position"]) - xyz(src["pos"]))) * ratio
    x, y, z = rec["rotation"]
    # Apply PMX Y-X-Z, exchange the up and depth axes. The collider's Y
    # remains the long axis, so flip local depth to retain handedness.
    ori = Matrix.Rotation(y, 3, "Y") @ Matrix.Rotation(x, 3, "X") @ Matrix.Rotation(z, 3, "Z")
    axes = Matrix([xyz(ori.col[0]), xyz(ori.col[1]), -xyz(ori.col[2])]).transposed()
    e.rotation = (local @ axes.to_quaternion()).to_euler()
    r, h, w = (abs(v) * ratio for v in rec["size"])
    if shape == "SPHERE":
        e.size = (r, r, r)
    elif shape == "BOX":
        e.size = (r, h, w)
    else:
        e.size = (r, h * 0.5 + r, r)
    return e


def assign_pmx(arm, bones, recs, selection=None, scale=0.0, helpers=False, replace=False, body=True):
    table = names(arm)
    joints = {i: table[normalize(a["name"])] for i, a in enumerate(bones) if normalize(a["name"]) in table}
    if not joints:
        raise ValueError("骨骼名称无法对上，请在原模型的骨架上操作")
    scale = scale or scale_for(bones, joints)
    if not math.isfinite(scale) or scale <= 0.0:
        raise ValueError("缩放比例必须大于零")
    match = {}
    for rec in recs:
        idx = rec["bone"]
        pb = joints.get(idx)
        if pb is None or rec["mode"] not in (0, 1, 2) or rec["shape"] not in (0, 1, 2) or rec["group"] >= 16:
            continue
        if selection is not None and pb.name not in selection or not body and not rec["mode"]:
            continue
        if not helpers and pb.name.endswith(("+", "＋")):
            continue
        if rec["mode"] and not accepts(pb) or pb.spring_proxy.enabled and not replace:
            continue
        if not all(math.isfinite(x) for x in (*rec["size"], *rec["position"], *rec["rotation"], *bones[idx]["pos"])):
            continue
        # Prefer the primary named volume to duplicate auxiliary volumes.
        rank = (normalize(rec["name"]) == normalize(bones[idx]["name"]), max(rec["size"]))
        if pb.name not in match or rank > match[pb.name][0]:
            match[pb.name] = (rank, pb, idx, rec)
    if not match:
        raise ValueError("没有可导入的代理。请检查选区、已有代理和辅助骨过滤")
    swing = 0
    for _, pb, idx, a in match.values():
        preset = selector(pb.name) if a["mode"] else "BODY"
        label = "PMX %02d · %s · %04X" % (a["group"] + 1, setup.PRESETS[preset][0], a["exclude"])
        slot = setup.slot_for(arm, preset, label)
        slot.send = tuple(j == a["group"] for j in range(16))
        slot.receive = tuple(not (1 << j) & a["exclude"] for j in range(16))
        e = apply_record(a, bones[idx], pb, slot, scale)
        swing += int(e.role == "SWING")
    return dict(
        matched=len(match), swing=swing, static=len(match) - swing, skipped=len(recs) - len(match), scale=scale
    )


def member_label(item):
    """Keep ZIP keys unchanged. Legacy Chinese ZIPs may have CP437 preview names."""
    key = item.filename
    if item.flag_bits & 2048 or key.isascii():
        return key
    try:
        raw = key.encode("cp437")
    except UnicodeError:
        return key
    for charset in ("utf-8", "gb18030", "cp932"):
        try:
            return raw.decode(charset)
        except UnicodeError:
            pass
    return key


def choices(arm, filepath, paths):
    """Pair enum identifiers with the ORIGINAL zip member indices even after sorting."""
    import zipfile

    refs = set(names(arm))
    total = max(1, len(arm.pose.bones))
    options = []
    with zipfile.ZipFile(filepath) as z:
        files = [z.getinfo(path) for path in paths]
        hint = [member_label(s).replace("\\", "/") for s in files]
        affordable = len(files) <= 10 and sum(x.file_size for x in files) <= 128 * 1024 * 1024
    for i, (item, fname) in enumerate(zip(files, hint)):
        title = fname.rsplit("/", 1)[-1]
        if sum(k.rsplit("/", 1)[-1] == title for k in hint) > 1:
            title = "/".join(fname.split("/")[-2:])
        meta = fname
        score = (0.0, 0)
        if affordable:
            try:
                bones, records = load_pmx(filepath, item.filename)
                common = {normalize(v["name"]) for v in bones} & refs
                n = len(common)
                score = (2 * n / max(1, total + len(bones)), n)
                summary = "同名 %d / %d　刚体 %d" % (n, len(bones), len(records))
                title = title + "　·　" + summary
                meta = fname + "\n" + summary + "。按骨名估算，仍需核对服装和版本"
            except Exception as err:
                title += "  ·  读取失败"
                meta = fname + "\n" + str(err)
                score = (-1.0, 0)
        options.append((score, (str(i), title, meta)))
    return [v for _, v in sorted(options, key=lambda pair: pair[0], reverse=True)]

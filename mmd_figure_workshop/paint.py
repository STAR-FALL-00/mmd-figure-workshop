# SPDX-License-Identifier: GPL-3.0-or-later
"""Texture-aware, area-weighted palette assignment. Never paints the original PMX."""

from pathlib import Path
import csv, io, json
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from .core import valid, unit, norm, table, write, save, read_json, hexcolor, linear, srgb, rgb, safe_name
from . import solid as so


def image_of(m):
    if m and m.node_tree:
        active = m.node_tree.nodes.active
        if active and active.type == "TEX_IMAGE" and active.image:
            return active.image
        for n in m.node_tree.nodes:
            if n.type == "TEX_IMAGE" and n.image:
                return n.image
    return None


def bitmap(m):
    """Unmodified sRGB image, accounting for Blender's flipped V."""
    im = image_of(m)
    if im:
        try:
            if im.packed_file:
                src = io.BytesIO(im.packed_file.data)
            else:
                import bpy

                src = bpy.path.abspath(im.filepath, library=im.library)
            with Image.open(src) as q:
                if q.width * q.height > 96000000:
                    raise ValueError("图像过大")
                return np.array(q.convert("RGBA"), np.uint8)
        except (OSError, ValueError):
            w, h = im.size
            if not 0 < w * h < 96000000:
                raise ValueError("贴图丢失或分辨率过大")
            b = np.empty(w * h * 4, "f")
            im.pixels.foreach_get(b)
            b = b.reshape(h, w, 4)[::-1]
            b[:, :, :3] = srgb(b[:, :, :3])
            return np.rint(np.clip(b, 0, 1) * 255).astype(np.uint8)
    return None


def sample(bitmap, uv):
    """Bilinear, repeated coordinates. Blender UV -> top left pixel."""
    h, w = bitmap.shape[:2]
    u = uv[..., 0] * w - 0.5
    v = (1.0 - uv[..., 1]) * h - 0.5
    x = np.floor(u).astype(np.int64)
    y = np.floor(v).astype(np.int64)
    fx = (u - x)[..., None].astype(np.float32)
    fy = (v - y)[..., None].astype(np.float32)
    return (
        (1 - fy) * ((1 - fx) * bitmap[y % h, x % w] + fx * bitmap[y % h, (x + 1) % w])
        + fy * ((1 - fx) * bitmap[(y + 1) % h, x % w] + fx * bitmap[(y + 1) % h, (x + 1) % w])
    ) / 255.0


def color_slot(m):
    return np.clip(srgb(np.array(m.diffuse_color[:3])) if m else [0.81, 0.84, 0.89], 0, 1)


def samples(d, details=True):
    ids = d["ids"]
    n = len(ids)
    if n == 0:
        raise ValueError("没有可上色的面")
    out = np.zeros((n, 3))
    alpha = np.ones(n)
    for mid in np.unique(ids):
        ii = np.flatnonzero(ids == mid)
        mat = d["mats"][mid] if mid < len(d["mats"]) else None
        tex = bitmap(mat) if d.get("uv") is not None else None
        out[ii] = color_slot(mat)
        if tex is None:
            continue
        B = np.array([[1 / 3] * 3, [0.72, 0.14, 0.14], [0.14, 0.72, 0.14], [0.14, 0.14, 0.72]], "f")
        if not details:
            B = B[:1]
        for j in range(0, len(ii), 60000):
            rows = ii[j : j + 60000]
            val = sample(tex, B @ d["uv"][rows])
            a = val[:, :, 3:]
            colors = (val[:, :, :3] * a).sum(1) / np.maximum(1.0e-6, a.sum(1))
            good = a.sum(1).ravel() > 0.09
            empty = ~good
            out[rows[good]] = colors[good]
            alpha[rows] = a.mean(1).ravel()
            if np.any(empty):
                out[rows[empty]] = color_slot(mat)
    return out, alpha


def lab(c):
    c = linear(c)
    x = np.cbrt(
        c
        @ np.array(
            [
                [0.4122214708, 0.5363325363, 0.0514459929],
                [0.2119034982, 0.6806995451, 0.1073969566],
                [0.0883024619, 0.2817188376, 0.6299787005],
            ]
        ).T
    )
    y = (
        x
        @ np.array(
            [
                [0.2104542553, 0.793617785, -0.0040720468],
                [1.9779984951, -2.428592205, 0.4505937099],
                [0.0259040371, 0.7827717662, -0.808675766],
            ]
        ).T
    )
    y[..., 0] *= 0.83
    return y


def nearest(a, b):
    out = np.empty(len(a), "i")
    for i in range(0, len(a), 65536):
        row = a[i : i + 65536]
        out[i : i + len(row)] = (np.sum(b * b, axis=-1)[None, :] - 2 * row @ b.T).argmin(1)
    return out


def classify(pixels, weight, num=6, fixed=None):
    colors = np.clip(pixels, 0, 1).reshape(-1, 3)
    weight = np.array(weight, float).ravel()
    if fixed:
        palette = np.array([rgb(x) for x in fixed])
        if len(palette) > 32:
            raise ValueError("请使用 32 色以内的替换色板")
    else:
        # Compress common shades without rounding final colour averages.
        idx = np.rint(colors * 63).astype(np.int64) @ [4096, 64, 1]
        uniq, inv = np.unique(idx, return_inverse=True)
        w = np.maximum(weight, 1.0e-9)
        acc = np.bincount(inv, w)
        px = np.array([np.bincount(inv, colors[:, j] * w) for j in range(3)]).T / acc[:, None]
        L = lab(px)
        n = max(1, min(int(num), len(px)))
        select = [int(acc.argmax())]
        near = np.full(len(L), np.inf)
        for _ in range(n - 1):
            near = np.minimum(near, ((L - L[select[-1]]) ** 2).sum(1))
            select.append(int(np.argmax(near * np.power(acc, 0.42))))
        centers = L[select]
        for k in range(28):
            ids = nearest(L, centers)
            denom = np.maximum(np.bincount(ids, acc, minlength=n), 1.0e-10)
            T = np.stack([np.bincount(ids, col * acc, minlength=n) for col in L.T], axis=1) / denom[:, None]
            if np.max(np.abs(T - centers)) < 1.0e-6:
                break
            centers = T
        palette = np.stack([np.bincount(ids, col * acc, minlength=n) for col in px.T], axis=1) / denom[:, None]
        palette = palette[np.argsort(-denom)]
    colorsHex = list(dict.fromkeys(hexcolor(t) for t in palette))
    labels = nearest(lab(colors), lab(np.array([rgb(x) for x in colorsHex])))
    return colorsHex, labels


def palette_csv(path):
    p = Path(path)
    with p.open("r", encoding="utf-8-sig", newline="") as fp:
        rows = list(csv.DictReader(fp))
    result = []
    for i, row in enumerate(rows):
        code = (row.get("原始 HEX") or row.get("sRGB") or row.get("HEX") or "").strip().upper()
        substitute = (row.get("替换 HEX") or "").strip().upper() or code
        if not code:
            continue
        base = hexcolor(rgb(code))
        new = hexcolor(rgb(substitute))
        result.append(
            (base, new, row.get("自有耗材名", "") or row.get("颜色名") or row.get("颜色") or ("颜色 %02d" % (i + 1)))
        )
    if not result:
        raise ValueError("色卡缺少「原始 HEX」列")
    return result


def reduce_components(ids, labels, f, areas, colors, swatches, small=0.07):
    if small <= 0:
        return labels
    e, idx, st, num = so.edges(f)
    st = st[num == 2]
    a = idx[st] // 3
    b = idx[st + 1] // 3
    ok = ids[a] == ids[b]
    a = a[ok]
    b = b[ok]
    change = labels.copy()
    for _ in range(2):
        same = change[a] == change[b]
        cc = so.components(len(f), np.column_stack((a[same], b[same])))
        weights = np.bincount(cc, areas, minlength=len(f))
        src = np.r_[a, b]
        dst = np.r_[b, a]
        update = (weights[cc[src]] < small) & (weights[cc[dst]] > weights[cc[src]])
        if not update.any():
            break
        lo = cc[src[update]]
        hi = dst[update]
        # Prefer a near shade and a long common boundary.
        score = norm(lab(colors[src[update]]) - lab(swatches[change[hi]]))
        table0 = np.full(len(f), -1, int)
        order = np.argsort(score)[::-1]
        table0[lo[order]] = change[hi[order]]
        mask = table0[cc] >= 0
        change[mask] = table0[cc[mask]]
    return change


def cards(path, codes, names, weights, counts, rules=None):
    p = Path(path)
    table(
        p / "色卡.csv",
        [["编号", "颜色名", "原始 HEX", "面积占比", "三角面", "替换 HEX", "自有耗材名", "锁定材质编号"]]
        + [
            [
                i + 1,
                name,
                code,
                "%.3f%%" % (100 * weights[i] / max(1.0e-9, sum(weights))),
                int(counts[i]),
                "",
                "",
                dict(rules or []).get(code, ""),
            ]
            for i, (code, name) in enumerate(zip(codes, names))
        ],
    )
    from xml.sax.saxutils import escape

    blocks = []
    for i, (code, label) in enumerate(zip(codes, names)):
        x = (i % 2) * 330 + 28
        y = (i // 2) * 85 + 84
        blocks.append(
            f'<g transform="translate({x} {y})"><rect x="0" y="0" width="72" height="58" rx="6" fill="{code}"/><text x="89" y="19">{i + 1:02}　{escape(label[:11])}</text><text x="89" y="47" fill="#afc0ca">{code}　{weights[i] * 100 / max(1.0e-9, sum(weights)):.1f}%</text></g>'
        )
    h = 106 + ((len(codes) + 1) // 2) * 85
    return write(
        p / "色卡.svg",
        f'<svg width="690" height="{h}" viewBox="0 0 690 {h}" xmlns="http://www.w3.org/2000/svg"><rect width="100%" height="100%" fill="#14222e"/><g fill="#e6eff7" font-family="Microsoft YaHei UI,sans-serif" font-size="16"><text x="28" y="42" font-size="22">有限色预览　/　{len(codes)} 色</text>'
        + "".join(blocks)
        + "</g></svg>",
    )


def material_locks(path, column="锁定材质编号"):
    if not path:
        return []
    out = []
    with Path(path).open("r", encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            pattern = (row.get(column) or "").strip()
            code = row.get("原始 HEX") or row.get("sRGB") or row.get("HEX")
            if pattern and code:
                out.append((hexcolor(rgb(code.strip())), pattern))
    return out


def colorize(o, cnt=6, fixed_csv=None, threshold=0.05, hide=True):
    from . import studio as s

    s.object_mode()
    d = s.meshdata(o)
    pixels, alpha = samples(d)
    area = so.area(d["v"], d["f"])
    opts = palette_csv(fixed_csv) if fixed_csv else None
    codes, idx = classify(pixels, area * np.clip(alpha, 0.03, 1), cnt, [t[0] for t in opts] if opts else None)
    swatches = np.array([rgb(c) for c in codes])
    idx = reduce_components(d["ids"], idx, d["f"], area, pixels, swatches, threshold)
    from .core import ranges

    forced = np.zeros(len(idx), bool)
    rules = material_locks(fixed_csv)
    for code, pattern in rules:
        choose = np.isin(d["ids"], ranges(pattern, len(d["mats"])))
        if (choose & forced).any():
            raise ValueError("同一材质被重复锁定，请检查色卡")
        idx[choose] = codes.index(code)
        forced |= choose
    vals = {a: (b, n) for a, b, n in opts} if opts else {}
    names = [vals.get(c, (c, "颜色 %02d" % (i + 1)))[1] for i, c in enumerate(codes)]
    newcodes = [vals.get(c, (c, ""))[0] for c in codes]
    mats = [s.material(n, c) for n, c in zip(names, newcodes)]
    z = lab(pixels) - lab(swatches[idx])
    summary = dict(
        colors=codes,
        applied=newcodes,
        labels=names,
        assigned=np.bincount(idx, minlength=len(mats)).tolist(),
        locked_triangles=int(forced.sum()),
        material_rules=rules,
        weak_alpha=int((alpha < 0.25).sum()),
        mean_delta=float(np.average(norm(z), weights=np.maximum(area, 1.0e-9))),
        note="三角面按原图多点采样，面积加权聚类并合并微小相近色。列出低透明度面以便检查。未指定耗材或槽位。",
    )
    d.update(mats=mats, ids=idx)
    obj = s.mesh_object("限色 · " + o.name, "COLOR", "60 限色预览", **d, smooth=True)
    obj["mfw_base_codes"] = ",".join(codes)
    obj["mfw_from"] = o.name
    obj["mfw_dye_rules"] = json.dumps(rules, ensure_ascii=False)
    obj["mfw_dye_preset"] = json.dumps(material_locks(fixed_csv, "底色材质编号"), ensure_ascii=False)
    obj["mfw_dye_names"] = json.dumps(names, ensure_ascii=False)
    if hide:
        s.show(o, False)
    dest = s.step("07 限色")
    cards(
        dest,
        codes,
        names,
        np.bincount(idx, area, minlength=len(codes)),
        np.bincount(idx, minlength=len(codes)),
        rules,
    )
    save(dest / "用色.json", summary)
    s.cfg().palette = str(dest / "色卡.csv")
    s.select(obj)
    s.shading("MATERIAL", obj)
    s.record("限色", f"{len(codes)} 色 · {len(idx)} 面", [dest])
    return obj, summary


def replace(objects, csvfile):
    from . import studio as s

    mapping = {orig: (new, name) for orig, new, name in palette_csv(csvfile)}
    count = 0
    for o in objects:
        if o.type != "MESH":
            continue
        labels = o.get("mfw_base_codes", "").split(",")
        original = []
        for i, slot in enumerate(o.material_slots):
            code = labels[i] if i < len(labels) and labels[i] else hexcolor(color_slot(slot.material))
            original.append(code)
            if code in mapping:
                val, name = mapping[code]
                slot.link = "OBJECT"
                slot.material = s.material(name, val)
                count += 1
        o["mfw_base_codes"] = ",".join(original)
    if not count:
        raise ValueError("色卡与选中对象的原色不对应")
    s.shading("MATERIAL")
    return count


def project_texture(source, carrier, max_mm=1.6):
    """Transfer nearest source UV per triangle corner; keep a mask on untrustworthy/remote facets."""
    from . import studio as s, checks
    from mathutils import Vector

    if carrier == source:
        raise ValueError("请选择承载件，另将源网格指定为带贴图的原件")
    ref = s.meshdata(source)
    d = s.meshdata(carrier)
    if ref["uv"] is None:
        raise ValueError("源模型没有 UV")
    tri = ref["v"][ref["f"]]
    if len(d["f"]) > 800000:
        raise ValueError("请分件投射，避免大网格阻塞操作")
    tree = checks.bvh(ref["v"], ref["f"])
    t = d["v"][d["f"]]
    cnt = len(t)
    hit = np.empty(cnt, int)
    distance = np.empty(cnt)
    angle = np.empty(cnt)
    fn = unit(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]))
    for i, pt in enumerate(t.mean(1)):
        p, n, j, dst = tree.find_nearest(Vector(pt))
        hit[i] = j
        distance[i] = dst
        angle[i] = np.dot(fn[i], n)
    good = (distance <= max_mm) & (angle > 0.12)
    if not np.any(good):
        raise ValueError("未命中同向源面，请检查坐标或间距")
    reftri = tri[hit]
    E = np.stack((reftri[:, 1] - reftri[:, 0], reftri[:, 2] - reftri[:, 0]), 1)
    ab = (t - reftri[:, :1]) @ np.linalg.pinv(E, rcond=1.0e-5)
    lam = np.concatenate((1.0 - ab.sum(axis=2, keepdims=True), ab), axis=2)
    lam = np.maximum(0.0, lam)
    lam /= np.maximum(1.0e-14, lam.sum(-1, keepdims=True))
    uv = lam @ ref["uv"][hit]
    ids = ref["ids"][hit].copy()
    ids[~good] = len(ref["mats"])
    name = "取色源映射 · " + carrier.name
    d.update(mats=ref["mats"] + [s.material("内侧与未命中", "#C6CED9")], uv=uv, ids=ids)
    obj = s.mesh_object(name, "MAPPED", "60 限色预览", **d)
    obj["mfw_from"] = carrier.name
    attr = obj.data.attributes.new("MFW_未命中", "BOOLEAN", "FACE")
    s.assign(attr.data, "value", ~good, bool)
    s.show(carrier, False)
    s.select(obj)
    s.shading("TEXTURE")
    weights = so.area(d["v"], d["f"])
    return obj, dict(
        total=cnt,
        matched=int(good.sum()),
        area_percent=float(100 * weights[good].sum() / weights.sum()),
        max_mm=max_mm,
    )

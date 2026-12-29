# SPDX-License-Identifier: GPL-3.0-or-later
"""Self-contained, locally rendered viewer reconstructed from delivered STL/3MF, not the viewport."""

import json, base64
from pathlib import Path
from urllib.parse import quote
import numpy as np
from . import checks, core, exchange


def encode(a, dtype):
    return base64.b64encode(np.asarray(a, dtype=dtype, order="C").tobytes()).decode("ascii")


def create(dest, info, objects=None):
    """Accept a verified delivery directory. Deliberately never load the original source or optional guide layer."""
    dest = Path(dest).resolve()
    if sum(item["before"]["triangles"] for item in info["models"].values()) > 1400000:
        return None
    path = dest / "位置与路径回读.json"
    audit = core.read_json(path) if path.is_file() else {}
    fmt = "3MF" if info["mode"] != "STL" else "STL"
    paths = audit.get(fmt, {})
    seq = paths.get("steps_mm", [])
    pivot = {}
    for ob in objects or []:
        if (
            ob.get("mfw_motion")
            and ob.get("mfw_mechanism") in ("HINGE", "BALL")
            and "mfw_axis" in ob
            and "mfw_center" in ob
        ):
            pivot[ob.name] = {
                "axis": list(ob["mfw_axis"]),
                "center": list(ob["mfw_center"]),
                "range": int(ob.get("mfw_turn_range", 60 if ob.get("mfw_view_set") == "D" else 35)),
            }
    # Persist only JSON numbers for a later offline viewer rebuild.
    if objects is not None:
        info["turn_preview"] = pivot
    else:
        pivot = info.get("turn_preview", {})
    if any(core.digest(core.sub(dest, f)) != h for f, h in info["files"].items()):
        raise ValueError("交付实体已被改动，重新验收后再生成网页")
    if fmt == "3MF":
        name = next(k for k in info["files"] if k.lower().endswith(".3mf"))
        docs = exchange.iter3mf(core.sub(dest, name), strict=True)
    else:

        def read_stl():
            for i, f in enumerate(sorted(info["files"].keys(), key=lambda s: int(Path(s).stem.split("_", 1)[0]))):
                v, tris = exchange.stl_read(core.sub(dest, f))
                yield dict(
                    name=list(info["models"])[i],
                    v=v,
                    f=tris,
                    colors=[("#E5E6E4", "原色")],
                    ids=np.zeros(len(tris), int),
                )

        name = ""
        docs = read_stl()
    data = dict(
        title=info["title"],
        fmt=fmt,
        credit=info["credit"],
        designer=info["designer"],
        parts=[],
        steps=len(seq),
        motion=paths.get("knees", {}).get("count", 0),
        limit=round(info["limit"], 3),
        scope=paths.get("scope", "单个实体"),
        download=quote(name) if name else "",
        colors=[],
        gaps=paths.get("pairs", []),
    )
    stls = sorted(
        [p for p in info["files"] if p.lower().endswith(".stl")], key=lambda s: int(Path(s).stem.split("_", 1)[0])
    )
    for i, item in enumerate(docs):
        n = item["name"]
        vs = item["v"]
        fs = item["f"]
        props = item["ids"]
        if n not in info["models"]:
            raise ValueError("表格与回读件名不同")
        colors = [p[0].upper() for p in item["colors"]]
        for c in colors:
            if c not in data["colors"]:
                data["colors"].append(c)
        if len(data["colors"]) > 64000:
            raise ValueError("检视页色数超限")
        colors = np.array([data["colors"].index(c) for c in colors])
        palette = colors[props]
        marks = np.zeros(len(fs), np.uint8)
        stats, short, lengths = checks.walls(vs, fs, info["limit"], classify=marks)
        # Stable order within each kind. Shortest first, face order as the tie-break.
        order = np.lexsort((short, lengths, marks[short]))
        normals = np.cross(vs[fs[:, 1]] - vs[fs[:, 0]], vs[fs[:, 2]] - vs[fs[:, 0]])
        areas = np.linalg.norm(normals, axis=1)
        unit = normals / np.maximum(areas[:, None], 1e-30)
        # A crease-preserving display normal. Positions and flat triangles always come from the read-back.
        sm = np.zeros(vs.shape)
        for j in range(3):
            u = core.unit(vs[fs[:, (j + 1) % 3]] - vs[fs[:, j]])
            v = core.unit(vs[fs[:, (j + 2) % 3]] - vs[fs[:, j]])
            angle = np.arccos(np.clip((u * v).sum(1), -1, 1))
            np.add.at(sm, fs[:, j], unit * angle[:, None])
        sm = core.unit(sm)
        entry = dict(
            name=n,
            v=encode(vs, "<f4"),
            f=encode(fs, "<u4"),
            vc=len(vs),
            fc=len(fs),
            normals=encode(np.rint(sm * 127), "<i1"),
            cid=encode(palette, "<u2"),
            warn=encode(marks, "<u1"),
            face_order=encode(short[order], "<u4"),
            ray_mm=encode(lengths[order], "<f4"),
            rays=stats["rays"],
            unresolved=stats["missed"],
            prefix=int(np.bincount(palette).argmax()),
            opp=stats["thin_opposite"],
            edges=stats["sharp_edge"],
            steps=[list(j.get(n, [0, 0, 0])) for j in seq],
            turn=pivot.get(n),
            stl=quote(stls[i]) if stls else "",
            mm=info["models"][n]["before"]["mm"],
            volume=round(float(info["models"][n]["before"]["signed_mm3"]), 3),
            bottom=bool(objects and objects[i].get("mfw_front") == "-Z"),
        )
        data["parts"].append(entry)
    view = Path(__file__).with_name("bench.html").read_text(encoding="utf-8")
    payload = (
        json.dumps(data, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    out = dest / "实体检视.html"
    if out.exists():
        out = dest / "实体检视_回读.html"
    if out.exists():
        raise ValueError("已有离线检视页，请另存到新批次")
    out.write_text(view.replace("__RELOAD__", payload), encoding="utf-8")
    return out

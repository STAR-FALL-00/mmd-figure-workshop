# SPDX-License-Identifier: GPL-3.0-or-later
"""Read only. Reconcile serialized Blender export reports and the exact files still on disk."""

from __future__ import annotations
import argparse, hashlib, json, sys, zipfile, struct
from pathlib import Path


def read(p):
    if p.stat().st_size > 128 * 1024 * 1024:
        raise ValueError("oversize report")
    return json.loads(p.read_text(encoding="utf-8-sig"))


def sha(p):
    h = hashlib.sha256()
    with p.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def contained(p, rel):
    path = (p / rel).resolve()
    if not path.is_relative_to(p.resolve()):
        raise ValueError("file outside pack")
    return path


def tree(base):
    root = Path(base).resolve(strict=True)
    if root.is_file():
        root = root.parent
    if len(root.parts) < 2:
        raise ValueError("choose a project folder")
    summary = dict(
        root=str(root),
        packs=[],
        jobs=[],
        errors=[],
        review=[],
        papers=[],
        motion=[],
        hands=[],
        backing=[],
        scope="只读核对工坊报告、实体和检视页摘要、STL 长度与 3MF 容器。不会重新计算曲面或试印。",
    )

    def fail(path, label):
        summary["errors"].append(f"{path.relative_to(root)} / {label}")

    def check(p, cond, label):
        if not cond:
            fail(p, label)

    for p in sorted(root.rglob("*.json")):
        if p.name not in {
            "运行报告.json",
            "模型复核.json",
            "双手检查.json",
            "纸样复核.json",
            "实体转印复核.json",
            "硬纹几何.json",
            "双膝联动.json",
            "导出后装配路径.json",
        }:
            continue
        if not p.resolve().is_relative_to(root):
            continue
        tag = str(p.parent.relative_to(root))
        try:
            d = read(p)
            if p.name == "运行报告.json":
                check(p, d["ok"] and all(q.get("ok", False) for q in d["steps"]), "配方中断")
                summary["jobs"].append(dict(folder=tag, ok=d["ok"], steps=len(d["steps"])))
            elif p.name == "模型复核.json":
                check(p, d["schema"] == "mfw.delivery/1" and d["unit"] == "mm", "未知格式或单位")
                check(p, d["status"].startswith("结构回读通过") and d["models"], "结构未通过")
                check(p, not any(x["conflict"] for x in d["pairs"]), "名义装配位相交")
                fmts = {"BOTH": ["STL", "3MF"], "3MF": ["3MF"], "STL": ["STL"]}[d["mode"]]
                check(
                    p,
                    len(d["files"]) == int("STL" in fmts) * len(d["models"]) + int("3MF" in fmts),
                    "文件数异常",
                )
                pack = dict(
                    folder=tag, parts=len(d["models"]), files=len(d["files"]), modes=fmts, thin=[], paths={}
                )
                summary["packs"].append(pack)
                if d.get("viewer") or d.get("viewer_sha256"):
                    preview = contained(p.parent, d.get("viewer", ""))
                    pack["viewer"] = bool(
                        preview.is_file() and sha(preview) == d.get("viewer_sha256")
                    )
                    check(p, pack["viewer"], "检视页内容已改，需重新导出")
                for f, h in d["files"].items():
                    path = contained(p.parent, f)
                    check(p, path.is_file() and sha(path) == h, "文件缺失或内容已改 " + f)
                    if not path.is_file():
                        continue
                    if path.suffix.lower() == ".stl":
                        with path.open("rb") as fp:
                            fp.seek(80)
                            n = struct.unpack("<I", fp.read(4))[0]
                            check(p, n > 0 and path.stat().st_size == 84 + 50 * n, "STL 长度异常 " + f)
                    elif path.suffix.lower() == ".3mf":
                        with zipfile.ZipFile(path) as z:
                            check(
                                p, any(f.lower().endswith(".model") for f in z.namelist()), "未发现 3MF 实体"
                            )
                            if sum(a.file_size for a in z.infolist()) < 512 * 1024**2:
                                check(p, not z.testzip(), "3MF CRC 异常")
                for name, m in d["models"].items():
                    for fmt in ["before"] + [k.lower() for k in fmts]:
                        q = m[fmt]
                        check(
                            p,
                            q["closed"]
                            and q["exportable"]
                            and q["solids"] == 1
                            and q["self_pairs"] == 0
                            and q["open_edges"]
                            == q["overused_edges"]
                            == q["reversed_edges"]
                            == q["zero_faces"]
                            == 0,
                            name + " " + fmt + " 拓扑异常",
                        )
                        if fmt == "3mf":
                            check(
                                p, q["library"] and q["facet_color_errors"] == 0, name + " 3MF 色面或容器异常"
                            )
                        if fmt != "before":
                            check(p, q["delta_mm"] <= 0.001, name + " 偏差超过 0.001 mm")
                    if m["before"].get("review"):
                        w = m["before"].get("walls", {})
                        pack["thin"].append(
                            dict(
                                part=name,
                                opposing=w.get("thin_opposite"),
                                rim=w.get("sharp_edge"),
                                limit=w.get("limit_mm"),
                            )
                        )
                if pack["thin"]:
                    summary["review"].append(tag + " / 需复核 " + str(len(pack["thin"])) + " 件的薄点或锐角")
                if pack["parts"] > 1:
                    r = p.parent / "位置与路径回读.json"
                    if not r.resolve().is_relative_to(root):
                        raise ValueError("装配报告路径超出工程")
                    if not r.exists():
                        summary["review"].append(tag + " / 未复查实体退出路径")
                    else:
                        g = read(r)
                        for k in fmts:
                            item = g[k]
                            check(
                                r,
                                item["clear"] and not any(x["conflict"] for x in item["pairs"]),
                                k + " 回读后发生干涉",
                            )
                            seq = item.get("sequence", {})
                            if not seq:
                                summary["review"].append(tag + " / " + k + " 只验证装配位")
                            else:
                                check(
                                    r,
                                    seq["clear"] and seq["stages"] and all(v["clear"] for v in seq["stages"]),
                                    k + " 退出阻挡",
                                )
                            pack["paths"][k] = len(seq.get("stages", []))
                            if item.get("knees"):
                                check(r, item["knees"]["clear"], k + " 双膝回读发生干涉")
                                summary["motion"].append(
                                    dict(
                                        folder=tag,
                                        format=k,
                                        count=item["knees"]["count"],
                                        clear=item["knees"]["clear"],
                                    )
                                )
            elif p.name == "双手检查.json":
                if d["pairs"]:
                    summary["review"].append(tag + " / 手指相交")
                summary["hands"].append(dict(folder=tag, pairs=d["pairs"], wrist=d.get("wrist_deg")))
            elif p.name == "硬纹几何.json":
                q = d.get("backing", {})
                if q.get("tested"):
                    if q["thin"]:
                        summary["review"].append(tag + " / 背衬存在薄点")
                    summary["backing"].append(
                        dict(folder=tag, min=q["min_projected_mm"], samples=q["samples"], thin=q["thin"])
                    )
            elif p.name == "双膝联动.json":
                check(
                    p,
                    d["independent"]["clear"] and all(v["valid"] and v["motion"] for v in d["tests"]),
                    "膝组件运动干涉",
                )
            elif p.name == "导出后装配路径.json":
                for k, v in d.items():
                    check(p, v["clear"] and v["sequence"]["clear"], k + " 子装配退出干涉")
            else:
                q = (
                    [v["stats"] for v in d["accepted"]]
                    if "accepted" in d
                    else [v["distortion"] for v in d["eyes"]]
                )
                check(p, q and all(v["ok"] and v["flipped"] == 0 for v in q), "纸样超限")
                if d.get("omitted"):
                    summary["review"].append(tag + " / 有跳过的纸样")
                pdfs = list(p.parent.glob("*.pdf"))
                check(p, len(pdfs) == 3, "缺少彩版、白墨版或裁线")
                summary["papers"].append(
                    dict(folder=tag, patches=len(q), max_pct=max(v["max_pct"] for v in q), pdfs=len(pdfs))
                )
        except (
            OSError,
            TypeError,
            KeyError,
            ValueError,
            IndexError,
            zipfile.BadZipFile,
            struct.error,
        ) as exc:
            fail(p, str(exc))
    if not summary["packs"] and not summary["jobs"]:
        summary["errors"].append("未找到工坊模型复核或运行报告")
    if not summary["packs"]:
        summary["review"].append("没有导出的实体，不能据此称成品通过")
    summary["ok"] = not summary["errors"]
    summary["file_count"] = sum(v["files"] for v in summary["packs"])
    return summary


def main():
    ap = argparse.ArgumentParser(description="核对指定工坊输出目录中的报告与实体文件")
    ap.add_argument("folder", type=Path)
    ap.add_argument("--strict", action="store_true", help="即使只有需要复核的事项也返回 2")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    r = tree(args.folder)
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        print(
            "报告与文件",
            "一致" if r["ok"] else "有问题",
            "· 交付组",
            len(r["packs"]),
            "· 实体文件",
            r["file_count"],
        )
        for p in r["packs"]:
            print(p["folder"], p["parts"], "件 · 退出步数", p["paths"])
        for line in r["review"]:
            print("复核", line)
        for line in r["errors"]:
            print("失败", line)
        print(r["scope"])
    return 1 if not r["ok"] else 2 if args.strict and r["review"] else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())

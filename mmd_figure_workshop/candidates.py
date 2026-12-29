# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional local RTMW observations. Never write raw inference into a rig without review."""

from pathlib import Path
import os, subprocess, json, numpy as np
from . import core, studio as s, reference as ref, pose


def runtime():
    r = os.getenv("MFW_RTM", "")
    if not r:
        return None
    d = Path(r).resolve()
    if (d / "python_env/Scripts/python.exe").is_file() and (d / "rtmw_pose.onnx").is_file():
        return d
    return None


def candidate_set(bundle, result):
    mapping = {
        k + name: j + delta
        for k, delta in [("L", 0), ("R", 1)]
        for name, j in (("shoulder", 5), ("elbow", 7), ("wrist", 9), ("hip", 11), ("knee", 13), ("ankle", 15))
    }
    mapping.update({"Rmid": 121, "Lmid": 100, "Ltoe": 17, "Rtoe": 20})
    coords = {}
    uncertain = {}
    summary = {}
    proc = {}
    keys = list(result["views"])
    for key, item in result["views"].items():
        w, h = item["size"]
        arr = {}
        for name, j in mapping.items():
            if name not in bundle["points"]:
                continue
            u, v = item["xy"][j]
            if 0 <= u < w and 0 <= v < h:
                arr[name] = ([u, v], item["score"][j])
        proc[key] = arr
    # RTMW scores are raw SimCC maxima. Normalize per view instead of reporting percentages as certainty.
    for k in keys:
        h = result["views"][k]["size"][1]
        scores = [sc for pt, sc in proc[k].values()]
        med = max(0.0001, np.median(scores or [1.0]))
        coords[k] = {}
        uncertain[k] = {}
        summary[k] = {}
        for label, (xy, sc) in proc[k].items():
            reasons = []
            if sc < 0.64 * med or sc < 0.07:
                reasons.append("相对分值偏低")
            if (
                k in ("RIGHT", "LEFT")
                and k[0] != label[0]
                and label[1:] in ("wrist", "elbow", "mid", "shoulder", "hip")
            ):
                reasons.append("远侧肢体易遮挡")
            if label.endswith("toe"):
                reasons.append("鞋尖和骨点定义不同")
            vs = []
            for other in keys:
                if k == other or label not in proc[other]:
                    continue
                p, confidence = proc[other][label]
                if confidence < sc * 0.5:
                    continue
                hh = result["views"][other]["size"][1]
                vs.append(abs(p[1] / hh - xy[1] / h))
            if vs and (min(vs) > 0.095 or (len(vs) > 1 and np.median(vs) > 0.085)):
                reasons.append("各图高度冲突")
            if label.endswith("mid") and label[0] + "wrist" in proc[k]:
                p, conf = proc[k][label[0] + "wrist"]
                if np.linalg.norm(np.array(p) - xy) > 0.092 * h:
                    reasons.append("手掌跨度异常")
            summary[k][label] = dict(raw_score=sc, xy=xy, issues=reasons)
            (uncertain if reasons else coords)[k][label] = xy
    bundle["marked"] = coords
    bundle["disputed"] = uncertain
    bundle["observations"] = summary
    bundle["engine"] = result["engine"]
    return bundle


def generate(start=True):
    r = runtime()
    if not r:
        raise ValueError("请通过启动器配置已安装的 Screenshot Pose 运行环境，或手工标记")
    if not ref.cameras():
        ref.mount(fit_height=True)
    tmp = s.step("03 自动候选")
    files = {}
    refs = {}
    for key, cam in ref.cameras().items():
        im = ref.ref_image(cam)
        if im is None:
            continue
        p = tmp / (key + ".png")
        im.save(p)
        files[key] = str(p)
        refs[key] = ref.uri(im, 94)
    if not files:
        raise ValueError("先设置一至四张单人参考图并建立相机")
    req = core.save(tmp / "视图.json", files)
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    job = subprocess.run(
        [
            str(r / "python_env/Scripts/python.exe"),
            "-I",
            "-B",
            str(Path(__file__).with_name("autopoints.py")),
            str(r),
            str(req),
        ],
        stdin=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
        stdout=subprocess.PIPE,
        shell=False,
        cwd=tmp,
        check=False,
        creationflags=flags,
        env=env,
        timeout=180,
    )
    if job.returncode:
        core.write(tmp / "失败记录.log", job.stdout[-40000:])
        raise ValueError("本地识别失败，检查运行环境或手工定位")
    row = core.read_json(req.with_suffix(".points.json"))
    b = candidate_set(ref.landmark_data(), row)
    num = sum(map(len, b["marked"].values()))
    bad = sum(map(len, b["disputed"].values()))
    core.save(tmp / "未审核候选.json", b)
    b["images"] = refs
    html = ref.html(tmp / "审核关节点.html", b, "markers.html")
    s.record("识别", f"{num} 个候选 · {bad} 个需另查 · 尚未改骨架", [html])
    if start:
        from .commands import launch

        launch(html)
    return html

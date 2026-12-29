# SPDX-License-Identifier: GPL-3.0-or-later
"""Run with the local Screenshot-Pose runtime only. Reads a cropped single character per frame."""

import sys, os, json, hashlib
from pathlib import Path


def main():
    root, request = map(Path, sys.argv[1:3])
    model = root / "rtmw_pose.onnx"
    if not model.is_file():
        raise ValueError("缺少 RTMW 本地模型")
    with model.open("rb") as f:
        sha = hashlib.sha256(f.read()).hexdigest()
    import cv2, numpy as np, onnxruntime as ort

    ort.set_default_logger_severity(3)
    cv2.setNumThreads(1)
    from rtmlib import RTMPose

    params = json.loads(request.read_text(encoding="utf8"))
    net = RTMPose(str(model), model_input_size=(288, 384), backend="onnxruntime", device="cpu", to_openpose=False)
    result = {"engine": "rtmlib · RTMW 133 / single cropped character", "sha256": sha, "views": {}}
    for k, file in params.items():
        img = cv2.imdecode(np.fromfile(file, dtype=np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError("无法解码输入图像")
        h, w = img.shape[:2]
        p, q = net(img, bboxes=[[0, 0, w, h]])
        p, q = np.asarray(p[0], float), np.asarray(q[0], float)
        if p.shape != (133, 2) or q.shape != (133,):
            raise ValueError("需要 133 点的 RTMW 模型")
        if not np.isfinite(p).all() or not np.isfinite(q).all():
            raise ValueError("含有无效预测值")
        result["views"][k] = dict(size=[w, h], xy=p.round(3).tolist(), score=q.round(5).tolist())
    request.with_suffix(".points.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf8")


if __name__ == "__main__":
    main()

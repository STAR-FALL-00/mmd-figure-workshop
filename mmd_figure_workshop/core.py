# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure helpers. Coordinates in the production library are millimetres."""

from pathlib import Path
import csv, json, os, re, hashlib, datetime, tempfile, unicodedata, math
import numpy as np

VERSION = "1.1.0"
VIEWS = ("FRONT", "RIGHT", "BACK", "LEFT")  # character's right seen from -X
LABELS = ("正面", "角色右侧", "背面", "角色左侧")
DEFAULT_MM = 100.0
NO_PRINT = {
    "5ef560b088866b4acc919b5ccc326f3a2cd59196457cc9377e5d706e30893804",
    "f61f67f214194201f7e529cbb614d087438136b9aa907811b60408036114b358",
}
WHITE = "f1f503ed7a0a4922fc16e6f28bff6b4130b02202ece1cbedae663c6cbca6679a"


def safe_name(s, n=78):
    s = re.sub(r'[\/\\*?:<>"|\x00-\x1f]+', "_", str(s)).strip(" .")[:n].rstrip(". ")
    if re.match(r"(?i)^(con|nul|aux|prn|com[1-9]|lpt[1-9])(\.|$)", s):
        s = "_" + s
    return s or "未命名"


def sub(root, *parts):
    root = Path(root).resolve()
    p = root.joinpath(*parts).resolve()
    if not p.is_relative_to(root):
        raise ValueError("路径超出工作目录")
    return p


def digest(src):
    if isinstance(src, (bytes, bytearray, memoryview)):
        return hashlib.sha256(src).hexdigest()
    with Path(src).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def read_json(p):
    p = Path(p)
    if p.stat().st_size > 128 * 1024 * 1024:
        raise ValueError("JSON 太大")
    return json.loads(p.read_text(encoding="utf-8-sig"))


def encode(a):
    return json.dumps(
        a,
        default=lambda v: v.tolist() if hasattr(v, "tolist") else str(v),
        indent=1,
        ensure_ascii=False,
        allow_nan=False,
    )


def write(p, b):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(b, str):
        b = b.encode("utf8")
    with tempfile.NamedTemporaryFile(dir=p.parent, suffix=".part", delete=False) as f:
        fn = Path(f.name)
        f.write(b)
    try:
        os.replace(fn, p)
    finally:
        fn.unlink(missing_ok=True)
    return p


def save(p, a):
    return write(p, encode(a) + "\n")


def table(p, rows):
    import io

    text = io.StringIO(newline="")
    csv.writer(text).writerows(
        [
            [
                ("'" + x if x.lstrip().startswith(("=", "+", "-", "@")) else x) if isinstance(x, str) else x
                for x in row
            ]
            for row in rows
        ]
    )
    return write(p, text.getvalue().encode("utf-8-sig"))


def folder(root, label):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    for k in range(10000):
        p = sub(root, safe_name(label) + ("" if not k else "_%02d" % k))
        try:
            p.mkdir()
            return p
        except FileExistsError:
            continue
    raise ValueError("项目目录重名过多，请更换输出目录")


def stamp():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def norm(v):
    return np.linalg.norm(v, axis=-1)


def unit(v):
    return np.asarray(v, float) / np.maximum(1.0e-12, norm(v)[..., None])


def srgb(u):
    return np.where(u <= 0.0031308, 12.92 * u, 1.055 * np.maximum(u, 0) ** (1 / 2.4) - 0.055)


def linear(u):
    u = np.array(u, float)
    return np.where(u <= 0.04045, u / 12.92, ((u + 0.055) / 1.055) ** 2.4)


def hexcolor(col):
    return "#" + bytes(np.clip(np.round(np.array(col) * 255), 0, 255).astype(np.uint8)).hex().upper()


def rgb(s):
    s = s.lstrip("#")
    if not re.fullmatch(r"[a-fA-F0-9]{6}", s):
        raise ValueError("色值格式用 #F8E6DC")
    return np.array(list(bytes.fromhex(s)), float) / 255.0


def valid(v):
    if not np.isfinite(v).all():
        raise ValueError("坐标中存在非有限数值")
    return v


def bound(a, low, high, name="数值"):
    if not math.isfinite(a) or not low <= a <= high:
        raise ValueError(f"{name}范围为 {low} 到 {high}")
    return a


def ranges(s, n):
    if isinstance(s, (list, tuple, set)):
        s = ",".join(map(str, s))
    a = set()
    for seg in re.split("[ ,，;；]+", str(s).strip()):
        if seg in ("*", "全部", "all"):
            return list(range(n))
        if not seg:
            continue
        if not re.fullmatch(r"\d+(-\d+)?", seg):
            raise ValueError("编号请按 0,2,4-6 填写")
        b = seg.split("-")
        lo, hi = int(b[0]), int(b[-1])
        if not 0 <= lo <= hi < n:
            raise ValueError("编号越界 " + seg)
        a.update(range(lo, hi + 1))
    return sorted(a)


def thumbnail(q, size=(360, 360)):
    q.thumbnail(size)
    return q


def axes(view):
    # projected right, up, towards the observer
    # Right profile of a frontal model looks to the right in a screenshot
    x = np.array([[1.0, 0, 0], [0, -1.0, 0], [-1.0, 0, 0], [0, 1.0, 0]])[VIEWS.index(view)]
    z = np.array([0.0, 0.0, 1.0])
    return np.stack((x, z, np.cross(x, z)), axis=0)

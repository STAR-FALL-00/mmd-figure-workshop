# SPDX-License-Identifier: GPL-3.0-or-later
"""Read a model in place. No extractall, shell evaluation or execution of model content."""

import os, zipfile, subprocess, pathlib, re, time, io, json, posixpath, unicodedata
from pathlib import Path, PurePosixPath
import numpy as np
from . import pmx
from .core import digest, save, sub, write, safe_name, table, ranges, norm, NO_PRINT, WHITE, VERSION

MAX_PART = 256 * 1024 * 1024
TEX_EXT = {".bmp", ".png", ".tga", ".jpg", ".jpeg", ".gif", ".tif", ".tiff", ".spa", ".sph", ".dds", ".webp"}
MODEL_EXT = {".pmx", ".pmd", ".blend"}
SOURCES = {".pmx", ".zip", ".7z", ".rar", ".pmd", ".blend"}


def cleaned(s):
    return unicodedata.normalize("NFC", str(s).replace("\\", "/")).strip()


def archive_key(name):
    name = cleaned(name)
    if name.startswith("/") or ":" in name or any(ord(x) < 32 for x in name):
        return ""
    p = posixpath.normpath(name)
    if p == ".." or p.startswith("../") or p == "." or p.startswith("__MACOSX/"):
        return ""
    return p


def display(info):
    raw = info.filename
    if not (info.flag_bits & 2048) and not raw.isascii():
        for enc in ("utf8", "gb18030", "cp932"):
            try:
                return raw.encode("cp437").decode(enc)
            except UnicodeError:
                pass
    return raw


def tarread(path, name=None):
    """Optional RAR/7z via built-in Windows bsdtar. Only bounded stdout, never -C or extract-to-disk."""
    if os.name != "nt":
        raise ValueError("请在本地解压后选择 PMX")
    tar = Path(os.environ["SystemRoot"]) / "System32" / "tar.exe"
    if not tar.is_file():
        raise ValueError("未找到系统 tar，请选择解压后的 PMX")
    cmd = [str(tar), "-tf" if name is None else "-xOf", str(path)]
    if name is not None:
        if any(x in name for x in "*?[\r\n") or not archive_key(name):
            raise ValueError("请手动解压带通配符名称的文件")
        cmd.extend(["--", name])
    limit = MAX_PART if name else 12000000
    import threading

    with subprocess.Popen(
        cmd,
        shell=False,
        creationflags=subprocess.CREATE_NO_WINDOW,
        stdout=subprocess.PIPE,
        stdin=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ) as pr:
        kill = threading.Timer(90, lambda: pr.kill() if pr.poll() is None else None)
        kill.start()
        try:
            val = pr.stdout.read(limit + 1)
            if len(val) > limit:
                pr.kill()
                raise ValueError("归档条目超出限制")
            if pr.wait():
                raise ValueError("系统 tar 解析失败，请单独解压并选择 PMX")
        finally:
            kill.cancel()
    return val


class Source:
    def __init__(self, path):
        self.path = Path(path).expanduser().resolve(strict=True)
        p = self.path
        if p.suffix.lower() not in SOURCES or not p.is_file():
            raise ValueError("选择一个模型或归档文件")
        self.entries = {}
        self.zip = None
        self.kind = ""
        self.invalid = []
        self.ambiguous = set()

        def put(k, ptr):
            key = archive_key(k)
            if not key:
                self.invalid.append(k)
                return
            if key in self.entries:
                self.ambiguous.add(key)
            else:
                self.entries[key] = ptr

        if p.suffix.lower() in MODEL_EXT:
            self.kind = p.suffix[1:].upper()
            put(p.name, p)
        elif zipfile.is_zipfile(p):
            self.kind = "ZIP"
            with zipfile.ZipFile(p) as z:
                if len(z.filelist) > 100000:
                    raise ValueError("归档条目过多")
                for i in z.infolist():
                    if i.is_dir():
                        continue
                    put(display(i), i)
        else:
            with p.open("rb") as src:
                magic = src.read(8)
            if magic.startswith(b"Rar!"):
                self.kind = "RAR"
            elif magic.startswith(b"7z"):
                self.kind = "7z"
            else:
                raise ValueError("无法识别的归档格式")
            raw = tarread(p)
            try:
                names = raw.decode("utf8").splitlines()
            except UnicodeError:
                try:
                    names = raw.decode("mbcs", errors="strict").splitlines()
                except UnicodeError:
                    names = raw.decode("gb18030", errors="strict").splitlines()
            for k in names:
                if not k.endswith("/"):
                    put(k, k)
        self.models = [
            k for k in self.entries if Path(k).suffix.lower() in MODEL_EXT and not Path(k).name.startswith("._")
        ]
        self.pmx = [k for k in self.models if k.lower().endswith(".pmx")]
        self.loose = self.kind in ("PMX", "BLEND", "PMD")
        self.case = {}
        for k in self.entries:
            self.case.setdefault(k.casefold(), []).append(k)

    def choose(self, name=""):
        if not self.pmx:
            raise ValueError("该包没有 PMX。BLEND 可在 Blender 中单独查看，PMD 需先转换")
        if not name:
            if len(self.pmx) == 1:
                return self.pmx[0]
            raise ValueError("同包有多个模型，请先选择具体 PMX")
        name = cleaned(name)
        if name in self.pmx:
            return name
        matches = [
            k
            for k in self.pmx
            if k.casefold() == name.casefold() or posixpath.basename(k).casefold() == name.casefold()
        ]
        if len(matches) != 1:
            raise ValueError("PMX 名称未找到或重名，请指定袋内完整路径")
        return matches[0]

    def read(self, name):
        if name in self.ambiguous:
            raise ValueError("包内同名条目 " + name)
        if not archive_key(name):
            raise ValueError("文件路径无效")
        if self.loose:
            p = sub(self.path.parent, name)
            if not p.is_file() or p.stat().st_size > MAX_PART:
                raise ValueError("文件缺失或过大 " + name)
            return p.read_bytes()
        item = self.entries[name]
        if self.kind == "ZIP":
            if item.flag_bits & 1 or item.file_size > MAX_PART:
                raise ValueError("加密或过大 " + name)
            with zipfile.ZipFile(self.path) as z:
                return z.read(item)
        return tarread(self.path, item)

    def texture(self, member, ref):
        r = cleaned(ref)
        if not r or Path(r).suffix.lower() not in TEX_EXT or posixpath.isabs(r) or ":" in r:
            return ""
        for a in (posixpath.join(posixpath.dirname(member), r), r):
            k = archive_key(a)
            if not k:
                continue
            if self.loose:
                if sub(self.path.parent, k).is_file():
                    return k
            elif k in self.entries:
                return k
            elif len(cases := self.case.get(k.casefold(), [])) == 1:
                return cases[0]
        if not self.loose:
            matches = [
                k for k in self.entries if posixpath.basename(k).casefold() == posixpath.basename(r).casefold()
            ]
            if len(matches) == 1:
                return matches[0]
        return ""


def mat_ids(m):
    return np.repeat(np.arange(len(m.mats), dtype=np.int32), [q["count"] for q in m.mats])


def hidden(m, sha):
    if sha == WHITE:
        return [3, 22, 34, 35, 36, 37, 38, 39, 40]
    return [i for i, x in enumerate(m.mats) if x["color"][3] < 0.001 or not x["count"]]


def read_model(src, member=""):
    s = src if isinstance(src, Source) else Source(src)
    name = s.choose(member)
    data = s.read(name)
    p = pmx.parse(data, name)
    p.sha = digest(data)
    p.archive = digest(s.path)
    p.member = name
    p.source = s
    p.mask = hidden(p, p.sha)
    p.no_print = p.sha in NO_PRINT or p.archive in NO_PRINT
    return p


def summary(p):
    return dict(
        version=VERSION,
        source=str(p.source.path),
        archive_sha=p.archive,
        member=p.member,
        sha=p.sha,
        name=p.name,
        credit=p.info,
        credit_en=p.info_en,
        review_only=p.no_print,
        vertices=len(p.v),
        triangles=len(p.f),
        bones=len(p.bones),
        rigids=len(p.rigids),
        joints=len(p.links),
        vertex_morphs=len(p.morphs),
        weights=dict(
            zip(("BDEF1", "BDEF2", "BDEF4", "SDEF", "QDEF"), np.bincount(p.weight_kind, minlength=5).tolist())
        ),
        materials=len(p.mats),
        hidden_for_preview=p.mask,
        pmx_range=np.ptp(p.v, axis=0).tolist(),
        ignored_bytes=p.bytes_remaining,
    )


def extracts(p, root, uv=True, include_extras=True):
    """Retain original bitmap bytes; also supply decoded display copies without changing alpha."""
    from PIL import Image

    root = Path(root)
    info = summary(p)
    s = p.source
    mapping = {}
    files = {}
    seen = {}
    total = 0
    refs = list(dict.fromkeys(p.tex if include_extras else [x["tex"] for x in p.mats]))
    for num, r in enumerate(refs):
        if not r:
            continue
        ent = files[r] = {"name": r}
        try:
            k = s.texture(p.member, r)
            if not k:
                raise ValueError("未解析该路径")
            ent["member"] = k
            if k in seen:
                ent.update(seen[k])
                mapping[r] = root / ent["preview"]
                continue
            data = s.read(k)
            total += len(data)
            if total > 1342177280:
                raise ValueError("贴图总量超过限制")
            base = "%03d_%s" % (num, safe_name(PurePosixPath(k).stem, 42))
            raw = "贴图原件/" + base + PurePosixPath(k).suffix.lower()
            write(sub(root, raw), data)
            ent.update(raw=raw, sha=digest(data))
            with Image.open(io.BytesIO(data)) as im:
                if im.width * im.height > 96000000:
                    raise ValueError("图像分辨率过大")
                preview = raw
                if im.format != "PNG" or im.mode not in ("RGBA", "RGB"):
                    preview = "预览贴图/" + base + ".png"
                    q = io.BytesIO()
                    im.convert("RGBA").save(q, "PNG", compress_level=2)
                    write(sub(root, preview), q.getvalue())
                ent.update(size=im.size, preview=preview)
                mapping[r] = root / preview
            seen[k] = ent.copy()
        except Exception as exc:
            ent["error"] = str(exc)
    rows = [["编号", "材质名", "原模型面数", "渲染层", "PMX 贴图", "输出贴图", "备注"]]
    uvdata = {}
    for i, m in enumerate(p.mats):
        ent = files.get(m["tex"], {})
        rows.append(
            [i, m["name"], m["count"], "隐藏" if i in p.mask else "显示", m["tex"], ent.get("raw", ""), m["note"]]
        )
        if uv and m["count"]:
            f = p.f[m["start"] : m["start"] + m["count"]]
            uvdata.setdefault(m["tex"], []).append((i, m["name"], f))
    if uv:
        for i, (r, obj) in enumerate(uvdata.items()):
            ent = files.get(r, {})
            base = "%03d_%s" % (i, safe_name(PurePosixPath(r).stem, 36) if r else "无贴图")
            ent["layout"] = "UV/" + base + ".svg"
            write(root / ent["layout"], uv_svg(p.uv, obj, ent.get("size", (2048, 2048)), ent.get("preview")))
    info.update(textures=files, material_data=p.mats, texture_errors=[k for k, x in files.items() if x.get("error")])
    table(root / "材质清单.csv", rows)
    save(root / "来源与材质.json", info)
    return mapping, info


def uv_svg(uv, objects, size, bitmap=None):
    from xml.sax.saxutils import escape, quoteattr
    from urllib.parse import quote

    w, h = size
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 {w} {h}" width="{w}" height="{h}">'
    ]
    if bitmap:
        out.append(f'<image width="{w}" height="{h}" xlink:href="../{quote(bitmap)}" opacity=".82"/>')
    for i, name, f in objects:
        e = np.unique(np.sort(np.vstack((f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]])), axis=1), axis=0)
        a = uv[e] * [w, h]
        out.append(
            f'<g id="mat_{i}" stroke="hsl({(i * 137 + 166) % 360},75%,47%)" fill="none" stroke-width="{max(w, h) / 1750:.2f}"><title>{escape(name)}</title>'
        )
        for j in range(0, len(e), 1600):
            path = "".join("M%.2f %.2fL%.2f %.2f" % tuple(r) for r in a[j : j + 1600].reshape(-1, 4))
            out.append('<path d="' + path + '"/>')
        out.append("</g>")
    return "\n".join(out + ["</svg>"])


def inventory(paths, deep=False, emit=None):
    rows = []
    for path in paths:
        row = dict(file=str(path), models=[], errors=[])
        try:
            s = Source(path)
            row.update(
                kind=s.kind,
                models=s.models,
                select=len(s.pmx) > 1,
                invalid=len(s.invalid),
                ambiguous=sorted(s.ambiguous),
            )
            row["pmx"] = []
            if not s.pmx:
                row["note"] = "无 PMX，只记录原件"
            if deep:
                for name in s.pmx:
                    try:
                        p = read_model(s, name)
                        row["pmx"].append(
                            dict(summary(p), unresolved=[r for r in p.tex if r and not s.texture(name, r)])
                        )
                    except Exception as exc:
                        row["errors"].append(name + " · " + str(exc))
        except Exception as exc:
            row["errors"].append(str(exc))
        rows.append(row)
        if emit:
            emit(row)
    return rows

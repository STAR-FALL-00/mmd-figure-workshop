# SPDX-License-Identifier: GPL-3.0-or-later
"""Transparent raster soft masks and vector outlines at native A4 millimetre coordinates."""

from pathlib import Path
import numpy as np
import io, zlib, math
from .core import write, save, table
from .pattern import loops

MM = 72.0 / 25.4


def num(a):
    return f"{a:.5f}"


def ustr(s):
    return "<FEFF" + str(s).encode("utf-16-be").hex().upper() + ">"


class PDF:
    def __init__(self, title, credit):
        self.objects = [b"", b""]
        self.pages = []
        self.font = self.add("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
        self.meta = self.add(
            "<< /Title " + ustr(title) + " /Author " + ustr(credit) + " /Creator (MMD Figure Workshop) >>"
        )

    def add(self, s):
        self.objects.append(s if isinstance(s, bytes) else s.encode("ascii"))
        return len(self.objects)

    def stream(self, desc, data):
        raw = zlib.compress(data, 6)
        return self.add(
            ("<< " + desc + " /Filter /FlateDecode /Length " + str(len(raw)) + " >>\nstream\n").encode("ascii")
            + raw
            + b"\nendstream"
        )

    def image(self, im, back=False):
        desc = f"/Type /XObject /Subtype /Image /Width {im.width} /Height {im.height} /BitsPerComponent 8 "
        alpha = im if back else im.getchannel("A")
        soft = self.stream(desc + "/ColorSpace /DeviceGray", alpha.tobytes())
        raw = bytes(im.width * im.height) if back else im.convert("RGB").tobytes()
        return self.stream(desc + f"/ColorSpace {'/DeviceGray' if back else '/DeviceRGB'} /SMask {soft} 0 R", raw)

    def page(self, commands, images):
        data = self.stream("", ("\n".join(commands)).encode("ascii"))
        refs = " ".join("/I%d %d 0 R" % (i, r) for i, r in enumerate(images))
        self.pages.append(
            self.add(
                "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.6f %.6f] /Resources << /Font << /F %d 0 R >> /XObject << %s >> >> /Contents %d 0 R >>"
                % (210 * MM, 297 * MM, self.font, refs, data)
            )
        )

    def save(self, path):
        self.objects[0] = b"<< /Type /Catalog /Pages 2 0 R /ViewerPreferences << /PrintScaling /None >> >>"
        self.objects[1] = (
            "<< /Type /Pages /Kids ["
            + " ".join("%d 0 R" % n for n in self.pages)
            + "] /Count %d >>" % len(self.pages)
        ).encode()
        b = io.BytesIO()
        b.write(b"%PDF-1.5\n%\xd0\xd4\xc5\xd8\n")
        offsets = [0]
        for j, q in enumerate(self.objects):
            offsets.append(b.tell())
            b.write(b"%d 0 obj\n" % (j + 1) + q + b"\nendobj\n")
        start = b.tell()
        b.write(b"xref\n0 %d\n0000000000 65535 f \n" % len(offsets))
        for x in offsets[1:]:
            b.write(b"%010d 00000 n \n" % x)
        b.write(
            b"trailer\n<< /Size %d /Root 1 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (len(offsets), self.meta, start)
        )
        write(path, b.getvalue())


def placement(items, copies=1):
    if not 1 <= copies <= 32:
        raise ValueError("每片份数需在 1–32 之间")
    x = 15.0
    y = 24.0
    row = 0.0
    page = 0
    rows = []
    for j in sorted(range(len(items)), key=lambda i: -items[i][2]["mm"][1]):
        w, h = items[j][2]["mm"]
        if w > 179 or h > 237:
            raise ValueError("图案在当前尺寸下超出 A4 安全区，请拆开。不会自动缩小")
        for count in range(copies):
            if x + w > 195:
                x = 15.0
                y += row + 9
                row = 0.0
            if y + h > 266:
                x = 15.0
                y = 24.0
                row = 0.0
                page += 1
            rows.append(dict(sheet=page + 1, label=items[j][0], id=j + 1, repeat=count + 1, x=x, y=y, w=w, h=h))
            row = max(row, h)
            x += max(w, 9.0) + 5
    return rows


def line(x0, y0, x1, y1):
    return "%.6f %.6f m %.6f %.6f l S" % (x0, 297 - y0, x1, 297 - y1)


def label(x, y, text, q=2.7):
    return "BT /F %.2f Tf %.5f %.5f Td (%s) Tj ET" % (q, x, 297.0 - y, text.replace("(", "[").replace(")", "]"))


def packet(folder, items, credit="", copies=1, mirror=False):
    dest = Path(folder)
    dest.mkdir(exist_ok=True, parents=True)
    rows = placement(items, copies=copies)
    for kind, file in enumerate(("01_彩版_A4.pdf", "02_裁线与试贴_A4.pdf", "03_白墨蒙版_A4.pdf")):
        pdf = PDF(file, credit)
        for idx in range(1, 1 + max(r["sheet"] for r in rows)):
            cmd = [f"{MM:.11f} 0 0 {MM:.11f} 0 0 cm", "0.12 w 0 G 0 g"]
            images = []
            if mirror:
                cmd.append("-1 0 0 1 210 0 cm")
            for x, y in [(11, 14), (199, 14), (11, 268), (199, 268)]:
                cmd.extend([line(x - 2, y, x + 2, y), line(x, y - 2, x, y + 2)])
            for p in (r for r in rows if r["sheet"] == idx):
                j = p["id"] - 1
                a = items[j][1]
                r = items[j][2]
                x, y, w, h = p["x"], p["y"], p["w"], p["h"]
                data = r["white"] if kind == 2 else (r["original"] if kind == 1 else r["art"])
                image = pdf.image(data, kind == 2)
                cmd.append("q %.7f 0 0 %.7f %.7f %.7f cm /I%d Do Q" % (w, h, x, 297 - y - h, len(images)))
                images.append(image)
                if kind == 1:
                    cmd.extend(["0.12 w .6 .09 .18 RG"])
                    for ring in loops(a["region"]):
                        xy = ring - r["start"] + [x, 297.0 - y]
                        path = (
                            "%.6f %.6f m " % tuple(xy[0])
                            + " ".join("%.6f %.6f l" % tuple(pt) for pt in xy[1:])
                            + " h S"
                        )
                        cmd.append(path)
                    cmd.append(label(x, y + h + 3.75, "P%02d" % (j + 1), 2.5))
            if kind == 1:
                cmd += [
                    "0 G 0 g",
                    label(15, 14, "MMD  /  PAPER FIT     +     CUT GUIDE        %02d" % idx, 3.3),
                    label(140, 14, "A4    1:1    /    Print at 100%", 3.0),
                    line(15, 279, 115, 279),
                ]
                for i in range(11):
                    cmd.append(line(15 + i * 10, 276.8 if i % 5 == 0 else 277.8, 15 + i * 10, 281))
                cmd.extend(
                    [
                        label(15, 285, "0", 2.4),
                        label(61, 285, "50 mm", 2.4),
                        label(107, 285, "100 mm", 2.4),
                        label(135, 279, "Check the 100 mm ruler first.", 2.7),
                        label(135, 284, "Artwork and backing are separate.", 2.7),
                    ]
                )
            pdf.page(cmd, images)
        pdf.save(dest / file)
    table(
        dest / "定位表.csv",
        [["代号", "条目", "页", "份", "左 mm", "上 mm", "宽 mm", "高 mm", "最大伸缩百分比", "重叠 mm²"]]
        + [
            [
                "P%02d" % p["id"],
                p["label"],
                p["sheet"],
                p["repeat"],
                *[round(p[k], 4) for k in ("x", "y", "w", "h")],
                round(items[p["id"] - 1][1]["stats"]["max_pct"], 4),
                round(items[p["id"] - 1][1]["stats"]["overlap_mm2"], 5),
            ]
            for p in rows
        ],
    )
    save(dest / "印刷坐标.json", dict(paper="A4", unit="mm", mirror=mirror, credit=credit, placement=rows))
    write(
        dest / "印刷说明.txt",
        "\n".join(
            [
                str(credit),
                "仅用于本地试制，先核对原作及编辑方规约。",
                "页面为 A4 原尺寸。先用普通纸打印 02，关闭适应纸张，选实际大小或 100%，量取 100 mm 标尺。",
                "按代号比对定位表与分片文件。预留边距包含出血。不要把 UV 贴图原件当成 1:1 纸样。",
                "01 为带透明通道的彩版，02 为检查裁线，03 的黑色表示需要白墨的位置。白墨版仅供支持白墨的印制流程。",
                "与厂商确认底色、印刷面和是否要镜像。当前镜像设置为" + ("已镜像。" if mirror else "正向。"),
                "彩版与白墨版按四角套准。请先试贴，贴纸和粘合剂实物附着力未验证。",
            ]
        ),
    )
    return rows

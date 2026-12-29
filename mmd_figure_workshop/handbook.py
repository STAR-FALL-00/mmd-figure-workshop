# SPDX-License-Identifier: GPL-3.0-or-later
"""Copy a self-contained, searchable offline handbook outside the installed add-on."""

from pathlib import Path


def create(root):
    src = Path(__file__).with_name("handbook.html")
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    data = src.read_bytes()
    for i in range(1, 10000):
        out = root / ("MMD手办工坊_操作手册" + ("" if i == 1 else "_" + str(i)) + ".html")
        try:
            with out.open("xb") as fp:
                fp.write(data)
            return out
        except FileExistsError:
            if (
                out.is_file()
                and not out.is_symlink()
                and out.stat().st_size == len(data)
                and out.read_bytes() == data
            ):
                return out
    raise ValueError("请选择新的工作目录")

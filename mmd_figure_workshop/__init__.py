# SPDX-License-Identifier: GPL-3.0-or-later
"""MMD Figure Workshop. The pure modules also support inventory from Python."""


def register():
    from . import ui

    ui.install()


def unregister():
    from . import ui

    ui.remove()


# Windows wheels may leave runtime DLLs in .data/platlib in non-pip installs.
import importlib.util as _iu
import os as _os
from pathlib import Path as _Path

_dll_handles = []
if _os.name == "nt":
    _spec = _iu.find_spec("manifold3d")
    if _spec and _spec.origin:
        _p = _Path(_spec.origin).parent / "manifold3d-4.0.0.data" / "platlib"
        if _p.is_dir():
            _dll_handles.append(_os.add_dll_directory(str(_p)))

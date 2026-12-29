# SPDX-License-Identifier: GPL-3.0-or-later
"""Pose Spring. An independent Blender pose and secondary motion tool."""

import bpy
from . import setup, actions, runtime, interface, overlay
from bpy.props import PointerProperty

classes = setup.CLASSES + actions.CLASSES + interface.CLASSES


def _start():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.PoseBone.spring_proxy = PointerProperty(type=setup.PS_BoneProxy)
    bpy.types.Object.pose_spring = PointerProperty(type=setup.PS_Data)
    for name, fn in runtime.HOOKS:
        hooks = getattr(bpy.app.handlers, name)
        if fn not in hooks:
            hooks.append(fn)
    overlay.ensure()
    actions.make_keys()


def _stop():
    runtime.cleanup()
    actions.remove_keys()
    overlay.remove()
    for name, fn in runtime.HOOKS:
        hooks = getattr(bpy.app.handlers, name)
        if fn in hooks:
            hooks.remove(fn)
    del bpy.types.Object.pose_spring
    del bpy.types.PoseBone.spring_proxy
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


# An embedded and a standalone install share a single set of RNA classes.
# Keep this registry on the Python module, not driver_namespace (reset when opening a file).
def register():
    shared = getattr(bpy, "_mfw_spring_shared", None)
    if shared is None:
        if hasattr(bpy.types.PoseBone, "spring_proxy"):
            # User has the independent 1.0 release installed already.
            return
        _start()
        shared = {"owners": set(), "stop": _stop, "runtime": runtime, "module": __import__("sys").modules[__name__]}
        bpy._mfw_spring_shared = shared
    shared["owners"].add(__name__)


def unregister():
    shared = getattr(bpy, "_mfw_spring_shared", None)
    if not shared:
        return
    shared["owners"].discard(__name__)
    if not shared["owners"]:
        shared["stop"]()
        del bpy._mfw_spring_shared

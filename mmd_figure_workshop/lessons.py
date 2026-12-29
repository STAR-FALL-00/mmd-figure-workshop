# SPDX-License-Identifier: GPL-3.0-or-later
"""Match panel context to authored, local video chapters. No remote resources."""

ROUTES = {
    "SOURCE": "m04",
    "POSE": {"ALIGN": "m06", "FINGERS": "s08", "SAVE": "m09"},
    "PHYS": {"SPRING": "s03", "BULLET": "s14"},
    "FORM": {"PATCH": "m12", "SHELL": "m12", "COMPARE": "m13"},
    "SKIN": {"UV": "m17", "SCULPT": "m15", "PRINT": "m19"},
    "PRINT": "m21",
    "JOINT": "m22",
    "CHECK": "v02",
    "LAB": {"QUICK": "m01", "KIT": "m30", "JOBS": "m30"},
}
PANES = {
    "POSE": "pose_page",
    "PHYS": "physics_page",
    "FORM": "coat_page",
    "SKIN": "texture_page",
    "LAB": "lab_page",
}
SPECIAL = ("m25", "s15", "v07", "v08", "v05", "m26")
KEYS = {s for v in ROUTES.values() for s in ([v] if isinstance(v, str) else v.values())} | set(SPECIAL)


def chapter(c, resident=False, active=None):
    if resident:
        return "s15"
    group = str(active.get("mfw_view_set", "")) if active and hasattr(active, "get") else ""
    if c.tab == "LAB" and c.lab_page == "QUICK" and (
        group.startswith("PP") or "泡泡" in c.title
    ):
        return "m25"
    if c.tab == "CHECK":
        if group in ("G", "H"):
            return "v05"
        if group == "D":
            return "v07"
    if c.tab == "JOINT" and group == "D":
        return "v07"
    if c.tab == "PRINT" and group == "PP":
        return "m26"
    if c.tab == "SKIN" and c.texture_page == "PRINT" and group in ("PP", "P"):
        return "v08"
    route = ROUTES.get(c.tab, "m01")
    if isinstance(route, str):
        return route
    return route.get(getattr(c, PANES[c.tab]), "m01")


def link(home, key):
    # A local navigation file preserves fragments even on systems which treat # as
    # a literal in Blender's filepath argument. Only the curated codes are valid.
    if key in KEYS:
        leaf = home / "工作流" / "视频索引" / (key + ".html")
        if leaf.is_file():
            return leaf
    return home / "先看这里.html"

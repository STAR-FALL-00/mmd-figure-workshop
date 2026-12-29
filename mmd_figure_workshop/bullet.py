# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared native Bullet implementation. The workshop supplies project provenance and PMX metadata."""

from .pose_spring import native
from . import studio
from .ingest import rig_data


def create(selected=True, raw=False, include_fixed=True, frames=42):
    return native.create(selected, raw, include_fixed, frames, s=studio, rig_data=rig_data)


def samples(end=None, all_frames=False):
    return native.samples(end, all_frames, s=studio)


def home():
    return native.home(s=studio)


def bake(all_frames=True, end=None):
    return native.bake(all_frames, end, s=studio)


def params(a, selected=True, import_pmx=False, include_fixed=True):
    return native.params(a, selected, import_pmx, include_fixed, s=studio, rig_data=rig_data)


def back():
    return native.back(studio)

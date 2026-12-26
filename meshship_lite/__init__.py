# MeshShip — Game Asset Export Pipeline for Blender 4.2 – 5.3+
# SPDX-License-Identifier: GPL-3.0-or-later

bl_info = {
    "name": "MeshShip — Game Asset Exporter",
    "author": "PolyForgeWorks",
    "version": (1, 0, 0),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar (N) > MeshShip",
    "description": "Non-destructive one-click game asset audit, auto-fix, colliders, LODs, and batch export for UE5, Unity & Godot 4.",
    "category": "Import-Export",
}

import bpy

from . import properties
from . import audit
from . import colliders
from . import lods
from . import exporter
from . import ui

# Edition flag: toggled automatically by build_releases.py ("PRO" vs "LITE")
EDITION = "LITE"

MODULES = (
    properties,
    audit,
    colliders,
    lods,
    exporter,
    ui,
)


def register():
    for mod in MODULES:
        mod.register()


def unregister():
    for mod in reversed(MODULES):
        mod.unregister()


if __name__ == "__main__":
    register()

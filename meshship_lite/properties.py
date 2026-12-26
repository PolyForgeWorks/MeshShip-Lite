# SPDX-License-Identifier: GPL-3.0-or-later

import bpy
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    EnumProperty,
    FloatProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)
from bpy.types import PropertyGroup


class MeshShipAuditItem(PropertyGroup):
    object_name: StringProperty(name="Object")
    code: StringProperty(name="Code")
    severity: EnumProperty(
        name="Severity",
        items=[
            ("ERROR", "Error", "Critical issue that may break engine import"),
            ("WARNING", "Warning", "Recommended to fix before shipping"),
            ("OK", "OK", "Passed check"),
        ],
        default="WARNING",
    )
    message: StringProperty(name="Message")
    fixable: BoolProperty(name="Fixable", default=False)


def _on_engine_update(self, _context):
    if self.target_engine == "UE5":
        self.export_format = "FBX"
        self.apply_unity_rotation = False
        self.collider_type = "CONVEX"
    elif self.target_engine == "UNITY":
        self.export_format = "FBX"
        self.apply_unity_rotation = True
        self.collider_type = "BOX"
    elif self.target_engine == "GODOT":
        self.export_format = "GLB"
        self.apply_unity_rotation = False
        self.collider_type = "CONVEX"


class MeshShipSettings(PropertyGroup):
    # --- Target Engine & Output ---
    target_engine: EnumProperty(
        name="Engine",
        description="Target game engine preset",
        items=[
            ("UE5", "Unreal Engine 5", "FBX with UE5 scale, smoothing & UCX/UBX/USP colliders"),
            ("UNITY", "Unity", "FBX with Unity axis fix (-90 X baked) & _LOD naming"),
            ("GODOT", "Godot 4", "glTF 2.0 (.glb) with native -colonly/-convcolonly suffixes"),
        ],
        default="UE5",
        update=_on_engine_update,
    )

    export_format: EnumProperty(
        name="Format",
        items=[
            ("FBX", "FBX (.fbx)", "Autodesk FBX binary"),
            ("GLB", "glTF Binary (.glb)", "Single-file glTF 2.0 binary (recommended for Godot)"),
            ("GLTF", "glTF Separate (.gltf)", "glTF 2.0 with separate textures"),
        ],
        default="FBX",
    )

    export_path: StringProperty(
        name="Export Folder",
        description="Directory where exported game assets will be saved",
        default="//exports/",
        subtype="DIR_PATH",
    )

    export_mode: EnumProperty(
        name="Batch Mode",
        items=[
            ("SINGLE", "Active / Combined", "Export selection as a single asset file"),
            ("PER_OBJECT", "Batch Per Object (Pro)", "Export each selected mesh as its own file"),
            ("PER_COLLECTION", "Batch Per Collection (Pro)", "Export each child collection as its own file"),
        ],
        default="SINGLE",
    )

    file_prefix: StringProperty(
        name="Prefix",
        description="Optional filename prefix (e.g. SM_ for Unreal Static Meshes)",
        default="SM_",
    )

    # --- Non-Destructive Prep ---
    non_destructive: BoolProperty(
        name="Non-Destructive Export",
        description="Run all transforms, triangulation, LODs & colliders on temporary copies without altering your scene",
        default=True,
    )

    origin_mode: EnumProperty(
        name="Origin",
        items=[
            ("KEEP", "Keep Original", "Preserve object origin as-is"),
            ("WORLD_ZERO", "Move to World Zero", "Temporarily center asset at (0,0,0) for export"),
            ("BOTTOM_CENTER", "Bottom Center", "Set pivot to bottom-center of bounding box and zero at origin"),
        ],
        default="WORLD_ZERO",
    )

    apply_transforms: BoolProperty(
        name="Apply Scale & Rotation",
        default=True,
    )

    apply_modifiers: BoolProperty(
        name="Apply Modifiers",
        default=True,
    )

    triangulate_mesh: BoolProperty(
        name="Triangulate on Export",
        description="Convert quads/n-gons to triangles on the exported copy",
        default=False,
    )

    apply_unity_rotation: BoolProperty(
        name="Fix Unity -90° X Rotation",
        description="Bake -90° X axis compensation so Unity imports with clean (0,0,0) rotation",
        default=False,
    )

    # --- Colliders (Pro) ---
    generate_colliders: BoolProperty(
        name="Include Auto-Colliders",
        description="Automatically generate engine-compliant collision meshes",
        default=False,
    )

    collider_type: EnumProperty(
        name="Collider Shape",
        items=[
            ("BOX", "Bounding Box", "Oriented box collider (UBX / -colonly)"),
            ("CONVEX", "Convex Hull", "Tight convex hull collider (UCX / -convcolonly)"),
            ("SPHERE", "Bounding Sphere", "Low-poly sphere collider (USP / -colonly)"),
        ],
        default="CONVEX",
    )

    collider_hull_ratio: FloatProperty(
        name="Hull Simplification",
        description="Decimate ratio for convex hull colliders (lower = simpler collision)",
        default=0.35,
        min=0.05,
        max=1.0,
        subtype="FACTOR",
    )

    # --- LODs (Pro) ---
    generate_lods: BoolProperty(
        name="Generate LOD Chain",
        description="Automatically generate multi-level LOD meshes on export",
        default=False,
    )

    lod_count: IntProperty(
        name="LOD Levels",
        description="Number of additional LOD levels beyond LOD0",
        default=2,
        min=1,
        max=3,
    )

    lod1_ratio: FloatProperty(name="LOD1 Ratio", default=0.50, min=0.05, max=0.95, subtype="FACTOR")
    lod2_ratio: FloatProperty(name="LOD2 Ratio", default=0.25, min=0.03, max=0.80, subtype="FACTOR")
    lod3_ratio: FloatProperty(name="LOD3 Ratio", default=0.10, min=0.01, max=0.50, subtype="FACTOR")

    # --- Audit Settings ---
    max_tri_budget: IntProperty(
        name="Triangle Budget",
        description="Warn when a mesh exceeds this triangle count",
        default=25000,
        min=100,
        max=2000000,
    )

    audit_results: CollectionProperty(type=MeshShipAuditItem)
    last_audit_summary: StringProperty(name="Last Audit", default="Not run yet")
    last_export_summary: StringProperty(name="Last Export", default="")


CLASSES = (
    MeshShipAuditItem,
    MeshShipSettings,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.meshship = PointerProperty(type=MeshShipSettings)


def unregister():
    if hasattr(bpy.types.Scene, "meshship"):
        del bpy.types.Scene.meshship
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)

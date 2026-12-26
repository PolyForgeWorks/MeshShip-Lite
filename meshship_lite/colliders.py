# SPDX-License-Identifier: GPL-3.0-or-later

import bpy
import bmesh
from mathutils import Vector
from bpy.types import Operator


def get_collider_name(base_name, engine, collider_type, index=1):
    """Return engine-compliant collision mesh naming."""
    if engine == "UE5":
        prefix = {"BOX": "UBX", "CONVEX": "UCX", "SPHERE": "USP"}.get(collider_type, "UCX")
        return f"{prefix}_{base_name}_{index:02d}"
    elif engine == "GODOT":
        suffix = "-convcolonly" if collider_type == "CONVEX" else "-colonly"
        return f"{base_name}{suffix}"
    else:  # UNITY
        return f"{base_name}_Collider_{index:02d}"


def create_collider_object(source_obj, engine="UE5", collider_type="CONVEX", hull_ratio=0.35, collection=None):
    """Create a collision mesh object matching source_obj's local bounds or convex hull.

    Returns the newly created collider Object.
    """
    col_name = get_collider_name(source_obj.name, engine, collider_type, index=1)
    mesh = bpy.data.meshes.new(name=f"{col_name}_Mesh")
    col_obj = bpy.data.objects.new(name=col_name, object_data=mesh)

    target_col = collection or (source_obj.users_collection[0] if source_obj.users_collection else bpy.context.scene.collection)
    target_col.objects.link(col_obj)

    col_obj.matrix_world = source_obj.matrix_world.copy()
    col_obj.display_type = "WIRE"
    col_obj.hide_render = True

    bm = bmesh.new()
    try:
        if collider_type == "BOX":
            bbox = [Vector(corner) for corner in source_obj.bound_box]
            min_v = Vector((min(v.x for v in bbox), min(v.y for v in bbox), min(v.z for v in bbox)))
            max_v = Vector((max(v.x for v in bbox), max(v.y for v in bbox), max(v.z for v in bbox)))
            center = (min_v + max_v) * 0.5
            size = max_v - min_v
            bmesh.ops.create_cube(bm, size=1.0)
            for v in bm.verts:
                v.co.x = v.co.x * max(size.x, 1e-4) + center.x
                v.co.y = v.co.y * max(size.y, 1e-4) + center.y
                v.co.z = v.co.z * max(size.z, 1e-4) + center.z

        elif collider_type == "SPHERE":
            bbox = [Vector(corner) for corner in source_obj.bound_box]
            min_v = Vector((min(v.x for v in bbox), min(v.y for v in bbox), min(v.z for v in bbox)))
            max_v = Vector((max(v.x for v in bbox), max(v.y for v in bbox), max(v.z for v in bbox)))
            center = (min_v + max_v) * 0.5
            radius = max((max_v - min_v).length * 0.5, 1e-4)
            bmesh.ops.create_icosphere(bm, subdivisions=2, radius=radius)
            for v in bm.verts:
                v.co += center

        else:  # CONVEX
            bm.from_mesh(source_obj.data)
            if len(bm.verts) >= 4:
                result = bmesh.ops.convex_hull(bm, input=bm.verts)
                hull_geom = set(result.get("geom", []))
                interior_verts = [v for v in bm.verts if v not in hull_geom]
                if interior_verts:
                    bmesh.ops.delete(bm, geom=interior_verts, context="VERTS")
                bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
            else:
                bmesh.ops.create_cube(bm, size=1.0)

        bm.to_mesh(mesh)
        mesh.update()
    finally:
        bm.free()

    # Optional simplification for dense convex hulls
    if collider_type == "CONVEX" and hull_ratio < 0.99 and len(mesh.polygons) > 24:
        mod = col_obj.modifiers.new(name="MeshShip_HullDecimate", type="DECIMATE")
        mod.ratio = hull_ratio
        depsgraph = bpy.context.evaluated_depsgraph_get()
        eval_obj = col_obj.evaluated_get(depsgraph)
        new_mesh = bpy.data.meshes.new_from_object(eval_obj)
        col_obj.modifiers.remove(mod)
        old_mesh = col_obj.data
        col_obj.data = new_mesh
        bpy.data.meshes.remove(old_mesh)

    col_obj["meshship_collider"] = True
    col_obj["meshship_source"] = source_obj.name
    return col_obj


class MESHSHIP_OT_generate_colliders(Operator):
    bl_idname = "meshship.generate_colliders"
    bl_label = "Generate Colliders in Scene"
    bl_description = "Generate engine-compliant collision meshes for selected objects"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import EDITION
        if EDITION != "PRO":
            self.report({"WARNING"}, "Auto-Collider generation is a MeshShip Pro feature.")
            return {"CANCELLED"}

        props = context.scene.meshship
        meshes = [o for o in context.selected_objects if o.type == "MESH" and not o.get("meshship_collider")]
        if not meshes:
            self.report({"WARNING"}, "Select at least one mesh object")
            return {"CANCELLED"}

        created = 0
        for obj in meshes:
            create_collider_object(
                obj,
                engine=props.target_engine,
                collider_type=props.collider_type,
                hull_ratio=props.collider_hull_ratio,
            )
            created += 1

        self.report({"INFO"}, f"Generated {created} {props.target_engine} collider(s)")
        return {"FINISHED"}


CLASSES = (
    MESHSHIP_OT_generate_colliders,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)

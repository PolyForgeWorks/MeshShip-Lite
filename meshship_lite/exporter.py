# SPDX-License-Identifier: GPL-3.0-or-later

import math
import os
import subprocess
import sys
import time
import json
import bpy
import bmesh
from mathutils import Euler, Matrix, Vector
from bpy.types import Operator
from bpy_extras.io_utils import ImportHelper

from . import colliders, lods


def _sanitize_filename(name):
    safe = "".join(c if (c.isalnum() or c in ("_", "-", ".")) else "_" for c in name)
    return safe.strip("_") or "Asset"


def _resolve_export_dir(raw_path):
    abs_path = bpy.path.abspath(raw_path)
    if not abs_path or raw_path.startswith("//") and not bpy.data.filepath:
        # Fallback to user home / MeshShip_Exports if .blend is unsaved
        abs_path = os.path.join(os.path.expanduser("~"), "MeshShip_Exports")
    os.makedirs(abs_path, exist_ok=True)
    return abs_path


def _duplicate_for_export(context, src_obj, temp_col, apply_modifiers=True):
    """Create an independent temporary copy of src_obj in temp_col."""
    if apply_modifiers:
        depsgraph = context.evaluated_depsgraph_get()
        eval_obj = src_obj.evaluated_get(depsgraph)
        mesh = bpy.data.meshes.new_from_object(eval_obj, preserve_all_data_layers=True, depsgraph=depsgraph)
    else:
        mesh = src_obj.data.copy()

    mesh.name = f"__ms_tmp_{src_obj.name}_mesh"
    dup = bpy.data.objects.new(name=src_obj.name, object_data=mesh)
    dup.matrix_world = src_obj.matrix_world.copy()
    temp_col.objects.link(dup)
    return dup


def _prepare_temp_objects(context, temp_objs, props):
    """Apply origin, transform, Unity axis compensation, and triangulation on temp copies."""
    if not temp_objs:
        return

    # 1. Compute group pivot offset if centering or bottom-centering
    if props.origin_mode in ("WORLD_ZERO", "BOTTOM_CENTER"):
        all_corners = []
        for obj in temp_objs:
            for corner in obj.bound_box:
                all_corners.append(obj.matrix_world @ Vector(corner))

        if all_corners:
            min_x = min(v.x for v in all_corners)
            max_x = max(v.x for v in all_corners)
            min_y = min(v.y for v in all_corners)
            max_y = max(v.y for v in all_corners)
            min_z = min(v.z for v in all_corners)

            if props.origin_mode == "BOTTOM_CENTER":
                offset = Vector(((min_x + max_x) * 0.5, (min_y + max_y) * 0.5, min_z))
            else:
                # Move active/first object's origin to world zero, keeping relative layout
                offset = temp_objs[0].matrix_world.translation.copy()

            for obj in temp_objs:
                obj.location -= offset

    # 2. Apply scale & rotation + optional Unity -90 X bake + optional triangulation
    for obj in temp_objs:
        if props.apply_transforms:
            # Bake scale & rotation directly into mesh vertices
            loc, rot, scale = obj.matrix_world.decompose()
            bake_mat = rot.to_matrix().to_4x4() @ Matrix.Diagonal((scale.x, scale.y, scale.z, 1.0))
            obj.data.transform(bake_mat)
            obj.matrix_world = Matrix.Translation(loc)

            # Fix normals if determinant was negative
            if bake_mat.determinant() < 0:
                bm = bmesh.new()
                try:
                    bm.from_mesh(obj.data)
                    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
                    bm.to_mesh(obj.data)
                finally:
                    bm.free()

        if props.apply_unity_rotation and props.target_engine == "UNITY":
            # Classic Blender->Unity fix: rotate mesh +90 X, rotate object -90 X
            rot_pos = Euler((math.radians(90.0), 0.0, 0.0), "XYZ").to_matrix().to_4x4()
            obj.data.transform(rot_pos)
            obj.rotation_euler.x -= math.radians(90.0)

        if props.triangulate_mesh:
            bm = bmesh.new()
            try:
                bm.from_mesh(obj.data)
                bmesh.ops.triangulate(bm, faces=bm.faces)
                bm.to_mesh(obj.data)
            finally:
                bm.free()

        obj.data.update()


def _export_objects_to_file(context, objects_to_export, filepath, props):
    """Select only objects_to_export and invoke Blender's native FBX/glTF exporter."""
    bpy.ops.object.select_all(action="DESELECT")
    for obj in objects_to_export:
        obj.select_set(True)
    if objects_to_export:
        context.view_layer.objects.active = objects_to_export[0]

    if props.export_format == "FBX":
        axis_forward = "-Z"
        axis_up = "Y"
        mesh_smooth = "FACE" if props.target_engine == "UE5" else "OFF"
        bpy.ops.export_scene.fbx(
            filepath=filepath,
            use_selection=True,
            global_scale=1.0,
            apply_unit_scale=True,
            apply_scale_options="FBX_SCALE_ALL",
            use_space_transform=True,
            bake_space_transform=False,
            object_types={"MESH", "EMPTY", "ARMATURE"},
            use_mesh_modifiers=False,  # already baked on temp copies
            mesh_smooth_type=mesh_smooth,
            add_leaf_bones=False,
            axis_forward=axis_forward,
            axis_up=axis_up,
        )
    else:
        export_fmt = "GLB" if props.export_format == "GLB" else "GLTF_SEPARATE"
        bpy.ops.export_scene.gltf(
            filepath=filepath,
            export_format=export_fmt,
            use_selection=True,
            export_apply=False,  # already baked on temp copies
            export_yup=True,
        )


def _export_group(context, source_meshes, asset_name, export_dir, props, is_pro):
    """Non-destructively prepare and export one logical asset group."""
    ext = {"FBX": ".fbx", "GLB": ".glb", "GLTF": ".gltf"}[props.export_format]
    prefix = props.file_prefix or ""
    clean_name = _sanitize_filename(asset_name)
    if prefix and not clean_name.startswith(prefix):
        filename = f"{prefix}{clean_name}{ext}"
    else:
        filename = f"{clean_name}{ext}"
    filepath = os.path.join(export_dir, filename)

    temp_col = bpy.data.collections.new(name="__MeshShip_TempExport")
    context.scene.collection.children.link(temp_col)

    created_objs = []
    created_meshes = []
    renamed_originals = []

    try:
        base_copies = []
        for src in source_meshes:
            orig_name = src.name
            src.name = f"__ms_orig_{orig_name}"
            renamed_originals.append((src, orig_name))

            dup = _duplicate_for_export(context, src, temp_col, apply_modifiers=props.apply_modifiers)
            dup.name = orig_name
            base_copies.append(dup)
            created_objs.append(dup)
            created_meshes.append(dup.data)

        _prepare_temp_objects(context, base_copies, props)

        export_batch = list(base_copies)

        # Pro: Auto-Colliders
        if is_pro and props.generate_colliders:
            for obj in base_copies:
                col_obj = colliders.create_collider_object(
                    obj,
                    engine=props.target_engine,
                    collider_type=props.collider_type,
                    hull_ratio=props.collider_hull_ratio,
                    collection=temp_col,
                )
                created_objs.append(col_obj)
                created_meshes.append(col_obj.data)
                export_batch.append(col_obj)

        # Pro: Auto-LODs
        if is_pro and props.generate_lods:
            ratios = lods.get_lod_ratios(props)
            for obj in base_copies:
                if not obj.name.endswith("_LOD0"):
                    obj.name = f"{obj.name}_LOD0"
                lod_objs = lods.create_lod_chain(obj, ratios, collection=temp_col)
                for lo in lod_objs:
                    created_objs.append(lo)
                    created_meshes.append(lo.data)
                    export_batch.append(lo)

        _export_objects_to_file(context, export_batch, filepath, props)
        return filepath

    finally:
        # Clean up every temporary object, mesh, and collection
        for obj in created_objs:
            if obj.name in bpy.data.objects:
                bpy.data.objects.remove(obj, do_unlink=True)
        for m in created_meshes:
            if m.name in bpy.data.meshes and m.users == 0:
                bpy.data.meshes.remove(m)
        if temp_col.name in bpy.data.collections:
            bpy.data.collections.remove(temp_col)
        # Restore original object names cleanly
        for src, orig_name in renamed_originals:
            if src.name in bpy.data.objects:
                src.name = orig_name


class MESHSHIP_OT_export(Operator):
    bl_idname = "meshship.export"
    bl_label = "Ship Asset(s)"
    bl_description = "Non-destructively prepare and export selected assets for your target game engine"
    bl_options = {"REGISTER"}

    def execute(self, context):
        from . import EDITION
        is_pro = EDITION == "PRO"
        props = context.scene.meshship

        if not is_pro and props.export_mode != "SINGLE":
            self.report({"WARNING"}, "Batch Per-Object / Per-Collection export is a MeshShip Pro feature. Switching to Single mode or upgrade to Pro!")
            return {"CANCELLED"}

        prev_active = context.view_layer.objects.active
        prev_selected = list(context.selected_objects)

        t0 = time.perf_counter()
        export_dir = _resolve_export_dir(props.export_path)
        exported_files = []

        try:
            if context.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")

            if props.export_mode == "PER_COLLECTION":
                collections = [c for c in context.scene.collection.children if any(o.type == "MESH" for o in c.all_objects)]
                if not collections:
                    self.report({"WARNING"}, "No child collections containing meshes found")
                    return {"CANCELLED"}
                for col in collections:
                    col_meshes = [o for o in col.all_objects if o.type == "MESH" and not o.get("meshship_collider")]
                    if col_meshes:
                        fp = _export_group(context, col_meshes, col.name, export_dir, props, is_pro)
                        exported_files.append(fp)

            else:
                meshes = [o for o in prev_selected if o.type == "MESH" and not o.get("meshship_collider")]
                if not meshes and prev_active and prev_active.type == "MESH":
                    meshes = [prev_active]

                if not meshes:
                    self.report({"WARNING"}, "Select at least one mesh object to export")
                    return {"CANCELLED"}

                if props.export_mode == "PER_OBJECT":
                    for obj in meshes:
                        fp = _export_group(context, [obj], obj.name, export_dir, props, is_pro)
                        exported_files.append(fp)
                else:
                    asset_name = prev_active.name if (prev_active and prev_active in meshes) else meshes[0].name
                    fp = _export_group(context, meshes, asset_name, export_dir, props, is_pro)
                    exported_files.append(fp)

        finally:
            bpy.ops.object.select_all(action="DESELECT")
            for s in prev_selected:
                if s.name in bpy.data.objects:
                    s.select_set(True)
            if prev_active and prev_active.name in bpy.data.objects:
                context.view_layer.objects.active = prev_active

        elapsed = time.perf_counter() - t0
        props.last_export_summary = f"Shipped {len(exported_files)} file(s) to {export_dir} ({elapsed:.2f}s)"
        self.report({"INFO"}, props.last_export_summary)
        return {"FINISHED"}


class MESHSHIP_OT_save_preset(Operator):
    bl_idname = "meshship.save_preset"
    bl_label = "Save JSON Preset"
    bl_description = "Save current MeshShip settings as a reusable JSON preset in the export folder"

    def execute(self, context):
        from . import EDITION
        if EDITION != "PRO":
            self.report({"WARNING"}, "JSON Presets are a MeshShip Pro feature.")
            return {"CANCELLED"}

        props = context.scene.meshship
        export_dir = _resolve_export_dir(props.export_path)
        preset_path = os.path.join(export_dir, f"meshship_preset_{props.target_engine.lower()}.json")

        data = {
            "target_engine": props.target_engine,
            "export_format": props.export_format,
            "export_mode": props.export_mode,
            "file_prefix": props.file_prefix,
            "origin_mode": props.origin_mode,
            "apply_transforms": props.apply_transforms,
            "apply_modifiers": props.apply_modifiers,
            "triangulate_mesh": props.triangulate_mesh,
            "apply_unity_rotation": props.apply_unity_rotation,
            "generate_colliders": props.generate_colliders,
            "collider_type": props.collider_type,
            "collider_hull_ratio": props.collider_hull_ratio,
            "generate_lods": props.generate_lods,
            "lod_count": props.lod_count,
            "lod1_ratio": props.lod1_ratio,
            "lod2_ratio": props.lod2_ratio,
            "lod3_ratio": props.lod3_ratio,
            "max_tri_budget": props.max_tri_budget,
        }
        with open(preset_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

        self.report({"INFO"}, f"Saved preset to {preset_path}")
        return {"FINISHED"}


class MESHSHIP_OT_load_preset(Operator, ImportHelper):
    bl_idname = "meshship.load_preset"
    bl_label = "Load JSON Preset"
    bl_description = "Load MeshShip export settings from a JSON preset file"
    filename_ext = ".json"
    filter_glob: bpy.props.StringProperty(default="*.json", options={"HIDDEN"})

    def execute(self, context):
        from . import EDITION
        if EDITION != "PRO":
            self.report({"WARNING"}, "JSON Presets are a MeshShip Pro feature.")
            return {"CANCELLED"}

        props = context.scene.meshship
        try:
            with open(self.filepath, "r", encoding="utf-8") as f:
                data = json.load(f)
            for key, val in data.items():
                if hasattr(props, key):
                    setattr(props, key, val)
        except Exception as exc:
            self.report({"ERROR"}, f"Failed to load preset: {exc}")
            return {"CANCELLED"}

        self.report({"INFO"}, f"Loaded preset from {os.path.basename(self.filepath)}")
        return {"FINISHED"}


class MESHSHIP_OT_open_export_folder(Operator):
    bl_idname = "meshship.open_export_folder"
    bl_label = "Open Export Folder"
    bl_description = "Open the current export folder in your system file explorer"

    def execute(self, context):
        props = context.scene.meshship
        export_dir = _resolve_export_dir(props.export_path)
        try:
            if sys.platform == "win32":
                os.startfile(export_dir)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", export_dir])
            else:
                subprocess.Popen(["xdg-open", export_dir])
        except Exception as exc:
            self.report({"WARNING"}, f"Could not open folder: {exc}")
            return {"CANCELLED"}
        return {"FINISHED"}


CLASSES = (
    MESHSHIP_OT_export,
    MESHSHIP_OT_save_preset,
    MESHSHIP_OT_load_preset,
    MESHSHIP_OT_open_export_folder,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)

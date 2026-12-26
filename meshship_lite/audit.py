# SPDX-License-Identifier: GPL-3.0-or-later

import math
import bpy
import bmesh
from bpy.types import Operator


def audit_mesh_object(obj, max_tri_budget=25000):
    """Run game-readiness health checks on a single mesh object.

    Returns a list of dicts: {object_name, code, severity, message, fixable}.
    """
    issues = []
    if obj.type != "MESH" or obj.data is None:
        return issues

    name = obj.name

    # 1. Negative scale (flips normals in game engines)
    sx, sy, sz = obj.scale
    if sx < 0 or sy < 0 or sz < 0:
        issues.append({
            "object_name": name,
            "code": "NEG_SCALE",
            "severity": "ERROR",
            "message": f"Negative scale ({sx:.2f}, {sy:.2f}, {sz:.2f}) will flip normals",
            "fixable": True,
        })
    # 2. Unapplied non-uniform or non-1 scale
    elif not (math.isclose(sx, 1.0, abs_tol=1e-4) and math.isclose(sy, 1.0, abs_tol=1e-4) and math.isclose(sz, 1.0, abs_tol=1e-4)):
        issues.append({
            "object_name": name,
            "code": "UNAPPLIED_SCALE",
            "severity": "WARNING",
            "message": f"Unapplied scale ({sx:.2f}, {sy:.2f}, {sz:.2f})",
            "fixable": True,
        })

    # 3. Missing UV map
    if len(obj.data.uv_layers) == 0:
        issues.append({
            "object_name": name,
            "code": "NO_UV",
            "severity": "ERROR",
            "message": "No UV map found (required for textures & lightmaps)",
            "fixable": True,
        })

    # 4. Empty material slots
    empty_slots = sum(1 for slot in obj.material_slots if slot.material is None)
    if empty_slots > 0:
        issues.append({
            "object_name": name,
            "code": "EMPTY_MAT_SLOT",
            "severity": "WARNING",
            "message": f"{empty_slots} empty material slot(s)",
            "fixable": True,
        })

    # 5. Geometry inspection via BMesh
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        ngon_count = 0
        tri_count = 0
        non_manifold_edges = 0

        for face in bm.faces:
            n_verts = len(face.verts)
            if n_verts > 4:
                ngon_count += 1
            if n_verts >= 3:
                tri_count += n_verts - 2

        for edge in bm.edges:
            if not edge.is_manifold:
                non_manifold_edges += 1

        if ngon_count > 0:
            issues.append({
                "object_name": name,
                "code": "NGONS",
                "severity": "WARNING",
                "message": f"{ngon_count} N-gon face(s) (>4 verts) may shade unpredictably",
                "fixable": True,
            })

        if non_manifold_edges > 0:
            issues.append({
                "object_name": name,
                "code": "NON_MANIFOLD",
                "severity": "WARNING",
                "message": f"{non_manifold_edges} non-manifold edge(s) detected",
                "fixable": False,
            })

        if tri_count > max_tri_budget:
            issues.append({
                "object_name": name,
                "code": "TRI_BUDGET",
                "severity": "WARNING",
                "message": f"{tri_count:,} tris exceeds budget ({max_tri_budget:,})",
                "fixable": False,
            })
    finally:
        bm.free()

    return issues


def fix_issue_on_object(context, obj, code):
    """Apply an automated fix for a specific issue code on obj."""
    if obj is None or obj.type != "MESH":
        return False

    prev_active = context.view_layer.objects.active
    prev_selected = list(context.selected_objects)

    try:
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        context.view_layer.objects.active = obj

        if code in ("NEG_SCALE", "UNAPPLIED_SCALE"):
            bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
            if code == "NEG_SCALE":
                # Recalculate outward normals after applying negative scale
                bm = bmesh.new()
                try:
                    bm.from_mesh(obj.data)
                    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
                    bm.to_mesh(obj.data)
                    obj.data.update()
                finally:
                    bm.free()
            return True

        if code == "NO_UV":
            obj.data.uv_layers.new(name="UVMap")
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.select_all(action="SELECT")
            bpy.ops.uv.smart_project(angle_limit=math.radians(66.0), island_margin=0.02)
            bpy.ops.object.mode_set(mode="OBJECT")
            return True

        if code == "EMPTY_MAT_SLOT":
            for i in reversed(range(len(obj.material_slots))):
                if obj.material_slots[i].material is None:
                    obj.active_material_index = i
                    bpy.ops.object.material_slot_remove()
            return True

        if code == "NGONS":
            bm = bmesh.new()
            try:
                bm.from_mesh(obj.data)
                ngons = [f for f in bm.faces if len(f.verts) > 4]
                if ngons:
                    bmesh.ops.triangulate(bm, faces=ngons)
                    bm.to_mesh(obj.data)
                    obj.data.update()
            finally:
                bm.free()
            return True

    finally:
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        bpy.ops.object.select_all(action="DESELECT")
        for s in prev_selected:
            if s.name in bpy.data.objects:
                s.select_set(True)
        if prev_active and prev_active.name in bpy.data.objects:
            context.view_layer.objects.active = prev_active

    return False


class MESHSHIP_OT_audit_selection(Operator):
    bl_idname = "meshship.audit_selection"
    bl_label = "Audit Selected Meshes"
    bl_description = "Scan selected mesh objects for common game-engine import issues"
    bl_options = {"REGISTER"}

    def execute(self, context):
        props = context.scene.meshship
        props.audit_results.clear()

        meshes = [o for o in context.selected_objects if o.type == "MESH"]
        if not meshes and context.active_object and context.active_object.type == "MESH":
            meshes = [context.active_object]

        if not meshes:
            props.last_audit_summary = "No mesh objects selected"
            self.report({"WARNING"}, "Select at least one mesh object to audit")
            return {"CANCELLED"}

        total_errors = 0
        total_warnings = 0

        for obj in meshes:
            issues = audit_mesh_object(obj, max_tri_budget=props.max_tri_budget)
            for issue in issues:
                item = props.audit_results.add()
                item.object_name = issue["object_name"]
                item.code = issue["code"]
                item.severity = issue["severity"]
                item.message = issue["message"]
                item.fixable = issue["fixable"]
                if issue["severity"] == "ERROR":
                    total_errors += 1
                else:
                    total_warnings += 1

        if total_errors == 0 and total_warnings == 0:
            props.last_audit_summary = f"All clear! ({len(meshes)} mesh(es) ready)"
            self.report({"INFO"}, props.last_audit_summary)
        else:
            props.last_audit_summary = f"{total_errors} Error(s), {total_warnings} Warning(s) across {len(meshes)} mesh(es)"
            self.report({"WARNING"}, props.last_audit_summary)

        return {"FINISHED"}


class MESHSHIP_OT_fix_single(Operator):
    bl_idname = "meshship.fix_single"
    bl_label = "Fix Issue"
    bl_description = "Automatically fix this detected issue"
    bl_options = {"REGISTER", "UNDO"}

    object_name: bpy.props.StringProperty()
    code: bpy.props.StringProperty()

    def execute(self, context):
        obj = bpy.data.objects.get(self.object_name)
        if obj is None:
            self.report({"ERROR"}, f"Object '{self.object_name}' not found")
            return {"CANCELLED"}

        ok = fix_issue_on_object(context, obj, self.code)
        if ok:
            bpy.ops.meshship.audit_selection()
            self.report({"INFO"}, f"Fixed {self.code} on {self.object_name}")
            return {"FINISHED"}
        self.report({"WARNING"}, f"Could not auto-fix {self.code}")
        return {"CANCELLED"}


class MESHSHIP_OT_fix_all(Operator):
    bl_idname = "meshship.fix_all"
    bl_label = "Auto-Fix All Issues"
    bl_description = "Automatically fix all fixable audit issues on selected meshes"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import EDITION
        if EDITION != "PRO":
            self.report({"WARNING"}, "One-Click Fix All is a MeshShip Pro feature. Fix items individually or upgrade to Pro!")
            return {"CANCELLED"}

        props = context.scene.meshship
        fix_list = [(item.object_name, item.code) for item in props.audit_results if item.fixable]
        fixed = 0
        for obj_name, code in fix_list:
            obj = bpy.data.objects.get(obj_name)
            if obj and fix_issue_on_object(context, obj, code):
                fixed += 1

        bpy.ops.meshship.audit_selection()
        self.report({"INFO"}, f"Auto-fixed {fixed} issue(s)")
        return {"FINISHED"}


CLASSES = (
    MESHSHIP_OT_audit_selection,
    MESHSHIP_OT_fix_single,
    MESHSHIP_OT_fix_all,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)

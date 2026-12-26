# SPDX-License-Identifier: GPL-3.0-or-later

import bpy
from bpy.types import Panel


class MESHSHIP_PT_main(Panel):
    bl_label = "MeshShip"
    bl_idname = "MESHSHIP_PT_main"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "MeshShip"

    def draw(self, context):
        from . import EDITION
        is_pro = EDITION == "PRO"
        layout = self.layout
        props = context.scene.meshship

        # Header badge
        header = layout.row(align=True)
        header.label(text=f"MeshShip {EDITION}", icon="EXPORT")

        # --- Engine Target ---
        box = layout.box()
        box.label(text="1. Target Engine & Output", icon="WORLD_DATA")
        box.prop(props, "target_engine", text="Engine")
        box.prop(props, "export_format", text="Format")
        box.prop(props, "export_mode", text="Mode")
        box.prop(props, "file_prefix")
        box.prop(props, "export_path", text="Folder")

        # --- Non-Destructive Prep ---
        prep = layout.box()
        prep.label(text="2. Non-Destructive Prep", icon="MODIFIER")
        prep.prop(props, "origin_mode")
        row = prep.row(align=True)
        row.prop(props, "apply_transforms")
        row.prop(props, "apply_modifiers")
        prep.prop(props, "triangulate_mesh")
        if props.target_engine == "UNITY":
            prep.prop(props, "apply_unity_rotation")

        # --- Primary Export CTA ---
        cta = layout.row()
        cta.scale_y = 1.6
        cta.operator("meshship.export", text="Ship Asset(s)", icon="EXPORT")

        if props.last_export_summary:
            info = layout.box()
            info.label(text=props.last_export_summary, icon="CHECKMARK")
            info.operator("meshship.open_export_folder", text="Open Export Folder", icon="FILE_FOLDER")

        if is_pro:
            preset_row = layout.row(align=True)
            preset_row.operator("meshship.save_preset", text="Save Preset", icon="FILE_TICK")
            preset_row.operator("meshship.load_preset", text="Load Preset", icon="FILE_FOLDER")


class MESHSHIP_PT_audit(Panel):
    bl_label = "Asset Health Audit"
    bl_idname = "MESHSHIP_PT_audit"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "MeshShip"
    bl_parent_id = "MESHSHIP_PT_main"

    def draw(self, context):
        from . import EDITION
        is_pro = EDITION == "PRO"
        layout = self.layout
        props = context.scene.meshship

        layout.prop(props, "max_tri_budget")
        row = layout.row(align=True)
        row.operator("meshship.audit_selection", text="Run Audit", icon="VIEWZOOM")
        fix_all_btn = row.row(align=True)
        fix_all_btn.enabled = is_pro and any(i.fixable for i in props.audit_results)
        fix_all_btn.operator("meshship.fix_all", text="Fix All (Pro)", icon="SHADERFX")

        layout.label(text=props.last_audit_summary)

        for item in props.audit_results:
            box = layout.box()
            row = box.row(align=True)
            icon = "ERROR" if item.severity == "ERROR" else "INFO"
            row.label(text=f"{item.object_name}: {item.message}", icon=icon)
            if item.fixable:
                op = row.operator("meshship.fix_single", text="Fix", icon="TOOL_SETTINGS")
                op.object_name = item.object_name
                op.code = item.code


class MESHSHIP_PT_colliders_lods(Panel):
    bl_label = "Colliders & LODs (Pro)"
    bl_idname = "MESHSHIP_PT_colliders_lods"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "MeshShip"
    bl_parent_id = "MESHSHIP_PT_main"

    def draw(self, context):
        from . import EDITION
        is_pro = EDITION == "PRO"
        layout = self.layout
        props = context.scene.meshship

        if not is_pro:
            notice = layout.box()
            notice.label(text="Unlock Batch Export, Colliders & LODs:", icon="LOCKED")
            op = notice.operator("wm.url_open", text="Get MeshShip Pro", icon="URL")
            op.url = "https://polyforgeworks.gumroad.com/l/meshship-pro"

        # Colliders
        col_box = layout.box()
        col_box.enabled = is_pro
        col_box.prop(props, "generate_colliders")
        if props.generate_colliders:
            col_box.prop(props, "collider_type")
            if props.collider_type == "CONVEX":
                col_box.prop(props, "collider_hull_ratio")
        col_box.operator("meshship.generate_colliders", icon="CUBE")

        # LODs
        lod_box = layout.box()
        lod_box.enabled = is_pro
        lod_box.prop(props, "generate_lods")
        if props.generate_lods:
            lod_box.prop(props, "lod_count")
            lod_box.prop(props, "lod1_ratio")
            if props.lod_count >= 2:
                lod_box.prop(props, "lod2_ratio")
            if props.lod_count >= 3:
                lod_box.prop(props, "lod3_ratio")
        lod_box.operator("meshship.preview_lods", icon="MOD_DECIM")


CLASSES = (
    MESHSHIP_PT_main,
    MESHSHIP_PT_audit,
    MESHSHIP_PT_colliders_lods,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)

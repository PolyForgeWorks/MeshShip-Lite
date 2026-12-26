# SPDX-License-Identifier: GPL-3.0-or-later

import bpy
from bpy.types import Operator


def get_lod_ratios(props):
    ratios = [props.lod1_ratio, props.lod2_ratio, props.lod3_ratio]
    return ratios[: props.lod_count]


def create_lod_chain(source_obj, ratios, collection=None):
    """Create decimated LOD1..LODn objects from source_obj.

    Returns list of newly created LOD objects.
    """
    target_col = collection or (source_obj.users_collection[0] if source_obj.users_collection else bpy.context.scene.collection)
    base_name = source_obj.name
    if base_name.endswith("_LOD0"):
        base_name = base_name[:-5]

    created = []
    depsgraph = bpy.context.evaluated_depsgraph_get()

    for idx, ratio in enumerate(ratios, start=1):
        lod_name = f"{base_name}_LOD{idx}"
        lod_mesh = source_obj.data.copy()
        lod_mesh.name = f"{lod_name}_Mesh"
        lod_obj = bpy.data.objects.new(name=lod_name, object_data=lod_mesh)
        lod_obj.matrix_world = source_obj.matrix_world.copy()
        target_col.objects.link(lod_obj)

        mod = lod_obj.modifiers.new(name="MeshShip_LOD_Decimate", type="DECIMATE")
        mod.decimate_type = "COLLAPSE"
        mod.ratio = max(0.01, min(0.99, float(ratio)))
        mod.use_collapse_triangulate = False

        # Bake modifier cleanly via depsgraph
        depsgraph.update()
        eval_obj = lod_obj.evaluated_get(depsgraph)
        baked_mesh = bpy.data.meshes.new_from_object(eval_obj)
        baked_mesh.name = f"{lod_name}_Mesh"
        lod_obj.modifiers.remove(mod)
        old_mesh = lod_obj.data
        lod_obj.data = baked_mesh
        bpy.data.meshes.remove(old_mesh)

        lod_obj["meshship_lod"] = idx
        lod_obj["meshship_source"] = source_obj.name
        created.append(lod_obj)

    return created


class MESHSHIP_OT_preview_lods(Operator):
    bl_idname = "meshship.preview_lods"
    bl_label = "Generate LODs in Scene"
    bl_description = "Generate decimated LOD1..LOD3 meshes in the scene for selected objects"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import EDITION
        if EDITION != "PRO":
            self.report({"WARNING"}, "Auto-LOD generation is a MeshShip Pro feature.")
            return {"CANCELLED"}

        props = context.scene.meshship
        meshes = [o for o in context.selected_objects if o.type == "MESH" and not o.get("meshship_lod") and not o.get("meshship_collider")]
        if not meshes:
            self.report({"WARNING"}, "Select at least one mesh object")
            return {"CANCELLED"}

        ratios = get_lod_ratios(props)
        total = 0
        for obj in meshes:
            lods = create_lod_chain(obj, ratios)
            # Offset LOD previews slightly on X so the artist can inspect them side by side
            width = max(obj.dimensions.x, 1.0) * 1.25
            for idx, lod_obj in enumerate(lods, start=1):
                lod_obj.location.x += width * idx
            total += len(lods)

        self.report({"INFO"}, f"Generated {total} LOD mesh(es)")
        return {"FINISHED"}


CLASSES = (
    MESHSHIP_OT_preview_lods,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)

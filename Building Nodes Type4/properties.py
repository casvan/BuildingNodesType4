import traceback
from typing import Optional

import bpy


class ObjectProperties(bpy.types.PropertyGroup):
    def is_building_tree(self, tree):
        return tree.bl_idname == 'bn_BuildingStyleTree'

    def update_style(self, context):
        if self.building_style is None:
            mod = self.get_modifier()
            if mod is not None:
                self.id_data.modifiers.remove(mod)
            self.error = ''
        else:
            self.building_style.show_in_areas(True)
            self._invalidate_apply_cache()
            try:
                self.building_style.apply(self.id_data)
            except Exception as e:
                self.error = repr(e)
                raise
            else:
                self.error = ''

    def update_show_in_edit(self, context):
        mod = self.get_modifier()
        if mod is not None:
            mod.show_in_editmode = self.show_in_edit_mode

    def update_realtime(self, context):
        mod = self.get_modifier()
        if mod is not None:
            mod.show_viewport = self.realtime
            if self.realtime:
                self._invalidate_apply_cache()
                self.building_style.apply(self.id_data)

    def update_show_in_render(self, context):
        mod = self.get_modifier()
        if mod is not None:
            mod.show_render = self.show_in_render

    def update_use_lod(self, context):
        mod = self.get_modifier()
        if mod is not None and self.building_style and self.realtime:
            self._invalidate_apply_cache()
            self.building_style.apply(self.id_data)

    building_style: bpy.props.PointerProperty(
        type=bpy.types.NodeTree, poll=is_building_tree, name="Building Style", update=update_style)
    points: bpy.props.PointerProperty(type=bpy.types.Object)
    roof_geom: bpy.props.PointerProperty(type=bpy.types.Object)
    error: bpy.props.StringProperty()
    show_in_edit_mode: bpy.props.BoolProperty(
        default=True, description="Show building style in edit mode", update=update_show_in_edit)
    realtime: bpy.props.BoolProperty(
        default=True, description='Display building style in viewport', update=update_realtime)
    show_in_render: bpy.props.BoolProperty(
        default=True, description='Use building style during render', update=update_show_in_render)
    use_lod: bpy.props.BoolProperty(
        default=False, name="Use LOD", description="Use LOD models instead of full detail models",
        update=update_use_lod)

    def _invalidate_apply_cache(self):
        if '_bn_applied_rev' in self.id_data:
            del self.id_data['_bn_applied_rev']

    def apply_needed(self) -> bool:
        """判断是否需要重建：树版本或模式变化才重建，重复事件直接跳过"""
        tree = self.building_style
        if tree is None:
            return False
        obj = self.id_data
        if obj.get('_bn_applied_rev') != tree.get('_bn_rev', 0):
            return True
        applied_mode = obj.get('_bn_applied_mode', 'OBJECT')
        if applied_mode == obj.mode:
            return False  # 模式未变且无变化 → 跳过
        if obj.mode == 'EDIT':
            return False  # 进入 Edit：网格与上次构建相同
        # 退出 Edit：仅当存在其他修改器影响结果时才需重建
        return self.get_modifier() is not None and len(obj.modifiers) > 1

    def apply_style(self):
        if not self.apply_needed():
            return
        can_be_updated = self.building_style and self.realtime
        if self.id_data.mode == 'EDIT':
            can_be_updated = can_be_updated and self.show_in_edit_mode
        if can_be_updated:
            try:
                self.building_style.apply(self.id_data)
            except Exception as e:
                self.error = repr(e)
                traceback.print_exc()
            else:
                self.error = ''

    def get_modifier(self) -> Optional[bpy.types.Modifier]:
        obj = self.id_data
        from .geometry_interface import GeometryTreeInterface
        for mod in obj.modifiers:
            if mod.type == 'NODES' and mod.node_group and GeometryTreeInterface.is_hostage_tree(mod.node_group):
                return mod

    def get_gn_tree(self):
        obj = self.id_data
        from .geometry_interface import GeometryTreeInterface
        modifier = self.get_modifier()

        # add new modifier
        if modifier is None:
            modifier = obj.modifiers.new("BuildingStyle", 'NODES')
            redundant_tree = modifier.node_group
            modifier.node_group = self._get_hostage_tree()
            if redundant_tree:  # is None in 3.3
                bpy.data.node_groups.remove(redundant_tree)
            interface = GeometryTreeInterface(modifier)
            interface.update_modifier_interface()
            return interface
        else:
            return GeometryTreeInterface(modifier)

    def _get_hostage_tree(self):
        from .geometry_interface import GeometryTreeInterface
        for tree in bpy.data.node_groups:
            if GeometryTreeInterface.VERSION_KEY in tree \
                    and GeometryTreeInterface.VERSION == tree[GeometryTreeInterface.VERSION_KEY]:
                return tree
        new_tree = bpy.data.node_groups.new('Hostage tree', 'GeometryNodeTree')
        return new_tree


class ExportSettings(bpy.types.PropertyGroup):
    """Export parameters stored on Scene, used by ExportPanel and ExportBuildingOperator."""
    output_path: bpy.props.StringProperty(
        name="Output Path",
        description="Directory where building assets will be exported",
        subtype='FILE_PATH',
    )
    target_engine: bpy.props.EnumProperty(
        name="Target Engine",
        items=[
            ('UNREAL', 'Unreal Engine', ''),
            ('GODOT', 'Godot', ''),
            ('UNITY', 'Unity', ''),
        ],
        default='GODOT',
    )
    export_format: bpy.props.EnumProperty(
        name="Export Format",
        items=[
            ('FBX', 'FBX', ''),
            ('GLTF', 'glTF 2.0', ''),
        ],
        default='GLTF',
    )
    lod_levels: bpy.props.IntProperty(
        name="LOD Levels",
        description="Number of LOD levels to export (1=LOD0 only, 2=LOD0+LOD1, etc.)",
        default=2, min=1, max=4,
    )
    lod_ratio: bpy.props.FloatProperty(
        name="LOD Ratio",
        description="Base face reduction ratio per LOD level (lower = fewer faces). LOD2 = ratio / 1.5, LOD3 = ratio / 2.5",
        default=0.5, min=0.01, max=1.0, soft_min=0.05, soft_max=1.0, step=1, precision=2,
    )
    apply_transform: bpy.props.BoolProperty(
        name="Apply Transform",
        description="Apply origin (bottom center) and rotation/scale to all LOD objects",
        default=True,
    )
    generate_hlod: bpy.props.BoolProperty(
        name="Generate HLOD",
        description="Generate HLOD (Hierarchical LOD) mesh for distant rendering",
        default=False,
    )
    hlod_texture_size: bpy.props.EnumProperty(
        name="HLOD Texture Size",
        description="Texture size for HLOD baked textures (square, pixels per side)",
        items=[
            ('128', '128', '128 x 128'),
            ('256', '256', '256 x 256'),
            ('512', '512', '512 x 512'),
            ('1024', '1024', '1024 x 1024'),
            ('2048', '2048', '2048 x 2048'),
            ('4096', '4096', '4096 x 4096'),
        ],
        default='512',
    )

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
                self.building_style.apply(self.id_data)

    def update_show_in_render(self, context):
        mod = self.get_modifier()
        if mod is not None:
            mod.show_render = self.show_in_render

    def update_use_lod(self, context):
        mod = self.get_modifier()
        if mod is not None and self.building_style and self.realtime:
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

    def apply_style(self):
        if self.id_data.mode == 'EDIT':
            can_be_updated = self.building_style and self.realtime and self.show_in_edit_mode
        else:
            can_be_updated = self.building_style and self.realtime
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

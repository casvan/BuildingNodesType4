import bpy
from bpy.types import Panel, Menu
from .properties import ObjectProperties


class StyleOperationsMenu(Menu):
    bl_idname = "OBJECT_MT_style_operations"
    bl_label = "Style operations"

    def draw(self, context):
        lay = self.layout
        lay.operator_enum("bn.apply_building_style", "mode")
        lay.separator()
        lay.operator("bn.link_building_style", text="Link style to selected")
        lay.operator("bn.select_by_style", text="Select with the same style")


class ObjectPanel(Panel):
    bl_idname = "VIEW3D_PT_ObjectPanel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Building nodes"
    bl_label = "Building properties"

    def draw(self, context):
        col = self.layout.column()
        obj = context.object
        if obj:
            if obj.building_props.error:
                col.label(text=obj.building_props.error, icon='ERROR')
            props: ObjectProperties = obj.building_props
            row = col.row(align=True)
            row1 = row.row(align=True, heading="Building style:")
            row1.active = props.building_style is not None
            row1.prop(props, 'show_in_edit_mode', text='', icon='EDITMODE_HLT')
            row1.prop(props, 'realtime', text='', icon='RESTRICT_VIEW_OFF' if props.realtime else 'RESTRICT_VIEW_ON')
            row1.prop(props, 'show_in_render', text='',
                     icon='RESTRICT_RENDER_OFF' if props.show_in_render else 'RESTRICT_RENDER_ON')
            row2 = row.row(align=True)
            row2.menu(StyleOperationsMenu.bl_idname, text='', icon='DOWNARROW_HLT')
            row = col.row(align=True, heading="LOD:")
            row.prop(props, 'use_lod', text='Use LOD Models')
            col.template_ID(props, 'building_style', new="bn.add_new_building_style",
                            unlink="bn.unlink_building_style")
        else:
            col.label(text='Select object')


class PanelPanel(Panel):
    bl_idname = "VIEW3D_PT_PanelPanel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Building nodes"
    bl_label = "Panel properties"

    def draw(self, context):
        col = self.layout.column()
        col.operator("bn.edit_panel_attributes", text="Set scope").operation = 'set_scope'

import bpy
import bmesh
from bpy.types import Panel, Menu
from .properties import ObjectProperties
from .operators import calc_panel_size


class StyleOperationsMenu(Menu):
    bl_idname = "OBJECT_MT_style_operations"
    bl_label = "Style operations"

    def draw(self, context):
        lay = self.layout
        lay.operator_enum("bn.apply_building_style", "mode")
        lay.separator()
        lay.operator("bn.link_building_style", text="Link style to selected")
        lay.operator("bn.select_by_style", text="Select with the same style")
        lay.separator()
        # 当前面板已有树时，提供"复制当前树"入口（template_ID 的 New 按钮只在 None 时显示）
        obj = context.object
        if obj and obj.building_props and obj.building_props.building_style:
            lay.operator("bn.add_new_building_style", text="Duplicate current style")


class ObjectPanel(Panel):
    bl_idname = "VIEW3D_PT_ObjectPanel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Building nodes"
    bl_label = "Building properties"
    bl_order = 0

    def draw(self, context):
        col = self.layout.column()
        # 全局实时刷新开关：关闭后冻结所有建筑（活动对象除外）的自动重建
        col.prop(context.scene, 'bn_realtime_refresh',
                 icon='PLAY' if context.scene.bn_realtime_refresh else 'PAUSE')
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
            row.prop(props, 'use_lod', text='Preview LOD')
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
    bl_order = 1

    def draw(self, context):
        col = self.layout.column()
        obj = context.object
        # 显示当前选中 mesh 对象的 panel 尺寸（calc_panel_size 处理 Edit/Object 模式 + Is scope）
        if obj and obj.type == 'MESH':
            size = calc_panel_size(obj)
            if size:
                row = col.row(align=True)
                row.label(text="Size:")
                row.label(text=f"W {size[0]:.3f}  H {size[1]:.3f}  D {size[2]:.3f}")
        col.operator("bn.edit_panel_attributes", text="Set scope").operation = 'set_scope'
        col.operator("bn.edit_panel_attributes", text="Set base Z").operation = 'set_origin'
        col.operator("bn.set_panel_size", text="Set size")


class ExportPanel(Panel):
    bl_idname = "VIEW3D_PT_ExportPanel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Building nodes"
    bl_label = "Export Building"
    bl_order = 2

    @classmethod
    def poll(cls, context):
        obj = context.object
        return bool(obj and obj.building_props and obj.building_props.building_style)

    def draw(self, context):
        layout = self.layout
        settings = context.scene.bn_export_settings
        col = layout.column(align=True)

        # 内联显示导出参数
        col.prop(settings, 'output_path', text="Output")
        col.prop(settings, 'target_engine', text="Engine")
        col.prop(settings, 'export_format', text="Format")
        col.prop(settings, 'lod_levels', text="LOD Levels")
        col.prop(settings, 'lod_ratio', text="LOD Ratio", slider=True)
        col.prop(settings, 'apply_transform', text="Apply Transform")

        col.separator()
        col.prop(settings, 'generate_hlod', text="Generate HLOD")
        if settings.generate_hlod:
            col.prop(settings, 'hlod_texture_size', text="Texture Size")

        col.separator()
        col.operator("bn.export_building", text="Export Building", icon='EXPORT')

        # 提示信息
        # 注意：导出 LOD 是否可用取决于是否在 PanelNode 上配置了 lod_model，
        # 与 ObjectPanel 中的 use_lod 视口预览开关无关。
        obj = context.object
        if obj and obj.building_props and obj.building_props.building_style:
            col.label(text=f"Active: {obj.name}", icon='OBJECT_DATA')
            style = obj.building_props.building_style
            has_lod_panels = (style.inst_col_lod is not None
                              and len(style.inst_col_lod.objects) > 0)
            if has_lod_panels:
                col.label(text="LOD1 panels ready", icon='CHECKMARK')
            else:
                col.label(text="LOD1 not configured", icon='INFO')

import bpy
import bmesh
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
        # 显示当前选中 mesh 对象的 panel 尺寸（与 PanelNode 逻辑一致：考虑 scope 顶点）
        if obj and obj.type == 'MESH':
            try:
                if obj.mode == 'EDIT':
                    bm = bmesh.from_edit_mesh(obj.data)
                    sc_lay = bm.verts.layers.int.get('Is scope')
                    verts = [v for v in bm.verts if v[sc_lay]] if sc_lay else list(bm.verts)
                else:
                    attr = obj.data.attributes.get('Is scope')
                    verts = [v for v, a in zip(obj.data.vertices, attr.data.values()) if a.value]\
                        if attr else obj.data.vertices
                if verts:
                    min_x = min(v.co.x for v in verts)
                    max_x = max(v.co.x for v in verts)
                    min_y = min(v.co.y for v in verts)
                    max_y = max(v.co.y for v in verts)
                    min_z = min(v.co.z for v in verts)
                    max_z = max(v.co.z for v in verts)
                    row = col.row(align=True)
                    row.label(text="Size:")
                    row.label(text=f"W {max_x - min_x:.3f}  H {max_y - min_y:.3f}  D {max_z - min_z:.3f}")
            except Exception:
                pass
        col.operator("bn.edit_panel_attributes", text="Set scope").operation = 'set_scope'
        col.operator("bn.edit_panel_attributes", text="Set base Z").operation = 'set_origin'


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

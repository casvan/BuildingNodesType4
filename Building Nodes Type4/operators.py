import bmesh
import bpy
from mathutils import Vector
from bpy.props import EnumProperty, BoolProperty, StringProperty, IntProperty
from pathlib import Path
from bpy.types import Operator
from typing import Optional


class EditSocketsOperator(Operator):
    bl_idname = "bn.edit_sockets"
    bl_label = "Edit socket"
    bl_options = {'INTERNAL', }

    operation: bpy.props.EnumProperty(items=[(i, i, '') for i in ['move_up', 'move_down', 'rename', 'add', 'delete']])

    # for internal usage only
    tree_name: bpy.props.StringProperty()
    node_name: bpy.props.StringProperty()
    socket_identifier: bpy.props.StringProperty()
    is_output: BoolProperty()
    old_socket_name: bpy.props.StringProperty()
    new_socket_name: bpy.props.StringProperty(name='New name')

    @classmethod
    def description(cls, context, properties):
        descriptions = {
            'move_up': "Move the socket upper",
            'move_down': "Move the socket downer",
            'rename': "Rename the socket",
            'add': "Add a new socket below",
            'delete': "Delete the socket",
        }
        return descriptions[properties.operation]

    def execute(self, context):
        tree = bpy.data.node_groups[self.tree_name]
        node = tree.nodes[self.node_name]
        sock_col = node.outputs if self.is_output else node.inputs
        socket = next(s for s in sock_col if s.identifier == self.socket_identifier)
        if self.operation == 'add':
            sock_col.new(socket.bl_idname, '')
            position = next(i for i, s in enumerate(sock_col) if s.identifier == socket.identifier) + 1
            sock_col.move(len(sock_col) - 1, position)
        elif self.operation == 'delete':
            sock_col.remove(socket)
        elif self.operation == 'rename':
            if self.new_socket_name.lower() == 'fill':
                self.report({'ERROR_INVALID_INPUT'}, f'"{self.new_socket_name}" socket name is forbidden')
                return {'CANCELLED'}
            socket.user_name = self.new_socket_name
        elif self.operation == 'move_up':
            current_index = next(i for i, s in enumerate(sock_col) if s.identifier == socket.identifier)
            sock_col.move(current_index, max([current_index - 1, 1]))
        elif self.operation == 'move_down':
            current_index = next(i for i, s in enumerate(sock_col) if s.identifier == socket.identifier)
            sock_col.move(current_index, current_index + 1)
        else:
            raise TypeError(f"It is not known how to handle the operation={self.operation}")
        return {'FINISHED'}

    def invoke(self, context, event):
        self.tree_name = context.node.id_data.name
        self.node_name = context.node.name
        self.socket_identifier = context.socket.identifier
        self.is_output = context.socket.is_output
        self.old_socket_name = context.socket.user_name
        self.new_socket_name = context.socket.name
        wm = context.window_manager
        if self.operation == 'rename':
            return wm.invoke_props_dialog(self)
        else:
            return self.execute(context)

    def draw(self, context):
        self.layout.prop(self, 'new_socket_name')


def calc_panel_size(obj) -> Optional[tuple[float, float, float]]:
    """计算 mesh 对象的 panel 尺寸（W, H, D），基于 'Is scope' 顶点 bounding box。
    逻辑与 PanelPanel.draw 中的尺寸计算一致。
    返回 (width_x, height_y, depth_z) 或 None（非 MESH / 无顶点时）。
    """
    if not obj or obj.type != 'MESH':
        return None
    try:
        if obj.mode == 'EDIT':
            bm = bmesh.from_edit_mesh(obj.data)
            sc_lay = bm.verts.layers.int.get('Is scope')
            verts = [v for v in bm.verts if v[sc_lay]] if sc_lay else list(bm.verts)
        else:
            attr = obj.data.attributes.get('Is scope')
            verts = [v for v, a in zip(obj.data.vertices, attr.data.values()) if a.value]\
                if attr else obj.data.vertices
        if not verts:
            return None
        min_x = min(v.co.x for v in verts)
        max_x = max(v.co.x for v in verts)
        min_y = min(v.co.y for v in verts)
        max_y = max(v.co.y for v in verts)
        min_z = min(v.co.z for v in verts)
        max_z = max(v.co.z for v in verts)
        return (max_x - min_x, max_y - min_y, max_z - min_z)
    except Exception:
        return None


class EditPanelAttributesOperator(Operator):
    bl_idname = "bn.edit_panel_attributes"
    bl_label = "Edit panel attributes"
    bl_options = {'INTERNAL', }

    operation: bpy.props.EnumProperty(items=[(i, i, '') for i in ['set_scope', 'set_origin']])

    @classmethod
    def description(cls, context, properties):
        descriptions = {
            'set_scope': "Mark selected points as scope of the panel",
            'set_origin': "Align the object origin's Z to the selected vertex Z",
        }
        return descriptions[properties.operation]

    @classmethod
    def poll(cls, context):
        return context.object and context.object.mode == 'EDIT'

    def execute(self, context):
        obj = context.object
        bm = bmesh.from_edit_mesh(obj.data)
        sc_lay = bm.verts.layers.int.get('Is scope') or bm.verts.layers.int.new('Is scope')
        if self.operation == 'set_scope':
            for vert in bm.verts:
                vert[sc_lay] = vert.select
            points = [v for v in bm.verts if v[sc_lay]] or bm.verts
            from .building import Geometry
            center = Geometry.get_bounding_center([v.co for v in points])
            glob_center = center * obj.scale
            glob_center.rotate(obj.rotation_euler)
            obj.location += glob_center
            for vert in bm.verts:
                vert.co -= center
        elif self.operation == 'set_origin':
            active = bm.select_history.active
            if isinstance(active, bmesh.types.BMVert):
                target_z = active.co.z
            else:
                selected = [v for v in bm.verts if v.select]
                if not selected:
                    self.report({'ERROR'}, "No vertex selected")
                    return {'CANCELLED'}
                target_z = sum(v.co.z for v in selected) / len(selected)
            offset_world = Vector((0, 0, target_z * obj.scale.z))
            offset_world.rotate(obj.rotation_euler)
            obj.location += offset_world
            for vert in bm.verts:
                vert.co.z -= target_z
        for fac_obj in (o for o in bpy.data.objects if o.building_props.building_style):
            props = fac_obj.building_props
            if obj in {panel for panel in props.building_style.inst_col.objects}:
                props.apply_style()
        obj.data.update()
        return {'FINISHED'}


class SetPanelSizeOperator(Operator):
    bl_idname = "bn.set_panel_size"
    bl_label = "Set panel size"
    bl_options = {'REGISTER', 'UNDO'}

    width: bpy.props.FloatProperty(name="Width (X)", min=0.001)
    height: bpy.props.FloatProperty(name="Height (Y)", min=0.001)
    depth: bpy.props.FloatProperty(name="Depth (Z)", min=0.001)

    @classmethod
    def poll(cls, context):
        return bool(context.object and context.object.type == 'MESH')

    def invoke(self, context, event):
        obj = context.object
        size = calc_panel_size(obj)
        if size:
            self.width, self.height, self.depth = size
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        layout = self.layout
        layout.prop(self, 'width')
        layout.prop(self, 'height')
        layout.prop(self, 'depth')

    def execute(self, context):
        obj = context.object
        size = calc_panel_size(obj)
        if not size:
            self.report({'ERROR'}, "Cannot determine current size")
            return {'CANCELLED'}
        cur_w, cur_h, cur_d = size
        if cur_w < 1e-6 or cur_h < 1e-6 or cur_d < 1e-6:
            self.report({'ERROR'}, "Current size has zero dimension")
            return {'CANCELLED'}
        scale = Vector((self.width / cur_w, self.height / cur_h, self.depth / cur_d))
        if obj.mode == 'EDIT':
            bm = bmesh.from_edit_mesh(obj.data)
            for v in bm.verts:
                v.co.x *= scale.x
                v.co.y *= scale.y
                v.co.z *= scale.z
            bmesh.update_edit_mesh(obj.data, destructive=False)
        else:
            mesh = obj.data
            for v in mesh.vertices:
                v.co.x *= scale.x
                v.co.y *= scale.y
                v.co.z *= scale.z
        for fac_obj in (o for o in bpy.data.objects if o.building_props.building_style):
            props = fac_obj.building_props
            if obj in {panel for panel in props.building_style.inst_col.objects}:
                props.apply_style()
        return {'FINISHED'}


class LinkBuildingStyleOperator(Operator):
    bl_idname = "bn.link_building_style"
    bl_label = "Link Building Style"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def description(cls, context, properties):
        return f'Add style="{context.object.building_props.building_style.name}" to selected objects'

    @classmethod
    def poll(cls, context):
        return bool(context.object)

    def execute(self, context):
        selected = context.selected_objects
        active = context.object
        style_tree = active.building_props.building_style
        for obj in selected:
            if obj != active:
                obj.building_props.building_style = style_tree
        return {'FINISHED'}


class SelectByStyleOperator(Operator):
    bl_idname = "bn.select_by_style"
    bl_label = "Select by style"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def description(cls, context, properties):
        return f'Select all objects with style="{context.object.building_props.building_style.name}"'

    @classmethod
    def poll(cls, context):
        if context.object and context.object.building_props.building_style:
            return True
        else:
            cls.poll_message_set("Active object doesn't have building style")
            return False

    def execute(self, context):
        active = context.object
        current_style = active.building_props.building_style
        for obj in context.scene.objects:
            if obj.building_props.building_style == current_style and obj.visible_get():
                obj.select_set(True)
        return {'FINISHED'}


class ApplyBuildingStyleOperator(Operator):
    bl_idname = "bn.apply_building_style"
    bl_label = "Apply Building Style"
    bl_options = {"REGISTER", "UNDO"}
    modes = [
        ("TO_ACTIVE", "Apply style (to active)", "Apply building style of active object"),
        ("TO_SELECTED", "Apply style (to selected)", "Apply building style of all selected objects"),
        ("CURRENT_TO_ALL", "Apply current style (to all)", "Apply style of visible objects with style equal to active object style"),
    ]

    mode: EnumProperty(items=modes)

    @classmethod
    def description(cls, context, properties):
        for mode in cls.modes:
            if mode[0] == properties.mode:
                return mode[2]

    @classmethod
    def poll(cls, context):
        if context.object and context.object.building_props.building_style:
            return True
        else:
            cls.poll_message_set("Active object doesn't have building style")
            return False

    def execute(self, context):
        if self.mode == 'TO_ACTIVE':
            self.apply_to_selected(context, context.object)
        elif self.mode == 'TO_SELECTED':
            for obj in context.selected_objects:
                if obj.type == 'MESH':
                    self.apply_to_selected(context, obj)
        elif self.mode == 'CURRENT_TO_ALL':
            current_style = context.object.building_props.building_style
            for obj in context.scene.objects:
                if obj.building_props.building_style == current_style and obj.visible_get():
                    self.apply_to_selected(context, obj)
        else:
            raise TypeError(f"Unknown({self.mode}) mode is given")
        return {'FINISHED'}

    @staticmethod
    def apply_to_selected(context, obj):
        bpy.ops.object.select_all(action='DESELECT')
        obj.select_set(True)
        context.view_layer.objects.active = None
        bpy.ops.object.duplicates_make_real()
        context.view_layer.objects.active = obj
        for mod in obj.modifiers:
            bpy.ops.object.modifier_apply(modifier=mod.name)
        obj.building_props.building_style = None

        # join
        obj.select_set(True)
        bpy.ops.object.join()


def populate_default_tree(tree):
    """向 BuildingStyleTree 填充默认节点（Panel/Floor/Facade/Style + Roof 链）。"""
    from mathutils import Vector
    from .nodes import RoofNode

    panel = tree.nodes.new('bn_PanelNode')
    floor = tree.nodes.new('bn_FloorNode')
    facade = tree.nodes.new('bn_FacadeNode')
    style = tree.nodes.new('bn_BuildingStyleNode')
    tree.links.new(floor.get_socket('fill', is_input=True), panel.outputs[0])
    tree.links.new(facade.get_socket('fill', is_input=True), floor.outputs[0])
    tree.links.new(style.get_socket('facade', is_input=True), facade.outputs[0])

    roof_panel = tree.nodes.new('bn_PanelNode')
    roof_edge = tree.nodes.new('bn_RoofEdgeNode')
    roof = tree.nodes.new('bn_RoofNode')
    # 默认新建的 Building Style 使用 Sloped 屋顶
    # Blender 程序化赋值不会触发 update_value 回调，需手动触发
    roof_type_sock = roof.get_socket('roof_type', True)
    roof_type_sock.value = 'SLOPED'
    # update_roof_type 需通过类调用，否则会绑定 roof 为 self
    RoofNode.update_roof_type(roof_type_sock, None)
    roof_mat = tree.nodes.new('bn_RoofMaterialNode')
    slope_panel = tree.nodes.new('bn_PanelNode')
    course = tree.nodes.new('bn_RoofCourseNode')
    slope = tree.nodes.new('bn_RoofSlopeNode')
    tree.links.new(roof_edge.get_socket('fill', is_input=True), roof_panel.outputs[0])
    tree.links.new(roof.get_socket('top', is_input=True), roof_edge.outputs[0])
    tree.links.new(roof.get_socket('material', is_input=True), roof_mat.outputs[0])
    tree.links.new(course.get_socket('fill', is_input=True), slope_panel.outputs[0])
    tree.links.new(slope.get_socket('fill', is_input=True), course.outputs[0])
    tree.links.new(roof.get_socket('courses', is_input=True), slope.outputs[0])
    tree.links.new(style.get_socket('roof', is_input=True), roof.outputs[0])

    panel.location = Vector((0, 0))
    floor.location = Vector((250, 0))
    facade.location = Vector((500, 0))
    roof_panel.location = Vector((0, -300))
    roof_edge.location = Vector((250, -300))
    roof.location = Vector((500, -300))
    roof_mat.location = Vector((500, -500))
    slope_panel.location = Vector((0, -700))
    course.location = Vector((250, -700))
    slope.location = Vector((500, -700))
    style.location = Vector((750, -150))


def create_default_tree_copy(name="BuildingStyle"):
    """创建默认节点树的副本。模板树临时创建并立即删除，不暴露给用户。"""
    from .tree import BuildingStyleTree
    # 临时创建模板树（用户不可见，仅在此次调用内存在）
    template = bpy.data.node_groups.new("__bn_default_template__", BuildingStyleTree.bl_idname)
    try:
        populate_default_tree(template)
        # 复制模板得到独立的新树
        new_tree = template.copy()
        new_tree.name = name
        new_tree['_bn_default_populated'] = True
        return new_tree
    finally:
        # 立即删除模板树，确保用户看不到它
        bpy.data.node_groups.remove(template)


def replace_empty_tree_with_default(empty_tree):
    """将空 BuildingStyleTree 替换为默认节点树的副本。
    模板树临时创建，不暴露给用户。供定时器兜底调用。"""
    # 创建默认模板的独立副本
    new_tree = create_default_tree_copy()
    new_tree.inst_col = None
    # 切换所有指向空树的引用到新树
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == 'NODE_EDITOR':
                for space in area.spaces:
                    if space.node_tree == empty_tree:
                        space.node_tree = new_tree
    for obj in bpy.data.objects:
        if hasattr(obj, 'building_props') and obj.building_props:
            if obj.building_props.building_style == empty_tree:
                obj.building_props.building_style = new_tree
    bpy.data.node_groups.remove(empty_tree)


class AddNewBuildingStyleOperator(Operator):
    bl_idname = "bn.add_new_building_style"
    bl_label = "Add new building style"
    bl_description = "Add new building style to the object"
    bl_options = {'INTERNAL', }

    @classmethod
    def poll(cls, context):
        return context.object is not None

    def execute(self, context):
        from .properties import ObjectProperties

        obj = context.object
        obj_props: ObjectProperties = obj.building_props

        # 当前面板无树（新建）→ 创建模板树；当前面板已有树（非新建）→ 复制当前树
        if obj_props.building_style is None:
            tree = create_default_tree_copy("BuildingStyle")
        else:
            tree = obj_props.building_style.copy()
            tree.name = "BuildingStyle"
        tree.inst_col = None
        try:
            obj_props.building_style = tree
        finally:
            tree.show_in_areas(True)
        return {'FINISHED'}


class UnlinkBuildingStyleOperator(Operator):
    bl_idname = "bn.unlink_building_style"
    bl_label = "Unlink building style"
    bl_description = "Unlink building style from the object"
    bl_options = {'INTERNAL', }

    @classmethod
    def poll(cls, context):
        return context.object is not None

    def execute(self, context):
        from .properties import ObjectProperties
        obj = context.object
        obj_props: ObjectProperties = obj.building_props
        try:
            obj_props.building_style.show_in_areas(False)
        finally:
            obj_props.building_style = None
        return {'FINISHED'}


class ExportBuildingOperator(Operator):
    """Export building with LOD levels to FBX or glTF for game engines."""
    bl_idname = "bn.export_building"
    bl_label = "Export Building"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        obj = context.object
        return bool(obj and obj.building_props and obj.building_props.building_style)

    def execute(self, context):
        """主编排流程：按 7 阶段顺序调用各 export_utils 函数。"""
        from . import export_utils as eu
        from pathlib import Path

        settings = context.scene.bn_export_settings
        output_path = settings.output_path
        target_engine = settings.target_engine
        export_format = settings.export_format
        lod_levels = settings.lod_levels
        lod_ratio = settings.lod_ratio
        apply_transform = settings.apply_transform
        generate_hlod = settings.generate_hlod
        hlod_texture_size = settings.hlod_texture_size

        obj = context.object
        building_name = obj.name
        building_dir = Path(output_path) / building_name
        meshes_dir = building_dir / "meshes"
        textures_dir = building_dir / "textures"
        meshes_dir.mkdir(parents=True, exist_ok=True)
        textures_dir.mkdir(parents=True, exist_ok=True)

        eu.log(f"[BN Export] === Start export: {building_name} ===")
        eu.log(f"[BN Export] output={output_path}, engine={target_engine}, fmt={export_format}, lods={lod_levels}")

        temp_objs = []        # 所有临时对象（烘焙/LOD），导出后清理
        export_objects = []   # 待导出对象列表 [(obj, filename)]

        try:
            # ── 阶段 1: LOD0 Bake（Phase 1，全细节面板）──
            lod0_obj = eu.bake_non_destructive(obj, use_lod=False, context=context)
            if len(lod0_obj.data.polygons) == 0:
                raise RuntimeError("LOD0 baked mesh is empty — check Geometry Nodes output")
            eu.clean_mesh(lod0_obj)
            # LOD0 共面面合并（保留 UV 孤岛和材质边界）
            eu.dissolve_coplanar_preserve_uv_material(lod0_obj, angle_deg=5.0)
            temp_objs.append(lod0_obj)
            export_objects.append((lod0_obj, f"SM_{building_name}_LOD0"))
            last_lod = lod0_obj  # LOD2+ 依赖链的起点

            # ── 阶段 1 续: LOD1 Bake（仅在配置了 LOD 面板时）──
            # LOD1 的可用性取决于 PanelNode 是否配置了 lod_model，
            # 与 ObjectPanel 中的 use_lod 视口预览开关无关。
            if lod_levels >= 2:
                style = obj.building_props.building_style
                has_lod_panels = (style.inst_col_lod is not None
                                  and len(style.inst_col_lod.objects) > 0)
                eu.log(f"[BN Export] LOD1 check: inst_col_lod={style.inst_col_lod}, has_lod_panels={has_lod_panels}")
                if has_lod_panels:
                    lod1_obj = eu.bake_non_destructive(obj, use_lod=True, context=context)
                    if len(lod1_obj.data.polygons) == 0:
                        # bake 出空网格（GN 树可能未输出 LOD 几何体），跳过 LOD1 导出
                        eu.log("WARNING: [BN Export] LOD1 baked mesh is empty, skipping LOD1 export")
                        temp_objs.append(lod1_obj)  # 由 finally 块清理
                    else:
                        eu.clean_mesh(lod1_obj)
                        # LOD1 共面面合并
                        eu.dissolve_coplanar_preserve_uv_material(lod1_obj, angle_deg=5.0)
                        temp_objs.append(lod1_obj)
                        export_objects.append((lod1_obj, f"SM_{building_name}_LOD1"))
                        last_lod = lod1_obj
                else:
                    eu.log("WARNING: [BN Export] LOD1 skipped — no lod_model configured on any PanelNode")

            # ── 阶段 2: LOD2+ 面积剔除（优先剔除小面积面，保留轮廓，不使用 Decimate）──
            for i in range(2, lod_levels):
                lod_obj = eu.generate_lod_by_area(
                    last_lod, target_face_ratio=lod_ratio / (i - 0.5), context=context)
                if len(lod_obj.data.polygons) == 0:
                    eu.log(f"WARNING: [BN Export] LOD{i} is empty, skipping")
                    temp_objs.append(lod_obj)  # 由 finally 块清理
                    continue  # last_lod 不更新，下一级基于上一级有效 LOD
                temp_objs.append(lod_obj)
                export_objects.append((lod_obj, f"SM_{building_name}_LOD{i}"))
                last_lod = lod_obj

            # ── 阶段 3: HLOD 生成 + 纹理烘焙 ──
            hlod_obj = None
            if generate_hlod:
                eu.log("[BN Export] Stage 3: HLOD generation")
                hlod_obj = eu.prepare_hlod_mesh(obj, context)
                temp_objs.append(hlod_obj)
                baked_mat, bake_warnings = eu.bake_hlod_textures(
                    lod0_obj, hlod_obj, building_dir, int(hlod_texture_size))
                for w in bake_warnings:
                    eu.log(f"WARNING: [BN Export] HLOD bake: {w}")
                export_objects.append((hlod_obj, f"HLOD_{building_name}"))

            # ── 阶段 5: Origin 设置与 Transform 应用 ──
            if apply_transform:
                eu.apply_origin_and_transform([o for o, _ in export_objects], obj)

            # ── 阶段 6: 逐对象导出 ──
            ext = 'fbx' if export_format == 'FBX' else 'gltf'
            for exp_obj, filename in export_objects:
                filepath = str(meshes_dir / f"{filename}.{ext}")
                eu.export_to_engine([exp_obj], filepath, target_engine, export_format)

            # ── 阶段 6.5: 纹理归档到 textures/ 目录 ──
            if export_format == 'GLTF':
                moved = eu.reorganize_gltf_textures(meshes_dir, textures_dir)
                if moved:
                    eu.log(f"[BN Export] Moved {moved} texture(s) to {textures_dir}")
            elif export_format == 'FBX':
                moved = eu.reorganize_fbx_textures(meshes_dir, textures_dir)
                if moved:
                    eu.log(f"[BN Export] Moved {moved} texture(s) to {textures_dir}")

            self.report({'INFO'}, f"Exported {len(export_objects)} LOD(s) to {meshes_dir}")
        except Exception as e:
            import traceback
            eu.log(f"ERROR: [BN Export] {e}")
            eu.log(traceback.format_exc())
            self.report({'ERROR'}, f"Export failed: {e}")
            return {'CANCELLED'}
        finally:
            # ── 清理所有临时对象 ──
            for tmp in temp_objs:
                eu._safe_delete_object(tmp)
            eu._cleanup_orphan_meshes()
            eu.log(f"[BN Export] === Export finished: {building_name} ===")

        return {'FINISHED'}

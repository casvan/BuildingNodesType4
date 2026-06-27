import bmesh
import bpy
from bpy.props import EnumProperty, BoolProperty
from bpy.types import Operator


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


class EditPanelAttributesOperator(Operator):
    bl_idname = "bn.edit_panel_attributes"
    bl_label = "Edit panel attributes"
    bl_options = {'INTERNAL', }

    operation: bpy.props.EnumProperty(items=[(i, i, '') for i in ['set_scope', 'set_origin']])

    @classmethod
    def description(cls, context, properties):
        descriptions = {
            'set_scope': "Mark selected points as scope of the panel",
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
        obj.data.update()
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
        from .tree import BuildingStyleTree
        from .tree import _bl_sort_str as bl_sort
        from functools import cmp_to_key
        from mathutils import Vector

        obj = context.object
        obj_props: ObjectProperties = obj.building_props

        existing = [t for t in bpy.data.node_groups if t.bl_idname == BuildingStyleTree.bl_idname]
        if existing:
            tree = existing[0].copy()
            tree.inst_col = None
            tree.name = "BuildingStyle"
        else:
            tree = bpy.data.node_groups.new("BuildingStyle", BuildingStyleTree.bl_idname)
            panel: bpy.types.Node = tree.nodes.new('bn_PanelNode')
            floor: bpy.types.Node = tree.nodes.new('bn_FloorNode')
            facade: bpy.types.Node = tree.nodes.new('bn_FacadeNode')
            style: bpy.types.Node = tree.nodes.new('bn_BuildingStyleNode')
            tree.links.new(floor.get_socket('fill', is_input=True), panel.outputs[0])
            tree.links.new(facade.get_socket('fill', is_input=True), floor.outputs[0])
            tree.links.new(style.get_socket('facade', is_input=True), facade.outputs[0])

            roof_panel: bpy.types.Node = tree.nodes.new('bn_PanelNode')
            roof_edge: bpy.types.Node = tree.nodes.new('bn_RoofEdgeNode')
            roof: bpy.types.Node = tree.nodes.new('bn_RoofNode')
            # 默认新建的 Building Style 使用 Sloped 屋顶
            # Blender 程序化赋值不会触发 update_value 回调，需手动触发
            roof_type_sock = roof.get_socket('roof_type', True)
            roof_type_sock.value = 'SLOPED'
            # update_roof_type 需通过类调用，否则会绑定 roof 为 self
            from .nodes import RoofNode
            RoofNode.update_roof_type(roof_type_sock, None)
            roof_mat: bpy.types.Node = tree.nodes.new('bn_RoofMaterialNode')
            slope_panel: bpy.types.Node = tree.nodes.new('bn_PanelNode')
            course: bpy.types.Node = tree.nodes.new('bn_RoofCourseNode')
            slope: bpy.types.Node = tree.nodes.new('bn_RoofSlopeNode')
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

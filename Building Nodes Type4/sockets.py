from collections import namedtuple
from typing import NamedTuple, Any

import bpy
from bpy.props import StringProperty, EnumProperty, BoolProperty
from bpy.types import NodeSocket, Node


def _resolve_ref(ref: str):
    """Resolve a dotted reference string (e.g. 'RoofNode.roof_type_items').
    
    Walks the attribute chain via getattr, starting from the nodes module
    and the global scope as fallback. Does NOT use eval(), avoiding
    arbitrary code execution.
    """
    from . import nodes as _nodes_mod
    parts = ref.split('.')
    # Route the first part to nodes module first, then globals()
    if hasattr(_nodes_mod, parts[0]):
        obj = getattr(_nodes_mod, parts[0])
    else:
        obj = globals().get(parts[0])
        if obj is None:
            raise NameError(f"Cannot resolve reference: {ref}")
    for part in parts[1:]:
        obj = getattr(obj, part)
    return obj


class BaseSocket:
    show_text = True
    default_shape = 'CIRCLE'

    def update_is_to_show(self, context):
        self.enabled = self.is_to_show

    user_name: bpy.props.StringProperty(description="Socket name given by user")
    is_deprecated: bpy.props.BoolProperty(description="In case the socket is not used by a node any more")
    is_to_show: bpy.props.BoolProperty(
        default=True, description="To display the socket in node interface", update=update_is_to_show)
    update_ref: StringProperty(description="Path to the update function for value property")

    def update_value(self, context):
        if self.update_ref:
            _resolve_ref(self.update_ref)(self, context)
        self.id_data.update()

    def draw(self, context, layout, node, text):
        if self.is_deprecated:
            row = layout.row()
            row.alert = True
            value = self.value if hasattr(self, 'value') else ''
            value_name = value.name if hasattr(value, 'name') else value
            row.label(text=f'{value_name or self.user_name or text or self.default_name} (deprecated)')
            row = layout.row()
            row.operator('bn.edit_sockets', text='', icon='REMOVE').operation = 'delete'

        elif hasattr(self, 'value') and not self.is_output and not self.is_linked:
            col = layout.column()
            col.prop(self, 'value', text=(self.user_name or text or self.default_name) if self.show_text else '')

        elif self.is_output and self.node.main_prop:
            row = layout.row(align=True)
            sock = self.node.get_socket(self.node.main_prop, is_input=True)
            if sock.enabled:
                row.label(text=self.user_name or text or self.default_name)
            else:
                row.prop(sock, 'value', text='')
            if self.node.settings_viewer:
                row.alignment = 'RIGHT'
                row.operator(self.node.settings_viewer.bl_idname, text='', icon='PREFERENCES')

        elif self.is_output and self.node.settings_viewer and self.index == 0:
            row = layout.row()
            row.alignment = 'RIGHT'
            row.operator(self.node.settings_viewer.bl_idname, text='Settings', icon='PREFERENCES')
            row.label(text=self.user_name or text or self.default_name)

        else:
            layout.label(text=self.user_name or text or self.default_name)

    def draw_color(self, context, node):
        return self.color

    @property
    def index(self):
        sockets = self.node.outputs if self.is_output else self.node.inputs
        for ind, sock in enumerate(sockets):
            if sock.identifier == self.identifier:
                return ind
        raise LookupError

    @property
    def py_identifier(self):
        return self.identifier.replace('.', '')


class FacadeSocket(BaseSocket, NodeSocket):
    bl_idname = 'bn_FacadeSocket'
    bl_label = "Facade Socket"
    color = 0.65, 0.25, 0.8, 1.0
    default_name = 'Facade'

    def draw(self, context, layout, node, text):
        super().draw(context, layout, node, text)
        if hasattr(node, 'edit_sockets') and node.edit_sockets:
            if self.identifier == node.inputs[0].identifier:
                layout.operator('bn.edit_sockets', text='', icon='ADD').operation = 'add'
            else:
                layout.operator('bn.edit_sockets', text='', icon='GREASEPENCIL').operation = 'rename'
                layout.operator('bn.edit_sockets', text='', icon='TRIA_UP').operation = 'move_up'
                layout.operator('bn.edit_sockets', text='', icon='TRIA_DOWN').operation = 'move_down'
                layout.operator('bn.edit_sockets', text='', icon='ADD').operation = 'add'
                layout.operator('bn.edit_sockets', text='', icon='REMOVE').operation = 'delete'


class RoofSocket(BaseSocket, NodeSocket):
    bl_idname = 'bn_RoofSocket'
    bl_label = "Roof Socket"
    color = 0.8, 0.4, 0.1, 1.0
    default_name = 'Roof'


class RoofMaterialSocket(BaseSocket, NodeSocket):
    bl_idname = 'bn_RoofMaterialSocket'
    bl_label = "Roof Material Socket"
    color = 0.52, 0.65, 0.75, 1.0
    default_name = 'Roof Material'


class RoofEdgeSocket(BaseSocket, NodeSocket):
    bl_idname = 'bn_RoofEdgeSocket'
    bl_label = "Roof Edge Socket"
    color = 0.10, 0.28, 0.20, 1.0
    default_name = 'Roof Edge'


class RoofCourseSocket(BaseSocket, NodeSocket):
    bl_idname = 'bn_RoofCourseSocket'
    bl_label = "Roof Course Socket"
    color = 0.70, 0.45, 0.15, 1.0
    default_name = 'Roof Course'

    def draw_color(self, context, node):
        # CourseNode output and RoofSlopeNode inputs → bright green to match
        # CourseNode's node color (#738C40 → #86BE02)
        if node.bl_idname == 'bn_RoofCourseNode' and self.is_output:
            return 0.53, 0.75, 0.01, 1.0
        if node.bl_idname == 'bn_RoofSlopeNode' and not self.is_output:
            return 0.53, 0.75, 0.01, 1.0
        return self.color


class FloorSocket(BaseSocket, NodeSocket):
    bl_idname = 'bn_FloorSocket'
    bl_label = "Floor Socket"
    color = 0.35, 0.35, 1.0, 1.0
    default_name = 'Floor'


class PanelSocket(BaseSocket, NodeSocket):
    bl_idname = 'bn_PanelSocket'
    bl_label = "Panel Socket"
    color = 0.0, 0.8, 0.8, 1.0
    default_name = 'Panel'


class FloatSocket(BaseSocket, NodeSocket):
    bl_idname = 'bn_FloatSocket'
    bl_label = "Float Socket"
    color = 0.5, 0.5, 0.5, 1.0
    default_shape = 'DIAMOND_DOT'
    default_name = 'Float'
    value: bpy.props.FloatProperty(update=BaseSocket.update_value)


class ObjectSocket(BaseSocket, NodeSocket):
    bl_idname = 'bn_ObjectSocket'
    bl_label = "Object Socket"
    default_name = 'Object'
    color = 1.0, 0.6, 0.45, 1.0
    show_text = False

    def poll_objects(self, obj):
        if obj.type != 'MESH':
            return False
        from .properties import ObjectProperties
        props: ObjectProperties = obj.building_props
        if props.building_style == self.id_data:
            return False
        scl_attr, wal_attr = obj.data.attributes.get('Scale'), obj.data.attributes.get('Wall index')
        if obj.name.split('.')[0] == 'Points' and scl_attr and wal_attr:
            return False
        return True

    value: bpy.props.PointerProperty(type=bpy.types.Object, update=BaseSocket.update_value, poll=poll_objects)


class MaterialSocket(BaseSocket, NodeSocket):
    bl_idname = 'bn_MaterialSocket'
    bl_label = "Material Socket"
    default_name = 'Material'
    color = 0.78, 0.78, 0.78, 1.0

    value: bpy.props.PointerProperty(type=bpy.types.Material, update=BaseSocket.update_value)


class IntSocket(BaseSocket, NodeSocket):
    bl_idname = 'bn_IntSocket'
    bl_label = "Int Socket"
    color = 0.0, 0.6, 0.0, 1.0
    default_shape = 'DIAMOND_DOT'
    default_name = 'Integer'
    value: bpy.props.IntProperty(update=BaseSocket.update_value)


class StringSocket(BaseSocket, NodeSocket):
    bl_idname = 'bn_StringSocket'
    bl_label = "String Socket"
    color = 0.4, 0.6, 0.8, 1.0
    default_shape = 'DIAMOND_DOT'
    default_name = 'String'
    value: bpy.props.StringProperty(update=BaseSocket.update_value)


class BoolSocket(BaseSocket, NodeSocket):
    bl_idname = 'bn_BoolSocket'
    bl_label = "Bool Socket"
    default_shape = 'DIAMOND_DOT'
    default_name = 'Bool'
    color = 0.75, 0.55, 0.75, 1.0
    value: bpy.props.BoolProperty(update=BaseSocket.update_value)


class VectorSocket(BaseSocket, NodeSocket):
    bl_idname = 'bn_VectorSocket'
    bl_label = "Vector Socket"
    default_shape = 'DIAMOND_DOT'
    default_name = 'Vector'
    color = 0.4, 0.3, 0.7, 1.0
    value: bpy.props.FloatVectorProperty(update=BaseSocket.update_value)


class EnumSocket(BaseSocket, NodeSocket):
    bl_idname = 'bn_EnumSocket'
    bl_label = "Enum Socket"
    default_shape = 'DIAMOND_DOT'
    default_name = "Enum"
    color = 0, 0.3, 0, 1

    def eval_items(self, context):
        try:
            return _resolve_ref(self.items_ref)
        except Exception:
            return [('ERROR', 'ERROR', '')]

    value: EnumProperty(items=eval_items, update=BaseSocket.update_value)
    items_ref: StringProperty(description="Path to the items")


class InputSocket(BaseSocket, NodeSocket):
    """Generic socket"""
    bl_idname = 'bn_InputSocket'
    bl_label = "Input Socket"
    default_shape = 'DIAMOND_DOT'
    default_name = "Input"
    color = 0.5, 0.5, 0.5, 1.0


class SocketTemplate(NamedTuple):
    type: NodeSocket
    name: str = ''
    enabled: bool = True
    display_shape: str = None
    default_value: Any = None
    items_ref: str = None
    update_ref: str = None

    def init(self, node: Node, is_input, identifier=None):
        node_sockets = node.inputs if is_input else node.outputs
        sock = node_sockets.new(self.type.bl_idname, self.name, identifier=identifier or '')
        sock.display_shape = self.display_shape or sock.default_shape
        if not self.enabled:
            sock.is_to_show = False
        if issubclass(self.type, EnumSocket):
            sock.items_ref = self.items_ref
        if self.update_ref:
            sock.update_ref = self.update_ref
        if self.default_value is not None:
            sock.value = self.default_value

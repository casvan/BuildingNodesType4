from typing import Literal

import bpy
from bpy.props import StringProperty
from bpy.types import Operator


class NodeSettingsOperator:
    bl_label = "Node settings"
    bl_options = {'INTERNAL', }

    # internal usage
    tree_name: StringProperty()
    node_name: StringProperty()

    def execute(self, context):  # without this method the Operator is considered as disabled :/
        return {'FINISHED'}

    @property
    def node(self):
        tree = bpy.data.node_groups[self.tree_name]
        node = tree.nodes[self.node_name]  # todo https://developer.blender.org/T92835
        return node

    @node.setter
    def node(self, node):
        self.tree_name = node.id_data.name
        self.node_name = node.name

    def invoke(self, context, event):
        node = context.node
        self.node = node

        if node.panel_props:
            panel_names = []
            for search_node in node.id_data.walk_back(node):
                if search_node.bl_idname == 'bn_PanelNode':
                    panel_names.append(search_node.name)
            node['panel_names'] = panel_names

        if node.floor_props:
            panel_names = []
            for search_node in node.id_data.walk_back(node):
                if search_node.bl_idname == 'bn_FloorNode':
                    panel_names.append(search_node.name)
            node['floor_names'] = panel_names

        wm = context.window_manager
        return wm.invoke_props_dialog(self, width=200)

    def draw(self, context):
        self.draw_all(self.layout, self.node)

    @staticmethod
    def draw_all(layout, node):  # should be used in Property panel
        box = layout.box()
        NodeSettingsOperator.draw_sockets(box, node)
        if node.panel_props:
            box = layout.box()
            NodeSettingsOperator.draw_remote_props(box, node, 'PANEL', node.panel_props)
        if node.floor_props:
            box = layout.box()
            NodeSettingsOperator.draw_remote_props(box, node, 'FLOOR', node.floor_props)
        if node.node_props:
            NodeSettingsOperator.draw_node_props(layout, node)

    @staticmethod
    def draw_sockets(layout, node):
        col = layout.column()
        col.alignment = 'RIGHT'
        row = col.row()
        row.label(text='Node properties value')
        row = row.row(align=True)
        row.alignment = 'RIGHT'
        row.label(text='Show')
        for sock in node.inputs:
            if not sock.is_linked and hasattr(sock, 'value'):
                row = col.row()
                row.prop(sock, 'value', text=sock.user_name or sock.name or sock.default_name)
                row.prop(sock, 'is_to_show', text='')

    @staticmethod
    def draw_remote_props(layout, node, props_type: Literal['PANEL', 'FLOOR'], sock_identifiers: list):
        node_names_key = 'panel_names' if props_type == 'PANEL' else 'floor_names'
        tree = node.id_data
        if node_names_key not in node or not node[node_names_key]:
            layout.label(text="Remote props was not found")
        else:
            remote_nodes = [tree.nodes[n] for n in node[node_names_key]]
            for identifier in sock_identifiers:
                col = layout.column(align=True, heading=identifier)
                for remote_node in remote_nodes:
                    socket = remote_node.get_socket(identifier, is_input=True)
                    node_label = remote_node.draw_label() if hasattr(remote_node, 'draw_label') else remote_node.bl_label
                    row = col.row()
                    row.prop(socket, 'value', text=f"{node_label}")

    @staticmethod
    def draw_node_props(layout, node):
        box = layout.box()
        for prop_name in node.node_props:
            if hasattr(node, prop_name):
                box.prop(node, prop_name)


class DefaultNodeSettings(NodeSettingsOperator, Operator):
    bl_idname = "bn.default_node_settings"

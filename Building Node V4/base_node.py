from __future__ import annotations
from collections import namedtuple
from itertools import chain, count
from typing import TYPE_CHECKING, Optional, Type, NamedTuple

from bpy.types import Node

if TYPE_CHECKING:
    from bpy.types import NodeSocket

from .categories import Categories
from .sockets import SocketTemplate, EnumSocket

# Use string constants to avoid circular imports with tree.py
_BUILDING_STYLE_TREE_ID = 'bn_BuildingStyleTree'
_VERSION = (3, 2, 0)


class BaseNode:
    category: Categories = None
    repeat_last_socket = False
    input_template: tuple[SocketTemplate] = []  # only for static sockets, cause it is used for checking sockets API
    output_template: tuple[SocketTemplate] = []  # only for static sockets, cause it is used for checking sockets API
    props_template: tuple = []
    settings_viewer = None
    main_prop = None  # name of the input socket to show its value in first output socket
    panel_props: list[str] = []  # list of panel remote properties to show
    floor_props: list[str] = []  # list of floor remote properties to show
    node_props: list[str] = []  # list of node properties to show in settings dialog

    @classmethod
    def poll(cls, tree):
        return tree.bl_idname == _BUILDING_STYLE_TREE_ID

    def init(self, context):
        # update node colors
        self['version'] = _VERSION
        if self.category is not None:
            self.use_custom_color = True
            self.color = self.category.color
        # create sockets
        for key, s_template in zip(self.input_template and self.input_template._fields, self.input_template):
            s_template.init(self, is_input=True, identifier=key)
        for key, s_template in zip(self.output_template and self.output_template._fields, self.output_template):
            s_template.init(self, is_input=False, identifier=key)

        self.node_init()

    def node_init(self):
        pass

    def draw_buttons_ext(self, context, layout):
        if self.settings_viewer:
            self.settings_viewer.draw_sockets(layout, self)

    def update(self):
        # update sockets
        links = {l.to_socket: l for l in self.id_data.links}
        if self.repeat_last_socket:
            sock_id_name = self.inputs[-1].bl_idname
            if sock_id_name == self.input_template[-1].type.bl_idname:
                if self.inputs[-1].is_linked:
                    identifier = self.input_template._fields[-1] if self.input_template else ''
                    self.input_template[-1].init(self, True, identifier)
                for low_sock, up_sock in zip(list(self.inputs)[::-1], list(self.inputs)[-2::-1]):
                    if up_sock in links or up_sock.bl_idname != sock_id_name:
                        break
                    if low_sock.bl_idname == sock_id_name and low_sock not in links:
                        self.inputs.remove(low_sock)

        self.node_update()

    def node_update(self):
        pass

    @staticmethod
    def execute(inputs, props):
        pass

    def gen_input_mapping(self) -> Optional[Type[NamedTuple]]:
        if self.input_template:  # this says that sockets have appropriate identifiers
            pos_identifiers = []
            key_identifiers = self.Inputs._fields
            if self.repeat_last_socket:  # there are extra socket not presented in the template
                for sock in reversed(self.inputs):
                    if sock.bl_idname == self.inputs[-1].bl_idname:
                        pos_identifiers.append(sock.py_identifier)
                    else:
                        break
                pos_identifiers.reverse()
                key_identifiers = key_identifiers[:-1]
            return namedtuple('Inputs', chain(key_identifiers, pos_identifiers))  # key words
        elif self.repeat_last_socket:
            input_names = []
            index = count()
            for sock in self.inputs:
                inp_name = sock.name or sock.default_name + str(next(index))
                input_names.append(inp_name.lower().replace(' ', '_'))
            return namedtuple('Inputs', input_names) if input_names else None
        elif hasattr(self, 'Inputs'):
            return self.Inputs

    def get_socket(self, identifier, is_input) -> Optional[NodeSocket]:
        for socket in self.inputs if is_input else self.outputs:
            if socket.identifier == identifier:
                return socket

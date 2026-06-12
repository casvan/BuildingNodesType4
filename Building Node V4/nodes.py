"""Building Nodes - Node definitions for the Building Style Editor."""
from __future__ import annotations
import math
import random
from collections import namedtuple
from itertools import count, chain, cycle, repeat, dropwhile
from math import isclose
from typing import TYPE_CHECKING

import bmesh
import bpy
from bpy.types import Node
from mathutils import Vector

if TYPE_CHECKING:
    from bpy.types import NodeSocket

from .base_node import BaseNode
from .categories import Categories
from .sockets import (
    SocketTemplate, FacadeSocket, RoofSocket, RoofEdgeSocket, RoofCourseSocket,
    RoofMaterialSocket, PanelSocket, FloorSocket, FloatSocket, BoolSocket,
    ObjectSocket, EnumSocket, IntSocket, InputSocket, MaterialSocket
)
from .shapes import BaseFacade, Facade, ShapesStack, Panel, EmptyPanel, Course, Floor, PanelShell
from .building import RoofMaterialBundle, Roof, RoofArea, Building, _apply_material_bundle
from .exceptions import SizeError
from .settings import DefaultNodeSettings


class BuildingStyleNode(BaseNode, Node):
    bl_idname = 'bn_BuildingStyleNode'
    bl_label = "Building Style"
    category = Categories.BUILDING
    Inputs = namedtuple('Inputs', ['facade', 'roof'])
    input_template = Inputs(SocketTemplate(FacadeSocket), SocketTemplate(RoofSocket))

    @staticmethod
    def execute(inputs: Inputs, base_bm: bmesh.types.BMesh):
        build = Building(base_bm)
        if inputs.facade:
            for base, grid in build.facades:
                facade: Facade = inputs.facade(base)
                floors_stack = facade.floors_stack
                if floors_stack:
                    floors_stack.is_full = isclose(base.size.y - floors_stack.width, 0, abs_tol=0.001)
                    for floor in floors_stack:
                        floor.panels_stack.is_full = isclose(base.size.x - floor.panels_stack.width, 0, abs_tol=0.001)
                    facade.do_instance(build, grid)

        if inputs.roof and build.roof_faces:
            for roof_area in build.roof_areas:
                roof = inputs.roof(roof_area)
                if roof:
                    roof.do_instance(build, roof_area)

        return build.bm, build.roof_bm, build.roof_materials, build.roof_uv_scales


class RoofEdgeNode(BaseNode, Node):
    bl_idname = 'bn_RoofEdgeNode'
    bl_label = "Roof Edge"
    category = Categories.EDGE
    settings_viewer = DefaultNodeSettings

    def init(self, context):
        super().init(context)
        self.use_custom_color = True
        self.color = 0.10, 0.28, 0.20

    Inputs = namedtuple('Inputs', ['left', 'fill', 'right', 'panel_scale'])
    input_template = Inputs(
        SocketTemplate(PanelSocket, 'Left'),
        SocketTemplate(PanelSocket, 'Fill'),
        SocketTemplate(PanelSocket, 'Right'),
        SocketTemplate(FloatSocket, 'Panel Scale', default_value=1.0),
    )
    Outputs = namedtuple('Outputs', ['edge'])
    output_template = Outputs(SocketTemplate(RoofEdgeSocket))

    @staticmethod
    def execute(inputs: Inputs, props):
        def edge_gen(facade, position='fill'):
            if position == 'left' and inputs.left:
                panel = inputs.left(facade)
                if panel is not None:
                    return panel
            if position == 'right' and inputs.right:
                panel = inputs.right(facade)
                if panel is not None:
                    return panel
            if inputs.fill:
                return inputs.fill(facade)
            return None
        edge_gen.panel_scale = inputs.panel_scale
        return edge_gen


class JoinEdgeNode(BaseNode, Node):
    bl_idname = 'bn_JoinEdgeNode'
    bl_label = "Join Edge"
    category = Categories.EDGE
    repeat_last_socket = True
    settings_viewer = DefaultNodeSettings
    Inputs = namedtuple('Inputs', ['align', 'edge'])
    input_template = Inputs(
        SocketTemplate(EnumSocket, 'Align', False, items_ref="JoinEdgeNode.align_items"),
        SocketTemplate(RoofEdgeSocket),
    )
    Outputs = namedtuple('Outputs', ['edge'])
    output_template = Outputs(SocketTemplate(RoofEdgeSocket))
    align_items = [(i, i.capitalize(), '') for i in ['RIGHT', 'TOP', 'LEFT', 'BOTTOM']]

    @staticmethod
    def execute(inputs: Inputs, props):
        def edge_gen(facade, position='fill'):
            shell = PanelShell()
            for _, edge_f in dropwhile(lambda inp: inp[0] != 'edge', zip(inputs._fields, inputs)):
                if edge_f is None:
                    continue
                panel = edge_f(facade, position)
                if not panel:
                    continue
                align = inputs.align(facade)
                if not shell.has_sub_panels():
                    shell.add_panel(panel, Vector((0, 0)))
                elif align == 'RIGHT':
                    shell.add_panel(panel, Vector((shell.size.x / 2 + panel.size.x / 2, 0)))
                elif align == 'TOP':
                    shell.add_panel(panel, Vector((0, shell.size.y / 2 + panel.size.y / 2)))
                elif align == 'LEFT':
                    shell.add_panel(panel, Vector((-shell.size.x / 2 + -panel.size.x / 2, 0)))
                elif align == 'BOTTOM':
                    shell.add_panel(panel, Vector((0, -shell.size.y / 2 + -panel.size.y / 2)))
            if shell.has_sub_panels():
                return shell
        return edge_gen


class RoofMaterialNode(BaseNode, Node):
    bl_idname = 'bn_RoofMaterialNode'
    bl_label = "Roof Material"
    category = Categories.ROOF
    settings_viewer = DefaultNodeSettings

    def init(self, context):
        super().init(context)
        self.use_custom_color = True
        self.color = 0.45, 0.55, 0.60

    Inputs = namedtuple('Inputs', ['top_material', 'side_material', 'gable_material', 'bottom_material',
                                    'top_uv_scale', 'side_uv_scale', 'gable_uv_scale', 'bottom_uv_scale'])
    input_template = Inputs(
        SocketTemplate(MaterialSocket, 'Top Material'),
        SocketTemplate(MaterialSocket, 'Side Material'),
        SocketTemplate(MaterialSocket, 'Gable Material'),
        SocketTemplate(MaterialSocket, 'Bottom Material'),
        SocketTemplate(FloatSocket, 'Top UV Scale', enabled=False, default_value=1.0),
        SocketTemplate(FloatSocket, 'Side UV Scale', enabled=False, default_value=1.0),
        SocketTemplate(FloatSocket, 'Gable UV Scale', enabled=False, default_value=1.0),
        SocketTemplate(FloatSocket, 'Bottom UV Scale', enabled=False, default_value=1.0),
    )
    Outputs = namedtuple('Outputs', ['materials'])
    output_template = Outputs(SocketTemplate(RoofMaterialSocket))

    @staticmethod
    def execute(inputs: Inputs, props):
        bundle = RoofMaterialBundle()
        bundle.top_material = inputs.top_material(None)
        bundle.side_material = inputs.side_material(None)
        bundle.gable_material = inputs.gable_material(None)
        bundle.bottom_material = inputs.bottom_material(None)
        bundle.top_uv_scale = inputs.top_uv_scale(None)
        bundle.side_uv_scale = inputs.side_uv_scale(None)
        bundle.gable_uv_scale = inputs.gable_uv_scale(None)
        bundle.bottom_uv_scale = inputs.bottom_uv_scale(None)
        return bundle


class RoofNode(BaseNode, Node):
    bl_idname = 'bn_RoofNode'
    bl_label = "Roof"
    category = Categories.ROOF
    settings_viewer = DefaultNodeSettings

    Inputs = namedtuple('Inputs', ['roof_type', 'overhang', 'parapet_height', 'parapet_thickness', 'top', 'bottom', 'side', 'courses', 'material'])
    input_template = Inputs(
        SocketTemplate(EnumSocket, 'Roof Type', False, default_value='FLAT', items_ref='RoofNode.roof_type_items', update_ref='RoofNode.update_roof_type'),
        SocketTemplate(FloatSocket, 'Overhang', default_value=0.0),
        SocketTemplate(FloatSocket, 'Parapet Height', default_value=0.0),
        SocketTemplate(FloatSocket, 'Parapet Thickness', default_value=0.2),
        SocketTemplate(RoofEdgeSocket, 'Top Edge'),
        SocketTemplate(RoofEdgeSocket, 'Bottom Edge', enabled=False),
        SocketTemplate(RoofEdgeSocket, 'Side Edge', enabled=False),
        SocketTemplate(RoofCourseSocket, 'Slope', enabled=False),
        SocketTemplate(RoofMaterialSocket, 'Material'),
    )
    Outputs = namedtuple('Outputs', ['roof'])
    output_template = Outputs(SocketTemplate(RoofSocket))
    roof_type_items = [
        ('FLAT', 'Flat', ''),
        ('SLOPED', 'Sloped', ''),
    ]
    main_prop = 'roof_type'

    def update_roof_type(self: NodeSocket, context):
        is_flat = self.value == 'FLAT'
        self.node.get_socket('parapet_height', True).is_to_show = is_flat
        self.node.get_socket('parapet_thickness', True).is_to_show = is_flat
        self.node.get_socket('courses', True).is_to_show = not is_flat
        self.node.get_socket('bottom', True).is_to_show = not is_flat
        self.node.get_socket('side', True).is_to_show = not is_flat

    @staticmethod
    def execute(inputs: Inputs, props):
        top_gen = inputs.top
        bottom_gen = inputs.bottom
        side_gen = inputs.side
        courses_gen = inputs.courses
        mat_bundle = inputs.material

        def roof_generator(base: RoofArea):
            roof_type = inputs.roof_type(base)
            base.roof_type = roof_type
            overhang = inputs.overhang(base)
            p_height = inputs.parapet_height(base) if roof_type == 'FLAT' else 0.0
            p_thick = inputs.parapet_thickness(base) if roof_type == 'FLAT' else 0.0
            roof = Roof(roof_type, overhang, p_height, p_thick,
                        top=top_gen, bottom=bottom_gen, side=side_gen)
            _apply_material_bundle(roof, mat_bundle)
            if courses_gen:
                roof.courses_stack = courses_gen(base)
            return roof
        return roof_generator


class RoofCourseNode(BaseNode, Node):
    bl_idname = 'bn_RoofCourseNode'
    bl_label = "Course"
    category = Categories.SLOPE
    settings_viewer = DefaultNodeSettings

    def init(self, context):
        super().init(context)
        self.color = 0.45, 0.55, 0.25
    Inputs = namedtuple('Inputs', ['height', 'scalable', 'left', 'fill', 'right', 'panel_scale'])
    input_template = Inputs(
        SocketTemplate(FloatSocket, 'Height', False, 'DIAMOND_DOT', 0.0),
        SocketTemplate(BoolSocket, 'Scalable', False, 'DIAMOND_DOT', True),
        SocketTemplate(PanelSocket, 'Left'),
        SocketTemplate(PanelSocket, 'Fill'),
        SocketTemplate(PanelSocket, 'Right'),
        SocketTemplate(FloatSocket, 'Panel Scale', default_value=1.0),
    )
    Outputs = namedtuple('Outputs', ['course'])
    output_template = Outputs(SocketTemplate(RoofCourseSocket))
    panel_props = ['scalable']

    @staticmethod
    def execute(inputs: Inputs, props):
        def course_gen(base: RoofArea):
            course = Course()
            course.is_scalable = inputs.scalable(base)
            course.left_fn = inputs.left
            course.fill_fn = inputs.fill
            course.right_fn = inputs.right
            raw_scale = inputs.panel_scale(base) if inputs.panel_scale else 1.0
            course.panel_scale = max(0.1, min(10.0, raw_scale))
            h = inputs.height(base) if inputs.height is not None else 0.0
            if h > 0:
                course.height = h
            else:
                course.height = 0.0
            stack: ShapesStack[Course] = ShapesStack(9999)
            stack.append(course, throw_error=False)
            return stack
        return course_gen


class JoinCourseNode(BaseNode, Node):
    bl_idname = 'bn_JoinCourseNode'
    bl_label = "Join Courses"
    category = Categories.SLOPE
    repeat_last_socket = True
    settings_viewer = DefaultNodeSettings
    Inputs = namedtuple('Inputs', ['match_mode', 'course'])
    input_template = Inputs(
        SocketTemplate(EnumSocket, 'Match mode', False, items_ref='JoinCourseNode.mode_items'),
        SocketTemplate(RoofCourseSocket),
    )
    Outputs = namedtuple('Outputs', ['course'])
    output_template = Outputs(SocketTemplate(RoofCourseSocket))
    mode_items = [(i, i.capitalize(), '') for i in ['NONE', 'REPEAT', 'CYCLE']]

    @staticmethod
    def execute(inputs: Inputs, props):
        def course_gen(base: RoofArea):
            course_funcs = list(filter(bool, reversed(inputs[inputs._fields.index('course'): -1])))
            mode = inputs.match_mode(base)
            merged = ShapesStack(9999)
            merged._match_mode = mode
            for cf in course_funcs:
                stack = cf(base)
                if stack:
                    for c in stack._shapes:
                        merged.append(c, throw_error=False)
            return merged
        return course_gen


class RoofSlopeNode(BaseNode, Node):
    bl_idname = 'bn_RoofSlopeNode'
    bl_label = "Roof Slope"
    category = Categories.SLOPE
    settings_viewer = DefaultNodeSettings

    def init(self, context):
        super().init(context)
        self.color = 0.60, 0.35, 0.25

    Inputs = namedtuple('Inputs', ['first', 'fill', 'last', 'max_height'])
    input_template = Inputs(
        SocketTemplate(RoofCourseSocket, 'First'),
        SocketTemplate(RoofCourseSocket, 'Fill'),
        SocketTemplate(RoofCourseSocket, 'Last'),
        SocketTemplate(FloatSocket, 'Height', default_value=0.0),
    )
    Outputs = namedtuple('Outputs', ['courses'])
    output_template = Outputs(SocketTemplate(RoofCourseSocket))

    @staticmethod
    def execute(inputs: Inputs, props):
        first_gen = inputs.first
        fill_gen = inputs.fill
        last_gen = inputs.last
        max_height = inputs.max_height

        def slope_gen(base: RoofArea):
            first_input = first_gen(base) if first_gen else None
            fill_input = fill_gen(base) if fill_gen else None
            last_input = last_gen(base) if last_gen else None
            first_courses = list(first_input._shapes) if first_input else []
            last_courses = list(last_input._shapes) if last_input else []

            match_mode = getattr(fill_input, '_match_mode',
                       getattr(first_input, '_match_mode',
                       getattr(last_input, '_match_mode', 'NONE')))

            result = ShapesStack(9999)
            result._first_courses = first_courses
            result._fill_fn = fill_gen
            result._last_courses = last_courses
            result._match_mode = match_mode
            result._max_height = max_height(base) if max_height else 0.0
            return result
        return slope_gen


class PanelNode(BaseNode, Node):
    bl_idname = 'bn_PanelNode'
    bl_label = "Panel"
    category = Categories.PANEL
    settings_viewer = DefaultNodeSettings
    Inputs = namedtuple('Inputs', ['object', 'scalable', 'probability', 'z_offset', 'y_offset', 'force_width', 'force_height', 'lod_model'])
    Props = namedtuple('Props', ['panel_index'])
    input_template = Inputs(
        SocketTemplate(ObjectSocket, enabled=False),
        SocketTemplate(BoolSocket, 'Scalable', enabled=False, default_value=True),
        SocketTemplate(FloatSocket, 'Probability', enabled=False, default_value=1),
        SocketTemplate(FloatSocket, 'Z Offset', enabled=False, default_value=0.0),
        SocketTemplate(FloatSocket, 'Height Offset', enabled=False, default_value=0.0),
        SocketTemplate(FloatSocket, 'Force Width', enabled=False, default_value=0.0),
        SocketTemplate(FloatSocket, 'Force Height', enabled=False, default_value=0.0),
        SocketTemplate(ObjectSocket, 'LOD Model', enabled=False),
    )
    Outputs = namedtuple('Outputs', ['panel'])
    output_template = Outputs(SocketTemplate(PanelSocket))
    main_prop = 'object'

    panel_index: bpy.props.IntProperty(description="Penal index in the collection")

    def draw_label(self):
        obj_socket = self.get_socket('object', is_input=True)
        return obj_socket.value and obj_socket.value.name or self.bl_label

    @staticmethod
    def execute(inputs: Inputs, props: Props):
        size_v_catch = None

        def panel_gen(facade: BaseFacade):
            # panel is expected to be in XY orientation
            nonlocal size_v_catch
            if size_v_catch is None:
                obj = inputs.object(facade)
                if obj is None:
                    return None
                if obj.mode == 'EDIT':
                    bm = bmesh.from_edit_mesh(obj.data)
                    sc_lay = bm.verts.layers.int.get('Is scope')
                    verts = [v for v in bm.verts if v[sc_lay]] if sc_lay else list(bm.verts)
                else:
                    attr = obj.data.attributes.get('Is scope')
                    verts = [v for v, a in zip(obj.data.vertices, attr.data.values()) if a.value]\
                        if attr else obj.data.vertices
                min_v = Vector((min(v.co.x for v in verts), min(v.co.y for v in verts)))
                max_v = Vector((max(v.co.x for v in verts), max(v.co.y for v in verts)))
                size_v_catch = max_v - min_v
                fw = inputs.force_width(facade)
                fh = inputs.force_height(facade)
                if fw > 0.001:
                    size_v_catch.x = fw
                if fh > 0.001:
                    size_v_catch.y = fh
            panel = Panel(props.panel_index, size_v_catch)
            panel.probability = inputs.probability(facade)
            panel.is_scalable = inputs.scalable(facade)
            panel.z_offset = inputs.z_offset(facade)
            panel.y_offset = inputs.y_offset(facade)
            return panel
        return panel_gen


class EmptyPanelNode(BaseNode, Node):
    bl_idname = 'bn_EmptyPanelNode'
    bl_label = "Empty Panel"
    category = Categories.PANEL
    settings_viewer = DefaultNodeSettings

    def init(self, context):
        super().init(context)
        self.color = 0.3, 0.45, 0.5
    Inputs = namedtuple('Inputs', ['width', 'height', 'scalable', 'y_offset'])
    input_template = Inputs(
        SocketTemplate(FloatSocket, 'Width', display_shape='DIAMOND_DOT', default_value=1.0),
        SocketTemplate(FloatSocket, 'Height', display_shape='DIAMOND_DOT', default_value=1.0),
        SocketTemplate(BoolSocket, 'Scalable', enabled=False, default_value=True),
        SocketTemplate(FloatSocket, 'Height Offset', enabled=False, default_value=0.0),
    )
    Outputs = namedtuple('Outputs', ['panel'])
    output_template = Outputs(SocketTemplate(PanelSocket))

    @staticmethod
    def execute(inputs: Inputs, props):
        def panel_gen(facade):
            size = Vector((inputs.width(facade), inputs.height(facade)))
            if size.x < 0.001 or size.y < 0.001:
                return None
            ep = EmptyPanel(size)
            ep.is_scalable = inputs.scalable(facade)
            ep.y_offset = inputs.y_offset(facade)
            return ep
        return panel_gen


class PanelAttributesNode(BaseNode, Node):
    bl_idname = 'bn_PanelAttributesNode'
    bl_label = "Panel Attributes"
    category = Categories.PANEL
    Outputs = namedtuple('Outputs', ['index'])
    output_template = Outputs(SocketTemplate(IntSocket, 'Index'))

    @staticmethod
    def execute(inputs, props):
        def panel_index(facade: BaseFacade):
            return facade.cur_panel_ind
        return panel_index


class PanelRandomizeNode(BaseNode, Node):
    bl_idname = 'bn_PanelRandomizeNode'
    bl_label = "Panel Randomize"
    category = Categories.PANEL
    repeat_last_socket = True
    settings_viewer = DefaultNodeSettings
    Inputs = namedtuple('Inputs', ['seed', 'panel'])
    input_template = Inputs(SocketTemplate(IntSocket, 'Seed'), SocketTemplate(PanelSocket))
    Outputs = namedtuple('Outputs', ['panel'])
    output_template = Outputs(SocketTemplate(PanelSocket))
    panel_props = ['probability']

    @staticmethod
    def execute(inputs: Inputs, params):
        random_streams = dict()
        last_facade = None

        def randomize_panels(facade: BaseFacade):
            nonlocal last_facade
            if facade != last_facade:
                random_streams.clear()
                last_facade = facade
            stream = random_streams.get(facade.cur_floor)
            if stream is None:
                stream = random.Random(int(inputs.seed(facade)) + facade.index)
                random_streams[facade.cur_floor] = stream
            panels = [p for inp in inputs[1: -1] if inp and (p := inp(facade)) is not None]
            weights = [max(p.probability, 0) for p in panels]
            if sum(weights) > 0:
                return stream.choices(panels, weights=weights)[0]
        return randomize_panels


class MirrorPanelNode(BaseNode, Node):
    bl_idname = 'bn_MirrorPanelNode'
    bl_label = 'Mirror Panel'
    category = Categories.PANEL
    settings_viewer = DefaultNodeSettings
    Inputs = namedtuple('Inputs', ['panel', 'mirror_x', 'mirror_y', 'flip_normal'])
    input_template = Inputs(
        SocketTemplate(PanelSocket),
        SocketTemplate(BoolSocket, 'Mirror along X', False, display_shape='DIAMOND_DOT', default_value=True),
        SocketTemplate(BoolSocket, 'Mirror along Y', False, display_shape='DIAMOND_DOT'),
        SocketTemplate(BoolSocket, 'Flip Normal', False, display_shape='DIAMOND_DOT'),
    )
    Outputs = namedtuple('Outputs', ['panel'])
    output_template = Outputs(SocketTemplate(PanelSocket))

    def draw_label(self):
        x = 'X' if self.get_socket('mirror_x', True).value else ''
        y = 'Y' if self.get_socket('mirror_y', True).value else ''
        if x or y:
            return f"{self.bl_label} - [{x}{' ' if x and y else ''}{y}]"
        return f"{self.bl_label}"

    @staticmethod
    def execute(inputs: Inputs, props):
        def mirror_panel(facade: BaseFacade):
            panel = inputs.panel(facade)
            if panel:
                if inputs.mirror_x(facade):
                    panel.mirror_x = True
                    panel.is_mirrored = True
                if inputs.mirror_y(facade):
                    panel.mirror_y = True
                    panel.is_mirrored = True
                if inputs.flip_normal(facade):
                    panel.flip_normal = True
                    panel.is_mirrored = True
            return panel
        return mirror_panel


class JoinPanelsNode(BaseNode, Node):
    bl_idname = 'bn_JoinPanelsNode'
    bl_label = 'Join Panels'
    category = Categories.PANEL
    repeat_last_socket = True
    settings_viewer = DefaultNodeSettings
    Inputs = namedtuple('Inputs', ['align', 'panel'])
    input_template = Inputs(
        SocketTemplate(EnumSocket, 'Align', False, items_ref="JoinPanelsNode.align_items"),
        SocketTemplate(PanelSocket),
    )
    Outputs = namedtuple('Outputs', ['panel'])
    output_template = Outputs(SocketTemplate(PanelSocket))
    align_items = [(i, i.capitalize(), '') for i in ['RIGHT', 'TOP', 'LEFT', 'BOTTOM']]

    @staticmethod
    def execute(inputs: Inputs, props):
        def join_panels(facade: BaseFacade):
            shell = PanelShell()
            for _, panel_f in dropwhile(lambda inp: inp[0] != 'panel', zip(inputs._fields, inputs)):
                if panel_f is None:
                    continue
                panel = panel_f(facade)
                if not panel:
                    continue

                align = inputs.align(facade)
                if shell.size == Vector((0, 0)):
                    shell.add_panel(panel, Vector((0, 0)))
                elif align == 'RIGHT':
                    shell.add_panel(panel, Vector((shell.size.x / 2 + panel.size.x / 2, 0)))
                elif align == 'TOP':
                    shell.add_panel(panel, Vector((0, shell.size.y / 2 + panel.size.y / 2)))
                elif align == 'LEFT':
                    shell.add_panel(panel, Vector((-shell.size.x / 2 + -panel.size.x / 2, 0)))
                elif align == 'BOTTOM':
                    shell.add_panel(panel, Vector((0, -shell.size.y / 2 + -panel.size.y / 2)))
                else:
                    raise TypeError

            if shell.has_sub_panels():
                return shell
        return join_panels


class FloorNode(BaseNode, Node):
    bl_idname = 'bn_FloorNode'
    bl_label = "Floor"
    category = Categories.FLOOR
    settings_viewer = DefaultNodeSettings
    Inputs = namedtuple('Inputs', ['height', 'length', 'scalable', 'is_ground', 'left', 'fill', 'right'])
    input_template = Inputs(
        SocketTemplate(FloatSocket, 'Height', False, 'DIAMOND_DOT'),
        SocketTemplate(FloatSocket, 'Length', False, 'DIAMOND_DOT'),
        SocketTemplate(BoolSocket, 'Scalable', False, 'DIAMOND_DOT', True),
        SocketTemplate(BoolSocket, 'Is ground', False, 'DIAMOND_DOT', True),
        SocketTemplate(PanelSocket, 'Left'),
        SocketTemplate(PanelSocket, 'Fill'),
        SocketTemplate(PanelSocket, 'Right'),
    )
    Outputs = namedtuple('Outputs', ['floor'])
    output_template = Outputs(SocketTemplate(FloorSocket))
    panel_props = ['scalable']

    @staticmethod
    def execute(inputs: Inputs, props):
        catch = None

        def floor_gen(base: BaseFacade):
            floor = base.get_floor(base.request_size.x if (l := inputs.length(base)) <= 0 else l)
            floor.is_scalable = inputs.scalable(base)
            floor.is_ground = inputs.is_ground(base)

            if base.read_props:
                return [floor]

            def get_panel(func, counter) -> Optional[Panel]:
                if func:
                    for fail_ind, try_ind in enumerate(counter):
                        if fail_ind > 10:
                            break
                        base.cur_panel_ind = try_ind
                        _panel = func(base)
                        if _panel:
                            return _panel

            pan_stack = floor.panels_stack
            if panel := get_panel(inputs.left, count()):
                pan_stack.append(panel, throw_error=False)
            if last_panel := get_panel(inputs.right, count()):
                pan_stack.append(last_panel, throw_error=False)
            if not pan_stack.is_full:
                fill_count = count()
                for _ in range(10000):
                    panel = get_panel(inputs.fill, fill_count)
                    if panel is None:
                        break
                    if isclose(panel.size.x, 0, abs_tol=0.001):
                        raise RuntimeError(f"The width of some panel is too small")
                    try:
                        if last_panel:
                            pan_stack.insert(-1, panel)
                        else:
                            pan_stack.append(panel)
                    except IndexError:
                        break

            facade = Facade(base.request_size.y)
            if pan_stack:
                floor.height = max((p.size.y for p in pan_stack), default=0) if (h := inputs.height(base)) <= 0 else h
                if floor.panels_stack.is_full:
                    pan_stack.fit_scale()
                facade.floors_stack.append(floor, throw_error=False)
            return facade

        return floor_gen


class FloorAttributesNode(BaseNode, Node):
    bl_idname = 'bn_FloorAttributesNode'
    bl_label = "Floor Attributes"
    category = Categories.FLOOR
    Outputs = namedtuple('Outputs', ['index'])
    output_template = Outputs(
        SocketTemplate(IntSocket, 'Index', display_shape='DIAMOND'),
    )

    @staticmethod
    def execute(inputs, props):
        def floor_index(facade: BaseFacade):
            facade.depth.add('floor_index')
            return facade.cur_floor_ind

        return floor_index


class JoinFloorsNode(BaseNode, Node):
    bl_idname = 'bn_JoinFloorsNode'
    bl_label = 'Join Floors'
    category = Categories.FLOOR
    repeat_last_socket = True
    Inputs = namedtuple('Inputs', ['match_mode', 'direction', 'floor'])
    input_template = Inputs(
        SocketTemplate(EnumSocket, 'Match mode', False, items_ref='JoinFloorsNode.mode_items'),
        SocketTemplate(EnumSocket, 'Direction', False, items_ref='JoinFloorsNode.direction_items'),
        SocketTemplate(FloorSocket),
    )
    Outputs = namedtuple('Outputs', ['floor'])
    output_template = Outputs(SocketTemplate(FloorSocket))
    mode_items = [(i, i.capitalize(), '') for i in ['NONE', 'REPEAT', 'CYCLE']]
    direction_items = [(i, i.capitalize(), '') for i in ['VERTICAL', 'HORIZONTAL']]
    settings_viewer = DefaultNodeSettings

    @staticmethod
    def execute(inputs: Inputs, props):
        def join_floors(base: BaseFacade):
            facade = Facade(base.request_size.y)
            fac_funcs = list(filter(bool, reversed(inputs[inputs._fields.index('floor'): -1])))
            mode = inputs.match_mode(base)
            iter_funcs = {'NONE': iter, 'REPEAT': lambda a: chain(a, repeat(a[-1], 1000)), 'CYCLE': cycle}
            direction = inputs.direction(base)

            for fac_func in iter_funcs[mode](fac_funcs if direction == 'VERTICAL' else fac_funcs[::-1]):
                cur_len = facade.floors_stack and facade.floors_stack[0].panels_stack.width or 0
                cur_size = Vector((0, facade.floors_stack.width)) if direction == 'VERTICAL' else Vector((cur_len, 0))
                with base.size_context(base.request_size - cur_size):
                    sub_f: Facade = fac_func(base)
                if not sub_f.floors_stack:
                    break
                try:
                    if direction == 'VERTICAL':
                        facade.join_along_y(sub_f)
                    else:
                        facade.join_along_x(sub_f, base.request_size.x)
                except IndexError:
                    break

            if facade.floors_stack.is_full:
                facade.floors_stack.fit_scale()
            return facade
        return join_floors


class JoinFacadesNode(BaseNode, Node):
    bl_idname = "bn_JoinFacadesNode"
    bl_label = "Join Facades"
    category = Categories.FACADE
    repeat_last_socket = True
    Inputs = namedtuple('Inputs', ['match_mode', 'direction',  'facade'])
    input_template = Inputs(
        SocketTemplate(EnumSocket, 'Match mode', False, items_ref='JoinFacadesNode.match_mode_items'),
        SocketTemplate(EnumSocket, 'Direction', False, items_ref='JoinFacadesNode.direction_items'),
        SocketTemplate(FacadeSocket),
    )
    Outputs = namedtuple('Outputs', ['facade'])
    output_template = Outputs(SocketTemplate(FacadeSocket))
    match_mode_items = [(i, i.capitalize(), '') for i in ['NONE', 'REPEAT', 'CYCLE']]
    direction_items = [(i, i.capitalize(), '') for i in ['VERTICAL', 'HORIZONTAL']]
    settings_viewer = DefaultNodeSettings

    @staticmethod
    def execute(inputs: Inputs, props):
        def join_facades(base: BaseFacade):
            facade = Facade(base.request_size.y)
            fac_funcs = list(filter(bool, reversed(inputs[inputs._fields.index('facade'): -1])))
            mode = inputs.match_mode(base)
            iter_funcs = {'NONE': iter, 'REPEAT': lambda a: chain(a, repeat(a[-1], 1000)), 'CYCLE': cycle}
            direction = inputs.direction(base)
            is_empty = {f: False for f in fac_funcs}

            for fac_func in iter_funcs[mode](fac_funcs if direction == 'VERTICAL' else fac_funcs[::-1]):
                cur_len = facade.floors_stack and facade.floors_stack[0].panels_stack.width or 0
                cur_size = Vector((0, facade.floors_stack.width)) if direction == 'VERTICAL' else Vector((cur_len, 0))

                # facade always returns at list one floor even if the height of a base facade is 0
                if direction == 'VERTICAL' and isclose(base.request_size.y - cur_size.y, 0, abs_tol=0.001):
                    break
                with base.size_context(base.request_size - cur_size):
                    sub_f: Facade = fac_func(base)

                # break if all facades are empty
                if not sub_f.floors_stack:
                    is_empty[fac_func] = True
                    if all(is_empty.values()):
                        break
                try:
                    if direction == 'VERTICAL':
                        facade.join_along_y(sub_f)
                    else:
                        facade.join_along_x(sub_f, base.request_size.x)
                except IndexError:
                    break

            if facade.floors_stack.is_full:
                facade.floors_stack.fit_scale()
            return facade
        return join_facades


class FacadeNode(BaseNode, Node):
    bl_idname = 'bn_FacadeNode'
    bl_label = "Facade"
    category = Categories.FACADE
    settings_viewer = DefaultNodeSettings
    Inputs = namedtuple('Inputs', ['height', 'length', 'last', 'fill', 'first'])
    input_template = Inputs(
        SocketTemplate(FloatSocket, 'Height', False, 'DIAMOND_DOT'),
        SocketTemplate(FloatSocket, 'Length', False, 'DIAMOND_DOT'),
        SocketTemplate(FloorSocket, 'Last'),
        SocketTemplate(FloorSocket, 'Fill'),
        SocketTemplate(FloorSocket, 'First'),
    )
    Outputs = namedtuple('Outputs', ['facade'])
    output_template = Outputs(SocketTemplate(FacadeSocket))
    floor_props = ['scalable', 'is_ground']

    @staticmethod
    def execute(inputs: Inputs, params):
        def facade_generator(base: BaseFacade):
            use_height = base.request_size.y > (height := inputs.height(base)) > 0
            request_size = Vector((length if(length := inputs.length(base)) > 0 else base.request_size.x,
                                   height if use_height else base.request_size.y))
            if base.read_props:
                return

            def get_floors(func, counter) -> Optional[Facade]:
                _floors = None
                if func:
                    for fail_ind, try_ind in enumerate(counter):
                        if fail_ind > 10:
                            break
                        base.cur_floor_ind = try_ind
                        _floors = func(base)
                        if _floors:
                            break
                return _floors

            with base.size_context(request_size):
                facade = Facade(request_size.y)
                if first_floor := get_floors(inputs.first, count()):
                    if first_floor.floors_stack:
                        first = first_floor.floors_stack[0]
                        if not first.is_ground or (first.is_ground and isclose(base.level, 0, abs_tol=0.001)):
                            facade.join_along_y(first_floor, throw_error=False)
                if last_floor := get_floors(inputs.last, count()):
                    for floor in last_floor.floors_stack:
                        floor.is_last = True
                    facade.join_along_y(last_floor, throw_error=False)
                # fill floors
                if not facade.floors_stack.is_full:
                    fill_count = count()
                    for i in range(1000):
                        if not (fill_floor := get_floors(inputs.fill, fill_count)) or not fill_floor.floors_stack:
                            break
                        if any(isclose(floor.height, 0, abs_tol=0.001) for floor in fill_floor.floors_stack):
                            raise SizeError(f"The height of some panel is too small")
                        try:
                            if last_floor:
                                facade.floors_stack.insert(-len(last_floor.floors_stack), list(fill_floor.floors_stack))
                            else:
                                facade.join_along_y(fill_floor)
                        except IndexError:
                            break

            if facade.floors_stack.is_full:
                facade.floors_stack.fit_scale()
            return facade

        return facade_generator


class FacadeAttributesNode(BaseNode, Node):
    bl_idname = 'bn_FacadeAttributesNode'
    bl_label = 'Facade Attributes'
    category = Categories.FACADE
    Outputs = namedtuple('Outputs', ['height', 'length', 'left_angle', 'right_angle', 'mat_id', 'facade_index'])
    output_template = Outputs(
        SocketTemplate(FloatSocket, 'Height', display_shape='DIAMOND'),
        SocketTemplate(FloatSocket, 'Length', display_shape='DIAMOND'),
        SocketTemplate(FloatSocket, 'Left corner angle', display_shape='DIAMOND'),
        SocketTemplate(FloatSocket, 'Right corner angle', display_shape='DIAMOND'),
        SocketTemplate(IntSocket, 'Material index', display_shape='DIAMOND'),
        SocketTemplate(IntSocket, 'Index', display_shape='DIAMOND'),
    )

    @staticmethod
    def execute(inputs, props):
        def facade_height(facade: BaseFacade):
            return facade.size.y

        def facade_length(facade: BaseFacade):
            return facade.size.x

        def left_corner_angle(facade: BaseFacade):
            return facade.left_wall_angle

        def right_corner_angle(facade: BaseFacade):
            return facade.right_wall_angle

        def material_id(facade: BaseFacade):
            return facade.material_index

        def facade_index(facade: BaseFacade):
            return facade.index
        return facade_height, facade_length, left_corner_angle, right_corner_angle, material_id, facade_index


class RoofAttributesNode(BaseNode, Node):
    bl_idname = 'bn_RoofAttributesNode'
    bl_label = "Roof Attributes"
    category = Categories.ROOF

    def init(self, context):
        super().init(context)
        self.color = 0.55, 0.25, 0.05
    Outputs = namedtuple('Outputs', ['index', 'roof_type', 'mat_index'])
    output_template = Outputs(
        SocketTemplate(IntSocket, 'Index', display_shape='DIAMOND'),
        SocketTemplate(IntSocket, 'Roof Type', display_shape='DIAMOND'),
        SocketTemplate(IntSocket, 'Material Index', display_shape='DIAMOND'),
    )

    @staticmethod
    def execute(inputs, props):
        def roof_index(base: RoofArea):
            return base.index

        def roof_type(base: RoofArea):
            return 0 if base.roof_type == 'FLAT' else 1

        def mat_index(base: RoofArea):
            return base.material_index

        return roof_index, roof_type, mat_index


class EdgeAttributesNode(BaseNode, Node):
    bl_idname = 'bn_EdgeAttributesNode'
    bl_label = "Edge Attributes"
    category = Categories.EDGE

    def init(self, context):
        super().init(context)
        self.color = 0.10, 0.28, 0.20
    Outputs = namedtuple('Outputs', ['length'])
    output_template = Outputs(
        SocketTemplate(FloatSocket, 'Length', display_shape='DIAMOND'),
    )

    @staticmethod
    def execute(inputs, props):
        def edge_length(base: BaseFacade):
            return base.request_size.x

        return edge_length,


class SlopeAttributesNode(BaseNode, Node):
    bl_idname = 'bn_CourseAttributesNode'
    bl_label = "Slope Attributes"
    category = Categories.SLOPE

    def init(self, context):
        super().init(context)
        self.color = 0.50, 0.40, 0.20
    Outputs = namedtuple('Outputs', ['face_count', 'pitch_angle', 'height', 'length'])
    output_template = Outputs(
        SocketTemplate(IntSocket, 'Face Count', display_shape='DIAMOND'),
        SocketTemplate(FloatSocket, 'Pitch Angle', display_shape='DIAMOND'),
        SocketTemplate(FloatSocket, 'Height', display_shape='DIAMOND'),
        SocketTemplate(FloatSocket, 'Length', display_shape='DIAMOND'),
    )

    @staticmethod
    def execute(inputs, props):
        def face_count(base: RoofArea):
            return sum(1 for ft in base.face_types.values() if ft == 'SLOPE')

        def pitch_angle(base: RoofArea):
            for f, ft in base.face_types.items():
                if ft == 'SLOPE':
                    dot = abs(f.normal.z)
                    dot = min(1.0, max(-1.0, dot))
                    return math.degrees(math.acos(dot))
            return 0.0

        def slope_height(base: RoofArea):
            zs = [v.co.z for f in base.faces for v in f.verts if base.face_types.get(f) == 'SLOPE']
            return max(zs) - min(zs) if zs else 0.0

        def slope_length(base: RoofArea):
            pts = [(v.co.x, v.co.y) for f in base.faces for v in f.verts if base.face_types.get(f) == 'SLOPE']
            if not pts:
                return 0.0
            max_dist = 0.0
            for i in range(len(pts)):
                for j in range(i + 1, len(pts)):
                    d = (pts[i][0] - pts[j][0]) ** 2 + (pts[i][1] - pts[j][1]) ** 2
                    if d > max_dist:
                        max_dist = d
            return math.sqrt(max_dist)

        return face_count, pitch_angle, slope_height, slope_length


class CourseAttributesNode(BaseNode, Node):
    bl_idname = 'bn_CourseIndexNode'
    bl_label = "Course Attributes"
    category = Categories.SLOPE

    def init(self, context):
        super().init(context)
        self.color = 0.45, 0.55, 0.25
    Outputs = namedtuple('Outputs', ['index'])
    output_template = Outputs(
        SocketTemplate(IntSocket, 'Index', display_shape='DIAMOND'),
    )

    @staticmethod
    def execute(inputs, props):
        def course_index(base: RoofArea):
            return base.cur_course_ind
        return course_index


class MathNode(BaseNode, Node):
    bl_idname = 'bn_MathNode'
    bl_label = "Math"
    Inputs = namedtuple('Inputs', ['operation', 'val1', 'val2'])
    input_template = Inputs(
        SocketTemplate(EnumSocket, 'Operation', False, items_ref='MathNode.operation_items'),
        SocketTemplate(FloatSocket, display_shape='DIAMOND_DOT'),
        SocketTemplate(FloatSocket, display_shape='DIAMOND_DOT'),
    )
    operation_items = [
        ('add', 'Add', '', 0),
        ('subtract', 'Subtract', '', 1),
        ('multiply', 'Multiply', '', 2),
        ('divide', 'Divide', '', 3),
        ('remainder', 'Reminder', '', 4),
    ]
    Outputs = namedtuple('Outputs', ['value'])
    output_template = Outputs(SocketTemplate(FloatSocket, display_shape='DIAMOND_DOT'))
    main_prop = 'operation'
    settings_viewer = DefaultNodeSettings

    @staticmethod
    def execute(inputs: Inputs, props):
        funcs = {
            'add': lambda v1, v2: v1 + v2,
            'subtract': lambda v1, v2: v1 - v2,
            'multiply': lambda v1, v2: v1 * v2,
            'divide': lambda v1, v2: v1 / v2,
            'remainder': lambda v1, v2: v1 % v2,
        }

        def math(facade):
            return funcs[inputs.operation(facade)](inputs.val1(facade), inputs.val2(facade))
        return math


class BooleanMathNode(BaseNode, Node):
    bl_idname = "bn_BooleanMathNode"
    bl_label = "Boolean Math"
    Inputs = namedtuple('Inputs', ['operation', 'val1', 'val2'])
    input_template = Inputs(
        SocketTemplate(EnumSocket, 'Operation', False, items_ref='BooleanMathNode.operation_items',
                       update_ref='BooleanMathNode.update_operation'),
        SocketTemplate(BoolSocket, display_shape='DIAMOND_DOT'),
        SocketTemplate(BoolSocket, display_shape='DIAMOND_DOT'),
    )
    Outputs = namedtuple('Outputs', ['value'])
    output_template = Outputs(SocketTemplate(BoolSocket, display_shape='DIAMOND_DOT'))
    operation_items = [(i, i.capitalize().replace('_', ' '), '') for i in ['and', 'or', 'not']]
    main_prop = 'operation'
    settings_viewer = DefaultNodeSettings

    def update_operation(self: NodeSocket, context):
        self.node.get_socket('val2', True).is_to_show = self.value != 'not'

    @staticmethod
    def execute(inputs: Inputs, props):
        funcs = {
            'and': lambda v1, v2: bool(v1) and bool(v2),
            'or': lambda v1, v2: bool(v1) or bool(v2),
            'not': lambda v1, _: not bool(v1),
        }

        def boolean_math(facade: BaseFacade):
            return funcs[inputs.operation(facade)](inputs.val1(facade), inputs.val2(facade))
        return boolean_math


class IntegerValueNode(BaseNode, Node):
    bl_idname = "bn_IntegerValueNode"
    bl_label = "Integer"
    Inputs = namedtuple('Inputs', ['value'])
    input_template = Inputs(SocketTemplate(IntSocket, enabled=False, display_shape='DIAMOND_DOT'))
    Outputs = namedtuple('Outputs', ['value'])
    output_template = Outputs(SocketTemplate(IntSocket, display_shape='DIAMOND_DOT'))
    main_prop = 'value'
    settings_viewer = DefaultNodeSettings

    @staticmethod
    def execute(inputs: Inputs, props):
        def get_integer(facade: BaseFacade):
            return inputs.value(facade)
        return get_integer


class FloatValueNode(BaseNode, Node):
    bl_idname = "bn_FloatValueNode"
    bl_label = "Float"
    Inputs = namedtuple('Inputs', ['value'])
    input_template = Inputs(SocketTemplate(FloatSocket, enabled=False, display_shape='DIAMOND_DOT'))
    Outputs = namedtuple('Outputs', ['value'])
    output_template = Outputs(SocketTemplate(FloatSocket, display_shape='DIAMOND_DOT'))
    main_prop = 'value'
    settings_viewer = DefaultNodeSettings

    @staticmethod
    def execute(inputs: Inputs, props):
        def get_float(facade: BaseFacade):
            return inputs.value(facade)
        return get_float


class SelectInputNode(BaseNode, Node):
    bl_idname = "bn_SelectInputNode"
    bl_label = "Select Input"
    repeat_last_socket = True
    Inputs = namedtuple('Inputs', ['match_mode', 'index', 'input'])
    mode_items = [(i, i.capitalize(), '') for i in ['NONE', 'REPEAT', 'CYCLE']]
    input_template = Inputs(
        SocketTemplate(EnumSocket, 'Match mode', False, items_ref="SelectInputNode.mode_items"),
        SocketTemplate(IntSocket, 'Index'),
        SocketTemplate(InputSocket),
    )
    Outputs = namedtuple('Outputs', ['input'])
    output_template = Outputs(SocketTemplate(InputSocket))
    settings_viewer = DefaultNodeSettings

    @staticmethod
    def execute(inputs: Inputs, props):
        def get_input(facade: BaseFacade):
            func_ind = inputs._fields.index('input')
            input_funcs = {i: f for i, f in enumerate(inputs[func_ind:-1])}
            mode = inputs.match_mode(facade)
            if mode == 'NONE':
                index = inputs.index(facade)
            elif mode == 'REPEAT':
                index = min(len(input_funcs) - 1, inputs.index(facade))
            elif mode == 'CYCLE':
                index = inputs.index(facade) % len(input_funcs)
            else:
                raise TypeError(f"Unknown mode {mode}")
            input_f = input_funcs.get(int(index) if index is not None else 0)
            if input_f:
                return input_f(facade)
        return get_input


class ComparisonMathNode(BaseNode, Node):
    bl_idname = "bn_ComparisonMathNode"
    bl_label = "Comparison Math"
    Inputs = namedtuple('Inputs', ['operation', 'value1', 'value2', 'tolerance'])
    input_template = Inputs(
        SocketTemplate(EnumSocket, 'Operation', False, items_ref='ComparisonMathNode.operation_items',
                       update_ref='ComparisonMathNode.update_mode'),
        SocketTemplate(FloatSocket, display_shape='DIAMOND_DOT'),
        SocketTemplate(FloatSocket, display_shape='DIAMOND_DOT'),
        SocketTemplate(FloatSocket, 'Tolerance', enabled=False, display_shape='DIAMOND_DOT', default_value=0.01),
    )
    Outputs = namedtuple('Outputs', ['value'])
    output_template = Outputs(SocketTemplate(BoolSocket, display_shape='DIAMOND_DOT'))

    def update_mode(self: NodeSocket, context):
        self.node.get_socket('tolerance', True).is_to_show = self.value == 'is_close'

    operation_items = [(i, i.capitalize().replace('_', ' '), '') for i in [
        'equal', 'is_close', 'not_equal', 'grater_than', 'grater_or_equal', 'less_than', 'less_or_equal']]
    main_prop = 'operation'
    settings_viewer = DefaultNodeSettings

    @staticmethod
    def execute(inputs: Inputs, props):
        funcs = {
            'equal': lambda v1, v2, v3: v1 == v2,
            'is_close': lambda v1, v2, v3: isclose(v1, v2, abs_tol=v3),
            'not_equal': lambda v1, v2, v3: v1 != v2,
            'grater_than': lambda v1, v2, _: v1 > v2,
            'grater_or_equal': lambda v1, v2, _: v1 >= v2,
            'less_than': lambda v1, v2, _: v1 < v2,
            'less_or_equal': lambda v1, v2, _: v1 <= v2,
        }

        def compare_values(facade: BaseFacade):
            return funcs[inputs.operation(facade)](inputs.value1(facade), inputs.value2(facade), inputs.tolerance(facade))
        return compare_values


class MaterialNode(BaseNode, Node):
    bl_idname = "bn_MaterialNode"
    bl_label = "Material"
    category = Categories.UTILS
    Inputs = namedtuple('Inputs', ['material'])
    input_template = Inputs(SocketTemplate(MaterialSocket, 'Material', enabled=False))
    Outputs = namedtuple('Outputs', ['material'])
    output_template = Outputs(SocketTemplate(MaterialSocket, 'Material'))
    main_prop = 'material'
    settings_viewer = DefaultNodeSettings

    @staticmethod
    def execute(inputs: Inputs, props):
        def get_material(ctx):
            return inputs.material(ctx)
        return get_material

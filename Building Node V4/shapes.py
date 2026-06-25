import bisect
import math
from abc import ABC, abstractmethod
from contextlib import contextmanager
from itertools import accumulate, chain, repeat, cycle
from math import isclose, inf
from typing import Optional, Union, TypeVar, Generic, Iterable, Iterator, overload, Callable

import bpy
from mathutils import Vector

from .exceptions import SizeError
from .constants import Tolerance, Limits


def make_iter_mode(mode: str, items: list):
    """Create an iterator based on the match mode.

    NONE: iterate once. REPEAT: repeat last item. CYCLE: cycle indefinitely.
    """
    if mode == 'NONE':
        return iter(items)
    elif mode == 'REPEAT':
        return chain(items, repeat(items[-1], 1000))
    elif mode == 'CYCLE':
        return cycle(items)
    raise ValueError(f"Unknown iter mode: {mode}")


class DistSlice:
    def __init__(self, start: float = None, stop: float = None):
        if start is None and stop is None:
            raise TypeError('Distance slice should either start or stop limit')
        self.start: Optional[float] = start
        self.stop: Optional[float] = stop

    @property
    def length(self):
        return self.stop - self.start

    def __add__(self, other: float) -> 'DistSlice':
        return DistSlice(self.start, None if self.stop is None else self.stop + other)

    def __iadd__(self, other: float) -> 'DistSlice':
        self.stop = None if self.stop is None else self.stop + other
        return self

    def __sub__(self, other: float) -> 'DistSlice':
        return DistSlice(self.start, None if self.stop is None else self.stop - other)

    def __isub__(self, other: float) -> 'DistSlice':
        if self.stop is not None:
            self.stop = self.stop - other
        return self

    def __eq__(self, other: 'DistSlice'):
        if isinstance(other, DistSlice):
            return self.start == other.start and self.stop == other.stop
        return NotImplemented

    def __repr__(self):
        start = self.start.__format__('.2f') if self.start is not None else None
        stop = self.stop.__format__('.2f') if self.stop is not None else None
        return f"<DistSlice({start}, {stop})>"


class Shape(ABC):
    is_scalable: bool

    @property
    @abstractmethod
    def stack_size(self):
        ...

    @abstractmethod
    def scale_along_stack(self, factor: float):
        ...

    @abstractmethod
    def copy(self):
        ...


class Panel(Shape):
    def __init__(self, obj_index: int, size: Vector):
        self.obj_index = obj_index
        self.size: Vector = size
        self.scale: Vector = Vector((1, 1))

        self.probability = 1
        self.is_scalable = True
        self.mirror_x = False
        self.mirror_y = False
        self.z_offset = 0.0
        self.y_offset = 0.0
        self.axis_swapped = False
        self.flip_normal = False
        self.is_mirrored = False

    def copy(self):
        panel = Panel(self.obj_index, self.size.copy())
        panel.scale = self.scale.copy()
        panel.probability = self.probability
        panel.is_scalable = self.is_scalable
        panel.mirror_x = self.mirror_x
        panel.mirror_y = self.mirror_y
        panel.z_offset = self.z_offset
        panel.y_offset = self.y_offset
        panel.axis_swapped = self.axis_swapped
        panel.flip_normal = self.flip_normal
        panel.is_mirrored = self.is_mirrored
        return panel

    @property
    def stack_size(self):
        if self.axis_swapped:
            return self.size.y * self.scale.y
        return self.size.x * self.scale.x

    def scale_along_stack(self, factor: float):
        if self.axis_swapped:
            self.scale *= Vector((1, factor))
        else:
            self.scale *= Vector((factor, 1))

    def set_scope_padding(self, padding):
        self.size.x += padding[0] + padding[2]
        self.size.y += padding[1] + padding[3]

    def do_instance(self, build, location: Vector, scale: Vector, normal: Vector, direction):
        mirror_vec = Vector((-1 if self.mirror_x else 1, -1 if self.mirror_y else 1))
        final_scale = self.scale * mirror_vec * scale
        y_dir = direction.cross(normal).normalized()
        offset_location = location + normal * self.z_offset + y_dir * self.y_offset
        vec = build.bm.verts.new(offset_location)
        vec[build.norm_lay] = -normal if self.flip_normal else normal
        vec[build.scale_lay] = (*final_scale, 1)
        vec[build.ind_lay] = self.obj_index
        vec[build.mirrored_lay] = 1 if self.is_mirrored else 0

    def __repr__(self):
        return f"<Panel:{self.obj_index}>"


class EmptyPanel(Panel):
    def __init__(self, size: Vector):
        super().__init__(-1, size)

    def copy(self):
        ep = EmptyPanel(self.size.copy())
        ep.scale = self.scale.copy()
        ep.probability = self.probability
        ep.is_scalable = self.is_scalable
        ep.is_mirrored = self.is_mirrored
        ep.mirror_x = self.mirror_x
        ep.mirror_y = self.mirror_y
        ep.z_offset = self.z_offset
        ep.y_offset = self.y_offset
        ep.axis_swapped = self.axis_swapped
        ep.flip_normal = self.flip_normal
        return ep

    def do_instance(self, build, location, scale, normal, direction):
        pass

    def __repr__(self):
        return f"<Empty:({self.size.x:.2f},{self.size.y:.2f})>"


class Course(Shape):
    def __init__(self):
        self.panels_stack = ShapesStack(9999)
        self.is_scalable = True
        self.height = 1.0
        self.left_fn = None
        self.fill_fn = None
        self.right_fn = None
        self.panel_scale = 1.0

    @property
    def stack_size(self):
        return self.height * self.panel_scale

    def scale_along_stack(self, factor: float):
        self.height *= factor

    def copy(self):
        course = Course()
        course.height = self.height
        course.is_scalable = self.is_scalable
        course.panels_stack = self.panels_stack.copy()
        course.left_fn = self.left_fn
        course.fill_fn = self.fill_fn
        course.right_fn = self.right_fn
        course.panel_scale = self.panel_scale
        return course

    def do_instance(self, build, start, u_dir, normal, u_span, base):
        if u_span < 0.001:
            return

        def z_scale_fn(panel, panels):
            return self.height / panel.size.y if panel.size.y > 0.001 else 1.0

        fill_and_instance_stack(
            build, u_span, start, u_dir, normal, z_scale_fn,
            base=base, panel_scale=self.panel_scale,
            left_fn=self.left_fn, right_fn=self.right_fn, fill_fn=self.fill_fn,
        )


class PanelShell(Shape):
    def __init__(self):
        self._sub_panels: list[Panel] = []
        self._sub_positions: list[Vector] = []
        self.size: Vector = Vector((0, 0))
        self.scale: Vector = Vector((1, 1))

        self.mirror_x = False
        self.mirror_y = False
        self.axis_swapped = False
        self.flip_normal = False

    def copy(self):
        shell = PanelShell()
        shell._sub_panels = [p.copy() for p in self._sub_panels]
        shell._sub_positions = [v.copy() for v in self._sub_positions]
        shell.size = self.size.copy()
        shell.scale = self.scale.copy()
        shell.mirror_x = self.mirror_x
        shell.mirror_y = self.mirror_y
        shell.axis_swapped = self.axis_swapped
        shell.flip_normal = self.flip_normal
        return shell

    @property
    def probability(self):
        return sum(p.probability for p in self._sub_panels) / len(self._sub_panels)

    @property
    def is_scalable(self):
        if self._sub_panels:
            return any(p.is_scalable for p in self._sub_panels)
        else:
            return True

    def add_panel(self, panel: Panel, position: Vector):
        self._sub_panels.append(panel)
        self._sub_positions.append(position)
        shell_corners = [Vector((-self.size.x / 2, -self.size.y / 2)), Vector((self.size.x / 2, self.size.y / 2))]
        panel_corners = [Vector((-panel.size.x / 2, -panel.size.y / 2)), Vector((panel.size.x / 2, panel.size.y / 2))]
        panel_corners = [c + position for c in panel_corners]
        from .building import Geometry
        min_v, max_v = Geometry.get_bounding_verts(shell_corners + panel_corners)
        new_center = Geometry.get_bounding_center([min_v, max_v])
        self._sub_positions = [p - new_center for p in self._sub_positions]
        self.size = max_v - min_v

    def add_aligned(self, panel: Panel, align: str):
        """Add a panel with automatic alignment positioning.
        First panel is placed at origin; subsequent panels offset by align direction."""
        if not self._sub_panels:
            self.add_panel(panel, Vector((0, 0)))
        else:
            self.add_panel(panel, self._align_offset(align, panel.size))

    def _align_offset(self, align: str, panel_size: Vector) -> Vector:
        """Calculate offset for aligning a panel to the shell edge."""
        sx, sy = self.size.x / 2, self.size.y / 2
        px, py = panel_size.x / 2, panel_size.y / 2
        if align == 'RIGHT':
            return Vector((sx + px, 0))
        elif align == 'TOP':
            return Vector((0, sy + py))
        elif align == 'LEFT':
            return Vector((-sx - px, 0))
        elif align == 'BOTTOM':
            return Vector((0, -sy - py))
        raise TypeError(f"Unknown align: {align}")

    @property
    def stack_size(self):
        return self.size.x * self.scale.x

    def scale_along_stack(self, factor: float):
        self.scale *= Vector((factor, 1))

    def do_instance(self, build, location: Vector, scale: Vector, normal: Vector, direction):
        mirror_vec = Vector((-1 if self.mirror_x else 1, -1 if self.mirror_y else 1))
        for panel, sub_loc in zip(self._sub_panels, self._sub_positions):
            sub_loc *= self.scale * scale * mirror_vec
            sub_loc_3d = direction * sub_loc.x + Vector((0, 0, sub_loc.y))
            panel.do_instance(build, location + sub_loc_3d, scale * self.scale * mirror_vec, normal, direction)

    def has_sub_panels(self) -> bool:
        return bool(self._sub_panels)

    def __repr__(self):
        indexes = ','.join([str(p.obj_index) for p in self._sub_panels])
        return f"<PanelShell:{indexes}>"


class Floor(Shape):
    def __init__(self, index, length):
        self.index = index
        self.z_scale = 1
        self.panels_stack: 'ShapesStack[Panel]' = ShapesStack(length)

        self.height = None
        self.is_scalable = True
        self.is_ground = True

        self.is_last = False

    def copy(self, copy_panels=True):
        floor = Floor(self.index, self.panels_stack.max_width)
        floor.z_scale = self.z_scale
        floor.height = self.height
        floor.is_scalable = self.is_scalable
        floor.is_ground = self.is_ground
        floor.is_last = self.is_last
        if copy_panels:
            floor.panels_stack = self.panels_stack.copy()
        return floor

    @property
    def stack_size(self):
        return self.height * self.z_scale

    @property
    def is_ledge(self):
        return isclose(self.panels_stack[0].size.y, 0, abs_tol=0.001) if self.panels_stack else False

    def scale_along_stack(self, factor: float):
        self.z_scale *= factor

    def do_instance(self, build, start: Vector, direction: Vector, normal: Vector, cell, z_factor):
        panels = cell.pick_panels(self)
        panels_range = cell.x_range

        if panels and panels[-1] == self.panels_stack[-1]:
            if cell.x_range.stop > self.panels_stack.width:
                panels_range -= cell.x_range.stop - self.panels_stack.width

        def z_scale_fn(panel, panels):
            return self.stack_size / panel.size.y * z_factor if not isclose(panel.size.y, 0, abs_tol=0.001) else 1

        fill_and_instance_stack(
            build, panels_range.length, start, direction, normal, z_scale_fn,
            panels=panels,
        )

    def __repr__(self):
        return f"<Floor i={self.index}, {self.panels_stack}>"


ShapeType = TypeVar('ShapeType')


class ShapesStack(Generic[ShapeType]):
    """Before replacing or adding new element it remove panels from right side if the size of the stack is too big"""
    def __init__(self, max_width):
        self._shapes: list[Shape] = []
        self._cum_width: list[float] = [0]
        self.max_width = max_width
        self.is_full = False

    def copy(self):
        stack = ShapesStack(self.max_width)
        stack._shapes = [shape.copy() for shape in self._shapes]
        stack._cum_width = self._cum_width.copy()
        return stack

    def append(self, shape, throw_error=True):
        if self.can_be_added(shape.stack_size):
            self._cum_width.append(self._cum_width[-1] + (shape and shape.stack_size or 0))
            self._shapes.append(shape)
        else:
            self.is_full = True
            if throw_error:
                raise IndexError("Given shape is too big or shape stuck is full")

    def extend(self, shapes: list, throw_error=True):
        if self.can_be_added(sum(s.stack_size for s in shapes)):
            self._cum_width.extend(self._cum_width[-1] + s.stack_size for s in shapes)
            self._shapes.extend(shapes)
        else:
            self.is_full = True
            if throw_error:
                raise IndexError("Given shapes are too big or shape stuck is full")

    def insert(self, index: int, shape):
        if isinstance(shape, list):
            if self.can_be_added(sum(s.stack_size for s in shape)):
                self[index: index] = shape
                return
        else:
            if self.can_be_added(shape.stack_size):
                self[index: index] = [shape]
                return

        self.is_full = True
        raise IndexError("Given shape is too big or shape stuck is full")

    def replace(self, shapes: list, position: DistSlice) -> list:
        replace_ind = self._range_to_indexes(position)
        removed_panels = self[replace_ind]
        self[replace_ind] = shapes
        return removed_panels

    @property
    def width(self):
        return self._cum_width[-1]

    def calc_scalable_width(self):
        return sum(s.stack_size for s in self._shapes if s.is_scalable)

    def fit_scale(self):
        scalable_width = self.calc_scalable_width()
        if not scalable_width:
            return
        scale = (self.max_width - (self.width - scalable_width)) / scalable_width
        for shape in (s for s in self._shapes if s.is_scalable):
            shape.scale_along_stack(scale)
        self._cum_width = list(accumulate((p.stack_size for p in self._shapes), initial=0))

    def can_be_added(self, size: float) -> bool:
        if not any(not isclose(s.stack_size, 0, abs_tol=0.001) for s in self._shapes):
            return True
        if size == 0:
            return True
        cur_scale_dist = self.max_width - self.width
        if cur_scale_dist < 0:
            return False
        new_scale_dist = self.width + size - self.max_width
        if new_scale_dist < 0:
            return True
        if new_scale_dist > self.calc_scalable_width():
            return False
        return new_scale_dist < cur_scale_dist

    def copy_range(self, dist_range: DistSlice) -> 'ShapesStack':
        stack = ShapesStack(None)
        panels_range = self._range_to_indexes(dist_range)
        stack._shapes = self._shapes[panels_range]
        stack._cum_width = self._cum_width[panels_range.start: panels_range.stop + 2]
        stack._cum_width -= dist_range.start
        return stack

    def _range_to_indexes(self, dist_range: DistSlice) -> slice:
        if dist_range.start is None:
            left_shape_ind = None
        else:
            left_shape_ind = bisect.bisect(self._cum_width, dist_range.start) - 1
            is_first_shape = left_shape_ind == -1
            before_dist = inf if is_first_shape else dist_range.start - self._cum_width[left_shape_ind]
            is_last_shape = left_shape_ind == len(self._cum_width) - 1
            after_dist = inf if is_last_shape else self._cum_width[left_shape_ind + 1] - dist_range.start
            if before_dist > after_dist:
                left_shape_ind += 1
        if dist_range.stop is None:
            right_shape_ind = None
        else:
            right_shape_ind = bisect.bisect(self._cum_width, dist_range.stop + 0.00001) - 1
            is_first_shape = right_shape_ind == -1
            before_dist = inf if is_first_shape else dist_range.stop - self._cum_width[right_shape_ind]
            is_last_shape = right_shape_ind == len(self._cum_width) - 1
            after_dist = inf if is_last_shape else self._cum_width[right_shape_ind + 1] - dist_range.stop
            if before_dist > after_dist:
                right_shape_ind += 1
        return slice(left_shape_ind, right_shape_ind)

    @overload
    def __getitem__(self, key: int) -> ShapeType: ...
    @overload
    def __getitem__(self, key: float) -> ShapeType: ...
    @overload
    def __getitem__(self, key: slice) -> list[ShapeType]: ...
    @overload
    def __getitem__(self, key: DistSlice) -> list[ShapeType]: ...

    def __getitem__(self, key):
        if isinstance(key, (int, slice)):
            return self._shapes[key]
        if isinstance(key, DistSlice):
            return self._shapes[self._range_to_indexes(key)]
        if isinstance(key, float):
            position = bisect.bisect(self._cum_width, key) - 1
            return self._shapes[position]
        raise TypeError

    @overload
    def __setitem__(self, key: int, shape: Shape): ...
    @overload
    def __setitem__(self, key: slice, shape: list[Shape]): ...

    def __setitem__(self, key, shape):
        if isinstance(key, int):
            index = key
            old_panel_size = self._cum_width[index + 1] - self._cum_width[index]
            new_panel_size = shape.stack_size
            impact_size = new_panel_size - old_panel_size
            self._shapes[index] = shape
            self._cum_width = [self._cum_width[:index + 1]] + [old_s + impact_size for old_s in
                                                               self._cum_width[index + 1:]]
        elif isinstance(key, slice):
            shapes = shape
            start = key.start if key.start is not None else 0
            stop = key.stop if key.stop is not None else len(self._shapes)
            old_shapes_size = sum(s - s_prev for s, s_prev in zip(
                self._cum_width[start + 1: stop + 1], self._cum_width[start: stop]))
            size = sum(s.stack_size for s in shapes)
            impact_size = size - old_shapes_size
            self._shapes[start: stop] = shapes
            self._cum_width[start + 1: stop + 1] = [self._cum_width[start] + size]
            self._cum_width = self._cum_width[:start + 2] + [old_s + impact_size for old_s
                                                                 in self._cum_width[start + 2:]]
        else:
            raise TypeError

    def __len__(self):
        return len(self._shapes)

    def __bool__(self):
        return bool(self._shapes)

    def __iter__(self) -> Iterable[ShapeType]:
        return iter(self._shapes)

    def __repr__(self):
        str_panels = ', '.join(str(p) for p in self._shapes)
        return f"[{str_panels}]"


def fill_and_instance_stack(build, span: float, start: Vector, direction: Vector,
                            normal: Vector, z_scale_fn: Callable[[Panel, list], float], *,
                            base: Optional['BaseFacade'] = None,
                            panel_scale: float = 1.0, swap_axis: bool = False,
                            left_fn: Optional[Callable] = None,
                            right_fn: Optional[Callable] = None,
                            fill_fn: Optional[Callable] = None,
                            panels: Optional[list[Panel]] = None) -> None:
    """Fill a ShapesStack with left/right/fill panels and instance them along ``span``.

    Shared implementation backing ``Course.do_instance``, ``Floor.do_instance``
    and ``Roof._place_edge_panels``.

    When ``panels`` is ``None`` a fresh :class:`ShapesStack` is built from the
    ``left_fn``/``right_fn``/``fill_fn`` callables (each receiving ``base`` and
    returning a panel or ``None``). ``ShapesStack.is_full`` is a sticky state,
    so a new stack instance is always created here. When ``panels`` is supplied
    the filling phase is skipped -- used by :class:`Floor`, whose panels are
    pre-picked per grid cell.

    ``z_scale_fn(panel, panels)`` returns the z scale for every panel. Panels
    flagged ``axis_swapped`` are instanced with the scale vector swapped, but
    only when ``swap_axis`` is ``True`` (so :class:`Floor` panels that happen to
    be axis swapped keep their original, unswapped scale vector).
    """
    if panels is None:
        pan_stack = ShapesStack(span)
        last_panel = None

        def _apply(p):
            p.scale *= Vector((panel_scale, panel_scale))
            if swap_axis:
                p.axis_swapped = True

        if left_fn is not None:
            base.cur_panel_ind = 0
            panel = left_fn(base)
            if panel:
                _apply(panel)
                pan_stack.append(panel, throw_error=False)

        if right_fn is not None:
            base.cur_panel_ind = 0
            panel = right_fn(base)
            if panel:
                _apply(panel)
                last_panel = panel
                pan_stack.append(panel, throw_error=False)

        if not pan_stack.is_full and fill_fn is not None:
            ind = 0
            for _ in range(Limits.FILL_MAX_ITER):
                base.cur_panel_ind = ind
                panel = fill_fn(base)
                if panel is None:
                    break
                if isclose(panel.size.x, 0, abs_tol=0.001):
                    raise RuntimeError("The width of some panel is too small")
                _apply(panel)
                try:
                    if last_panel:
                        pan_stack.insert(-1, panel)
                    else:
                        pan_stack.append(panel)
                except IndexError:
                    break
                ind += 1

        if not pan_stack._shapes:
            return

        if pan_stack.is_full:
            pan_stack.fit_scale()

        panels = pan_stack._shapes

    if not panels:
        return

    width = sum(p.stack_size for p in panels)
    scalable_width = sum(p.stack_size for p in panels if p.is_scalable)
    xy_factor = (span - (width - scalable_width)) / scalable_width if scalable_width > 0.0001 else 1.0

    xy_shift = 0.0
    for panel in panels:
        p_xy_factor = xy_factor if panel.is_scalable else 1.0
        size_x = panel.stack_size * p_xy_factor
        z_scale = z_scale_fn(panel, panels)
        if swap_axis and panel.axis_swapped:
            scale_vec = Vector((z_scale, p_xy_factor))
        else:
            scale_vec = Vector((p_xy_factor, z_scale))
        xy_shift += size_x / 2
        panel.do_instance(build, start + direction * xy_shift, scale_vec, normal, direction)
        xy_shift += size_x / 2


class Facade:
    def __init__(self, height: float):
        self.floors_stack: ShapesStack[Floor] = ShapesStack(height)

    def join_along_y(self, other: 'Facade', height=None, throw_error=True):
        for floor in other.floors_stack:
            if floor.is_last:
                floor.is_last = False
            self.floors_stack.append(floor, throw_error=throw_error)

    def join_along_x(self, other: 'Facade', x_length: float, throw_error=True):
        if not self.floors_stack or len(self.floors_stack) != len(other.floors_stack):
            raise RuntimeError("Facades have different floor count")
        for floor, other_floor in zip(self.floors_stack, other.floors_stack):
            for panel in other_floor.panels_stack:
                panel.axis_swapped = True
                floor.panels_stack.append(panel, throw_error=throw_error)
            floor.panels_stack.max_width = x_length

    def do_instance(self, build, grid):
        """Place all floors/panels onto the building mesh grid."""
        used_faces = set()
        for cell in grid:
            if all(fi in used_faces for fi in cell.face_indexes):
                continue
            elif any(fi in used_faces for fi in cell.face_indexes):
                raise RuntimeError("Some polygon was already handled")

            cell = cell.fit_to_shape(self.floors_stack)
            if cell is None:
                continue
            used_faces.update(cell.face_indexes)
            floors = cell.pick_floors(self.floors_stack)

            current_range = cell.y_range
            is_top = floors[-1] == self.floors_stack[-1]
            if is_top:
                if cell.y_range.stop > self.floors_stack.width:
                    current_range -= cell.y_range.stop - self.floors_stack.width

            height = sum(f.stack_size for f in floors)
            scalable_height = sum(f.stack_size for f in floors if f.is_scalable)
            if scalable_height <= 0.0001:
                z_factor = 1.0
            else:
                z_factor = (current_range.length - (height - scalable_height)) / scalable_height

            if not cell.face_indexes:
                continue
            face = build._base_bm.faces[cell.face_indexes[0]]
            from .building import Geometry
            start, max_l = Geometry.get_bounding_loops(face)
            if start is None or max_l is None:
                continue
            direction = Vector((0, 0, 1))
            panels_direction = ((max_l.vert.co - start.vert.co) * Vector((1, 1, 0))).normalized()
            z_shift = 0.0
            for floor in floors:
                f_z_factor = z_factor if floor.is_scalable else 1.0
                size = floor.stack_size * f_z_factor
                z_shift += size / 2.0
                floor.do_instance(build, start.vert.co + direction * z_shift,
                                  panels_direction, face.normal, cell, f_z_factor)
                z_shift += size / 2.0


class BaseFacade:
    def __init__(self, index: int, size: Vector, material_index: int, level: float = 0):
        self.index = index
        self.size: Vector = size
        self.material_index = material_index
        self.level = level
        self.left_wall_angle = 0
        self.right_wall_angle = 0
        self.request_size: Vector = size.copy()
        self._cur_floor_ind = 0
        self.cur_panel_ind = 0
        self._contexts = []
        self.read_props = False
        self.depth = set()

    @property
    def cur_floor(self):
        return self._cur_floor_ind

    @property
    def cur_floor_ind(self):
        return self._cur_floor_ind

    @cur_floor_ind.setter
    def cur_floor_ind(self, value):
        self._cur_floor_ind = value

    def get_floor(self, length) -> Floor:
        floor = Floor(self._cur_floor_ind, length)
        return floor

    @contextmanager
    def size_context(self, size: Vector):
        self._contexts.append(self.request_size)
        self.request_size = size
        yield
        self.request_size = self._contexts.pop()

    @contextmanager
    def read_mode(self):
        """Context manager to read facade properties without creating floors"""
        self.read_props = True
        yield
        self.read_props = False


def join_facades_generic(base: BaseFacade, inputs, field_name: str, track_empty: bool = False) -> Facade:
    """Generic join logic shared by JoinFloorsNode and JoinFacadesNode.

    Extracts facade/floor functions from ``inputs`` (filtering out ``None``
    values), then iterates over them to build up a :class:`Facade` by joining
    sub-facades along ``y`` (vertical) or ``x`` (horizontal).

    Parameters
    ----------
    base:
        The base facade providing the request size and size context.
    inputs:
        The node inputs namedtuple. Must expose ``match_mode`` and ``direction``
        callables plus a sequence of facade/floor functions starting at the
        field named ``field_name``.
    field_name:
        Name of the field marking the start of the facade/floor function list
        (e.g. ``'floor'`` for JoinFloorsNode or ``'facade'`` for
        JoinFacadesNode).
    track_empty:
        When ``True`` (JoinFacadesNode), track which facade functions returned
        an empty result and only break once *all* of them are empty. When
        ``False`` (JoinFloorsNode), break immediately on the first empty
        result.
    """
    facade = Facade(base.request_size.y)
    fac_funcs = list(filter(bool, reversed(inputs[inputs._fields.index(field_name): -1])))
    mode = inputs.match_mode(base)
    direction = inputs.direction(base)
    is_empty = {f: False for f in fac_funcs} if track_empty else None

    for fac_func in make_iter_mode(mode, fac_funcs if direction == 'VERTICAL' else fac_funcs[::-1]):
        cur_len = facade.floors_stack and facade.floors_stack[0].panels_stack.width or 0
        cur_size = Vector((0, facade.floors_stack.width)) if direction == 'VERTICAL' else Vector((cur_len, 0))

        # facade always returns at list one floor even if the height of a base facade is 0
        if track_empty and direction == 'VERTICAL' and isclose(base.request_size.y - cur_size.y, 0, abs_tol=0.001):
            break
        with base.size_context(base.request_size - cur_size):
            sub_f: Facade = fac_func(base)

        # break when the sub-facade is empty
        if not sub_f.floors_stack:
            if track_empty:
                # break if all facades are empty
                is_empty[fac_func] = True
                if all(is_empty.values()):
                    break
            else:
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

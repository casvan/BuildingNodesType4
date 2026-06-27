from __future__ import annotations

import math
from collections import defaultdict, namedtuple
from itertools import count, chain, cycle, repeat, accumulate
from math import isclose, inf
from typing import Optional, Iterable, Iterator

import bmesh
import bpy
import numpy as np
from bmesh.types import BMFace, BMLoop, BMVert, BMEdge, BMesh
from mathutils import Vector

from .shapes import DistSlice, Panel, BaseFacade, Floor, ShapesStack, Course, fill_and_instance_stack
from .constants import Tolerance, Limits

_SlopeUVPlane = namedtuple('_SlopeUVPlane', [
    'u_dir', 'v_dir', 'n', 'd', 'v_min', 'v_range',
    'u_min_b', 'u_max_b', 'u_min_t', 'u_max_t'
])


class RoofMaterialBundle:
    __slots__ = ('top_material', 'side_material', 'gable_material', 'bottom_material', 'top_uv_scale', 'side_uv_scale', 'gable_uv_scale', 'bottom_uv_scale')
    def __init__(self):
        self.top_material = None
        self.side_material = None
        self.gable_material = None
        self.bottom_material = None
        self.top_uv_scale = 1.0
        self.side_uv_scale = 1.0
        self.gable_uv_scale = 1.0
        self.bottom_uv_scale = 1.0


class RoofArea:
    def __init__(self, index: int):
        self.index = index
        self.faces: list[BMFace] = []
        self.roof_type: str = ''
        self.face_types: dict[BMFace, str] = {}
        self.edge_types: dict[BMEdge, str] = {}
        self.cur_panel_ind = None
        self.cur_course_ind = None

    @property
    def face(self):
        return self.faces[0] if self.faces else None

    @property
    def material_index(self):
        return self.face.material_index if self.face else 0


def _pick_extruded_face(geom, original):
    picked = None
    for f in geom:
        if isinstance(f, bmesh.types.BMFace):
            if picked is None:
                picked = f
            try:
                if f.normal.dot(original.normal) > 0.9:
                    return f
            except (ValueError, RuntimeError):
                # Degenerate face normal, skip this face
                pass
    return picked


def _apply_material_bundle(roof, bundle):
    if bundle is None:
        return
    roof.top_material = bundle.top_material
    roof.side_material = bundle.side_material
    roof.gable_material = bundle.gable_material
    roof.bottom_material = bundle.bottom_material
    roof.top_uv_scale = bundle.top_uv_scale
    roof.side_uv_scale = bundle.side_uv_scale
    roof.gable_uv_scale = bundle.gable_uv_scale
    roof.bottom_uv_scale = bundle.bottom_uv_scale


class Roof:
    def __init__(self, roof_type: str, overhang: float, parapet_height: float = 0.0, parapet_thickness: float = 0.0,
                 top=None, bottom=None, side=None,
                 top_material=None, side_material=None, gable_material=None, bottom_material=None,
                 top_uv_scale=1.0, side_uv_scale=1.0, gable_uv_scale=1.0, bottom_uv_scale=1.0,
                 show_slope: bool = True):
        self.roof_type = roof_type
        self.overhang = overhang
        self.parapet_height = parapet_height
        self.parapet_thickness = parapet_thickness
        self.top = top
        self.bottom = bottom
        self.side = side
        self.top_material = top_material
        self.side_material = side_material
        self.gable_material = gable_material
        self.bottom_material = bottom_material
        self.top_uv_scale = top_uv_scale
        self.side_uv_scale = side_uv_scale
        self.gable_uv_scale = gable_uv_scale
        self.bottom_uv_scale = bottom_uv_scale
        self.show_slope = show_slope
        self.courses_stack: ShapesStack[Course] = None

    def copy(self):
        roof = Roof(self.roof_type, self.overhang, self.parapet_height, self.parapet_thickness,
                    self.top, self.bottom, self.side,
                    self.top_material, self.side_material, self.gable_material, self.bottom_material,
                    self.top_uv_scale, self.side_uv_scale, self.gable_uv_scale, self.bottom_uv_scale,
                    self.show_slope)
        roof.courses_stack = self.courses_stack
        return roof

    def _has_edge(self, edge_gen):
        return edge_gen is not None

    def _place_edge_panels(self, edge_gen, p1, p2, outward_normal, build, base, base_z=None, swap_axis=False):
        edge_vec = p2 - p1
        edge_len = edge_vec.length
        if edge_len < 0.001:
            return
        direction = edge_vec.normalized()
        z = base_z if base_z is not None else p1.z

        height_fn = getattr(edge_gen, 'panel_scale', None)
        raw_scale = height_fn(base) if height_fn else 1.0
        panel_scale_val = max(0.1, min(10.0, raw_scale))

        temp_base = BaseFacade(base.index, Vector((edge_len, 1.0)), base.material_index, z)

        edge_height_cache = []

        def z_scale_fn(panel, panels):
            if not edge_height_cache:
                edge_height = self.parapet_height
                if edge_height < 0.001:
                    if swap_axis:
                        edge_height = max(p.size.x for p in panels) if panels else 1.0
                    else:
                        edge_height = max(p.size.y for p in panels) if panels else 1.0
                edge_height_cache.append(edge_height)
            edge_height = edge_height_cache[0]
            if panel.axis_swapped:
                return edge_height / panel.size.x if panel.size.x > 0.001 else 1.0
            return edge_height / panel.size.y if panel.size.y > 0.001 else 1.0

        fill_and_instance_stack(
            build, edge_len, p1, direction, outward_normal, z_scale_fn,
            base=temp_base, panel_scale=panel_scale_val, swap_axis=swap_axis,
            left_fn=lambda b: edge_gen(b, 'left'),
            right_fn=lambda b: edge_gen(b, 'right'),
            fill_fn=lambda b: edge_gen(b, 'fill'),
        )

    def do_instance(self, build, base: RoofArea):
        Geometry.classify_roof_faces(base)
        Geometry.classify_roof_edges(base)

        roof_bm = build.roof_bm
        
        wall_lay = build._base_bm.faces.layers.int.get("Is wall")
        if wall_lay:
            for f in base.faces:
                f[wall_lay] = 1
        
        face_groups: dict[str, list] = {'top': [], 'side': [], 'gable': [], 'bottom': []}
        vert_map, face_map = self._copy_roof_faces_to_bm(roof_bm, base)

        if self.roof_type == 'FLAT':
            self._build_flat_structure(roof_bm, base, face_map, face_groups, build)
        else:
            self._merge_coplanar_slopes(roof_bm, base, face_map, vert_map, face_groups)
            self._build_sloped_structure(base, vert_map, face_map, face_groups, build)
            self._place_surface_panels(base, build, vert_map, face_map)

        # Optionally hide slope faces from the final mesh (gable walls unaffected).
        # Done after _place_surface_panels so course panels still compute correctly.
        if not self.show_slope and face_groups.get('side'):
            bmesh.ops.delete(roof_bm, geom=list(face_groups['side']), context='FACES_KEEP_BOUNDARY')
            face_groups['side'] = []

        if self.top_material is not None:
            top_idx = build.add_roof_material_unique(self.top_material)
            for f in face_groups.get('top', []):
                try:
                    f.material_index = top_idx
                except ReferenceError:
                    pass
            build.roof_uv_scales[top_idx] = self.top_uv_scale
        if self.side_material is not None:
            side_idx = build.add_roof_material_unique(self.side_material)
            for f in face_groups.get('side', []):
                try:
                    f.material_index = side_idx
                except ReferenceError:
                    pass
            build.roof_uv_scales[side_idx] = self.side_uv_scale
        if self.gable_material is not None:
            gable_idx = build.add_roof_material_unique(self.gable_material)
            for f in face_groups.get('gable', []):
                try:
                    f.material_index = gable_idx
                except ReferenceError:
                    pass
            build.roof_uv_scales[gable_idx] = self.gable_uv_scale
        if self.bottom_material is not None:
            bottom_idx = build.add_roof_material_unique(self.bottom_material)
            for f in face_groups.get('bottom', []):
                try:
                    f.material_index = bottom_idx
                except ReferenceError:
                    pass
            build.roof_uv_scales[bottom_idx] = self.bottom_uv_scale

    @staticmethod
    def _copy_roof_faces_to_bm(roof_bm, roof_area):
        vert_map = {}
        face_map = {}
        for f in roof_area.faces:
            new_verts = []
            for v in f.verts:
                if v not in vert_map:
                    vert_map[v] = roof_bm.verts.new(v.co)
                new_verts.append(vert_map[v])
            try:
                face_map[f] = roof_bm.faces.new(new_verts)
            except (ValueError, TypeError):
                # ngon or degenerate face: triangulate into smaller faces
                tmp_bm = bmesh.new()
                tmp_verts = [tmp_bm.verts.new(v.co) for v in f.verts]
                try:
                    tmp_face = tmp_bm.faces.new(tmp_verts)
                except (ValueError, TypeError):
                    tmp_bm.free()
                    continue
                ret = bmesh.ops.triangulate(tmp_bm, faces=[tmp_face])
                for tri in ret['faces']:
                    tri_verts = [roof_bm.verts.new(v.co) for v in tri.verts]
                    try:
                        fm = roof_bm.faces.new(tri_verts)
                        if f not in face_map:
                            face_map[f] = fm
                    except (ValueError, TypeError):
                        pass
                tmp_bm.free()
        return vert_map, face_map

    def _build_flat_structure(self, bm, roof_area, face_map, face_groups, build):
        for f, ftype in roof_area.face_types.items():
            if ftype != 'FLAT_TOP':
                continue
            bm_face = face_map[f]
            orig_face = bm_face
            ret = bmesh.ops.extrude_face_region(bm, geom=[bm_face])
            bm_face = _pick_extruded_face(ret['geom'], bm_face)
            bmesh.ops.translate(bm, verts=bm_face.verts, vec=(0, 0, 0.1))

            face_groups['bottom'].append(orig_face)
            for geom_f in ret['geom']:
                if isinstance(geom_f, bmesh.types.BMFace) and geom_f != orig_face and geom_f != bm_face:
                    face_groups['bottom'].append(geom_f)

            if abs(self.overhang) > 0.001:
                bmesh.ops.inset_region(bm, faces=[bm_face], thickness=-self.overhang, depth=0.0, use_even_offset=True)

            if self._has_edge(self.top):
                for loop in list(bm_face.loops):
                    p1 = loop.vert.co.copy()
                    p2 = loop.link_loop_next.vert.co.copy()
                    outward_normal = (p2 - p1).normalized().cross(bm_face.normal).normalized()
                    self._place_edge_panels(self.top, p1, p2, outward_normal, build, roof_area)
                face_groups['top'].append(bm_face)
            elif self.parapet_height > 0.001:
                self._build_mesh_parapet(bm, bm_face, face_groups)
            else:
                face_groups['top'].append(bm_face)

    @staticmethod
    def _merge_coplanar_slopes(roof_bm, roof_area, face_map, vert_map, face_groups):
        """Dissolve interior edges between coplanar slope faces.
        
        When a sloped roof surface is tessellated into many small faces
        (e.g. curved or subdivided geometry), this merges adjacent faces
        with similar normals back into larger polygons.  This eliminates
        interior edges that would otherwise be misclassified as TOP/SIDE
        in classify_roof_edges.
        """
        slope_faces = [f for f, ft in roof_area.face_types.items() if ft == 'SLOPE']
        if len(slope_faces) < 2:
            return

        # Build edge-adjacency between slope faces in the copied bmesh
        bm_slope = {f: face_map[f] for f in slope_faces if f in face_map}
        if len(bm_slope) < 2:
            return

        # Collect interior edges between two slope faces.
        # Exclude edges adjacent to gable faces to avoid corrupting
        # the gable geometry during the dissolve operation.
        gable_bm_faces = set()
        for orig_f, ft in roof_area.face_types.items():
            if ft == 'GABLE_WALL' and orig_f in face_map:
                gable_bm_faces.add(face_map[orig_f])
        gable_bm_verts = {v for bmf in gable_bm_faces for v in bmf.verts} if gable_bm_faces else set()

        dissolve_edges = set()
        for bm_face in bm_slope.values():
            for bm_edge in bm_face.edges:
                linked_slope = [f for f in bm_edge.link_faces
                                if f in bm_slope.values()]
                if len(linked_slope) == 2:
                    # Skip if edge touches a gable vertex
                    if gable_bm_verts and (bm_edge.verts[0] in gable_bm_verts or bm_edge.verts[1] in gable_bm_verts):
                        continue
                    f0, f1 = linked_slope
                    if abs(f0.normal.dot(f1.normal)) > 0.98:
                        dissolve_edges.add(bm_edge)

        _dissolve_ok = True
        if dissolve_edges:
            _dissolve_ok = False
            try:
                bmesh.ops.dissolve_edges(
                    roof_bm, edges=list(dissolve_edges),
                    use_verts=False, use_face_split=False)
                roof_bm.faces.ensure_lookup_table()
                roof_bm.verts.ensure_lookup_table()
                _dissolve_ok = True
            except (RuntimeError, ValueError):
                print("Building Nodes: dissolve_edges failed, skipping face_map rebuild")

        if _dissolve_ok:
            # Rebuild face_map entries that were dissolved into larger faces
            # Pre-build sets for O(1) membership tests (avoids O(n²) repeated list construction)
            bm_slope_set = set(bm_slope.values())
            face_map_set = set(face_map.values())
            valid_bm_faces = {f for f in bm_slope_set if f.is_valid}
            for orig_f, bm_f in list(bm_slope.items()):
                if not bm_f.is_valid:
                    # Get original face's bmesh verts for vertex-based matching
                    orig_bm_verts = set(vert_map.get(v) for v in orig_f.verts if v in vert_map)
                    # Find the merged parent face (new face not previously mapped)
                    merged = None
                    for bm_f2 in roof_bm.faces:
                        if bm_f2 not in bm_slope_set and bm_f2 not in face_map_set:
                            # Primary: vertex containment (dissolved face's verts ⊆ merged face's verts)
                            if orig_bm_verts and orig_bm_verts.issubset(bm_f2.verts):
                                merged = bm_f2
                                break
                            # Fallback: normal match
                            if getattr(bm_f2, 'normal', None) is not None:
                                if bm_f2.normal.dot(orig_f.normal) > 0.98:
                                    merged = bm_f2
                                    break
                    if merged is None and valid_bm_faces:
                        # Fallback: use any valid remaining face with matching normal
                        for bm_f2 in valid_bm_faces:
                            if getattr(bm_f2, 'normal', None) is not None:
                                if bm_f2.normal.dot(orig_f.normal) > 0.98:
                                    merged = bm_f2
                                    break
                    if merged is not None:
                        face_map[orig_f] = merged

            # Reclassify roof faces after merging
            Geometry.classify_roof_faces(roof_area)
            Geometry.classify_roof_edges(roof_area)

    def _build_sloped_structure(self, roof_area, vert_map, face_map, face_groups, build):
        for f, ftype in roof_area.face_types.items():
            bm_face = face_map[f]
            if ftype == 'SLOPE':
                face_groups['side'].append(bm_face)
            elif ftype == 'GABLE_WALL':
                face_groups['gable'].append(bm_face)

        all_verts = [v.co for f in roof_area.faces for v in f.verts]
        base_z = min(v.z for v in all_verts)

        self._apply_overhang(roof_area, vert_map)
        # Compute outer_normal from post-overhang vertex positions (bmesh
        # normal cache is stale after vert.co modification).
        outer_normal = self._post_overhang_normal(roof_area.face, face_map).copy()
        self._place_top_edge(roof_area, vert_map, build)
        self._place_bottom_edge(roof_area, vert_map, build, outer_normal, base_z)
        self._place_side_edge(roof_area, vert_map, build, outer_normal)
        self._create_bottom_faces(roof_area, vert_map, build, face_groups)

    def _apply_overhang(self, roof_area, vert_map):
        """Apply overhang to bottom edge vertices, projecting outward."""
        if abs(self.overhang) > 0.001:
            bottom_vert_to_out_dir: dict[BMVert, Vector] = {}
            for e, etype in roof_area.edge_types.items():
                if etype != 'BOTTOM':
                    continue
                if e.verts[0] not in vert_map or e.verts[1] not in vert_map:
                    continue
                if any(roof_area.face_types.get(rf) == 'GABLE_WALL'
                       for rf in e.link_faces if rf in roof_area.face_types):
                    continue
                slope_face = next((rf for rf in e.link_faces
                                   if rf in roof_area.face_types
                                   and roof_area.face_types.get(rf) == 'SLOPE'), None)
                if slope_face is None:
                    continue
                face_xy = Vector((slope_face.normal.x, slope_face.normal.y, 0))
                if face_xy.length < 0.001:
                    continue
                v0, v1 = vert_map[e.verts[0]], vert_map[e.verts[1]]
                edge_dir = (v1.co - v0.co).normalized()
                out_dir = edge_dir.cross(Vector((0, 0, 1)))
                if out_dir.dot(face_xy) < 0:
                    out_dir = -out_dir
                for bmv in (v0, v1):
                    existing = bottom_vert_to_out_dir.get(bmv)
                    if existing is not None:
                        bottom_vert_to_out_dir[bmv] = (existing + out_dir).normalized()
                    else:
                        bottom_vert_to_out_dir[bmv] = out_dir
            for bmv, out_dir in bottom_vert_to_out_dir.items():
                bmv.co += out_dir * self.overhang

    def _place_top_edge(self, roof_area, vert_map, build):
        """Place panels along top (ridge) edges."""
        if self._has_edge(self.top):
            for e, etype in roof_area.edge_types.items():
                if etype != 'TOP':
                    continue
                if e.verts[0] not in vert_map or e.verts[1] not in vert_map:
                    continue
                v1, v2 = vert_map[e.verts[0]], vert_map[e.verts[1]]
                p1, p2 = v1.co.copy(), v2.co.copy()
                direction = (p2 - p1).normalized()
                ridge_normal = Vector((-direction.y, direction.x, 0)).normalized()
                self._place_edge_panels(self.top, p1, p2, ridge_normal, build, roof_area, p1.z)

    def _place_bottom_edge(self, roof_area, vert_map, build, outer_normal, base_z):
        """Place panels along bottom (eave) edges."""
        if self._has_edge(self.bottom):
            for e, etype in roof_area.edge_types.items():
                if etype != 'BOTTOM':
                    continue
                if e.verts[0] not in vert_map or e.verts[1] not in vert_map:
                    continue
                if any(roof_area.face_types.get(rf) == 'GABLE_WALL'
                       for rf in e.link_faces if rf in roof_area.face_types):
                    continue
                v1, v2 = vert_map[e.verts[0]], vert_map[e.verts[1]]
                p1, p2 = v1.co.copy(), v2.co.copy()
                edge_dir = p2 - p1
                if abs(edge_dir.z) < 0.01:
                    bottom_normal = edge_dir.normalized().cross(Vector((0, 0, 1)))
                    if bottom_normal.dot(outer_normal) < 0:
                        bottom_normal = -bottom_normal
                    self._place_edge_panels(self.bottom, p1, p2, bottom_normal, build, roof_area, base_z)

    def _place_side_edge(self, roof_area, vert_map, build, outer_normal):
        """Place panels along side (gable) edges."""
        if self._has_edge(self.side):
            for e, etype in roof_area.edge_types.items():
                if etype != 'SIDE':
                    continue
                if e.verts[0] not in vert_map or e.verts[1] not in vert_map:
                    continue
                v1, v2 = vert_map[e.verts[0]], vert_map[e.verts[1]]
                p1, p2 = v1.co.copy(), v2.co.copy()
                if abs(p1.z - p2.z) < 0.01:
                    continue
                edge_dir = (p2 - p1).normalized()
                ex, ey, ez = edge_dir.x, edge_dir.y, edge_dir.z
                nz = math.sqrt(ex * ex + ey * ey)
                if nz > 0.001:
                    side_normal = Vector((-ex * ez / nz, -ey * ez / nz, nz))
                else:
                    d_xy = Vector((edge_dir.x, edge_dir.y, 0))
                    if d_xy.length > 0.001:
                        d_xy = d_xy.normalized()
                        side_normal = Vector((-d_xy.y, d_xy.x, 0))
                    else:
                        side_normal = Vector((1, 0, 0))
                if side_normal.dot(outer_normal) < 0:
                    side_normal = -side_normal
                mid_z = (p1.z + p2.z) / 2
                self._place_edge_panels(self.side, p1, p2, side_normal, build, roof_area, mid_z, swap_axis=True)

    def _create_bottom_faces(self, roof_area, vert_map, build, face_groups):
        """Create bottom cap faces for the roof structure."""
        bottom_edges = [e for e, etype in roof_area.edge_types.items() if etype == 'BOTTOM']
        if bottom_edges:
            bottom_verts = set()
            bottom_bm_edges = []
            for e in bottom_edges:
                bv0 = vert_map.get(e.verts[0])
                bv1 = vert_map.get(e.verts[1])
                if bv0 and bv1:
                    bottom_verts.add(bv0)
                    bottom_verts.add(bv1)
                    bottom_bm_edges.append((bv0, bv1))
            if len(bottom_verts) >= 3:
                adj = defaultdict(list)
                for v0, v1 in bottom_bm_edges:
                    adj[v0].append(v1)
                    adj[v1].append(v0)
                # Multi-component BFS walk — handles disconnected bottom boundaries
                # that occur with tessellated/curved slope surfaces
                visited = set()
                for start in bottom_verts:
                    if start in visited:
                        continue
                    # Walk a single connected component
                    ordered = []
                    cur = start
                    prev = None
                    while True:
                        if cur in visited:
                            break
                        visited.add(cur)
                        ordered.append(cur)
                        nbrs = [n for n in adj[cur] if n != prev]
                        if not nbrs:
                            break
                        nxt = nbrs[0]
                        if nxt == start:
                            break  # closed loop
                        prev, cur = cur, nxt
                    # Try to close the loop with the last vertex
                    if len(ordered) >= 3:
                        # Try to create a face spanning this component
                        try:
                            bottom_face = build.roof_bm.faces.new(ordered)
                            face_groups['bottom'].append(bottom_face)
                        except (ValueError, TypeError):
                            pass
                    # Continue to next component

    @staticmethod
    def _post_overhang_normal(f, face_map):
        """Compute face normal from post-overhang vertex positions.

        bmesh's face.normal cache is NOT invalidated when vert.co is modified
        directly (no normal_update is called), so we compute the normal
        manually from the copy face's own vertex coordinates, which reflect
        the overhang offset applied by _apply_overhang.
        """
        copy_f = face_map.get(f, f) if face_map else f
        try:
            verts = list(copy_f.verts)
            if len(verts) >= 3:
                e1 = verts[1].co - verts[0].co
                e2 = verts[2].co - verts[0].co
                n = e1.cross(e2)
                if n.length > 1e-6:
                    return n.normalized()
        except (ReferenceError, IndexError):
            pass
        return copy_f.normal

    def _place_surface_panels(self, roof_area, build, vert_map=None, face_map=None):
        if self.courses_stack is None:
            return

        slope_faces = [(f, ftype) for f, ftype in roof_area.face_types.items()
                       if ftype == 'SLOPE']
        if not slope_faces:
            return

        # Level 1: Group slope faces by XY normal direction.
        # Opposing slopes (e.g. gable roof) have normals that cancel out
        # when averaged, so they must be processed separately.
        xy_groups: list[tuple[Vector, list[tuple]]] = []
        for f, _ in slope_faces:
            n = self._post_overhang_normal(f, face_map)
            n_xy = Vector((n.x, n.y, 0))
            if n_xy.length < 0.001:
                continue
            n_xy.normalize()
            found = False
            for group in xy_groups:
                if group[0].dot(n_xy) > 0.5:  # ~60° tolerance
                    group[1].append((f, n))
                    found = True
                    break
            if not found:
                xy_groups.append((n_xy, [(f, n)]))

        # Level 2: Within each XY group, sub-group by 3D normal steepness.
        # Faces in the same XY direction but different slope angle (mansard
        # steep+shallow, or curved arc facets) must form separate segments
        # so each gets its own UV plane.
        SEGMENT_DOT_TOLERANCE = 0.95  # ~18°
        for _, face_list in xy_groups:
            segments: list[tuple[Vector, list]] = []
            for f, n in face_list:
                found = False
                for seg in segments:
                    if seg[0].dot(n) > SEGMENT_DOT_TOLERANCE:
                        seg[1].append((f, 'SLOPE'))
                        found = True
                        break
                if not found:
                    segments.append((n.normalized().copy(), [(f, 'SLOPE')]))

            for _, seg_faces in segments:
                uv_plane = self._compute_slope_uv_plane(seg_faces, vert_map, face_map)
                if uv_plane is None:
                    continue
                course_stack = self._build_course_stack(uv_plane.v_range, roof_area)
                if course_stack is None:
                    continue
                self._instance_courses(course_stack, uv_plane, roof_area, build)

    def _compute_slope_uv_plane(self, slope_faces, vert_map, face_map=None):
        # Compute dominant normal (average of all slope face normals).
        # Use post-overhang normal (computed from copy face verts) so the
        # UV plane reflects the actual slope direction after overhang.
        avg_normal = Vector((0, 0, 0))
        for f, _ in slope_faces:
            avg_normal += self._post_overhang_normal(f, face_map)
        if avg_normal.length < 0.001:
            return None
        avg_normal.normalize()

        up = Vector((0, 0, 1))
        u_dir = avg_normal.cross(up).normalized()
        v_dir = avg_normal.cross(u_dir).normalized()
        # Project ALL slope vertices onto a unified UV plane
        all_v_vals = []
        top_uv_pts = []
        bottom_uv_pts = []
        seen_verts = set()

        for f, _ in slope_faces:
            src_verts = [vert_map.get(v, v) for v in f.verts] if vert_map else list(f.verts)
            for sv in src_verts:
                v_key = id(sv)
                if v_key in seen_verts:
                    continue
                seen_verts.add(v_key)
                uv = (sv.co.dot(u_dir), sv.co.dot(v_dir))
                all_v_vals.append(uv[1])
                if sv.co.z >= max(v.co.z for v in src_verts) - 0.001:
                    top_uv_pts.append(uv)
                if sv.co.z <= min(v.co.z for v in src_verts) + 0.001:
                    bottom_uv_pts.append(uv)

        if not all_v_vals:
            return None
        v_min = min(all_v_vals)
        v_max = max(all_v_vals)
        v_range = v_max - v_min
        if v_range < 0.001:
            return None

        max_height = getattr(self.courses_stack, '_max_height', 0.0)
        if max_height > 0.001:
            v_range = min(v_range, max_height)

        bottom_us = [pt[0] for pt in bottom_uv_pts] if bottom_uv_pts else [pt[0] for pt in top_uv_pts]
        top_us = [pt[0] for pt in top_uv_pts] if top_uv_pts else [pt[0] for pt in bottom_uv_pts]
        u_min_b = min(bottom_us) if bottom_us else 0
        u_max_b = max(bottom_us) if bottom_us else 0
        u_min_t = min(top_us) if top_us else 0
        u_max_t = max(top_us) if top_us else 0

        # Use the representative face for plane offset
        n = avg_normal
        rep_f, _ = slope_faces[0]
        p0 = (vert_map.get(rep_f.verts[0], rep_f.verts[0]) if vert_map else rep_f.verts[0]).co
        d = -n.dot(p0)

        return _SlopeUVPlane(u_dir, v_dir, n, d, v_min, v_range,
                             u_min_b, u_max_b, u_min_t, u_max_t)

    def _build_course_stack(self, v_range, roof_area):
        # Copy first/last courses: multiple slope groups (e.g. L-shape, gable)
        # call this method repeatedly, and fit_scale() mutates Course.height.
        # Without copying, the first group's scaling would corrupt later groups.
        first_courses = [c.copy() for c in getattr(self.courses_stack, '_first_courses', [])]
        fill_fn = getattr(self.courses_stack, '_fill_fn', None)
        last_courses = [c.copy() for c in getattr(self.courses_stack, '_last_courses', [])]
        match_mode = getattr(self.courses_stack, '_match_mode', 'NONE')

        if not first_courses and not fill_fn and not last_courses:
            return None

        def _prep_course(course):
            if course.height < 0.001 and course.fill_fn:
                roof_area.cur_panel_ind = 0
                sample = course.fill_fn(roof_area)
                if sample:
                    course.height = sample.size.y
            return course.stack_size > 0.001

        course_stack: ShapesStack[Course] = ShapesStack(v_range)
        for c in first_courses:
            if _prep_course(c):
                course_stack.append(c, throw_error=False)
            if course_stack.is_full:
                break

        if not course_stack.is_full and fill_fn:
            from .shapes import make_iter_mode
            for _ in range(Limits.FILL_MAX_ITER):
                fill_input = fill_fn(roof_area)
                if not fill_input:
                    break
                fill_courses = list(fill_input._shapes)
                if not fill_courses:
                    break
                added = 0
                for course in make_iter_mode(match_mode, fill_courses):
                    if _prep_course(course):
                        course_stack.append(course, throw_error=False)
                        added += 1
                    if course_stack.is_full:
                        break
                if added == 0 or course_stack.is_full:
                    break

        for c in last_courses:
            if course_stack.is_full:
                break
            if _prep_course(c):
                course_stack.append(course, throw_error=False)

        if not course_stack:
            return None

        if course_stack.is_full:
            course_stack.fit_scale()

        return course_stack

    def _instance_courses(self, course_stack, uv_plane, roof_area, build):
        z_shift = 0.0
        course_ind = 0

        for course in course_stack._shapes:
            roof_area.cur_course_ind = course_ind
            course_ind += 1
            size = course.stack_size
            z_shift += size / 2
            v_pos = uv_plane.v_min + z_shift
            t = z_shift / uv_plane.v_range if uv_plane.v_range > 0.001 else 0
            u_min_cur = uv_plane.u_min_b + (uv_plane.u_min_t - uv_plane.u_min_b) * t
            u_max_cur = uv_plane.u_max_b + (uv_plane.u_max_t - uv_plane.u_max_b) * t
            u_span_cur = u_max_cur - u_min_cur
            if u_span_cur < 0.001:
                z_shift += size / 2
                continue
            pos = u_min_cur * uv_plane.u_dir + v_pos * uv_plane.v_dir - uv_plane.d * uv_plane.n
            course.do_instance(build, pos, uv_plane.u_dir, uv_plane.n, u_span_cur, roof_area)
            z_shift += size / 2


    def _build_mesh_parapet(self, bm, face, face_groups):
        loops = list(face.loops)
        boundary_verts = [loop.vert for loop in loops]
        normal = face.normal.normalized().copy()
        n = len(boundary_verts)
        roof_z = sum(v.co.z for v in boundary_verts) / n
        thick = self.parapet_thickness
        height = self.parapet_height

        top_outer = [bm.verts.new(v.co + normal * height) for v in boundary_verts]

        bmesh.ops.delete(bm, geom=[face], context='FACES_ONLY')

        # D) outer vertical walls → wall
        for i in range(n):
            try:
                f = bm.faces.new((boundary_verts[i], boundary_verts[(i + 1) % n],
                              top_outer[(i + 1) % n], top_outer[i]))
                face_groups['bottom'].append(f)
            except (ValueError, TypeError):
                continue

        center = sum((v.co for v in top_outer), Vector()) / n

        top_inner = []
        for v in top_outer:
            to_center = (center - v.co)
            to_center.z = 0
            if to_center.length > 0.001:
                to_center.normalize()
            top_inner.append(bm.verts.new(v.co + to_center * thick))

        for i in range(n):
            try:
                f = bm.faces.new((top_outer[i], top_outer[(i + 1) % n],
                              top_inner[(i + 1) % n], top_inner[i]))
                face_groups['bottom'].append(f)
            except (ValueError, TypeError):
                continue

        inner_bottom = [bm.verts.new(Vector((v.co.x, v.co.y, roof_z))) for v in top_inner]

        for i in range(n):
            try:
                f = bm.faces.new((top_inner[i], top_inner[(i + 1) % n],
                              inner_bottom[(i + 1) % n], inner_bottom[i]))
                face_groups['bottom'].append(f)
            except (ValueError, TypeError):
                continue

        try:
            fb = bm.faces.new(inner_bottom)
            face_groups['bottom'].append(fb)
        except (ValueError, TypeError):
            pass




class Building:
    def __init__(self, base_bm):
        bm = bmesh.new()
        self.norm_lay = bm.verts.layers.float_vector.new("Normal")
        self.scale_lay = bm.verts.layers.float_vector.new("Scale")
        self.ind_lay = bm.verts.layers.int.new("Wall index")
        self.mirrored_lay = bm.verts.layers.int.new("Is mirrored")
        self.bm: BMesh = bm

        self.roof_bm: BMesh = bmesh.new()
        self.roof_bm.loops.layers.uv.new("UVMap")
        self.roof_materials: dict[int, bpy.types.Material] = {}
        self.roof_uv_scales: dict[int, float] = {}

        self.cur_facade: BaseFacade = None

        self._base_bm: BMesh = base_bm

    def add_roof_material_unique(self, mat):
        new_idx = len(self.roof_materials)
        self.roof_materials[new_idx] = mat
        return new_idx

    @property
    def roof_faces(self) -> list:
        """Return all faces that belong to the roof area.
        
        Vertical faces with 4+ vertices were historically excluded as
        building walls, but gable walls on tessellated slopes can also
        have 4+ vertices.  We include vertical faces that share ≥2
        edges with slope/top faces — gable walls touch the roof on
        multiple edges, while regular walls touch only on their top edge."""
        result = []
        for f in self._base_bm.faces:
            if self._is_bottom_face(f):
                continue
            if self._is_vertical_face(f) and len(f.verts) > 3:
                if not self._is_gable_wall(f):
                    continue  # vertical quad/ngon → building wall, skip
            result.append(f)
        return result

    @staticmethod
    def _is_vertical_face(face):
        return isclose(face.normal.dot(Vector((0, 0, 1))), 0, abs_tol=0.05)

    @staticmethod
    def _is_bottom_face(face):
        return isclose(face.normal.dot(Vector((0, 0, -1))), 1, abs_tol=0.05)

    def _is_gable_wall(self, face):
        """Check if a vertical face is a gable wall (≥2 edges touch slope/top)."""
        if not self._is_vertical_face(face):
            return False
        roof_edge_count = 0
        for e in face.edges:
            for nf in e.link_faces:
                if nf != face and not self._is_vertical_face(nf) and not self._is_bottom_face(nf):
                    roof_edge_count += 1
                    break
        return roof_edge_count >= 2

    @property
    def roof_areas(self) -> list:
        areas, _ = Geometry.group_roof_faces(self.roof_faces)
        return areas

    @property
    def facades(self) -> Iterable[tuple[BaseFacade, CentredMeshGrid]]:
        wall_lay = self._base_bm.faces.layers.int.get("Is wall") or self._base_bm.faces.layers.int.new("Is wall")
        crease_lay = self._base_bm.edges.layers.float.get('crease_edge')
        if crease_lay is None:
            crease_lay = self._base_bm.edges.layers.float.new('crease_edge')
        min_build_v, _ = Geometry.get_bounding_verts([v.co for v in self._base_bm.verts])

        visited = set()
        fac_ind = count()
        for face in self._base_bm.faces:
            if face in visited:
                continue
            is_vertical = isclose(face.normal.dot(Vector((0, 0, 1))), 0, abs_tol=0.1)
            is_valid = (is_vertical and len(face.verts) > 3
                        and not self._is_gable_wall(face)
                        and not isclose(face.calc_area(), 0, abs_tol=0.1))
            if is_valid:

                facade_grid = Geometry.connected_coplanar_faces(face, crease_lay)
                first_cell = next(iter(facade_grid))
                min_facade_v, _ = Geometry.get_bounding_verts([v.co for v in self._base_bm.faces[first_cell.face_indexes[0]].verts])
                facade = BaseFacade(next(fac_ind), facade_grid.size, face.material_index, min_facade_v.z - min_build_v.z)
                left_ind, right_ind = facade_grid.corner_cells()
                left_loop, _ = Geometry.get_bounding_loops(self._base_bm.faces[left_ind])
                facade.left_wall_angle = left_loop.link_loop_prev.edge.calc_face_angle(3.14)
                _, right_loop = Geometry.get_bounding_loops(self._base_bm.faces[right_ind])
                facade.right_wall_angle = right_loop.link_loop_prev.edge.calc_face_angle(3.14)
                self.cur_facade = facade
                yield facade, facade_grid

                for cell in facade_grid:
                    _face = self._base_bm.faces[cell.face_indexes[0]]
                    visited.add(_face)
                    _face[wall_lay] = 1
            else:
                face[wall_lay] = 0

    @staticmethod
    def calc_azimuth(vec: Vector):
        vec = vec.normalized()
        north = Vector((0, 1, 0))
        is_right = vec.cross(north).normalized().z < 0
        return vec @ north + 3 if is_right else 1 - vec @ north


class GridCell:
    """
    >>> gr = CentredMeshGrid()
    >>> gr.add(Vector((0, 0)), Vector((1., 1.)), 0)
    >>> gr.add(Vector((1, 0)), Vector((2., 1.)), 1)
    >>> gr.add(Vector((0, 1)), Vector((1., 2.)), 2)
    >>> gr.add(Vector((1, 1)), Vector((2., 2.)), 3)
    >>> gr.add(Vector((1, 2)), Vector((2., 2.)), 4)
    >>> gr.clean_grid()
    >>> gr
    array([[-1,  4],
           [ 2,  3],
           [ 0,  1]])
    >>> first_cell = next(iter(gr))
    >>> first_cell
    array([[0]])
    >>> first_cell.x_range
    <DistSlice(0.00, 1.00)>
    >>> first_cell.is_right
    False
    >>> first_cell.is_top
    False
    >>> first_cell.face_indexes
    [0]
    >>> joined_cell = first_cell.join_up()
    >>> joined_cell
    array([[0],
           [2]])
    >>> joined_cell.join_up()
    Traceback (most recent call last):
        ...
    RuntimeError: Up row can't be appended
    >>> joined_cell = joined_cell.join_right()
    >>> joined_cell
    array([[0, 1],
           [2, 3]])
    >>> joined_cell.x_range
    <DistSlice(0.00, 3.00)>
    >>> joined_cell.y_range
    <DistSlice(0.00, 3.00)>
    >>> joined_cell.is_top
    False
    >>> joined_cell.is_right
    True
    >>> joined_cell.face_indexes
    [0, 1, 2, 3]
    >>> visited_cells = set(gr)
    >>> visited_cells.update(gr)
    >>> len(visited_cells)
    5
    """
    def __init__(self, grid, row_range: slice, col_range: slice):
        if -1 in grid.cell_data[row_range, col_range]:
            raise TypeError(f"There are empty cells in given range ({grid.cell_data[row_range, col_range]})")

        self._grid: CentredMeshGrid = grid
        self._row_range: slice = row_range
        self._col_range: slice = col_range

    @staticmethod
    def can_create(grid: 'CentredMeshGrid', row_range: slice, col_range: slice) -> bool:
        """Check if a GridCell can be created without empty cells in the range."""
        return -1 not in grid.cell_data[row_range, col_range]

    @property
    def x_range(self) -> DistSlice:
        return DistSlice(self._grid.cum_size_x[self._col_range.start], self._grid.cum_size_x[self._col_range.stop])

    @property
    def y_range(self) -> DistSlice:
        return DistSlice(self._grid.cum_size_y[self._row_range.start], self._grid.cum_size_y[self._row_range.stop])

    @property
    def is_top(self) -> bool:
        is_last_row = len(self._grid.cell_data) == self._row_range.stop
        widest_cell_i = max((i for i in range(self._col_range.start, self._col_range.stop)),
                            key=lambda i: self._grid.size_x[i])
        return is_last_row or self._grid.cell_data[self._row_range.stop, widest_cell_i] == -1

    @property
    def is_right(self) -> bool:
        is_last_column = len(self._grid.cell_data[0]) == self._col_range.stop
        return is_last_column or -1 in self._grid.cell_data[self._row_range, self._col_range.stop]

    @property
    def face_indexes(self) -> list[int]:
        return self._grid.cell_data[self._row_range, self._col_range].flatten().tolist()

    def join_up(self) -> GridCell:
        if not self.is_top:
            new_row_range = slice(self._row_range.start, self._row_range.stop+1)
            if GridCell.can_create(self._grid, new_row_range, self._col_range):
                return GridCell(self._grid, new_row_range, self._col_range)
        raise RuntimeError(f"Up row can't be appended")

    def join_right(self) -> GridCell:
        if not self.is_right:
            new_col_range = slice(self._col_range.start, self._col_range.stop+1)
            if GridCell.can_create(self._grid, self._row_range, new_col_range):
                return GridCell(self._grid, self._row_range, new_col_range)
        raise RuntimeError(f"Right column can't be appended")

    def fit_to_shape(self, floors: ShapesStack[Floor]) -> Optional[GridCell]:

        # join along Y
        joined_cell = None
        floors_in_range = None
        nothing_to_join = False
        last_normal_floor = next(f for f in reversed(floors) if not f.is_ledge)
        for _ in range(1000):
            try:
                if joined_cell is None:
                    joined_cell = self
                else:
                    joined_cell = joined_cell.join_up()
            except RuntimeError:
                nothing_to_join = True

            floors_in_range = floors[joined_cell.y_range]
            # if last cell is too short to fit a floor
            if nothing_to_join and not floors_in_range:
                floors_in_range = joined_cell.pick_floors(floors)
                if not floors_in_range:
                    return None
                break

            # the floor row is too small
            if not nothing_to_join and not floors_in_range:
                continue

            # check if there is unused top rows
            if not nothing_to_join and floors_in_range[-1] == last_normal_floor:
                continue

            break

        # join along X
        nothing_to_join = False
        start_cell = joined_cell
        joined_cell = None
        for _ in range(1000):
            try:
                if joined_cell is None:
                    joined_cell = start_cell
                else:
                    joined_cell = joined_cell.join_right()
            except RuntimeError:
                nothing_to_join = True

            panels = [f.panels_stack[joined_cell.x_range] for f in floors_in_range]
            if nothing_to_join and not all(panels):
                panels = [joined_cell.pick_panels(f) for f in floors_in_range]
                if not all(panels):
                    return None
                break

            # the column is too small
            if not nothing_to_join and not all(panels):
                continue

            # check if there is unused right columns
            if not nothing_to_join and any([ps[-1] == f.panels_stack[-1] for ps, f in zip(panels, floors_in_range)]):
                continue

            break
        return joined_cell

    def pick_floors(self, floors: ShapesStack[Floor]) -> list[Floor]:
        f_in_range = floors[self.y_range]
        if not f_in_range:
            try:
                f_in_range.append(floors[self.y_range.start + self.y_range.length / 2])
            except IndexError:
                pass
        return f_in_range

    def pick_panels(self, floor: Floor) -> list[Panel]:
        panels = floor.panels_stack[self.x_range]
        if not panels:
            try:
                panels.append(floor.panels_stack[self.x_range.start + self.x_range.length / 2])
            except IndexError:
                pass
        return panels

    def __eq__(self, other: GridCell):
        if isinstance(other, GridCell):
            return id(self._grid) == id(other._grid) and self._row_range == other._row_range \
                   and self._col_range == other._col_range
        return NotImplemented

    def __hash__(self):
        return hash((self._grid, self._row_range.start, self._row_range.stop, self._col_range.start, self._col_range.stop))

    def __repr__(self):
        return repr(self._grid.cell_data[self._row_range, self._col_range])


class CentredMeshGrid:
    """      Y
    row 1    ↑  +-----+-----+
             │  │     │     │
    row 0       +-----+-----+
                │     │     │
    row -1      +-----+-----+   --→ X
           col-1   col 0   col 1

    >>> gr = CentredMeshGrid()
    >>> gr.add(Vector((0, 0)), Vector((1., 1.)), 0)
    >>> gr.add(Vector((1, 0)), Vector((2., 1.)), 1)
    >>> gr.add(Vector((0, 1)), Vector((1., 3.)), 2)
    >>> gr.clean_grid()
    >>> gr.cell_data
    array([[ 0,  1],
           [ 2, -1]])
    >>> gr.size_x
    array([1., 2.])
    >>> gr.size_y
    array([1., 3.])
    >>> [fi.face_indexes[0] for fi in gr]
    [0, 1, 2]
    """

    def __init__(self):
        self.cell_data: np.array[int] = np.full((Limits.GRID_SIZE, Limits.GRID_SIZE), -1)
        self.size_x = np.full(Limits.GRID_SIZE, -1.0)
        self.size_y = np.full(Limits.GRID_SIZE, -1.0)

        self._center_row = 50
        self._center_col = 50

        self.cum_size_x = None
        self.cum_size_y = None

    def add(self, cord: Vector, size: Vector, face_ind: int):
        if self.cum_size_x is not None:
            raise RuntimeError("Can't add new items to initialized grid")
        grid_pos = self._to_ind(cord)
        if not (0 <= grid_pos[0] < Limits.GRID_SIZE and 0 <= grid_pos[1] < Limits.GRID_SIZE):
            raise IndexError(f"Building mesh grid exceeds {Limits.GRID_SIZE}x{Limits.GRID_SIZE} cell limit at ({grid_pos[0]}, {grid_pos[1]})")
        self.cell_data[grid_pos] = face_ind
        self.size_x[grid_pos[1]] = size.x
        self.size_y[grid_pos[0]] = size.y

    def clean_grid(self):
        self.size_x = self.size_x[np.any(self.cell_data != -1, 0)]
        self.size_y = self.size_y[np.any(self.cell_data != -1, 1)]
        self.cell_data = self.cell_data[..., np.any(self.cell_data != -1, 0)][np.any(self.cell_data != -1, 1), ...]
        self.cum_size_x = list(accumulate(self.size_x, initial=0))
        self.cum_size_y = list(accumulate(self.size_y, initial=0))

    @property
    def size(self) -> Vector:
        return Vector((np.sum(self.size_x[self.size_x > 0]), np.sum(self.size_y[self.size_y > 0])))

    def corner_cells(self) -> tuple[int, int]:
        left = next(fi[0] for fi in self.cell_data if fi[0] != -1)
        right = next(fi[-1] for fi in self.cell_data if fi[-1] != -1)
        return left, right

    def _to_ind(self, coord: Vector) -> tuple[int, int]:
        return self._center_row + int(coord.y), self._center_col + int(coord.x)

    def __iter__(self) -> Iterator[GridCell]:
        return self._walk_cells()

    def __repr__(self):
        return repr(self.cell_data[::-1])

    def _walk_cells(self):
        for i_row in range(len(self.cell_data)):
            for i_col in range(len(self.cell_data[0])):
                if self.cell_data[i_row, i_col] != -1:
                    yield GridCell(self, slice(i_row, i_row+1), slice(i_col, i_col+1))


class Geometry:
    @staticmethod
    def get_bounding_verts(verts: list[Vector]) -> tuple[Vector, Vector]:  # min, max
        dim = len(verts[0])
        if dim == 3:
            min_v = Vector((min(v.x for v in verts), min(v.y for v in verts), min(v.z for v in verts)))
            max_v = Vector((max(v.x for v in verts), max(v.y for v in verts), max(v.z for v in verts)))
        elif dim == 2:
            min_v = Vector((min(v.x for v in verts), min(v.y for v in verts)))
            max_v = Vector((max(v.x for v in verts), max(v.y for v in verts)))
        else:
            raise TypeError(f"Vectors of size 2 or 3 are expected, size:{dim} is given")
        return min_v, max_v

    @staticmethod
    def get_bounding_center(verts: list[Vector]) -> Vector:
        min_v, max_v = Geometry.get_bounding_verts(verts)
        return (max_v - min_v) * 0.5 + min_v

    @staticmethod
    def left_right_loops(face: BMFace) -> tuple[Optional[BMLoop], Optional[BMLoop]]:
        """
                Z → ↑   left→ o←-------o  Only 4 vertices are expected
        direction   │   loop  │        ↑
                    │         │        │
                    │         ↓        │  right
                    │         o-------→o ←loop
        """
        if len(face.verts) != 4:
            return None, None
        for loop in face.loops:
            loop_dir = (loop.link_loop_next.vert.co - loop.vert.co).normalized()
            z_angle = Vector((0, 0, 1)).dot(loop_dir)
            is_right = isclose(1, z_angle, abs_tol=0.3)  # 45 degrees
            is_left = isclose(-1, z_angle, abs_tol=0.3)
            if is_left or is_right:
                break
        if is_left:
            return loop, loop.link_loop_next.link_loop_next
        elif is_right:
            return loop.link_loop_next.link_loop_next, loop
        return None, None

    @staticmethod
    def get_bounding_loops(face: BMFace) -> tuple[Optional[BMLoop], Optional[BMLoop]]:
        """
                                    right bounding loop
                                            ↓
                Z → ↑         o←------------o  Any number of vertices are expected
        direction   │         │             ↑  but the shape should be close to quad
                    │         ↓             │
                    │         o             o
                    │         │             ↑
                    │         ↓             │
                    │         o-----→o-----→o
                              ↑
                    left bounding loop
        """
        left_l, right_l = None, None
        for loop in face.loops:  # https://developer.blender.org/T92620
            loop_dir = (loop.link_loop_next.vert.co - loop.vert.co).normalized()
            z_angle = Vector((0, 0, 1)).dot(loop_dir)
            is_z_up = isclose(1, z_angle, abs_tol=0.3)  # 45 degrees
            if is_z_up:
                next_loop = loop.link_loop_next
                next_loop_dir = (next_loop.link_loop_next.vert.co - next_loop.vert.co).normalized()
                next_z_angle = Vector((0, 0, 1)).dot(next_loop_dir)
                is_next_z_up = isclose(1, next_z_angle, abs_tol=0.3)
                if not is_next_z_up:
                    right_l = next_loop

            elif is_z_down := isclose(-1, z_angle, abs_tol=0.3):
                next_loop = loop.link_loop_next
                next_loop_dir = (next_loop.link_loop_next.vert.co - next_loop.vert.co).normalized()
                next_z_angle = Vector((0, 0, 1)).dot(next_loop_dir)
                is_next_z_down = isclose(-1, next_z_angle, abs_tol=0.3)
                if not is_next_z_down:
                    left_l = next_loop

            if left_l and right_l:
                break

        return left_l, right_l

    @staticmethod
    def get_bounding_vertices(face: BMFace) -> tuple[Optional[BMVert], Optional[BMVert]]:
        """Works the same as 'get_bounding_loops' but with vertices. Expects the face aligned along Z axis
        Vertices has the same order as loops"""
        left_v, right_v = None, None
        for last_vert, vert, next_vert in zip(
                chain([face.verts[-1]], face.verts[:-1]), face.verts, chain(face.verts[1:]), [face.verts[0]]):
            direction = (vert.co - last_vert.co).normalized()
            z_angle = Vector((0, 0, 1)).dot(direction)
            is_z_up = isclose(1, z_angle, abs_tol=0.3)  # 45 degrees
            if is_z_up:
                next_vert_dir = (next_vert.co - vert.co).normalized()
                next_z_angle = Vector((0, 0, 1)).dot(next_vert_dir)
                is_next_z_up = isclose(1, next_z_angle, abs_tol=0.3)
                if not is_next_z_up:
                    right_v = next_vert

            elif is_z_down := isclose(-1, z_angle, abs_tol=0.3):
                next_vert_dir = (next_vert.co - vert.co).normalized()
                next_z_angle = Vector((0, 0, 1)).dot(next_vert_dir)
                is_next_z_down = isclose(-1, next_z_angle, abs_tol=0.3)
                if not is_next_z_down:
                    left_v = next_vert

            if left_v and right_v:
                break

        return left_v, right_v

    @staticmethod
    def mesh_loop_walk(direction_loop: BMLoop) -> Iterable[BMLoop]:
        prev_loop = direction_loop
        while (opos_loop := prev_loop.link_loop_radial_next) != prev_loop:
            next_direction_loop = opos_loop.link_loop_next.link_loop_next
            if len(next_direction_loop.face.verts) != 4:
                break
            yield next_direction_loop
            prev_loop = next_direction_loop

    @staticmethod
    def connected_coplanar_faces(start_face: BMFace, crease_layer=None, split_by_material=True) -> CentredMeshGrid:
        def is_radial_face_valid(n_loop) -> bool:
            _current_face = n_loop.face
            _next_face = n_loop.link_loop_radial_next.face
            if _next_face == face or _next_face in visited:  # last condition does not protect entirely
                pass
            elif split_by_material and _current_face.material_index != _next_face.material_index:
                pass
            elif crease_layer and n_loop.edge[crease_layer] == 1:
                pass
            elif len(_next_face.edges) != 4:
                pass
            elif isclose(n_loop.edge.calc_face_angle(3.14), 0, abs_tol=0.17):
                return True
            return False

        gr = CentredMeshGrid()
        left_loop, right_loop = Geometry.get_bounding_loops(start_face)
        if len(start_face.verts) != 4:
            xy_size = ((right_loop.vert.co - left_loop.vert.co) * Vector((1, 1, 0))).length
            z_size = (right_loop.vert.co - left_loop.vert.co).z
            gr.add(Vector((0, 0)), Vector((xy_size, z_size)), start_face.index)
            gr.clean_grid()
            return gr
        visited: set[BMFace] = set()
        next_faces: list[tuple[tuple[BMLoop, BMLoop], Vector]] = [((left_loop, right_loop), Vector((0, 0)))]
        while next_faces:
            (left_loop, right_loop), pos = next_faces.pop()
            face = left_loop.face
            if face in visited:
                continue
            face_size = Vector((left_loop.edge.calc_length(), right_loop.link_loop_prev.edge.calc_length()))
            gr.add(pos, face_size, face.index)
            visited.add(face)

            # face below
            if is_radial_face_valid(left_loop):
                left_next = left_loop.link_loop_radial_next.link_loop_next.link_loop_next
                right_next = left_loop.link_loop_radial_next
                next_faces.append(((left_next, right_next), pos + Vector((0, -1))))
            # face right
            if is_radial_face_valid(left_loop.link_loop_next):
                left_next = left_loop.link_loop_next.link_loop_radial_next.link_loop_next
                right_next = left_next.link_loop_next.link_loop_next
                next_faces.append(((left_next, right_next), pos + Vector((1, 0))))
            # face up
            if is_radial_face_valid(right_loop):
                left_next = right_loop.link_loop_radial_next
                right_next = left_next.link_loop_next.link_loop_next
                next_faces.append(((left_next, right_next), pos + Vector((0, 1))))
            # face left
            if is_radial_face_valid(right_loop.link_loop_next):
                left_next = right_loop.link_loop_next.link_loop_radial_next.link_loop_prev
                right_next = left_next.link_loop_next.link_loop_next
                next_faces.append(((left_next, right_next), pos + Vector((-1, 0))))
        gr.clean_grid()
        return gr

    @staticmethod
    def group_roof_faces(roof_faces):
        areas = []
        if not roof_faces:
            return areas, {}
        visited = set()
        face_to_area = {}
        edge_to_faces = defaultdict(list)
        for f in roof_faces:
            for e in f.edges:
                edge_to_faces[e].append(f)
        for start_face in roof_faces:
            if start_face in visited:
                continue
            area = RoofArea(len(areas))
            queue = [start_face]
            while queue:
                f = queue.pop()
                if f in visited:
                    continue
                visited.add(f)
                area.faces.append(f)
                face_to_area[f] = area
                for e in f.edges:
                    for neighbor in edge_to_faces[e]:
                        if neighbor not in visited:
                            queue.append(neighbor)
            areas.append(area)
        return areas, face_to_area

    @staticmethod
    def classify_roof_faces(roof_area):
        roof_type = roof_area.roof_type
        face_types = roof_area.face_types
        face_types.clear()

        for f in roof_area.faces:
            nz = abs(f.normal.z)
            if nz > 0.95:
                face_types[f] = 'FLAT_TOP'
            elif nz < 0.05:
                face_types[f] = 'GABLE_WALL'
            else:
                face_types[f] = 'SLOPE'

        flat_count = sum(1 for t in face_types.values() if t == 'FLAT_TOP')
        slope_count = sum(1 for t in face_types.values() if t == 'SLOPE')
        gable_count = sum(1 for t in face_types.values() if t == 'GABLE_WALL')

        if roof_type == 'FLAT':
            valid = slope_count == 0 and gable_count == 0
        elif roof_type == 'SLOPED':
            valid = slope_count >= 2
        else:
            valid = False

        if not valid:
            print(f"RoofArea[{roof_area.index}]: face classification mismatch for "
                  f"roof_type={roof_type} (flat={flat_count}, slope={slope_count}, gable={gable_count})")

    @staticmethod
    def classify_roof_edges(roof_area):
        edge_types = roof_area.edge_types
        edge_types.clear()

        all_verts = [v for f in roof_area.faces for v in f.verts]
        roof_min_z = min(v.co.z for v in all_verts)
        roof_max_z = max(v.co.z for v in all_verts)

        roof_face_set = set(roof_area.faces)

        for f in roof_area.faces:
            for e in f.edges:
                if e in edge_types:
                    continue
                mid_z = (e.verts[0].co.z + e.verts[1].co.z) / 2
                edge_dir = (e.verts[1].co - e.verts[0].co).normalized()
                is_horizontal = abs(edge_dir.z) < 0.1

                roof_faces_on_edge = [rf for rf in e.link_faces if rf in roof_face_set]
                is_boundary = len(roof_faces_on_edge) == 1

                if is_boundary:
                    if is_horizontal:
                        if mid_z >= roof_max_z - 0.01:
                            edge_types[e] = 'TOP'
                        elif mid_z <= roof_min_z + 0.01:
                            edge_types[e] = 'BOTTOM'
                        else:
                            edge_types[e] = 'SIDE'
                    else:
                        edge_types[e] = 'SIDE'
                elif len(roof_faces_on_edge) == 2:
                    face_types_on_edge = [roof_area.face_types.get(rf) for rf in roof_faces_on_edge]
                    both_slope = all(ft == 'SLOPE' for ft in face_types_on_edge)

                    # Skip segment boundaries: interior edges between SLOPE
                    # faces sharing the same XY normal direction (mansard
                    # break line, curved roof segmentation). These are not
                    # real roof edges and must not get edge panels.
                    if both_slope:
                        n1_xy = Vector((roof_faces_on_edge[0].normal.x, roof_faces_on_edge[0].normal.y, 0))
                        n2_xy = Vector((roof_faces_on_edge[1].normal.x, roof_faces_on_edge[1].normal.y, 0))
                        if n1_xy.length > 0.001 and n2_xy.length > 0.001:
                            n1_xy.normalize()
                            n2_xy.normalize()
                            if n1_xy.dot(n2_xy) > 0.5:  # same XY direction (~60°)
                                continue

                    if is_horizontal:
                        # Interior horizontal edges between slope faces are only
                        # considered ridges (TOP) if at the actual roof peak.
                        # Lower horizontal edges between tessellation faces
                        # are NOT ridges and should be skipped.
                        if both_slope and mid_z < roof_max_z - 0.01:
                            continue
                        edge_types[e] = 'TOP'
                    else:
                        edge_types[e] = 'SIDE'

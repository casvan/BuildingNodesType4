import bpy
import bmesh
from collections import namedtuple, defaultdict
from functools import cmp_to_key
from graphlib import TopologicalSorter
from typing import Optional, Iterable

from bpy.types import NodeTree, Node, NodeSocket
from mathutils import Vector

# Node bl_idname constants to avoid circular imports
NODE_IDS = {
    'panel': 'bn_PanelNode',
    'building_style': 'bn_BuildingStyleNode',
    'floor': 'bn_FloorNode',
    'facade': 'bn_FacadeNode',
    'roof': 'bn_RoofNode',
    'roof_edge': 'bn_RoofEdgeNode',
    'roof_material': 'bn_RoofMaterialNode',
    'roof_course': 'bn_RoofCourseNode',
}


def _bl_sort_str(str1: str, str2: str) -> int:
    """Blender sorts objects names differently compared to the sorted Python function"""
    for c1, c2 in zip(str1, str2):
        if c1 == c2:
            continue
        elif c1 == '.':
            return -1
        elif c2 == '.':
            return 1
        elif c1 < c2:
            return -1
        elif c1 > c2:
            return 1
    if len(str1) > len(str2):
        return 1
    elif len(str1) < len(str2):
        return -1
    else:
        return 0


class BuildingStyleTree(NodeTree):
    bl_idname = 'bn_BuildingStyleTree'
    bl_label = "Building Style Editor"
    bl_icon = 'HOME'
    was_changes = False

    inst_col: bpy.props.PointerProperty(type=bpy.types.Collection, description="Keep all panels to be instanced")
    inst_col_lod: bpy.props.PointerProperty(type=bpy.types.Collection, description="Keep all LOD panel models to be instanced")
    was_changed: bpy.props.BoolProperty(description="If True the tree should be reevaluated")

    def update(self):
        BuildingStyleTree.was_changes = True
        self.was_changed = True
        self['_bn_rev'] = self.get('_bn_rev', 0) + 1
        self.check_reroutes_sockets()

    def check_reroutes_sockets(self):
        if not any(n.bl_idname == 'NodeReroute' for n in self.nodes):
            return
        Req = namedtuple('Req', ['left_s', 'type', 'shape', 'reroute'])
        socket_job: dict[NodeSocket, Req] = dict()
        for node, left_ss in self.walk():
            if node.bl_idname == 'NodeReroute' and left_ss and left_ss[0] is not None:
                left_s, *_ = left_ss
                if left_s in socket_job:
                    s_type = socket_job[left_s].type
                    s_shape = socket_job[left_s].shape
                else:
                    s_type = left_s.bl_idname
                    s_shape = left_s.display_shape
                if s_type != node.inputs[0].bl_idname or s_shape != node.inputs[0].display_shape:
                    socket_job[node.outputs[0]] = Req(left_s, s_type, s_shape, node)
        for props in reversed(socket_job.values()):
            in_s = props.reroute.inputs.new(props.type, props.left_s.name)
            in_s.display_shape = props.shape
            self.links.new(in_s, props.left_s)
            props.reroute.inputs.remove(props.reroute.inputs[0])
            out_s = props.reroute.outputs.new(props.type, props.left_s.name)
            out_s.display_shape = props.shape
            for right_s in (l.to_socket for l in props.reroute.outputs[0].links):
                self.links.new(right_s, out_s)
            props.reroute.outputs.remove(props.reroute.outputs[0])

    def apply(self, obj):
        from .properties import ObjectProperties
        obj_props: ObjectProperties = obj.building_props
        # Guard against depsgraph re-trigger: our own mesh writes should
        # not cause the depsgraph handler to queue another rebuild
        obj['_bn_applying'] = True
        try:
            gn_tree = obj_props.get_gn_tree()
            if obj_props.points is None or obj_props.points['owner_name'] != obj.name:
                obj_props.points = bpy.data.objects.new('Points', bpy.data.meshes.new('Points'))
                obj_props.points['owner_name'] = obj.name
            if obj_props.roof_geom is None or obj_props.roof_geom['owner_name'] != obj.name:
                obj_props.roof_geom = bpy.data.objects.new('Roof', bpy.data.meshes.new('Roof'))
                obj_props.roof_geom['owner_name'] = obj.name
            if obj.mode == 'EDIT':
                bm = bmesh.from_edit_mesh(obj.data)
            else:
                # Always read the original mesh (for writing wall attributes back)
                bm = bmesh.new()
                bm.from_mesh(obj.data)
            bm.faces.ensure_lookup_table()

            # If upstream modifiers exist (before Hostage tree), evaluate them
            # to get the actual wall positions for building generation.
            gn_mod = obj_props.get_modifier()
            eval_bm = None
            if gn_mod and len(obj.modifiers) > 1 and obj.mode != 'EDIT':
                was_enabled = gn_mod.show_viewport
                gn_mod.show_viewport = False
                try:
                    depsgraph = bpy.context.evaluated_depsgraph_get()
                    depsgraph.update()
                    eval_obj = obj.evaluated_get(depsgraph)
                    tmp_mesh = eval_obj.to_mesh()
                    eval_bm = bmesh.new()
                    eval_bm.from_mesh(tmp_mesh)
                    eval_bm.faces.ensure_lookup_table()
                    eval_obj.to_mesh_clear()
                finally:
                    gn_mod.show_viewport = was_enabled

            # Use evaluated mesh for building generation if available
            build_bm = eval_bm if eval_bm else bm
            
            points_bm = None
            roof_bm = None
            roof_mats = {}
            roof_uv_scales = {}
            res = self.get_points(build_bm)

            # Copy wall attributes from evaluated mesh back to original mesh
            # (Hostage tree reads "Is wall" from the base mesh data)
            if eval_bm is not None:
                eval_wall_lay = eval_bm.faces.layers.int.get("Is wall")
                if eval_wall_lay is not None:
                    wall_lay = bm.faces.layers.int.get("Is wall") or bm.faces.layers.int.new("Is wall")
                    if len(eval_bm.faces) == len(bm.faces):
                        for orig_face, eval_face in zip(bm.faces, eval_bm.faces):
                            orig_face[wall_lay] = eval_face[eval_wall_lay]
                    else:
                        # Topology changed by upstream modifier: can't map 1:1
                        # Fall back to marking all original faces as walls
                        for face in bm.faces:
                            face[wall_lay] = 1
                eval_bm.free()
                eval_bm = None

            if res:
                if len(res) >= 4:
                    points_bm, roof_bm, roof_mats, roof_uv_scales = res
                elif len(res) == 3:
                    points_bm, roof_bm, roof_mats = res
                else:
                    points_bm, roof_bm = res
                
            if points_bm:
                points_bm.to_mesh(obj_props.points.data)
                points_bm.free()
                points_bm = None
            if roof_bm:
                roof_bm.to_mesh(obj_props.roof_geom.data)
                roof_bm.free()
                roof_bm = None
                if roof_mats:
                    mesh = obj_props.roof_geom.data
                    for idx in sorted(roof_mats):
                        while len(mesh.materials) <= idx:
                            mesh.materials.append(None)
                        mesh.materials[idx] = roof_mats[idx]
                self._compute_roof_uvs(obj_props.roof_geom.data, roof_uv_scales)
                
            if obj.mode != 'EDIT':
                bm.to_mesh(obj.data)
                bm.free()
                bm = None
            gn_tree.set_points(obj_props.points)
            gn_tree.set_roof(obj_props.roof_geom)
            gn_tree.set_instances(self.inst_col)
            gn_tree.set_lod_instances(self.inst_col_lod if self.inst_col_lod else self.inst_col)
            gn_tree.set_use_lod(obj_props.use_lod)
            # Mark that we just applied: depsgraph events from our own writes
            # should be consumed and not re-trigger a rebuild
            obj['_bn_just_applied'] = True
            # Record the applied revision & mode so redundant applies
            # (mode switches, repeated depsgraph events) can be skipped
            obj['_bn_applied_rev'] = self.get('_bn_rev', 0)
            obj['_bn_applied_mode'] = obj.mode
        finally:
            if '_bn_applying' in obj:
                del obj['_bn_applying']
            # Ensure all bmesh objects are freed on exception paths
            # bm from from_edit_mesh (EDIT mode) must not be freed
            for _bm_name in ('eval_bm', 'points_bm', 'roof_bm'):
                _bm = locals().get(_bm_name)
                if _bm is not None and hasattr(_bm, 'free'):
                    try:
                        _bm.free()
                    except (ValueError, ReferenceError):
                        pass
            if obj.mode != 'EDIT':
                _bm = locals().get('bm')
                if _bm is not None and hasattr(_bm, 'free'):
                    try:
                        _bm.free()
                    except (ValueError, ReferenceError):
                        pass

    @staticmethod
    def _compute_roof_uvs(mesh, uv_scales=None):
        if not mesh.polygons:
            return
        uv_layer = mesh.uv_layers.active
        if not uv_layer:
            return
        from mathutils import Vector as V
        up = V((0, 0, 1))
        x_axis = V((1, 0, 0))
        y_axis = V((0, 1, 0))
        for p in mesh.polygons:
            uv_scale = uv_scales.get(p.material_index, 1.0) if uv_scales else 1.0
            inv_scale = 1.0 / uv_scale if uv_scale > 0.0001 else 1.0
            n = p.normal
            if abs(n.z) > 0.99:
                u_dir, v_dir = x_axis, y_axis
            else:
                u_dir = n.cross(up).normalized()
                v_dir = n.cross(u_dir).normalized()
            origin = p.center
            for li in p.loop_indices:
                v = mesh.vertices[mesh.loops[li].vertex_index].co
                pv = v - origin
                uv_layer.data[li].uv = (pv.dot(u_dir) * inv_scale, pv.dot(v_dir) * inv_scale)

    def get_points(self, base_bm):
        self.store_instances()
        sock_data = dict()
        for node, prev_socks in self.walk():
            in_data = dict()
            for from_sock, to_sock in zip(prev_socks, node.inputs):
                if from_sock is not None:
                    in_data[to_sock.py_identifier] = sock_data[from_sock]
                elif hasattr(to_sock, 'value'):
                    def sock_value(build, *, _value=to_sock.value):
                        return _value
                    in_data[to_sock.py_identifier] = sock_value
                else:
                    in_data[to_sock.py_identifier] = None

            if node.bl_idname == 'NodeReroute':
                res = in_data[node.inputs[0].identifier.replace('.', '')]
                sock_data[node.outputs[0]] = res
                continue

            is_last_node = node.bl_idname == NODE_IDS['building_style']
            if is_last_node:
                props = base_bm
            elif node.props_template:
                props = node.props_template
            elif hasattr(node, 'Props'):
                props = node.Props(*[getattr(node, n) for n in node.Props._fields])
            else:
                props = None

            if node.input_template:
                mapping = node.gen_input_mapping()
                input_data = mapping(*[in_data[key] for key in mapping._fields])
            else:
                input_data = (Inp := node.gen_input_mapping()) and Inp(*in_data.values())

            res = node.execute(input_data, props)

            if is_last_node:
                return res
            if not isinstance(res, tuple):
                res = (res, )
            for i, data in enumerate(res):
                if hasattr(node, 'Outputs'):
                    out_sock = node.get_socket(node.Outputs._fields[i], is_input=False)
                else:
                    out_sock = node.outputs[i]
                sock_data[out_sock] = data

    def _isolate_collection(self, attr_name):
        col = getattr(self, attr_name)
        if col is not None:
            for other_tree in bpy.data.node_groups:
                if other_tree != self and other_tree.bl_idname == BuildingStyleTree.bl_idname:
                    if getattr(other_tree, attr_name, None) == col:
                        setattr(self, attr_name, None)
                        return None
        return col

    def store_instances(self) -> bpy.types.Collection:
        self.inst_col = self._isolate_collection('inst_col')
        if self.inst_col is None:
            self.inst_col = bpy.data.collections.new("Panel instances - DON'T USE")

        for obj in list(self.inst_col.all_objects):
            if obj is not None:
                try:
                    self.inst_col.objects.unlink(obj)
                except RuntimeError:
                    pass

        # Single pass: collect panel nodes, link objects, detect LOD usage
        panel_nodes = []
        has_lod = False
        for node in self.nodes:
            if node.bl_idname == NODE_IDS['panel']:
                panel_nodes.append(node)
                sock = node.get_socket('object', is_input=True)
                if sock.value is not None:
                    try:
                        self.inst_col.objects.link(sock.value)
                    except RuntimeError:
                        pass
                lod_sock = node.get_socket('lod_model', is_input=True)
                if lod_sock.value is not None:
                    has_lod = True

        # Assign panel indices based on Blender-sorted order
        sorted_objs = sorted(self.inst_col.objects, key=lambda o: cmp_to_key(_bl_sort_str)(o.name))
        obj_index = {obj: i for i, obj in enumerate(sorted_objs)}
        for node in panel_nodes:
            panel_obj = node.inputs[0].value
            if panel_obj and panel_obj in obj_index:
                node.panel_index = obj_index[panel_obj]

        self.inst_col_lod = self._isolate_collection('inst_col_lod')
        if has_lod:
            if self.inst_col_lod is None:
                self.inst_col_lod = bpy.data.collections.new("Panel instances LOD - DON'T USE")
            for obj in list(self.inst_col_lod.all_objects):
                if obj is not None:
                    try:
                        self.inst_col_lod.objects.unlink(obj)
                    except RuntimeError:
                        pass

            lod_map = {}
            for node in panel_nodes:
                lod_sock = node.get_socket('lod_model', is_input=True)
                if lod_sock.value is not None:
                    lod_map[node.panel_index] = lod_sock.value

            for obj in sorted_objs:
                idx = obj_index[obj]
                target = lod_map.get(idx, obj)
                try:
                    self.inst_col_lod.objects.link(target)
                except RuntimeError:
                    pass
        else:
            self.inst_col_lod = None

        return self.inst_col

    def walk(self) -> Iterable[tuple[Node, list[Optional[NodeSocket]]]]:
        node_graph = defaultdict(set)
        prev_sock = dict()
        for link in (l for l in self.links if not l.is_muted):
            node_graph[link.to_node].add(link.from_node)
            prev_sock[link.to_socket] = link.from_socket
        for node in TopologicalSorter(node_graph).static_order():
            yield node, [prev_sock[s] if s in prev_sock else None for s in node.inputs]

    def walk_back(self, from_node: Node) -> Iterable[Node]:
        nodes = {l.to_socket: l.from_node for l in self.links}
        prev_nodes = [from_node]
        visited = set()
        while prev_nodes:
            if (node := prev_nodes.pop()) in visited:
                continue
            yield node
            visited.add(node)
            prev_nodes.extend(prev_node for s in list(node.inputs)[::-1] if (prev_node := nodes.get(s)) is not None)

    def update_sockets(self):
        for node in (n for n in self.nodes if n.bl_idname not in {'NodeReroute', 'NodeFrame', 'NodeUndefined'}):
            if node.input_template:
                socks = {s.identifier: s for s in node.inputs}
                if node.repeat_last_socket:
                    sock_keys = node.input_template._fields[:-1]
                    sock_templates = node.input_template[:-1]
                else:
                    sock_keys = node.input_template._fields
                    sock_templates = node.input_template
                for pos, (key, template) in enumerate(zip(sock_keys, sock_templates)):
                    if key not in socks:
                        template.init(node, is_input=True, identifier=key)
                        node.inputs.move(len(node.inputs) - 1, pos)
                for key, sock in socks.items():
                    if sock.bl_idname == 'NodeSocketUndefined':
                        node.inputs.remove(sock)
                        continue
                    is_deprecated = not hasattr(node.input_template, key)
                    if is_deprecated and node.repeat_last_socket:
                        if sock.bl_idname == node.input_template[-1].type.bl_idname:
                            if sock.bl_idname == node.inputs[-1].bl_idname:
                                is_deprecated = False
                    sock.is_deprecated = is_deprecated
                    if is_deprecated:
                        sock.enabled = True
            if node.output_template:
                socks = {s.identifier: s for s in node.outputs}
                for pos, (key, template) in enumerate(zip(node.output_template._fields, node.output_template)):
                    if key not in socks:
                        template.init(node, is_input=False, identifier=key)
                        node.outputs.move(len(node.outputs) - 1, pos)
                for key, sock in socks.items():
                    sock.is_deprecated = not hasattr(node.output_template, key)

    def show_in_areas(self, is_to_show):
        target = self if is_to_show else None
        for area in bpy.context.screen.areas:
            if area.ui_type == BuildingStyleTree.bl_idname:
                if area.spaces[0].node_tree is not target:
                    area.spaces[0].node_tree = target

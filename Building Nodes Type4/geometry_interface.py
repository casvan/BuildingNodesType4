import bpy


class GeometryTreeInterface:
    VERSION = "0.14"
    VERSION_KEY = 'bn_version'

    def __init__(self, mod):
        self._mod = mod

        # bad tree
        if self.VERSION_KEY not in mod.node_group:
            if len(mod.node_group.nodes) > 2:
                raise ValueError(f'Given tree={mod.node_group} was created by user - changes are forbidden')
            else:
                self._arrange_tree(mod.node_group, mod.id_data)
                mod.node_group[self.VERSION_KEY] = self.VERSION
                self.update_modifier_interface()

        # old version
        elif mod.node_group[self.VERSION_KEY] != self.VERSION:
            self._arrange_tree(mod.node_group, mod.id_data)
            mod.node_group[self.VERSION_KEY] = self.VERSION
            self.update_modifier_interface()

    def _set_input_value(self, socket_name: str, value):
        """Set a modifier input value.

        Blender 5.x: NodesModifier no longer supports ID properties; inputs are
        exposed via mod.properties.inputs.<identifier>.value. Blender 4.x and
        older keep the ID-property API mod[identifier] = value.
        """
        identifier = self._tree_inputs(self._mod.node_group)[socket_name].identifier
        props = getattr(self._mod, 'properties', None)
        if props is not None:
            inp = getattr(props.inputs, identifier, None)
            if inp is None:
                raise ValueError(f'Modifier input "{socket_name}" ({identifier}) not found')
            inp.value = value
        else:
            self._mod[identifier] = value

    def set_points(self, obj: bpy.types.Object):
        self._set_input_value('Object', obj)

    def set_roof(self, obj: bpy.types.Object):
        self._set_input_value('Roof', obj)

    def set_instances(self, col: bpy.types.Collection):
        self._set_input_value('Collection', col)

    def set_lod_instances(self, col: bpy.types.Collection):
        if col:
            self._set_input_value('LOD Collection', col)

    def set_use_lod(self, use_lod: bool):
        self._set_input_value('Use LOD', use_lod)

    def set_realize_instances(self, realize: bool):
        self._set_input_value('Realize Instances', realize)

    @classmethod
    def is_hostage_tree(cls, tree) -> bool:
        return cls.VERSION_KEY in tree

    @classmethod
    def _arrange_tree(cls, tree, obj):
        tree.nodes.clear()

        # add nodes
        out_n = tree.nodes.new('NodeGroupOutput')
        in_n = tree.nodes.new('NodeGroupInput')
        del_n = tree.nodes.new('GeometryNodeDeleteGeometry')
        join_n = tree.nodes.new('GeometryNodeJoinGeometry')
        obj_n = tree.nodes.new('GeometryNodeObjectInfo')
        roof_obj_n = tree.nodes.new('GeometryNodeObjectInfo')
        inst_n = tree.nodes.new('GeometryNodeInstanceOnPoints')
        col_n = tree.nodes.new('GeometryNodeCollectionInfo')
        math_n = tree.nodes.new('ShaderNodeVectorMath')
        scale_n = tree.nodes.new('ShaderNodeVectorMath')
        rotate_n1 = tree.nodes.new('FunctionNodeAlignRotationToVector')
        rotate_n2 = tree.nodes.new('FunctionNodeAlignRotationToVector')
        
        # New nodes for realize instances
        realize_n = tree.nodes.new('GeometryNodeRealizeInstances')
        flip_faces_n = tree.nodes.new('GeometryNodeFlipFaces')
        merge_n = tree.nodes.new('GeometryNodeMergeByDistance')
        named_attr_n = tree.nodes.new('GeometryNodeInputNamedAttribute')
        switch_n = tree.nodes.new('GeometryNodeSwitch')
        switch_n.input_type = 'GEOMETRY'

        # New nodes for LOD switch
        lod_col_n = tree.nodes.new('GeometryNodeCollectionInfo')
        lod_switch_n = tree.nodes.new('GeometryNodeSwitch')
        lod_switch_n.input_type = 'GEOMETRY'

        # add tress sockets - since Blender 3.5 it should be done manually
        cls._new_tree_socket(tree, 'NodeSocketGeometry', 'Geometry', in_out='INPUT')
        cls._new_tree_socket(tree, 'NodeSocketVector', 'Vector', in_out='INPUT', default_attribute_name="Normal")
        cls._new_tree_socket(tree, 'NodeSocketVector', 'Scale', in_out='INPUT', default_attribute_name="Scale")
        cls._new_tree_socket(tree, 'NodeSocketBool', 'Selection', in_out='INPUT', default_attribute_name="Is wall")
        cls._new_tree_socket(tree, 'NodeSocketInt', 'Instance Index', in_out='INPUT', default_attribute_name="Wall index")
        cls._new_tree_socket(tree, 'NodeSocketObject', 'Object', in_out='INPUT')
        cls._new_tree_socket(tree, 'NodeSocketCollection', 'Collection', in_out='INPUT')
        cls._new_tree_socket(tree, 'NodeSocketObject', 'Roof', in_out='INPUT')
        
        # New socket for Realize Instances switch
        sock_realize = cls._new_tree_socket(tree, 'NodeSocketBool', 'Realize Instances', in_out='INPUT')
        if hasattr(sock_realize, 'default_value'):
            sock_realize.default_value = True

        # New sockets for LOD switch
        sock_use_lod = cls._new_tree_socket(tree, 'NodeSocketBool', 'Use LOD', in_out='INPUT')
        if hasattr(sock_use_lod, 'default_value'):
            sock_use_lod.default_value = False
        cls._new_tree_socket(tree, 'NodeSocketCollection', 'LOD Collection', in_out='INPUT')

        cls._new_tree_socket(tree, 'NodeSocketGeometry', 'Geometry', in_out='OUTPUT')

        # add links
        tree.links.new(join_n.inputs[0], del_n.outputs[0])
        tree.links.new(del_n.inputs[0], in_n.outputs[0])
        tree.links.new(inst_n.inputs[0], obj_n.outputs['Geometry'])
        tree.links.new(lod_switch_n.inputs['False'], col_n.outputs[0])
        tree.links.new(lod_switch_n.inputs['True'], lod_col_n.outputs[0])
        tree.links.new(inst_n.inputs['Instance'], lod_switch_n.outputs[0])
        tree.links.new(inst_n.inputs['Rotation'], rotate_n2.outputs[0])
        tree.links.new(rotate_n2.inputs['Vector'], scale_n.outputs[0])
        tree.links.new(scale_n.inputs[0], in_n.outputs[1])
        tree.links.new(math_n.inputs[0], in_n.outputs[1])
        tree.links.new(rotate_n1.inputs['Vector'], math_n.outputs[0])
        tree.links.new(rotate_n2.inputs['Rotation'], rotate_n1.outputs[0])
        tree.links.new(inst_n.inputs['Scale'], in_n.outputs[2])
        tree.links.new(del_n.inputs['Selection'], in_n.outputs[3])
        tree.links.new(inst_n.inputs['Instance Index'], in_n.outputs['Instance Index'])
        tree.links.new(obj_n.inputs[0], in_n.outputs['Object'])
        tree.links.new(col_n.inputs[0], in_n.outputs['Collection'])
        tree.links.new(lod_col_n.inputs[0], in_n.outputs['LOD Collection'])
        tree.links.new(lod_switch_n.inputs['Switch'], in_n.outputs['Use LOD'])
        tree.links.new(roof_obj_n.inputs[0], in_n.outputs['Roof'])
        tree.links.new(join_n.inputs[0], inst_n.outputs[0])
        tree.links.new(join_n.inputs[0], roof_obj_n.outputs['Geometry'])
        
        # New links for Realize Instances logic
        tree.links.new(realize_n.inputs[0], join_n.outputs[0])
        tree.links.new(switch_n.inputs['False'], join_n.outputs[0])
        tree.links.new(flip_faces_n.inputs['Mesh'], realize_n.outputs[0])
        tree.links.new(merge_n.inputs['Geometry'], flip_faces_n.outputs['Mesh'])
        tree.links.new(switch_n.inputs['True'], merge_n.outputs['Geometry'])
        tree.links.new(flip_faces_n.inputs['Selection'], named_attr_n.outputs['Attribute'])
        tree.links.new(switch_n.inputs['Switch'], in_n.outputs['Realize Instances'])
        tree.links.new(out_n.inputs[0], switch_n.outputs[0])

        # set node properties
        if 'Pick Instance' in inst_n.inputs:
            inst_n.inputs['Pick Instance'].default_value = True
        math_n.operation = 'CROSS_PRODUCT'
        math_n.inputs[1].default_value = (0, 0, -1)
        scale_n.operation = 'SCALE'
        scale_n.inputs[3].default_value = 1
        if hasattr(rotate_n1, 'pivot_axis'):
            rotate_n1.pivot_axis = 'Z'
        if hasattr(rotate_n1, 'axis'):
            rotate_n1.axis = 'X'  # For Blender 4.1+
        if hasattr(rotate_n2, 'axis'):
            rotate_n2.axis = 'Z'
        if hasattr(rotate_n2, 'pivot_axis'):
            rotate_n2.pivot_axis = 'X'
        if 'Separate Children' in col_n.inputs:
            col_n.inputs['Separate Children'].default_value = True
        if 'Reset Children' in col_n.inputs:
            col_n.inputs['Reset Children'].default_value = True
        if 'Separate Children' in lod_col_n.inputs:
            lod_col_n.inputs['Separate Children'].default_value = True
        if 'Reset Children' in lod_col_n.inputs:
            lod_col_n.inputs['Reset Children'].default_value = True
        if hasattr(del_n, 'domain'):
            del_n.domain = 'FACE'
        else:
            del_n.inputs['Domain'].default_value = 'FACE'
        
        if hasattr(del_n, 'mode'):
            del_n.mode = 'ONLY_FACE'
        else:
            del_n.inputs['Mode'].default_value = 'ONLY_FACE'

        # Named Attribute node for Is mirrored
        if hasattr(named_attr_n, 'data_type'):
            named_attr_n.data_type = 'BOOLEAN'
        named_attr_n.inputs['Name'].default_value = "Is mirrored"

        # Merge by Distance after flip faces
        merge_n.inputs['Distance'].default_value = 0.01

        # arrange nodes visually
        in_n.location = (-800, 0)
        obj_n.location = (-600, 150)
        col_n.location = (-600, 0)
        lod_col_n.location = (-600, -100)
        lod_switch_n.location = (-400, 0)
        math_n.location = (-600, -200)
        scale_n.location = (-600, -400)
        del_n.location = (-400, 300)
        rotate_n1.location = (-400, -200)
        rotate_n2.location = (-200, -200)
        inst_n.location = (0, 0)
        join_n.location = (200, 100)
        realize_n.location = (400, 200)
        flip_faces_n.location = (550, 200)
        merge_n.location = (650, 200)
        named_attr_n.location = (550, 50)
        switch_n.location = (750, 150)
        out_n.location = (900, 100)

    def update_modifier_interface(self):
        inputs = self._tree_inputs(self._mod.node_group)
        
        attr_map = {
            'Vector': "Normal",
            'Scale': "Scale",
            'Selection': "Is wall",
            'Instance Index': "Wall index"
        }
        
        props = getattr(self._mod, 'properties', None)

        for name, attr_name in attr_map.items():
            if name in inputs:
                item = inputs[name]
                identifier = item.identifier if hasattr(item, 'identifier') else name

                try:
                    if props is not None:
                        # Blender 5.x: real RNA input with type/attribute_name
                        inp = getattr(props.inputs, identifier, None)
                        if inp is not None:
                            inp.type = 'ATTRIBUTE'
                            inp.attribute_name = attr_name
                    else:
                        # Blender 4.x: ID-property API
                        self._mod[f"{identifier}_use_attribute"] = True
                        self._mod[f"{identifier}_attribute_name"] = attr_name
                except (TypeError, AttributeError):
                    pass

        hidden_names = {
            'Geometry', 'Vector', 'Scale', 'Selection',
            'Instance Index', 'Object', 'Collection', 'Roof',
            'LOD Collection'
        }
        for name, item in inputs.items():
            if hasattr(item, 'hide_in_modifier'):
                item.hide_in_modifier = name in hidden_names

    @staticmethod
    def _new_tree_socket(tree, bl_idname, name, in_out='INPUT', default_attribute_name=None):
        sock = tree.interface.new_socket(name, in_out=in_out, socket_type=bl_idname)
        if default_attribute_name:
            sock.default_attribute_name = default_attribute_name
        return sock

    @staticmethod
    def _tree_inputs(tree):
        return tree.interface.items_tree

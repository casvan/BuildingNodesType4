"""
Building Nodes Type4 - Procedural Building Modeling Tool for Blender.
Copyright (C) 2021 Soluyanov Sergey
Copyright (C) 2026 Azen

License: GPLv3
"""
import sys
import traceback
from cProfile import Profile
from functools import wraps
from pathlib import Path
from pstats import Stats
from typing import Literal

import bpy
from bpy.app.handlers import persistent

# ============================================================
# Plugin Metadata
# ============================================================
bl_info = {
    "name": "Building Nodes Type4",
    "author": "Original author:Soluyanov Sergey,modified by Azen",
    "version": (4, 0, 0),
    "blender": (5, 0, 0),
    "location": "Property panel -> Building nodes panel and Building style tree editor",
    "description": "Tool for procedural building modeling",
    "warning": "",
    "category": "Object",
}

FACE_STYLE_LAYER_NAME = "BnStyleName"  # should be unchanged between versions


# ============================================================
# Utility Functions
# ============================================================
def profile(fun=None, *, sort: Literal['time', 'cumulative'] = 'time', length=10, file: Path = None):
    if fun is None:
        return lambda f: profile(f, sort=sort, length=length, file=file)

    @wraps(fun)
    def inner(*args, **kwargs):
        with Profile() as pr:
            res = fun(*args, **kwargs)
            if file is not None:
                print(f"Save into file: {file}")
                pr.dump_stats(file)
            else:
                Stats(pr).strip_dirs().sort_stats(sort).print_stats(length)
        return res
    return inner


# ============================================================
# Import all modules (order matters for registration)
# ============================================================
from . import exceptions
from . import constants
from . import categories
from . import nodeitems
from . import sockets
from . import settings
from . import base_node
from . import shapes
from . import building
from . import nodes
from . import panels
from . import operators
from . import tree
from . import geometry_interface
from . import properties
from . import export_utils

# Re-export commonly used symbols for backward compatibility
from .nodeitems import nodeitems_utils
from .categories import Categories
from .sockets import (
    BaseSocket, FacadeSocket, RoofSocket, RoofMaterialSocket, RoofEdgeSocket,
    RoofCourseSocket, FloorSocket, PanelSocket, FloatSocket, ObjectSocket,
    MaterialSocket, IntSocket, StringSocket, BoolSocket, VectorSocket,
    EnumSocket, InputSocket, SocketTemplate
)
from .exceptions import SizeError
from .settings import DefaultNodeSettings, NodeSettingsOperator

# ============================================================
# Build class registry for registration/unregistration
# ============================================================
_blender_bases = (bpy.types.NodeTree, bpy.types.NodeSocket, bpy.types.Node,
                  bpy.types.Panel, bpy.types.Operator, bpy.types.PropertyGroup,
                  bpy.types.Menu)

_classes = {}
for _mod in [
    categories, exceptions, nodeitems, sockets, settings,
    base_node, shapes, building, nodes, panels, operators,
    tree, geometry_interface, properties, export_utils
]:
    for _name in dir(_mod):
        _member = getattr(_mod, _name)
        if isinstance(_member, type) and getattr(_member, '__module__', None) == _mod.__name__:
            if any(issubclass(_member, base) for base in _blender_bases):
                _classes[_member] = None

# ============================================================
# Handler Functions
# ============================================================
_last_modes = {}  # obj.name -> mode, used to detect mode-switch events
_timer_tick = 0   # timer tick counter for rate-limiting the fallback check


@persistent
def update_active_object(scene, depsgraph=None):
    obj = bpy.context.object

    # Detect active-object mode switch: entering/exiting EDIT mode fires
    # depsgraph events with is_updated_geometry=True even though nothing
    # changed — those must not mark trees as changed (would cause a
    # full rebuild on every Tab press)
    mode_switched = False
    if obj is not None:
        mode_switched = _last_modes.get(obj.name) != obj.mode
        _last_modes[obj.name] = obj.mode

    # When upstream modifiers change the mesh geometry, mark the building
    # style tree as needing rebuild so the timer picks it up automatically
    if depsgraph is not None and hasattr(depsgraph, 'updates'):
        geo_ids = set()
        for update in depsgraph.updates:
            if update.is_updated_geometry:
                uid = update.id
                if isinstance(uid, bpy.types.Object):
                    if uid.type == 'MESH':
                        geo_ids.add(uid.name)
                elif isinstance(uid, bpy.types.Mesh):
                    geo_ids.add(uid.name)
        if mode_switched and obj is not None:
            # Drop the fake geometry updates produced by the mode switch itself
            geo_ids -= {obj.name, obj.data.name if obj.type == 'MESH' else ''}
        if geo_ids:
            # If any object has _bn_just_applied, this depsgraph event is
            # from our own apply() mesh writes — skip marking to avoid
            # ping-pong between multiple building style objects
            from .tree import BuildingStyleTree
            consume_guard = False
            affected_trees = set()
            for scene_obj in bpy.context.scene.objects:
                if '_bn_just_applied' in scene_obj:
                    del scene_obj['_bn_just_applied']
                    consume_guard = True
                if scene_obj.type == 'MESH':
                    props = scene_obj.building_props
                    if props and props.building_style:
                        affected_trees.add(props.building_style)
            if affected_trees and not consume_guard:
                for tree in affected_trees:
                    tree['_bn_rev'] = tree.get('_bn_rev', 0) + 1
                    tree.was_changed = True
                BuildingStyleTree.was_changes = True

    # change active object event, update tree property of Building tree editors
    try:
        if (prev_obj := scene['active_obj']) != obj:
            scene['active_obj'] = obj
            if obj and (cur_tree := obj.building_props.building_style):
                cur_tree.show_in_areas(True)
            elif prev_obj and (prev_tree := prev_obj.building_props.building_style):
                prev_tree.show_in_areas(False)
    except KeyError:
        scene['active_obj'] = obj

    # update active object —— 活动对象（当前正在编辑的建筑）始终刷新，
    # 其余建筑由定时器按全局开关控制
    if obj is None:
        return
    obj_props = obj.building_props

    if obj.mode == 'EDIT':
        obj['was_in_edit'] = True
        obj_props.apply_style()
    else:
        if 'was_in_edit' in obj:
            del obj['was_in_edit']
            obj_props.apply_style()


def update_tree_timer(*args):
    from .tree import BuildingStyleTree
    global _timer_tick
    if args: return None
    # 兜底：检测非 header 路径创建的空 BuildingStyleTree（限频 ~1s 一次，
    # 避免定时器每 tick 都遍历全部 node_groups）
    _timer_tick += 1
    if _timer_tick % 100 == 0:
        for tree in list(bpy.data.node_groups):
            if tree.bl_idname == BuildingStyleTree.bl_idname:
                if len(tree.nodes) == 0 and '_bn_default_populated' not in tree:
                    tree['_bn_default_populated'] = True
                    from .operators import replace_empty_tree_with_default
                    try:
                        replace_empty_tree_with_default(tree)
                    except Exception:
                        traceback.print_exc()
    refresh_on = getattr(bpy.context.scene, 'bn_realtime_refresh', True)
    if BuildingStyleTree.was_changes:
        active_obj = bpy.context.object
        update_trees = []
        for obj in bpy.context.scene.objects:
            obj_props = obj.building_props
            if obj_props.building_style and obj_props.building_style.was_changed and obj_props.realtime:
                if not refresh_on and obj != active_obj:
                    continue  # 冻结时仅活动对象继续刷新
                if not obj_props.apply_needed():
                    # 已由直接路径构建，仅需复位标志
                    update_trees.append(obj_props.building_style)
                    continue
                try:
                    obj_props.building_style.apply(obj)
                except Exception as e:
                    traceback.print_exc()
                    obj_props.error = repr(e)
                else:
                    obj_props.error = ''
                finally:
                    update_trees.append(obj_props.building_style)
        for tree in update_trees:
            tree.was_changed = False
        if refresh_on:
            # 冻结时保留 was_changes，解冻后自动补刷积压的建筑
            BuildingStyleTree.was_changes = False
    return 0.01


@persistent
def update_file(scene):
    from .tree import BuildingStyleTree
    _last_modes.clear()
    for tree in (t for t in bpy.data.node_groups if t.bl_idname == BuildingStyleTree.bl_idname):
        try:
            tree.update_sockets()
        except Exception:
            traceback.print_exc()


def transfer_data_menu(self, context):
    if not hasattr(self, 'layout'): return
    self.layout.operator('bn.link_building_style', icon='HOME')


def get_node_categories():
    from .categories import Categories
    from .base_node import BaseNode
    from .nodeitems import NodeItem, NodeCategory

    class Base:
        @classmethod
        def poll(cls, context):
            return context.space_data.tree_type == 'bn_BuildingStyleTree'

    category_classes = {c: type(c.name.lower(), (Base, NodeCategory), {}) for c in Categories}
    category_items = {c: [] for c in Categories}
    for node_cls in (c for c in _classes if issubclass(c, BaseNode) and hasattr(c, 'bl_idname')):
        nodetype = node_cls.bl_idname
        cat_items = category_items[node_cls.category or Categories.UTILS]
        if not any(item.nodetype == nodetype for item in cat_items):
            cat_items.append(NodeItem(nodetype, label=getattr(node_cls, 'bl_label', nodetype)))
    return [category_classes[cat](cat.name, cat.name.capitalize().replace('_', ' '), items=category_items[cat])
            for cat in Categories]


def _update_colors():
    from .tree import BuildingStyleTree
    for tree in (t for t in bpy.data.node_groups if t.bl_idname == BuildingStyleTree.bl_idname):
        for node in (n for n in tree.nodes if n.bl_idname not in {'NodeReroute', 'NodeFrame', 'NodeUndefined'}):
            if node.category is not None:
                node.use_custom_color = True
                node.color = node.category.color


# ============================================================
# Registration
# ============================================================
def register():
    from . import tree as _tree_module
    from . import nodeitems as _ni_module
    from . import properties as _props_module

    for cls in _classes:
        bpy.utils.register_class(cls)

    _ni_module.nodeitems_utils.register_node_categories('CUSTOM_NODES', get_node_categories())
    bpy.types.Object.building_props = bpy.props.PointerProperty(type=_props_module.ObjectProperties)
    bpy.types.Scene.bn_export_settings = bpy.props.PointerProperty(type=_props_module.ExportSettings)
    bpy.types.Scene.bn_realtime_refresh = bpy.props.BoolProperty(
        name="Realtime Refresh",
        description="Automatically rebuild building styles when meshes or node trees change. "
                    "Disable to freeze all buildings except the active object while editing other geometry",
        default=True)
    bpy.app.handlers.depsgraph_update_post.append(update_active_object)
    bpy.app.handlers.load_post.append(update_tree_timer)
    bpy.app.timers.register(update_tree_timer, persistent=True)
    bpy.app.handlers.load_post.append(transfer_data_menu)
    bpy.types.VIEW3D_MT_make_links.append(transfer_data_menu)
    if __name__ == "__main__":
        update_file(None)
    else:
        bpy.app.handlers.load_post.append(update_file)
    print(f"Building Nodes add-on v{'.'.join(str(i) for i in bl_info['version'])}: initialized")


def _remove_handler(handler_list, handler_name):
    """Remove a handler by name from a handler list. Returns True if removed."""
    try:
        idx = [f.__name__ for f in handler_list].index(handler_name)
    except ValueError:
        return False
    handler_list.remove(handler_list[idx])
    return True


def unregister():
    from . import nodeitems as _ni_module

    _remove_handler(bpy.app.handlers.load_post, update_file.__name__)
    if _remove_handler(bpy.app.handlers.load_post, update_tree_timer.__name__):
        bpy.app.timers.unregister(update_tree_timer)
    _remove_handler(bpy.app.handlers.depsgraph_update_post, update_active_object.__name__)
    if hasattr(bpy.types.Object, 'building_props'):
        del bpy.types.Object.building_props
    if hasattr(bpy.types.Scene, 'bn_export_settings'):
        del bpy.types.Scene.bn_export_settings
    if hasattr(bpy.types.Scene, 'bn_realtime_refresh'):
        del bpy.types.Scene.bn_realtime_refresh
    try:
        _ni_module.nodeitems_utils.unregister_node_categories('CUSTOM_NODES')
    except KeyError:
        pass
    if _remove_handler(bpy.app.handlers.load_post, transfer_data_menu.__name__):
        bpy.types.VIEW3D_MT_make_links.remove(transfer_data_menu)

    for cls in reversed(list(_classes)):
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass


if __name__ == "__main__":
    unregister()
    register()
    _update_colors()

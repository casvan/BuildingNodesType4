import bpy


class NodeItem:
    def __init__(self, nodetype, label=None, settings=None):
        self.nodetype = nodetype
        self.label = label
        self.settings = settings or {}


class NodeCategory:
    def __init__(self, identifier, name, description="", items=None):
        self.identifier = identifier
        self.name = name
        self.description = description
        self.items = items or []

    @classmethod
    def poll(cls, context):
        return True


class MockNodeItemsUtils:
    _menu_classes = []
    _draw_funcs = {}

    @classmethod
    def register_node_categories(cls, identifier, category_list):
        funcs = getattr(bpy.types.NODE_MT_add, "_dyn_ui_initialize", lambda: [])()
        for f in list(funcs):
            if f.__name__ == 'bn_draw_node_menus' or (f.__name__ == 'draw_menu' and 'building' in getattr(f, '__module__', '').lower()):
                try:
                    bpy.types.NODE_MT_add.remove(f)
                except Exception:
                    pass

        for cat in category_list:
            menu_class_name = f"NODE_MT_category_{cat.identifier}"

            def make_draw(items):
                def draw(self, context):
                    layout = self.layout
                    for item in items:
                        props = layout.operator("node.add_node", text=item.label if item.label else getattr(bpy.types, item.nodetype).bl_label if hasattr(bpy.types, item.nodetype) else item.nodetype)
                        props.type = item.nodetype
                        props.use_transform = True
                        for key, value in item.settings.items():
                            setting = props.settings.add()
                            setting.name = key
                            setting.value = repr(value)
                return draw

            menu_class = type(menu_class_name, (bpy.types.Menu,), {
                "bl_idname": menu_class_name,
                "bl_label": cat.name,
                "draw": make_draw(cat.items)
            })

            bpy.utils.register_class(menu_class)
            cls._menu_classes.append(menu_class)

        def bn_draw_node_menus(self, context):
            if context.space_data.tree_type == 'bn_BuildingStyleTree':
                layout = self.layout
                for cat in category_list:
                    layout.menu(f"NODE_MT_category_{cat.identifier}")

        bpy.types.NODE_MT_add.append(bn_draw_node_menus)
        cls._draw_funcs[identifier] = bn_draw_node_menus

    @classmethod
    def unregister_node_categories(cls, identifier):
        if identifier in cls._draw_funcs:
            try:
                bpy.types.NODE_MT_add.remove(cls._draw_funcs[identifier])
            except ValueError:
                pass
            del cls._draw_funcs[identifier]
        for menu_class in cls._menu_classes:
            try:
                bpy.utils.unregister_class(menu_class)
            except RuntimeError:
                pass
        cls._menu_classes.clear()


nodeitems_utils = MockNodeItemsUtils()

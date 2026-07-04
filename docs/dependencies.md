# Building Nodes Type4 - Module Dependency Map

## Architecture Overview

原 4,937 行单体 `__init__.py` 已拆分为 **15 个独立模块**，按职责分层：

```
┌────────────────────────────────────────────────────────────┐
│                    __init__.py (入口层)                      │
│  bl_info, register/unregister, handlers, utility functions │
└──────────────┬────────────────────────────┬────────────────┘
               │                            │
    ┌──────────┴──────────┐     ┌──────────┴──────────┐
    │   UI / 交互层        │     │   核心逻辑层          │
    │  panels.py           │     │   tree.py            │
    │  settings.py         │     │   nodes.py           │
    │  operators.py        │     │   geometry_interface │
    │  properties.py       │     │                      │
    └──────────┬──────────┘     └──────────┬──────────┘
               │                            │
         ┌─────┴─────┐            ┌────────┴────────┐
         │  基础设施层 │            │   领域模型层      │
         │ nodeitems  │            │  buildings.py    │
         │ categories │            │  shapes.py       │
         │ exceptions │            │                  │
         └────────────┘            └────────┬─────────┘
                                           │
                                    ┌──────┴──────┐
                                    │  类型系统层   │
                                    │  sockets.py  │
                                    │  base_node   │
                                    └─────────────┘
```

## Module Descriptions

### Layer 0: Foundation (无内部依赖)
| 文件 | 行数 | 职责 | 开放类 |
|------|------|------|--------|
| `exceptions.py` | 2 | 自定义异常 | `SizeError` |
| `categories.py` | 26 | 节点分类枚举 | `Categories` |
| `nodeitems.py` | 87 | 菜单注册工具类 | `NodeItem`, `NodeCategory`, `MockNodeItemsUtils` |

### Layer 1: Type System
| 文件 | 行数 | 职责 | 开放类 |
|------|------|------|--------|
| `sockets.py` | 260 | 套接字类型系统 | `BaseSocket`, `FacadeSocket`, `RoofSocket`, `RoofMaterialSocket`, `RoofEdgeSocket`, `RoofCourseSocket`, `FloorSocket`, `PanelSocket`, `FloatSocket`, `ObjectSocket`, `MaterialSocket`, `IntSocket`, `StringSocket`, `BoolSocket`, `VectorSocket`, `EnumSocket`, `InputSocket`, `SocketTemplate` |
| `base_node.py` | 102 | 节点基类 | `BaseNode` |

### Layer 2: Domain Model
| 文件 | 行数 | 职责 | 开放类 |
|------|------|------|--------|
| `shapes.py` | 611 | 形状与堆叠系统 | `DistSlice`, `Shape`, `Panel`, `EmptyPanel`, `Course`, `PanelShell`, `Floor`, `ShapesStack`, `Facade`, `BaseFacade` |
| `building.py` | 1224 | 建筑生成引擎 | `RoofMaterialBundle`, `RoofArea`, `Roof`, `Building`, `GridCell`, `CentredMeshGrid`, `Geometry` |

### Layer 3: Node Definitions
| 文件 | 行数 | 职责 | 开放类 |
|------|------|------|--------|
| `nodes.py` | 1198 | 全部 31 个节点类型 | `BuildingStyleNode`, `RoofEdgeNode`, `JoinEdgeNode`, `RoofMaterialNode`, `RoofNode`, `RoofCourseNode`, `JoinCourseNode`, `RoofSlopeNode`, `PanelNode`, `EmptyPanelNode`, `PanelAttributesNode`, `PanelRandomizeNode`, `MirrorPanelNode`, `JoinPanelsNode`, `FloorNode`, `FloorAttributesNode`, `JoinFloorsNode`, `JoinFacadesNode`, `FacadeNode`, `FacadeAttributesNode`, `RoofAttributesNode`, `EdgeAttributesNode`, `SlopeAttributesNode`, `CourseAttributesNode`, `MathNode`, `BooleanMathNode`, `IntegerValueNode`, `FloatValueNode`, `SelectInputNode`, `ComparisonMathNode`, `MaterialNode` |

### Layer 4: Core Systems
| 文件 | 行数 | 职责 | 开放类 |
|------|------|------|--------|
| `settings.py` | 107 | 节点设置对话框 | `NodeSettingsOperator`, `DefaultNodeSettings` |
| `tree.py` | 351 | 核心节点树 | `BuildingStyleTree` |
| `geometry_interface.py` | 228 | GN 修改器接口 | `GeometryTreeInterface` |
| `properties.py` | 110 | 对象属性组 | `ObjectProperties` |

### Layer 5: UI / Operators
| 文件 | 行数 | 职责 | 开放类 |
|------|------|------|--------|
| `panels.py` | 58 | UI 面板 | `StyleOperationsMenu`, `ObjectPanel`, `PanelPanel` |
| `operators.py` | 301 | 所有操作器 | `EditSocketsOperator`, `EditPanelAttributesOperator`, `LinkBuildingStyleOperator`, `SelectByStyleOperator`, `ApplyBuildingStyleOperator`, `AddNewBuildingStyleOperator`, `UnlinkBuildingStyleOperator` |

### Layer 6: Entry Point
| 文件 | 行数 | 职责 |
|------|------|------|
| `__init__.py` | 275 | 插件入口，注册/注销，处理器，类注册表 |

## Dependency Graph

```
__init__.py
├── exceptions.py          (no deps)
├── categories.py          (no deps)
├── nodeitems.py           (bpy only)
├── sockets.py             → categories
├── base_node.py           → sockets, categories
├── shapes.py              → exceptions, building (lazy)
├── building.py            → shapes
├── nodes.py               → base_node, sockets, categories, shapes, building, settings
├── settings.py            → tree.bl_idname (string refs to nodes)
├── panels.py              → properties (type hint)
├── operators.py           → properties, tree, building (lazy)
├── tree.py                → building, shapes, properties (lazy)
├── geometry_interface.py  → (bpy only)
└── properties.py          → geometry_interface (lazy)
```

## Circular Dependency Resolution

为避免循环导入，采用以下策略：

1. **字符串常量引用** - `base_node.py` 使用字符串 `'bn_BuildingStyleTree'` 而非导入 `BuildingStyleTree`
2. **惰性导入** - `shapes.py` 中 `PanelShell.add_panel()` 在方法内部 `from .building import Geometry`
3. **包装函数** - `nodes.py` 中 `_apply_material_bundle()` 通过惰性导入包装器调用 `building.py` 版本
4. **字符串 bl_idname** - `operators.py` 和 `panels.py` 使用字符串常量引用其他操作器的 `bl_idname`

## Registration Order

Blender 类注册顺序至关重要（PropertyGroup 必须在依赖类之前注册）：

```python
register():
    1. 所有 PropertyGroup 类 (ObjectProperties)
    2. 所有 NodeSocket 类
    3. 所有 Node 类 (Nodes + BuildingStyleTree)
    4. 所有 Operator 类
    5. 所有 Panel/Menu 类
    6. 菜单分类注册
    7. Object.building_props 属性
    8. 处理器和计时器
```

## 向后兼容性

- `bl_info` 不变，Blender 5.0.0 兼容
- `register()` / `unregister()` 签名不变
- 所有 `bl_idname` 字符串不变
- 节点序列化格式不变
- `Object.building_props` 属性路径不变

# Building Nodes Type4

Procedural building modeling add-on for Blender 5.0+

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](https://www.gnu.org/licenses/gpl-3.0)

Fork of [BuildingNodes](https://github.com/Durman/BuildingNodes) by Soluyanov Sergey, with major enhancements.

---

## What's New in Type4 / Type4 新特性

### Sloped Roof System / 坡屋顶系统

**EN:** The original BuildingNodes had no roof support. Type4 adds a complete sloped roof engine with auto-classification of faces/edges from base mesh geometry. Supports gable, hip, mansard, curved, L-shaped, and flat roofs — with overhang, edge panels, bottom-face capping, and course panel placement (two-level grouping by direction → steepness with per-segment UV mapping).

**CN:** 原版没有屋顶功能。Type4 增加了完整的坡屋顶引擎，自动从基础网格几何体分类面和边。支持人字形、四坡、曼莎、曲面、L 形和平顶 — 带出檐、边缘面板、底面封口和 course 面板放置（两级分组：方向 → 坡度段，每段独立 UV 映射）。

### Geometry Nodes Integration / Geometry Nodes 集成

**EN:** Output wall geometry, roof geometry, and panel instances through GN modifiers instead of direct mesh writes. Enables stacking modifiers (bevel, subdivision) on top of generated buildings.

**CN:** 通过 Geometry Nodes 修改器输出墙体几何、屋顶几何和面板实例，替代直接写入网格。允许在生成的建筑上叠加修改器（倒角、细分）。

### Export Pipeline & LOD / 导出管线与 LOD

**EN:** Batch export to GLB/GLTF/FBX with multi-level LOD: LOD0 (full detail) → LOD1 (optional authored simplification) → LOD2+ (automatic area-based reduction) → HLOD (baked maps onto merged mesh).

**CN:** 批量导出 GLB/GLTF/FBX，支持多级 LOD：LOD0（全细节）→ LOD1（可选手动简化）→ LOD2+（自动按面积减面）→ HLOD（烘焙贴图到合并网格）。

### macOS Support / macOS 支持

**EN:** The original did not support macOS. Type4 runs on Apple Silicon with file-based logging.

**CN:** 原版不支持 macOS。Type4 可在 Apple Silicon 上运行，使用文件日志替代系统控制台。

### Architecture / 架构

**EN:** The original 4,937-line monolith was split into 15 focused modules (~4,000 lines total), organized in layers:

**CN:** 原版 4,937 行单体文件拆分为 15 个专注的模块（共约 4,000 行），按层级组织：

```
__init__.py              Entry: registration, handlers, timer
├── panels.py            UI panels
├── operators.py         7 operators (new/apply/link etc.)
├── properties.py        Object property groups
├── tree.py              BuildingStyleTree: evaluation engine
├── geometry_interface.py  GN modifier bridge
├── nodes.py             31 node type definitions
├── building.py          Building, Roof, RoofArea, CentredMeshGrid
├── shapes.py            Panel, Floor, Course, Facade, ShapesStack
├── sockets.py           17 socket types + SocketTemplate
├── base_node.py         BaseNode: socket templates, input mapping
├── categories.py        Node category enums
├── nodeitems.py         Menu registration
├── exceptions.py        Custom exceptions
└── constants.py         Tolerance/limit constants
```

### Other Improvements / 其他改进

**EN:** Real-time live update via depsgraph + timer; centralized constants; structured error handling; panel randomization with weighted probabilities.

**CN:** 通过 depsgraph + 定时器实现实时更新；集中常量管理；结构化错误处理；带权重概率的面板随机化。

---

## Requirements / 环境要求

- Blender 5.0+ (Windows, macOS, Linux)

## Installation / 安装

```bash
cd "Building node V4"
python3 -c "
import zipfile
from pathlib import Path
src = Path('Building Node V4')
with zipfile.ZipFile('Building_Nodes_V4.zip', 'w', zipfile.ZIP_DEFLATED) as zf:
    for py in sorted(src.glob('*.py')):
        zf.write(py, f'Building Node V4/{py.name}')
"
```

Blender → Edit → Preferences → Add-ons → Install → select `Building_Nodes_V4.zip`.

## Credits / 致谢

- **Original / 原作者**: Soluyanov Sergey — [BuildingNodes](https://github.com/Durman/BuildingNodes)
- **Type4 fork**: Azen — License: GPLv3

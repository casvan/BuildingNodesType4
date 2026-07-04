# Building Nodes Type4

Procedural building modeling add-on for Blender 5.0+

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](https://www.gnu.org/licenses/gpl-3.0)

A fork and enhanced continuation of [BuildingNodes](https://github.com/Durman/BuildingNodes) by Soluyanov Sergey. Type4 adds sloped/curved roof support, export utilities, Geometry Nodes integration, and many quality-of-life improvements.

## Description

Building Nodes Type4 generates detailed building geometry from base meshes using a node-based styling system, similar to panel housing construction:

1. **Create a Panel** — model a single wall/roof panel with standard Blender tools
2. **Design a Building Style** — compose panels into facades, floors, and roofs via a node tree editor
3. **Model a Base Mesh** — create the rough building shape (walls + roof form)

Apply the style to any base mesh, and the add-on generates the full building geometry in real time. Edit the base mesh or style nodes — changes apply instantly.

## Type4 Enhancements

| Feature | Description |
|---|---|
| **Sloped Roofs** | Mansard, hip, gable, curved, and L-shaped roofs via slope segmentation |
| **Roof Course Panels** | Two-level grouping (XY direction + steepness) with per-segment UV planes |
| **Flat Roof Details** | Parapet walls, edge panels, and bottom-face generation |
| **Geometry Nodes Bridge** | Output points, roof geometry, and instances directly to GN modifiers |
| **Export Utilities** | GLB/GLTF batch export with LOD options, material packing, HLOD textures |
| **macOS Support** | Fully functional on Apple Silicon (Blender 5.0+) |
| **Code Quality** | Structured error handling, centralized constants, modular architecture |

## Quick Start

1. Download this repository (or clone it)
2. In Blender: **Edit → Preferences → Add-ons → Install**
3. Select the `Building Nodes Type4` folder (or zip it first)
4. Enable the add-on
5. In the 3D View sidebar (N panel), find the **Building Nodes** tab

### Basic Workflow

1. Create a **Panel** object (e.g., a simple cube scaled to wall-panel proportions)
2. Create a **Building Style** from the add-on panel
3. In the node editor, add nodes: `Floor` → `Panel` (select your panel), connect to `Facade` → `BuildingStyle`
4. Optionally add `Roof` + `RoofCourse` (or `RoofSlope`) for sloped roofs
5. Model a **base mesh** (the building's footprint/volume) and apply the style

## Node Categories

| Category | Color | Nodes |
|---|---|---|
| BUILDING | Dark Red | BuildingStyle |
| FACADE | Dark Purple | Facade, FacadeAttributes, JoinFacades |
| FLOOR | Dark Blue | Floor, FloorAttributes, JoinFloors |
| PANEL | Cyan-Gray | Panel, EmptyPanel, PanelAttributes, PanelRandomize, MirrorPanel, JoinPanels |
| ROOF | Orange-Red | Roof, RoofMaterial, RoofAttributes, RoofEdge, EdgeAttributes |
| SLOPE | Brown-Yellow | RoofSlope, RoofCourse, JoinCourse, SlopeAttributes, CourseAttributes |
| UTILS | Gray | Math, BooleanMath, FloatValue, IntegerValue, SelectInput, ComparisonMath, Material, HLODExport |

## Roof System

Type4 supports both flat and sloped roofs. Slope angles are read from base mesh face normals — you model the roof shape directly.

**Supported roof types:**
- Gable (2 opposite slopes)
- Hip (4 directions)
- L-shaped (3–4 directions)
- Mansard (4 directions × steep/shallow segments)
- Curved (1 direction × N arc segments)

Roof generation automatically classifies faces and edges, applies overhang, and places course panels along slope surfaces with correct UV mapping.

## Architecture

```
Building Nodes Type4/
├── __init__.py            # Plugin entry: register/unregister, handlers, timers
├── base_node.py           # BaseNode: socket templates, repeat sockets, lifecycle
├── building.py            # Core domain: Roof, Building, RoofArea, Geometry
├── categories.py          # Node categories & colors
├── constants.py           # Centralized tolerance/value constants
├── exceptions.py          # Custom SizeError exception
├── export_utils.py        # GLB/GLTF batch export with LOD & texture options
├── geometry_interface.py  # Geometry Nodes modifier bridge
├── nodeitems.py           # Node menu registration
├── nodes.py               # 31+ node definitions
├── operators.py           # Operators (create, apply, link styles, export)
├── panels.py              # UI panels
├── properties.py          # ObjectProperties PropertyGroup
├── settings.py            # Default node settings
├── shapes.py              # Domain models: Shape, Panel, Course, Floor, Facade
├── sockets.py             # 17 socket types + SocketTemplate
└── tree.py                # BuildingStyleTree: evaluation engine, apply flow
```

## Installation from Source

```bash
# Clone and zip the add-on folder
git clone https://github.com/casvan/BuildingNodesType4
cd BuildingNodesType4
zip -r BuildingNodesType4.zip "Building Nodes Type4"
```

Then install `BuildingNodesType4.zip` in Blender via Add-ons preferences.

## Requirements

- **Blender 5.0+**
- Works on Windows, macOS (Apple Silicon), and Linux

## Limitations

- Base mesh should use quads for best results
- Animation is not supported
- Custom properties per building instance and node groups are not supported
- Using Loop Cut with live update may cause instability (Blender issue)
- Not all original `Edge` category features are fully ported

## Credits

- **Original author**: Soluyanov Sergey ([Durman/BuildingNodes](https://github.com/Durman/BuildingNodes))
- **Type4 fork**: Azen
- **License**: GPLv3

## Documentation

See [docs/](docs/) for module dependencies and API reference.

---

*Building Nodes Type4 — procedural architecture, node by node.*

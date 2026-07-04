# Building Nodes Type4

Procedural building modeling add-on for Blender 5.0+

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](https://www.gnu.org/licenses/gpl-3.0)

Fork of [BuildingNodes](https://github.com/Durman/BuildingNodes) by Soluyanov Sergey, with major enhancements.

## What's New in Type4

### Roof System
Sloped roof support — gable, hip, mansard, curved, and L-shaped. Roof angles are read from base mesh normals. Includes automatic face/edge classification, overhang, and course panel placement with per-segment UV mapping.

### Export Pipeline
Batch export styled buildings to GLB/GLTF/FBX with a multi-level LOD system:
- **LOD0** — full detail baked mesh
- **LOD1** — artist-authored simplification via PanelNode's `lod_model` (optional)
- **LOD2+** — automatic area-based reduction (seam-preserving, no decimate modifier)
- **HLOD** — bake diffuse/emission/roughness maps onto a simplified merge mesh

### Geometry Nodes Integration
Output points, roof geometry, and instances through GN modifiers instead of direct mesh writes, enabling non-destructive workflows.

### Other Improvements
- macOS support (Apple Silicon)
- Centralized constants and structured error handling
- Flat roof details (parapet, edge panels, bottom faces)

## Quick Start

1. **Install**: Blender → Edit → Preferences → Add-ons → Install → select `Building Nodes Type4` folder (or `.zip`)
2. **Enable**: Search "Building Nodes Type4" and check the box
3. **Use**: Open the **Building Nodes** tab in the 3D View sidebar (N panel)

Basic workflow:
1. Model a **Panel** object (e.g., a wall panel)
2. Create a **Building Style** → add nodes in the node editor (Floor → Panel → Facade → BuildingStyle)
3. Add **Roof** + **RoofCourse** nodes for sloped roofs
4. Model a **base mesh** and apply the style

## Installation from Source

```bash
git clone https://github.com/casvan/BuildingNodesType4
cd BuildingNodesType4
zip -r BuildingNodesType4.zip "Building Nodes Type4"
```

## Requirements

- Blender 5.0+ (Windows, macOS, Linux)

## Credits

- **Original**: Soluyanov Sergey ([BuildingNodes](https://github.com/Durman/BuildingNodes))
- **Type4 fork**: Azen — [License: GPLv3](https://www.gnu.org/licenses/gpl-3.0)

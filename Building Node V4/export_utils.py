"""Building export utilities: LOD bake, clean, decimate, transform, export, cleanup."""
import bmesh
import bpy
import time
from mathutils import Vector

# 日志文件路径（由 set_log_file 设置），None 时仅输出到控制台
_log_file = None


def set_log_file(path):
    """设置日志文件路径，后续 log() 调用会同时写入该文件。"""
    global _log_file
    _log_file = path
    if _log_file:
        try:
            with open(_log_file, 'w', encoding='utf-8') as f:
                f.write(f"=== Building Node V4 Export Log ===\n")
                f.write(f"=== {time.strftime('%Y-%m-%d %H:%M:%S')} ===\n\n")
        except Exception:
            pass


def log(msg):
    """同时输出到控制台和日志文件。"""
    print(msg)
    if _log_file:
        try:
            with open(_log_file, 'a', encoding='utf-8') as f:
                f.write(f"{msg}\n")
        except Exception:
            pass


def _unify_uv_layers(objects):
    """join 前统一所有对象的 UV 层名称为 UVMap，删除多余层。"""
    TARGET_UV_NAME = "UVMap"
    for obj in objects:
        mesh = obj.data
        if mesh.uv_layers:
            mesh.uv_layers[0].name = TARGET_UV_NAME
            while len(mesh.uv_layers) > 1:
                mesh.uv_layers.remove(mesh.uv_layers[-1])
        else:
            mesh.uv_layers.new(name=TARGET_UV_NAME)


def bake_non_destructive(obj, use_lod, context):
    """非破坏性烘焙：复制对象，强制 Realize Instances，apply 后 join。"""
    obj_copy = obj.copy()
    obj_copy.data = obj.data.copy()
    obj_copy.name = f"{obj.name}_bake_lod{'1' if use_lod else '0'}"
    context.collection.objects.link(obj_copy)

    # obj.copy() 会复制修饰器栈，先清除所有修饰器避免重复 GN 修饰器叠加导致空输出
    while obj_copy.modifiers:
        obj_copy.modifiers.remove(obj_copy.modifiers[0])
    # 重新创建唯一的 GN 修饰器
    src_mod = obj.building_props.get_modifier()
    if src_mod:
        new_mod = obj_copy.modifiers.new(src_mod.name, src_mod.type)
        new_mod.node_group = src_mod.node_group

    # 先设置 use_lod（独立于原对象的视口预览开关），再设置 building_style。
    # 顺序很重要：若先设 building_style，update_style 回调会用副本继承的（可能错误的）
    # use_lod 值触发 apply；先设 use_lod 可保证后续所有 apply（无论是回调还是显式）都用正确值。
    obj_copy.building_props.use_lod = use_lod
    obj_copy.building_props.building_style = obj.building_props.building_style

    # 幂等 apply，确保 points/roof/instances/lod 已配置
    obj_copy.building_props.building_style.apply(obj_copy)

    # 强制开启 Realize Instances（必须在 apply 之后，否则 apply 会重建树并重置开关）
    gn_mod = obj_copy.building_props.get_modifier()
    if gn_mod:
        from .geometry_interface import GeometryTreeInterface
        GeometryTreeInterface(gn_mod).set_realize_instances(True)

    # 破坏性 apply（仅在副本上）
    bpy.ops.object.select_all(action='DESELECT')
    obj_copy.select_set(True)
    context.view_layer.objects.active = obj_copy
    bpy.ops.object.duplicates_make_real()

    # UV 层统一（join 前必须）
    bake_objects = [o for o in context.selected_objects if o.type == 'MESH']
    if obj_copy not in bake_objects:
        bake_objects.append(obj_copy)
    _unify_uv_layers(bake_objects)

    # 重新选中 obj_copy，应用所有修饰器（duplicates_make_real 可能改变选择状态）
    bpy.ops.object.select_all(action='DESELECT')
    obj_copy.select_set(True)
    context.view_layer.objects.active = obj_copy
    for mod in list(obj_copy.modifiers):
        try:
            bpy.ops.object.modifier_apply(modifier=mod.name)
        except Exception as e:
            log(f"WARNING: [BN Export] modifier_apply failed for {mod.name}: {e}")

    # 选中所有 bake 对象，join 到 obj_copy
    bpy.ops.object.select_all(action='DESELECT')
    for o in bake_objects:
        try:
            if o.name in context.scene.objects:
                o.select_set(True)
        except Exception:
            pass  # 对象可能已被删除
    context.view_layer.objects.active = obj_copy
    if len(context.selected_objects) > 1:
        bpy.ops.object.join()

    # 检查 bake 结果
    face_count = len(obj_copy.data.polygons)
    log(f"[BN Export] bake_non_destructive({obj_copy.name}) result: {face_count} faces")
    if face_count == 0:
        log(f"WARNING: [BN Export] {obj_copy.name} baked mesh is empty (0 faces)")

    # 诊断材质信息
    log(f"[BN Export] bake_non_destructive({obj_copy.name}) materials: {len(obj_copy.material_slots)} slots")
    for i, slot in enumerate(obj_copy.material_slots):
        if slot.material:
            log(f"[BN Export]   material[{i}]: {slot.material.name}")
        else:
            log(f"[BN Export]   material[{i}]: None")
    from collections import Counter
    material_indices = Counter(p.material_index for p in obj_copy.data.polygons)
    log(f"[BN Export]   face material_indices: {dict(material_indices)}")

    return obj_copy


def _merge_doubles_preserve_uv(bm, dist=0.01):
    """合并重合顶点，但保留 UV 孤岛边界（只合并位置相同且 UV 相同的顶点）。

    Blender 5.1 的 bmesh.ops.remove_doubles 会合并所有重合顶点（破坏 UV 孤岛），
    本函数手动按 (位置, UV) 分组，只合并完全相同的顶点。
    返回合并的顶点数。
    """
    from collections import defaultdict

    uv_layer = bm.loops.layers.uv.active

    # 按位置分组顶点（使用网格化分组避免 O(n²) 比较）
    position_groups = defaultdict(list)
    for v in bm.verts:
        key = (round(v.co.x / dist), round(v.co.y / dist), round(v.co.z / dist))
        position_groups[key].append(v)

    # 收集要合并的顶点组：位置相同 + UV 相同
    merge_targets = []  # [(target_vert, [other_verts])]
    for key, verts in position_groups.items():
        if len(verts) < 2:
            continue

        # 对每个顶点，获取其 UV 签名（所有关联 loop 的 UV 集合）
        def get_uv_signature(v):
            if not uv_layer:
                return None
            uvs = []
            for loop in v.link_loops:
                uv = loop[uv_layer].uv
                uvs.append((round(uv.x, 4), round(uv.y, 4)))
            return tuple(sorted(uvs))

        # 按 UV 签名分组
        uv_groups = defaultdict(list)
        for v in verts:
            uv_groups[get_uv_signature(v)].append(v)

        # 每组中保留第一个，其余合并到它
        for uv_key, uv_verts in uv_groups.items():
            if len(uv_verts) < 2:
                continue
            # 验证距离（网格化分组可能误判）
            target = uv_verts[0]
            others = []
            for v in uv_verts[1:]:
                if (v.co - target.co).length <= dist:
                    others.append(v)
            if others:
                merge_targets.append((target, others))

    # 执行合并：使用 weld 操作
    merged_count = 0
    if merge_targets:
        all_merge_verts = set()
        for target, others in merge_targets:
            for v in others:
                all_merge_verts.add(v)
        if all_merge_verts:
            # 使用 remove_doubles 但只传入 UV 相同的顶点子集
            # 注意：remove_doubles 仍会合并这些顶点中所有重合的，但因为我们已经筛选过 UV 相同，
            # 所以不会破坏 UV 孤岛
            bmesh.ops.remove_doubles(bm, verts=list(all_merge_verts), dist=dist)
            merged_count = len(all_merge_verts)

    return merged_count


def clean_mesh(obj):
    """清理网格：合并重合顶点（仅 UV 相同的，保留 UV 孤岛）→ 删松散 → 重算法线 → 非流形检查。"""
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        verts_before = len(bm.verts)

        # UV 感知合并：只合并位置相同且 UV 相同的顶点
        merged = _merge_doubles_preserve_uv(bm, dist=0.01)
        verts_after = len(bm.verts)
        log(f"[BN Export] clean_mesh({obj.name}): verts {verts_before} -> {verts_after} (merged {verts_before - verts_after})")

        # 手动删除松散元素
        loose_verts = [v for v in bm.verts if not v.link_edges]
        if loose_verts:
            bmesh.ops.delete(bm, geom=loose_verts, context='VERTS')
        loose_edges = [e for e in bm.edges if not e.link_faces]
        if loose_edges:
            bmesh.ops.delete(bm, geom=loose_edges, context='EDGES')

        # 注意：不调用 recalc_face_normals，因为它会与镜像面板的 flip_faces 冲突，
        # 导致某些面法线翻转。保持原始法线状态（与手动导出行为一致）。

        # 非流形检查
        non_manifold = sum(1 for e in bm.edges if len(e.link_faces) != 2)

        bm.to_mesh(obj.data)
        return non_manifold == 0
    finally:
        bm.free()


def dissolve_coplanar_preserve_uv_material(obj, angle_deg=5.0):
    """合并共面面（角度小于阈值），但保留 UV 孤岛边界和材质边界。
    
    LOD0 优化：建筑模型有大量共面面（如墙面被分割为多个小面），
    合并后减少顶点/面数，不影响视觉。
    
    Args:
        obj: 网格对象
        angle_deg: 共面角度阈值（度），小于此角度视为共面
    Returns:
        合并的面数
    """
    import math
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        bm.faces.ensure_lookup_table()
        bm.edges.ensure_lookup_table()
        
        faces_before = len(bm.faces)
        uv_layer = bm.loops.layers.uv.active
        
        # 标记不能溶解的边：UV 边界边 + 材质边界边
        # UV 边界：边两侧的面在该边上的 UV 不连续
        # 材质边界：边两侧的面 material_index 不同
        non_dissolvable_edges = set()
        
        for edge in bm.edges:
            if len(edge.link_faces) != 2:
                # 非流形边或边界边，不能溶解
                non_dissolvable_edges.add(edge)
                continue
            
            f1, f2 = edge.link_faces
            
            # 材质边界检查
            if f1.material_index != f2.material_index:
                non_dissolvable_edges.add(edge)
                continue
            
            # UV 边界检查
            if uv_layer:
                # 找到两个面在共享边上的 loop
                f1_loops_on_edge = [l for l in f1.loops if l.edge == edge]
                f2_loops_on_edge = [l for l in f2.loops if l.edge == edge]
                if f1_loops_on_edge and f2_loops_on_edge:
                    uv1 = f1_loops_on_edge[0][uv_layer].uv
                    uv2 = f2_loops_on_edge[0][uv_layer].uv
                    # UV 差异较大，视为 UV 边界
                    if (uv1 - uv2).length > 0.001:
                        non_dissolvable_edges.add(edge)
                        continue
            
            # 法线角度检查（共面判断）
            angle = f1.normal.angle(f2.normal)
            if angle > math.radians(angle_deg):
                non_dissolvable_edges.add(edge)
                continue
        
        # 收集可溶解的边（共面 + 非 UV 边界 + 非材质边界）
        dissolvable_edges = [e for e in bm.edges if e not in non_dissolvable_edges and len(e.link_faces) == 2]
        
        if not dissolvable_edges:
            log(f"[BN Export] dissolve_coplanar({obj.name}): no dissolvable edges, faces={faces_before}")
            return 0
        
        # 使用 dissolve_edges 合并共面面
        try:
            bmesh.ops.dissolve_edges(bm, edges=dissolvable_edges, use_verts=False)
        except Exception as e:
            log(f"WARNING: [BN Export] dissolve_edges failed: {e}")
            return 0
        
        # 删除松散元素
        loose_verts = [v for v in bm.verts if not v.link_edges]
        if loose_verts:
            bmesh.ops.delete(bm, geom=loose_verts, context='VERTS')
        
        faces_after = len(bm.faces)
        dissolved = faces_before - faces_after
        log(f"[BN Export] dissolve_coplanar({obj.name}): faces {faces_before} -> {faces_after} (dissolved {dissolved})")
        
        bm.to_mesh(obj.data)
        return dissolved
    finally:
        bm.free()


def generate_decimate_lod_by_material(source_obj, target_face_ratio, context):
    """生成 LOD：预处理共面面 + Decimate（关闭三角化，保留四边形）。
    
    工作流程：
    1. 复制源对象
    2. 预处理：溶解共面面（保留 UV 孤岛和材质边界）
    3. Decimate（COLLAPSE 模式，关闭三角化）
    4. 清理网格
    
    优势：
    - 预处理减少面数，提高 Decimate 效果
    - 关闭三角化保留四边形，减少顶点膨胀
    - 保留材质边界（dissolve 不跨材质合并）
    - 简单可靠，无 join 材质处理问题
    """
    lod_obj = source_obj.copy()
    lod_obj.data = source_obj.data.copy()
    lod_obj.name = f"{source_obj.name}_decimate"
    context.collection.objects.link(lod_obj)

    # 清除修饰器
    while lod_obj.modifiers:
        lod_obj.modifiers.remove(lod_obj.modifiers[0])

    current_faces = len(lod_obj.data.polygons)
    if current_faces == 0:
        log(f"WARNING: [BN Export] {lod_obj.name} has 0 faces, skipping Decimate")
        return lod_obj

    log(f"[BN Export] Decimate {lod_obj.name}: starting with {current_faces} faces")

    # 预处理：溶解共面面（保留 UV 孤岛和材质边界）
    dissolved = dissolve_coplanar_preserve_uv_material(lod_obj, angle_deg=5.0)
    current_faces = len(lod_obj.data.polygons)
    if current_faces == 0:
        log(f"WARNING: [BN Export] {lod_obj.name} has 0 faces after dissolve, skipping Decimate")
        return lod_obj

    # Decimate
    target_faces = max(1, int(current_faces * target_face_ratio))
    ratio = max(0.01, target_faces / current_faces)
    log(f"[BN Export] Decimate {lod_obj.name}: {current_faces} -> {target_faces} faces (ratio={ratio:.3f})")

    dec_mod = lod_obj.modifiers.new("Decimate", 'DECIMATE')
    dec_mod.decimate_type = 'COLLAPSE'
    dec_mod.ratio = ratio
    dec_mod.use_collapse_triangulate = False  # 关闭三角化，保留四边形

    bpy.ops.object.select_all(action='DESELECT')
    lod_obj.select_set(True)
    context.view_layer.objects.active = lod_obj
    try:
        bpy.ops.object.modifier_apply(modifier=dec_mod.name)
    except Exception as e:
        log(f"WARNING: [BN Export] Decimate modifier_apply failed: {e}")

    log(f"[BN Export] Decimate {lod_obj.name} result: {len(lod_obj.data.polygons)} faces")

    # 诊断材质信息
    log(f"[BN Export] Decimate {lod_obj.name} materials: {len(lod_obj.material_slots)} slots")
    from collections import Counter
    material_indices = Counter(p.material_index for p in lod_obj.data.polygons)
    log(f"[BN Export]   face material_indices: {dict(material_indices)}")

    clean_mesh(lod_obj)
    return lod_obj


def generate_lod_by_area(source_obj, target_face_ratio, context, preserve_seams=True):
    """基于面积剔除的 LOD 生成：优先剔除面积小的面，不使用 Decimate。

    工作流程：
    1. 复制源对象
    2. 预处理：溶解共面面（保留 UV 孤岛和材质边界）
    3. 按面积从小到大排序所有面
    4. 逐个处理小面积面：找最短共享边，dissolve 合并到相邻面
       （批次优化：同一批内不共享面，减少 bmesh.ops 调用次数）
    5. 无法合并的面（UV/材质全边界）直接删除
    6. 清理松散元素

    相比 Decimate 的优势：
    - 优先移除小面积面（细节），保留大面积面（轮廓）
    - 不做顶点塌缩，UV 映射保持更好
    - 保留材质边界和 UV 接缝

    Args:
        source_obj: 源对象
        target_face_ratio: 目标面数比例（0-1）
        context: Blender 上下文
        preserve_seams: 是否保留 UV 接缝和材质边界（True=不跨边界合并）
    Returns:
        LOD 对象
    """
    lod_obj = source_obj.copy()
    lod_obj.data = source_obj.data.copy()
    lod_obj.name = f"{source_obj.name}_lod_area"
    context.collection.objects.link(lod_obj)

    # 清除修饰器
    while lod_obj.modifiers:
        lod_obj.modifiers.remove(lod_obj.modifiers[0])

    current_faces = len(lod_obj.data.polygons)
    if current_faces == 0:
        log(f"WARNING: [BN Export] {lod_obj.name} has 0 faces, skipping area LOD")
        return lod_obj

    log(f"[BN Export] Area LOD {lod_obj.name}: starting with {current_faces} faces")

    # 预处理：溶解共面面（保留 UV 孤岛和材质边界）
    dissolved = dissolve_coplanar_preserve_uv_material(lod_obj, angle_deg=5.0)
    current_faces = len(lod_obj.data.polygons)
    if current_faces == 0:
        log(f"WARNING: [BN Export] {lod_obj.name} has 0 faces after dissolve, skipping area LOD")
        return lod_obj

    # 计算目标面数
    target_faces = max(1, int(current_faces * target_face_ratio))
    faces_to_remove = current_faces - target_faces

    log(f"[BN Export] Area LOD {lod_obj.name}: {current_faces} -> {target_faces} faces (remove {faces_to_remove})")

    if faces_to_remove <= 0:
        clean_mesh(lod_obj)
        return lod_obj

    bm = bmesh.new()
    try:
        bm.from_mesh(lod_obj.data)
        bm.faces.ensure_lookup_table()
        bm.edges.ensure_lookup_table()

        uv_layer = bm.loops.layers.uv.active

        # 计算面积并排序（从小到大）
        face_data = [(f, f.calc_area()) for f in bm.faces]
        face_data.sort(key=lambda x: x[1])

        log(f"[BN Export] Area LOD: smallest={face_data[0][1]:.6f}, "
            f"largest={face_data[-1][1]:.6f}")

        # 迭代剔除：按面积从小到大处理，每个小面找最短共享边 dissolve 合并到相邻面
        # 批次优化：同一批内收集不共享面的边，一次性 dissolve，减少 bmesh.ops 调用
        BATCH_SIZE = 64
        edges_batch = []
        involved_faces = set()  # 当前批次中已涉及的面（避免同批内边共享面）
        removed = 0
        merged_count = 0
        deleted_count = 0
        unmerged_faces = []

        def _flush_batch():
            nonlocal merged_count, edges_batch, involved_faces
            if edges_batch:
                try:
                    bmesh.ops.dissolve_edges(bm, edges=edges_batch, use_verts=False)
                    merged_count += len(edges_batch)
                except Exception as e:
                    log(f"WARNING: [BN Export] dissolve_edges batch failed: {e}")
                edges_batch = []
                involved_faces = set()

        for face, area in face_data:
            if removed >= faces_to_remove:
                break
            if not face.is_valid:
                continue
            if face in involved_faces:
                # 该面已在当前批次中被涉及，跳过（避免同批内边共享面）
                continue

            # 找到可合并的相邻边（按长度排序，优先溶解短边）
            candidate_edges = []
            for edge in face.edges:
                if not edge.is_valid:
                    continue
                adjacent_faces = [f for f in edge.link_faces if f != face and f.is_valid]
                if not adjacent_faces:
                    continue
                af = adjacent_faces[0]
                if af in involved_faces:
                    continue  # 相邻面已在当前批次中，避免冲突
                # 材质边界检查
                if preserve_seams and af.material_index != face.material_index:
                    continue
                # UV 边界检查
                if preserve_seams and uv_layer:
                    f_loops = [l for l in face.loops if l.edge == edge]
                    af_loops = [l for l in af.loops if l.edge == edge]
                    if f_loops and af_loops:
                        uv1 = f_loops[0][uv_layer].uv
                        uv2 = af_loops[0][uv_layer].uv
                        if (uv1 - uv2).length > 0.001:
                            continue
                candidate_edges.append((edge.calc_length(), edge, af))

            if candidate_edges:
                candidate_edges.sort(key=lambda x: x[0])
                _, edge, af = candidate_edges[0]
                edges_batch.append(edge)
                involved_faces.add(face)
                involved_faces.add(af)
                removed += 1
                if len(edges_batch) >= BATCH_SIZE:
                    _flush_batch()
            else:
                # 无法合并（所有边都是 UV/材质边界或边界边），标记直接删除
                unmerged_faces.append(face)
                removed += 1

        # 刷新剩余批次
        _flush_batch()

        # 直接删除无法合并的小面积面
        if unmerged_faces:
            valid_faces = [f for f in unmerged_faces if f.is_valid]
            if valid_faces:
                try:
                    bmesh.ops.delete(bm, geom=valid_faces, context='FACES')
                    deleted_count = len(valid_faces)
                    log(f"[BN Export] Area LOD: deleted {deleted_count} unmerged faces")
                except Exception as e:
                    log(f"WARNING: [BN Export] delete faces failed: {e}")

        log(f"[BN Export] Area LOD: merged={merged_count}, deleted={deleted_count}")

        # 清理松散元素
        loose_verts = [v for v in bm.verts if not v.link_edges]
        if loose_verts:
            bmesh.ops.delete(bm, geom=loose_verts, context='VERTS')
        loose_edges = [e for e in bm.edges if not e.link_faces]
        if loose_edges:
            bmesh.ops.delete(bm, geom=loose_edges, context='EDGES')

        bm.to_mesh(lod_obj.data)
    finally:
        bm.free()

    log(f"[BN Export] Area LOD {lod_obj.name} result: {len(lod_obj.data.polygons)} faces")

    # 诊断材质信息
    log(f"[BN Export] Area LOD {lod_obj.name} materials: {len(lod_obj.material_slots)} slots")
    from collections import Counter
    material_indices = Counter(p.material_index for p in lod_obj.data.polygons)
    log(f"[BN Export]   face material_indices: {dict(material_indices)}")

    clean_mesh(lod_obj)
    return lod_obj


def apply_origin_and_transform(objects, source_obj):
    """设置 Origin 到建筑底部中心，并应用 Rotation & Scale。所有对象共享同一 origin。"""
    src_bbox = [source_obj.matrix_world @ Vector(corner) for corner in source_obj.bound_box]
    min_z = min(v.z for v in src_bbox)
    center_x = (min(v.x for v in src_bbox) + max(v.x for v in src_bbox)) * 0.5
    center_y = (min(v.y for v in src_bbox) + max(v.y for v in src_bbox)) * 0.5

    cursor = bpy.context.scene.cursor
    saved_cursor_loc = cursor.location.copy()
    saved_transform_pivot = bpy.context.scene.tool_settings.transform_pivot_point

    try:
        bpy.context.scene.tool_settings.transform_pivot_point = 'CURSOR'
        for obj in objects:
            cursor.location = (center_x, center_y, min_z)
            bpy.ops.object.select_all(action='DESELECT')
            obj.select_set(True)
            bpy.context.view_layer.objects.active = obj
            bpy.ops.object.origin_set(type='ORIGIN_CURSOR', center='MEDIAN')
            bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    finally:
        cursor.location = saved_cursor_loc
        bpy.context.scene.tool_settings.transform_pivot_point = saved_transform_pivot


def _unpack_images_for_export(objects, temp_dir):
    """为导出对象材质中的打包/无效纹理图像创建临时外部副本。
    不修改原始图像，只将材质节点临时指向副本。
    返回 saved_state 列表，包含 (node, original_image, temp_image) 用于恢复。"""
    from pathlib import Path
    import os

    temp_dir = Path(temp_dir)
    temp_dir.mkdir(parents=True, exist_ok=True)

    saved_state = []  # [(node, original_image, temp_image)]
    seen_images = set()

    for obj in objects:
        if obj.type != 'MESH':
            continue
        for slot in obj.material_slots:
            mat = slot.material
            if mat is None or not mat.use_nodes or mat.node_tree is None:
                continue
            for node in mat.node_tree.nodes:
                if node.type != 'TEX_IMAGE':
                    continue
                img = node.image
                if img is None:
                    continue
                if id(img) in seen_images:
                    continue
                seen_images.add(id(img))

                # 判断是否需要创建临时副本：
                # 1. 打包的图像（packed_file 不为 None）
                # 2. 外部文件引用但文件不存在
                filepath_abs = bpy.path.abspath(img.filepath) if img.filepath else ""
                needs_temp = (img.packed_file is not None) or \
                             (img.source == 'FILE' and img.filepath and not os.path.exists(filepath_abs))

                if not needs_temp:
                    log(f"[BN Export] Image OK (external file exists): {img.name}")
                    continue

                # 创建图像副本并保存为外部文件
                temp_path = temp_dir / f"{img.name}.png"
                counter = 1
                while temp_path.exists():
                    temp_path = temp_dir / f"{img.name}_{counter}.png"
                    counter += 1

                try:
                    # 创建副本（不修改原始图像）
                    img_copy = img.copy()
                    img_copy.filepath_raw = str(temp_path)
                    img_copy.file_format = 'PNG'
                    img_copy.save()
                    img_copy.source = 'FILE'
                    # 移除副本的打包数据（原始图像的打包数据保留）
                    if img_copy.packed_file is not None:
                        img_copy.unpack(method='REMOVE')

                    # 临时将节点指向副本
                    node.image = img_copy
                    saved_state.append((node, img, img_copy))
                    log(f"[BN Export] Created temp image: {img.name} -> {temp_path.name}")
                except Exception as e:
                    log(f"WARNING: [BN Export] Failed to create temp image {img.name}: {e}")

    return saved_state


def _restore_packed_images(saved_state):
    """恢复材质节点指向原始图像，删除临时副本。"""
    for node, original_image, temp_image in saved_state:
        try:
            node.image = original_image
        except Exception as e:
            log(f"WARNING: [BN Export] Failed to restore image: {e}")
        try:
            bpy.data.images.remove(temp_image)
        except Exception:
            pass


def export_to_engine(objects, output_path, engine, fmt):
    """导出对象到引擎格式。隐藏非导出对象，选中导出对象，导出后恢复。"""
    # 诊断日志：打印导出前对象状态
    log(f"[BN Export] export_to_engine: path={output_path}, fmt={fmt}, engine={engine}")
    for i, obj in enumerate(objects):
        face_count = len(obj.data.polygons) if obj.type == 'MESH' else -1
        log(f"[BN Export]   obj[{i}]={obj.name}, type={obj.type}, faces={face_count}, "
              f"mods={len(obj.modifiers)}, hide_viewport={obj.hide_viewport}, "
              f"hide_render={obj.hide_render}, visible_get={obj.visible_get()}")
        # 诊断材质信息
        if obj.type == 'MESH':
            for slot_idx, slot in enumerate(obj.material_slots):
                mat = slot.material
                if mat is None:
                    log(f"[BN Export]     material[{slot_idx}]: None")
                    continue
                log(f"[BN Export]     material[{slot_idx}]: {mat.name}, use_nodes={mat.use_nodes}")
                if mat.use_nodes and mat.node_tree:
                    image_nodes = [n for n in mat.node_tree.nodes if n.type == 'TEX_IMAGE']
                    for img_node in image_nodes:
                        img = img_node.image
                        if img:
                            # 检查文件路径是否有效
                            import os
                            filepath_abs = bpy.path.abspath(img.filepath)
                            file_exists = os.path.exists(filepath_abs) if img.filepath else False
                            log(f"[BN Export]       image: {img.name}, filepath={img.filepath}, "
                                  f"packed={img.packed_file is not None}, "
                                  f"source={img.source}, "
                                  f"file_exists={file_exists}, "
                                  f"size={img.size[0]}x{img.size[1]}")
                        else:
                            log(f"[BN Export]       image node '{img_node.name}': no image assigned")
                    if not image_nodes:
                        log(f"[BN Export]       no image texture nodes (likely procedural material)")

    # 保存并清理导出对象的可见性/渲染隐藏状态（glTF/FBX 会跳过隐藏对象）
    saved_state = []
    for obj in objects:
        saved_state.append((obj, obj.hide_viewport, obj.hide_render))
        obj.hide_viewport = False
        obj.hide_render = False

    # 隐藏所有非导出对象，避免被导出器纳入
    hidden = []
    for obj in bpy.data.objects:
        if obj not in objects and obj.visible_get():
            obj.hide_viewport = True
            hidden.append(obj)
    try:
        # 选中导出对象，取消选中其他对象（use_selection=True 依赖选择状态）
        bpy.ops.object.select_all(action='DESELECT')
        for obj in objects:
            obj.hide_viewport = False
            obj.select_set(True)
        if objects:
            bpy.context.view_layer.objects.active = objects[0]

        # 确认选择状态生效
        selected_meshes = [o for o in bpy.context.selected_objects if o.type == 'MESH']
        log(f"[BN Export]   selected_meshes={len(selected_meshes)}, "
              f"active={bpy.context.view_layer.objects.active.name if bpy.context.view_layer.objects.active else None}")

        if fmt == 'FBX':
            # FBX 导出前：将打包的纹理图像保存为外部临时文件
            # （FBX 导出器不会自动解包，只能复制外部文件）
            from pathlib import Path
            temp_unpack_dir = Path(output_path).parent / "_temp_textures"
            saved_images = _unpack_images_for_export(objects, temp_unpack_dir)

            try:
                bpy.ops.export_scene.fbx(
                    filepath=output_path, use_selection=True,
                    object_types={'MESH'}, use_custom_props=True,
                    axis_forward='-Z',
                    axis_up='Z' if engine == 'UNREAL' else 'Y',
                    path_mode='COPY',
                    embed_textures=False,
                    use_visible=False)
            finally:
                # 恢复图像的原始打包状态
                _restore_packed_images(saved_images)
                # 清理临时目录
                try:
                    import shutil
                    if temp_unpack_dir.exists():
                        shutil.rmtree(temp_unpack_dir)
                except Exception:
                    pass
        elif fmt == 'GLTF':
            bpy.ops.export_scene.gltf(
                filepath=output_path, use_selection=True,
                export_format='GLTF_SEPARATE',
                export_materials='EXPORT',
                export_yup=(engine != 'UNREAL'),
                export_apply=True,
                use_visible=False,
                use_renderable=False,
                export_cameras=False,
                export_lights=False)
        log(f"[BN Export]   export done: {output_path}")
    except Exception as e:
        log(f"ERROR: [BN Export] Export failed: {e}")
        raise
    finally:
        # 恢复导出对象的 hide_viewport/hide_render
        for obj, hv, hr in saved_state:
            try:
                obj.hide_viewport = hv
                obj.hide_render = hr
            except Exception:
                pass
        for obj in hidden:
            obj.hide_viewport = False


def reorganize_gltf_textures(meshes_dir, textures_dir):
    """将 meshes_dir 中的 glTF 纹理文件(.png/.jpg/.jpeg)移动到 textures_dir，
    并修改 .gltf JSON 中的 image.uri 引用为相对路径 ../textures/xxx。
    多个 LOD 引用相同贴图时去重，避免重复存储。
    返回移动的文件数。"""
    import json
    import shutil
    import filecmp
    from pathlib import Path

    meshes_dir = Path(meshes_dir)
    textures_dir = Path(textures_dir)
    textures_dir.mkdir(parents=True, exist_ok=True)

    moved = 0
    TEXTURE_EXTS = {'.png', '.jpg', '.jpeg', '.tga', '.bmp', '.webp'}

    # 维护一个已处理文件的映射：源文件路径 -> textures/ 中的目标文件名
    # 用于多个 LOD 引用相同贴图时去重
    processed_files = {}  # {source_file_name: dest_file_name}

    for gltf_file in meshes_dir.glob('*.gltf'):
        try:
            with open(gltf_file, 'r', encoding='utf-8') as f:
                gltf_data = json.load(f)
        except Exception as e:
            log(f"WARNING: [BN Export] Failed to read {gltf_file.name}: {e}")
            continue

        images = gltf_data.get('images', [])
        if not images:
            continue

        modified = False
        for img in images:
            uri = img.get('uri', '')
            if not uri or uri.startswith('data:'):
                continue  # 嵌入式数据跳过
            img_path = meshes_dir / uri
            if img_path.suffix.lower() not in TEXTURE_EXTS:
                continue

            img_name = img_path.name

            # 源文件不存在，可能已被其他 LOD 移动到 textures/
            if not img_path.is_file():
                # 检查 textures/ 中是否已有同名文件
                existing_dest = textures_dir / img_name
                if existing_dest.is_file():
                    img['uri'] = f"../textures/{img_name}"
                    modified = True
                    log(f"[BN Export] Texture reference updated: {gltf_file.name} -> ../textures/{img_name}")
                else:
                    log(f"WARNING: [BN Export] {gltf_file.name} references {img_name} but file not found")
                continue

            # 检查是否已经处理过相同文件名的贴图
            if img_name in processed_files:
                dest_name = processed_files[img_name]
                # 检查源文件是否与已移动的文件内容相同
                existing_dest = textures_dir / dest_name
                if existing_dest.exists():
                    try:
                        if filecmp.cmp(str(img_path), str(existing_dest), shallow=False):
                            # 相同内容，删除源文件，引用已存在的 textures/ 文件
                            img_path.unlink()
                            img['uri'] = f"../textures/{dest_name}"
                            modified = True
                            log(f"[BN Export] Texture deduplicated: {img_name} -> textures/{dest_name}")
                            continue
                    except Exception:
                        pass
                # 内容不同，需要新文件名
                base = Path(img_name).stem
                suffix = Path(img_name).suffix
                counter = 1
                dest_name = f"{base}_{counter}{suffix}"
                while (textures_dir / dest_name).exists():
                    counter += 1
                    dest_name = f"{base}_{counter}{suffix}"
            else:
                dest_name = img_name

            dest = textures_dir / dest_name
            try:
                shutil.move(str(img_path), str(dest))
                moved += 1
                processed_files[img_name] = dest_name
                img['uri'] = f"../textures/{dest_name}"
                modified = True
                log(f"[BN Export] Texture moved: {img_name} -> textures/{dest_name}")
            except Exception as e:
                log(f"WARNING: [BN Export] Failed to move {img_name}: {e}")

        if modified:
            try:
                with open(gltf_file, 'w', encoding='utf-8') as f:
                    json.dump(gltf_data, f, indent=2)
            except Exception as e:
                log(f"WARNING: [BN Export] Failed to write {gltf_file.name}: {e}")

    return moved


def reorganize_fbx_textures(meshes_dir, textures_dir):
    """将 FBX 导出产生的 .fbm 子目录中的纹理复制到 textures_dir。
    多个 LOD 的 .fbm 目录包含相同纹理时，只保留第一个的原文件，其余用符号链接替代。
    保持 FBX 内部引用（.fbm/xxx.png）仍然有效。
    返回复制的文件数。"""
    import shutil
    import os
    from pathlib import Path

    meshes_dir = Path(meshes_dir)
    textures_dir = Path(textures_dir)
    textures_dir.mkdir(parents=True, exist_ok=True)

    copied = 0
    TEXTURE_EXTS = {'.png', '.jpg', '.jpeg', '.tga', '.bmp', '.webp'}

    # 诊断日志
    log(f"[BN Export] reorganize_fbx_textures: scanning {meshes_dir}")
    for item in meshes_dir.iterdir():
        if item.is_dir():
            log(f"[BN Export]   DIR: {item.name}/")
        else:
            log(f"[BN Export]   FILE: {item.name}")

    # 查找所有 .fbm 目录
    fbm_dirs = sorted([d for d in meshes_dir.glob('*.fbm') if d.is_dir()])
    if not fbm_dirs:
        log(f"[BN Export] No .fbm directories found")
        return 0

    log(f"[BN Export] Found {len(fbm_dirs)} .fbm directories")

    # 第一个 .fbm 目录作为主目录，保留原文件
    primary_fbm = fbm_dirs[0]
    log(f"[BN Export] Primary .fbm: {primary_fbm.name}")

    # 复制主 .fbm 中的纹理到 textures/
    for tex_file in primary_fbm.iterdir():
        if not tex_file.is_file() or tex_file.suffix.lower() not in TEXTURE_EXTS:
            continue
        dest = textures_dir / tex_file.name
        if dest.exists():
            try:
                import filecmp
                if filecmp.cmp(str(tex_file), str(dest), shallow=False):
                    copied += 1
                    continue
            except Exception:
                pass
            base = dest.stem
            suffix = dest.suffix
            counter = 1
            while dest.exists():
                dest = textures_dir / f"{base}_{counter}{suffix}"
                counter += 1
        try:
            shutil.copy2(str(tex_file), str(dest))
            copied += 1
            log(f"[BN Export] Texture copied: {tex_file.name} -> textures/{dest.name}")
        except Exception as e:
            log(f"WARNING: [BN Export] Failed to copy {tex_file.name}: {e}")

    # 其他 .fbm 目录：用符号链接替代重复纹理（去重）
    for fbm_dir in fbm_dirs[1:]:
        log(f"[BN Export] Deduplicating: {fbm_dir.name}")
        for tex_file in list(fbm_dir.iterdir()):
            if not tex_file.is_file() or tex_file.suffix.lower() not in TEXTURE_EXTS:
                continue
            # 检查主 .fbm 中是否有同名文件
            primary_tex = primary_fbm / tex_file.name
            if primary_tex.exists():
                try:
                    import filecmp
                    if filecmp.cmp(str(tex_file), str(primary_tex), shallow=False):
                        # 相同文件，删除并创建符号链接指向主 .fbm
                        tex_file.unlink()
                        link_target = os.path.relpath(str(primary_tex), str(fbm_dir))
                        os.symlink(link_target, str(tex_file))
                        log(f"[BN Export] Deduplicated: {fbm_dir.name}/{tex_file.name} -> symlink")
                        continue
                except Exception as e:
                    log(f"WARNING: [BN Export] Failed to deduplicate {fbm_dir.name}/{tex_file.name}: {e}")
            # 不同文件，复制到 textures/
            dest = textures_dir / tex_file.name
            if dest.exists():
                try:
                    import filecmp
                    if filecmp.cmp(str(tex_file), str(dest), shallow=False):
                        copied += 1
                        continue
                except Exception:
                    pass
                base = dest.stem
                suffix = dest.suffix
                counter = 1
                while dest.exists():
                    dest = textures_dir / f"{base}_{counter}{suffix}"
                    counter += 1
            try:
                shutil.copy2(str(tex_file), str(dest))
                copied += 1
                log(f"[BN Export] Texture copied: {tex_file.name} -> textures/{dest.name}")
            except Exception as e:
                log(f"WARNING: [BN Export] Failed to copy {tex_file.name}: {e}")

    return copied


def _safe_delete_object(obj):
    """安全删除单个临时对象，异常隔离。"""
    if obj is None or obj.name not in bpy.data.objects:
        return
    try:
        bpy.ops.object.select_all(action='DESELECT')
        obj.select_set(True)
        bpy.ops.object.delete()
    except Exception as e:
        log(f"WARNING: Failed to delete {obj.name}: {e}")
        try:
            bpy.data.objects.remove(obj)
        except Exception:
            pass


def _cleanup_orphan_meshes():
    """清理孤立网格数据（删除对象后其 mesh 可能残留）。"""
    for mesh in list(bpy.data.meshes):
        if mesh.users == 0:
            bpy.data.meshes.remove(mesh)

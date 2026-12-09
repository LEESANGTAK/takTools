"""
Author: Tak
Created: 03/04/2025
Updated: 12/09/2026
Contact: chst27@gmail.com

Description:
Extracts a smooth center NURBS curve from selected vertices, CVs, or polygon meshes in Maya
using multi-source geodesic level-set centroids.
"""

import time
import numpy as np
from scipy.spatial import cKDTree
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components, dijkstra
from maya.api import OpenMaya as om
import maya.cmds as cmds


DEFAULT_CURVATURE = 2.0  # Default curvature value for the curve creation
TIME_OUT_THRESHOLD = 3.0  # Time threshold in seconds for the curve creation process
MAX_SAMPLE_POINTS = 1500  # Max points sampled for centerline extraction
MIN_REBUILD_SPANS = 4
MAX_REBUILD_SPANS = 200


def _taubin_smooth(pts, iterations=4, lam=0.5, mu=-0.53):
    """Apply shrinkage-free Taubin smoothing while keeping endpoints fixed."""
    if len(pts) < 4:
        return pts.copy()

    p = pts.copy()
    for _ in range(iterations):
        p_new = p.copy()
        p_new[1:-1] = p[1:-1] + lam * (0.5 * (p[:-2] + p[2:]) - p[1:-1])
        p = p_new
        p_new = p.copy()
        p_new[1:-1] = p[1:-1] + mu * (0.5 * (p[:-2] + p[2:]) - p[1:-1])
        p = p_new
    return p


def _build_connected_knn_graph(points, k=10):
    """Build a single-component k-NN Euclidean distance graph over 3D points."""
    pts = np.asarray(points, dtype=np.float64)
    n = len(pts)
    tree = cKDTree(pts)
    k_use = min(k, n)
    dists, idxs = tree.query(pts, k=k_use)
    if k_use <= 1:
        return csr_matrix((n, n)), 0.0

    src = np.repeat(np.arange(n), k_use - 1)
    dst = idxs[:, 1:].ravel()
    d = dists[:, 1:].ravel()
    eps = 1e-12
    local_sp = float(np.percentile(dists[:, min(2, k_use - 1)], 90))

    w = np.maximum(d, eps)
    rows = np.concatenate([src, dst])
    cols = np.concatenate([dst, src])
    weights = np.concatenate([w, w])
    graph = csr_matrix((weights, (rows, cols)), shape=(n, n))

    # Bridge disconnected components via Prim MST so the entire point cloud is spanned
    n_comp, labels = connected_components(graph, directed=False)
    if n_comp > 1:
        comp_indices = [np.where(labels == c)[0] for c in range(n_comp)]
        connected = {0}
        remaining = set(range(1, n_comp))
        extra_r, extra_c, extra_w = [], [], []
        while remaining:
            conn_pts_idx = np.concatenate([comp_indices[c] for c in connected])
            conn_tree = cKDTree(pts[conn_pts_idx])
            best_d = np.inf
            best_pair = None
            best_comp = None
            for c in remaining:
                c_idx = comp_indices[c]
                cd, ci = conn_tree.query(pts[c_idx], k=1)
                min_pos = int(np.argmin(cd))
                if cd[min_pos] < best_d:
                    best_d = float(cd[min_pos])
                    best_pair = (int(conn_pts_idx[ci[min_pos]]), int(c_idx[min_pos]))
                    best_comp = c
            u, v = best_pair
            ew = max(best_d, eps)
            extra_r.extend([u, v])
            extra_c.extend([v, u])
            extra_w.extend([ew, ew])
            connected.add(best_comp)
            remaining.remove(best_comp)

        rows = np.concatenate([rows, extra_r])
        cols = np.concatenate([cols, extra_c])
        weights = np.concatenate([weights, extra_w])
        graph = csr_matrix((weights, (rows, cols)), shape=(n, n))

    return graph, local_sp


def _detect_and_normalize_split(points, s_coord, local_sp):
    """
    Detect if the far end of a geodesic field splits into multiple spatial branches.
    When split, align each branch's tip coordinate to s_max so unequal branch lengths
    blend smoothly along their true midline without snapping to one tip.
    """
    s_min = float(s_coord.min())
    s_max = float(s_coord.max())
    s_span = max(s_max - s_min, 1e-6)
    s_thresh = s_min + 0.72 * s_span
    far_idx = np.where(s_coord >= s_thresh)[0]
    if len(far_idx) < 8:
        return False, s_coord

    far_pts = points[far_idx]
    tree_all = cKDTree(points)
    d_nn, _ = tree_all.query(points, k=min(4, len(points)))
    med_nn = float(np.median(d_nn[:, -1]))
    rad = max(med_nn * 2.5, local_sp * 1.25)

    tree_far = cKDTree(far_pts)
    pairs = tree_far.query_pairs(r=rad)
    if pairs:
        p_arr = np.array(list(pairs), dtype=np.int64)
        rows = np.concatenate([p_arr[:, 0], p_arr[:, 1]])
        cols = np.concatenate([p_arr[:, 1], p_arr[:, 0]])
        g_far = csr_matrix((np.ones(len(rows)), (rows, cols)), shape=(len(far_pts), len(far_pts)))
    else:
        g_far = csr_matrix((len(far_pts), len(far_pts)))

    n_comp, labels = connected_components(g_far, directed=False)
    counts = np.bincount(labels)
    min_cluster_size = max(5, int(len(far_pts) * 0.15))
    major_cids = [cid for cid in range(n_comp) if counts[cid] >= min_cluster_size]
    if len(major_cids) < 2:
        return False, s_coord

    s_adj = s_coord.copy()
    for cid in major_cids:
        c_global = far_idx[labels == cid]
        c_max = float(s_coord[c_global].max())
        c_span = c_max - s_thresh
        if c_span > 1e-6 and c_max < s_max - 1e-6:
            scale = min((s_max - s_thresh) / c_span, 2.0)
            s_adj[c_global] = s_thresh + (s_coord[c_global] - s_thresh) * scale

    return True, s_adj


def _slice_centerline(pts, s_coord, bb_w, local_sp, curv, w_detour=None):
    """Compute Gaussian-weighted level-set centroids along coordinate s_coord."""
    s_min = float(s_coord.min())
    s_max = float(s_coord.max())
    s_span = max(s_max - s_min, 1e-6)

    sigma_floor = max(local_sp * 0.85, s_span * 0.012)
    sigma_mid = max(bb_w / (curv * 2.2), sigma_floor)
    sigma_tip = min(sigma_mid, max(s_span * 0.025, local_sp * 0.85))

    n_samples = max(20, min(200, int(round(max(curv, 2.0) * 8.0 * (s_span / max(bb_w, 1e-6))))))
    s_grid = np.linspace(s_min, s_max, n_samples)

    dist_to_end = np.minimum(s_grid - s_min, s_max - s_grid)
    sigma_per_sample = np.minimum(sigma_mid, np.maximum(sigma_tip, dist_to_end * 0.5 + sigma_tip))

    diff = s_coord[None, :] - s_grid[:, None]
    w = np.exp(-0.5 * (diff / sigma_per_sample[:, None]) ** 2)
    if w_detour is not None:
        w = w * w_detour[None, :]

    w_sum = w.sum(axis=1, keepdims=True)
    empty = w_sum[:, 0] <= 1e-12
    if np.any(empty):
        nearest = np.argmin(np.abs(diff[empty]), axis=1)
        w[empty] = 0.0
        w[empty, nearest] = 1.0
        w_sum = w.sum(axis=1, keepdims=True)

    curve_pts = (w @ pts) / w_sum
    return _taubin_smooth(curve_pts, iterations=3)


def extract_centerline_points(points, curvature=DEFAULT_CURVATURE, root_pos=None):
    """
    Extract ordered centerline points using multi-source end-cap geodesic level-set centroids.

    Automatically detects Y-like split branches at the far end and normalizes branch
    tips so the centerline passes smoothly between split strands instead of hugging one side.
    """
    pts = np.asarray(points, dtype=np.float64)
    n = len(pts)
    if n < 2:
        return pts.copy()

    bb_w = float(np.max(pts.max(axis=0) - pts.min(axis=0)))
    if bb_w <= 1e-9:
        return pts[:2].copy()

    curv = max(float(curvature), 0.01)

    # 1. Connected k-NN graph
    graph, local_sp = _build_connected_knn_graph(pts, k=10)

    # 2. Double Dijkstra to locate approximate geodesic diameter endpoints
    d0 = dijkstra(graph, directed=False, indices=0)
    end_a = int(np.argmax(np.where(np.isfinite(d0), d0, -1.0)))
    ga_init = dijkstra(graph, directed=False, indices=end_a)
    end_b = int(np.argmax(np.where(np.isfinite(ga_init), ga_init, -1.0)))
    d_ab_init = float(ga_init[end_b])
    if d_ab_init <= 1e-9:
        return pts[:2].copy()

    # 3. Multi-source end-cap geodesic fields so slices align orthogonally at wide ends
    cap_b = np.where(ga_init >= d_ab_init * 0.95)[0]
    gb = dijkstra(graph, directed=False, indices=cap_b, min_only=True)
    d_ba = float(np.max(np.where(np.isfinite(gb), gb, 0.0)))
    cap_a = np.where(gb >= d_ba * 0.95)[0]
    ga = dijkstra(graph, directed=False, indices=cap_a, min_only=True)
    d_ab = float(np.max(np.where(np.isfinite(ga), ga, 0.0)))
    if d_ab <= 1e-9:
        return pts[:2].copy()

    # 4. Detect split branches from either end and choose appropriate geodesic coordinate
    split_a, ga_norm = _detect_and_normalize_split(pts, ga, local_sp)
    split_b, gb_norm = _detect_and_normalize_split(pts, gb, local_sp)

    def _symmetric_with_detour(g_start, g_end):
        coord = 0.5 * (g_start - g_end + d_ab)
        span = max(float(coord.max() - coord.min()), 1e-6)
        excess = np.maximum(0.0, (g_start + g_end) - float(np.percentile(g_start + g_end, 20)))
        med_exc = float(np.median(excess))
        detour_scale = max(med_exc * 2.0, span * 0.15, 1e-6)
        detour_w = np.exp(-0.5 * (excess / detour_scale) ** 2)
        return coord, detour_w

    w_detour = None
    if root_pos is not None:
        rp = np.asarray(root_pos, dtype=np.float64)
        da = float(np.linalg.norm(pts[cap_a].mean(axis=0) - rp))
        db = float(np.linalg.norm(pts[cap_b].mean(axis=0) - rp))
        if da <= db:
            if split_a:
                s_coord = ga_norm
            else:
                s_coord, w_detour = _symmetric_with_detour(ga, gb)
        else:
            if split_b:
                s_coord = gb_norm
            else:
                s_coord, w_detour = _symmetric_with_detour(gb, ga)
    elif split_b and not split_a:
        s_coord = gb_norm
    elif split_a and not split_b:
        s_coord = ga_norm
    else:
        s_coord, w_detour = _symmetric_with_detour(ga, gb)

    # 5. Curvature-controlled geodesic slice centroids
    return _slice_centerline(pts, s_coord, bb_w, local_sp, curv, w_detour=w_detour)


def create_nurbs_curve_from_points(points):
    """
    Creates a NURBS curve in Maya from the given points.

    Args:
    - points (np.array): Array of points in the format [[x1, y1, z1], [x2, y2, z2], ...].
    """
    pts = np.asarray(points, dtype=np.float64)
    if len(pts) < 2:
        return None

    # Remove consecutive duplicate points while preserving order
    seg_lens = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    keep = np.concatenate([[True], seg_lens > 1e-6])
    unique_pts = pts[keep]

    if len(unique_pts) < 2:
        return None

    total_len = float(np.sum(np.linalg.norm(np.diff(unique_pts, axis=0), axis=1)))
    if total_len < 1e-6:
        return None

    # Upsample to 4 points if only 2-3 unique points exist so degree-3 curve can be created
    if len(unique_pts) < 4:
        cum = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(unique_pts, axis=0), axis=1))])
        s_new = np.linspace(0.0, cum[-1], 4)
        unique_pts = np.column_stack([np.interp(s_new, cum, unique_pts[:, k]) for k in range(3)])

    curve_points = [(float(point[0]), float(point[1]), float(point[2])) for point in unique_pts]
    crv = cmds.curve(p=curve_points, d=3)

    return crv


def showGUI():
    if cmds.window('centerCurveWin', exists=True):
        cmds.deleteUI('centerCurveWin')

    cmds.window('centerCurveWin', title="Center Curve of Points", mnb=False, mxb=False)
    cmds.columnLayout(adjustableColumn=True)

    cmds.rowColumnLayout(numberOfColumns=2, columnWidth=[(1, 100), (2, 100)])
    cmds.text(
        label='Curvature:',
        annotation=(
            'Higher value follows tighter curves with more spans.\n'
            'Lower value creates a smoother curve with fewer spans.\n'
            f'Default is {DEFAULT_CURVATURE}'
        ),
    )
    cmds.floatField('curvatureFltFld', min=0.01, value=DEFAULT_CURVATURE, precision=2)

    cmds.setParent('..')
    cmds.rowColumnLayout(numberOfColumns=3, columnWidth=[(1, 100), (2, 100)])
    cmds.text(label='Root Locator:', annotation='This locator is for right direction of the curves.\nPlace the locator at the desired starting point for the curves such as the center of the skull.')
    cmds.textField('rootLocTxtFld')
    cmds.button(
        label='<<',
        command='sels = cmds.ls(sl=True); cmds.textField("rootLocTxtFld", e=True, text=sels[0]) if sels else None',
        annotation='Select a locator to set as root locator.',
    )

    cmds.setParent('..')
    cmds.button(label='Create Curve', command=main)

    cmds.showWindow('centerCurveWin')


def main(*args):
    # Get user input
    curvature = cmds.floatField('curvatureFltFld', q=True, value=True)
    rootLocator = cmds.textField('rootLocTxtFld', q=True, text=True)

    centerCurves = create_from_selection(curvature, rootLocator)
    if centerCurves:
        cmds.select(centerCurves, r=True)


def create_from_selection(curvature=DEFAULT_CURVATURE, rootLocator=None):
    centerCurves = []

    # Filter selected vertices and meshes
    sels = cmds.ls(sl=True, fl=True)
    selected_vertices = cmds.filterExpand(sels, sm=[28, 31])
    selected_meshes = cmds.filterExpand(sels, sm=12)

    # End process if has no selected vertices or meshes
    if not selected_vertices and not selected_meshes:
        cmds.error("Please select vertices or a meshe(s).")
        return centerCurves

    if cmds.window('centerCrvProgWin', exists=True):
        cmds.deleteUI('centerCrvProgWin')

    # Create progress window
    cmds.window('centerCrvProgWin', title='Creating center curves...', mnb=False, mxb=False)
    cmds.columnLayout(adj=True)
    cmds.progressBar('progBar', isMainProgressBar=True, beginProgress=True, isInterruptable=True, w=300)
    cmds.showWindow('centerCrvProgWin')

    try:
        # Process for the selected vertices
        if selected_vertices:
            centerCrv = createCurve(curvature, rootLocator, selected_vertices)
            if not centerCrv:
                cmds.warning("Can't create a curve from selected vertices.")
                return centerCurves
            centerCurves.append(centerCrv)

        # Process for the selected meshes
        if selected_meshes:
            cmds.progressBar('progBar', e=True, min=0, max=len(selected_meshes))
            noCurveMeshes = []

            # Process first pass for the meshes
            for mesh in selected_meshes:
                if cmds.progressBar('progBar', q=True, isCancelled=True):
                    break

                vertices = cmds.ls(cmds.polyListComponentConversion(mesh, toVertex=True), flatten=True)
                centerCrv = createCurve(curvature, rootLocator, vertices)
                if centerCrv:
                    centerCurves.append(centerCrv)
                else:
                    noCurveMeshes.append(mesh)

            # Process for the meshes that could not create curve
            if noCurveMeshes:
                cmds.window('centerCrvProgWin', e=True, title='Creating center curves for error meshes.')
                cmds.progressBar('progBar', e=True, min=0, max=len(noCurveMeshes))

                noCurveMeshesRemesh = noCurveMeshes
                noCurveMeshes = []

                for noCrvMeshRemesh in noCurveMeshesRemesh:
                    if cmds.progressBar('progBar', q=True, isCancelled=True):
                        break

                    remesh = cmds.polyRemesh(
                        noCrvMeshRemesh,
                        constructionHistory=1,
                        maxEdgeLength=1,
                        useRelativeValues=1,
                        collapseThreshold=20,
                        smoothStrength=0,
                        tessellateBorders=1,
                        interpolationType=2
                    )

                    vertices = cmds.ls(cmds.polyListComponentConversion(noCrvMeshRemesh, toVertex=True), flatten=True)
                    centerCrv = createCurve(curvature, rootLocator, vertices)
                    if centerCrv:
                        centerCurves.append(centerCrv)
                    else:
                        noCurveMeshes.append(noCrvMeshRemesh)

                    cmds.delete(remesh)

            # User feedback for the final error meshes
            if noCurveMeshes:
                if not cmds.objExists('noCurveMeshes_set'):
                    cmds.sets(noCurveMeshes, n='noCurveMeshes_set')
                else:
                    cmds.sets(noCurveMeshes, forceElement='noCurveMeshes_set')
                cmds.warning("Could not create curves for the following meshes: {}\nCheck the 'noCurveMeshes_set' object set.".format(", ".join(noCurveMeshes)))
    finally:
        # End progress bar and clean up UI even on early return or error
        if cmds.progressBar('progBar', exists=True):
            cmds.progressBar('progBar', e=True, endProgress=True)
        if cmds.window('centerCrvProgWin', exists=True):
            cmds.deleteUI('centerCrvProgWin')

    return centerCurves


def createCurve(curvature, rootLocator, vertices):
    if cmds.progressBar('progBar', exists=True):
        cmds.progressBar('progBar', e=True, step=1)

    crv = None

    arcLength = 0.0
    minArcLen = 0.001
    tempCurvature = max(float(curvature), 0.01)
    start_time = time.time()
    attempts = 0
    max_attempts = 6

    while arcLength < minArcLen and attempts < max_attempts:
        if tempCurvature < 0.01:
            break

        if attempts > 0 and (time.time() - start_time) > TIME_OUT_THRESHOLD:
            break

        crv = create(vertices, tempCurvature, rootLocator=rootLocator)
        if crv:
            arcLength = cmds.arclen(crv, ch=False)
            if arcLength < minArcLen:
                cmds.delete(crv)
                crv = None

        if arcLength >= minArcLen:
            break

        tempCurvature *= 0.7
        attempts += 1

    if crv:
        crv = post_process_curve(vertices, crv, rootLocator, curvature=tempCurvature)

    return crv


def create(vertices=[], curvature=DEFAULT_CURVATURE, rootLocator=None):
    if not vertices or len(vertices) < 2:
        return None

    # Batch query world positions for performance; fall back per-component if needed
    points = None
    try:
        flat_pos = cmds.xform(vertices, q=True, ws=True, t=True)
        if flat_pos and len(flat_pos) == len(vertices) * 3:
            points = np.asarray(flat_pos, dtype=np.float64).reshape(-1, 3)
    except Exception:
        points = None

    if points is None:
        points = np.asarray([cmds.pointPosition(vertex, w=True) for vertex in vertices], dtype=np.float64)

    if len(points) < 2:
        return None

    curv = max(float(curvature), 0.01)

    # Get bounding box width for selected vertices
    bb_w = float(np.max(points.max(axis=0) - points.min(axis=0)))
    if bb_w <= 1e-6:
        return None

    # Uniformly downsample only when vertex count exceeds MAX_SAMPLE_POINTS
    if len(points) > MAX_SAMPLE_POINTS:
        sample_idx = np.linspace(0, len(points) - 1, MAX_SAMPLE_POINTS, dtype=int)
        sub_points = points[sample_idx]
    else:
        sub_points = points

    root_pos = None
    if rootLocator and cmds.objExists(rootLocator):
        root_pos = cmds.xform(rootLocator, q=True, ws=True, t=True)

    # Extract centerline via multi-source geodesic level-set centroids
    center_points = extract_centerline_points(sub_points, curvature=curv, root_pos=root_pos)

    # Create NURBS curve from centerline points
    return create_nurbs_curve_from_points(center_points)


def post_process_curve(vertices, curve, rootLocator=None, curvature=None):
    # Reverse curve if curve is upside down from the root locator
    if rootLocator and cmds.objExists(rootLocator):
        cvs = cmds.ls('{}.cv[*]'.format(curve), fl=True)
        rootCvPoint = om.MPoint(cmds.xform(cvs[0], q=True, ws=True, t=True))
        endCvPoint = om.MPoint(cmds.xform(cvs[-1], q=True, ws=True, t=True))
        locPoint = om.MPoint(cmds.xform(rootLocator, q=True, ws=True, t=True))

        locToRootCvLen = (rootCvPoint - locPoint).length()
        locToEndCvLen = (endCvPoint - locPoint).length()

        if locToRootCvLen > locToEndCvLen:
            cmds.reverseCurve(curve, ch=False, rpo=True)

    # Compute dynamic span count proportional to curvature and curve-to-bbox length ratio
    if curvature is not None:
        bb = cmds.exactWorldBoundingBox(vertices)
        bb_w = max(bb[3] - bb[0], bb[4] - bb[1], bb[5] - bb[2])
        arc_len = cmds.arclen(curve, ch=False)
        target_spans = int(round(2.0 * float(curvature) * (arc_len / max(bb_w, 1e-6))))
        target_spans = max(MIN_REBUILD_SPANS, min(MAX_REBUILD_SPANS, target_spans))
    else:
        cur_spans = cmds.getAttr('{}.spans'.format(curve)) if cmds.attributeQuery('spans', node=curve, exists=True) else 8
        target_spans = max(MIN_REBUILD_SPANS, min(MAX_REBUILD_SPANS, int(cur_spans)))

    # Rebuild curve to make it uniform and smooth without erasing high-curvature detail
    cmds.rebuildCurve(curve, rpo=1, rt=0, end=1, kr=0, kcp=0, kep=1, kt=0, s=target_spans, d=3)
    cmds.select(curve, r=True)

    # Rename curve to match the mesh name
    objs = cmds.ls(vertices, o=True)
    parents = cmds.listRelatives(objs[0], p=True)
    mesh = parents[0] if parents else objs[0]
    niceName = cmds.rename(curve, '{}_centerCurve'.format(mesh))

    return niceName

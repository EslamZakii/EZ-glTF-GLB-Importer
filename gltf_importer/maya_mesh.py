"""Create a Maya polygon mesh from MeshData using OpenMaya 2 (fast, no history)."""
import maya.api.OpenMaya as om
from maya import cmds


def _face_vertex_arrays(data, values):
    """Collect per-face-vertex entries for the source vertices that have a value."""
    picked, faces, verts = [], om.MIntArray(), om.MIntArray()
    for corner, src in enumerate(data.corner_src):
        value = values[src]
        if value is None:
            continue
        picked.append(value)
        faces.append(corner // 3)
        verts.append(data.face_connects[corner])
    return picked, faces, verts


def _apply_uvs(fn, data, counts):
    uv_ids = om.MIntArray(data.corner_src)
    existing = fn.getUVSetNames()
    for index, (name, us, vs) in enumerate(data.uv_sets):
        if index == 0 and existing:
            name = existing[0]
        elif name not in existing:
            name = fn.createUVSet(name)
        fn.setUVs(om.MFloatArray(us), om.MFloatArray(vs), name)
        fn.assignUVs(counts, uv_ids, name)


def _apply_normals(fn, data, shape_path):
    if data.normals is None:
        cmds.polySoftEdge(shape_path, angle=0, constructionHistory=False)  # glTF: flat when absent
        return
    normals, faces, verts = _face_vertex_arrays(data, data.normals)
    if normals:
        fn.setFaceVertexNormals(om.MVectorArray([om.MVector(*n) for n in normals]), faces, verts)


def _apply_colors(fn, data):
    if data.colors is None:
        return False
    colors, faces, verts = _face_vertex_arrays(data, data.colors)
    if not colors:
        return False
    fn.createColorSet("colorSet1", True)
    fn.setCurrentColorSetName("colorSet1")
    fn.setFaceVertexColors(om.MColorArray([om.MColor(c) for c in colors]), faces, verts)
    return True


def create_mesh(data, parent_obj, name):
    """Build the mesh shape under ``parent_obj`` (a transform MObject). Returns the shape's full path.

    Raises RuntimeError if Maya rejects the topology (caller may retry unwelded).
    """
    if data.face_count == 0:
        raise RuntimeError("mesh has no triangles")
    points = om.MFloatPointArray([om.MFloatPoint(p[0], p[1], p[2]) for p in data.points])
    counts = om.MIntArray([3] * data.face_count)
    fn = om.MFnMesh()
    shape_obj = fn.create(points, counts, om.MIntArray(data.face_connects), parent=parent_obj)
    fn.setName(name + "Shape")
    shape_path = om.MDagPath.getAPathTo(shape_obj).fullPathName()
    try:
        if data.uv_sets:
            _apply_uvs(fn, data, counts)
        _apply_normals(fn, data, shape_path)
        has_colors = _apply_colors(fn, data)
        no_materials = all(material is None for material, _, _ in data.face_ranges)
        if has_colors and no_materials:
            cmds.setAttr(shape_path + ".displayColors", True)
        fn.updateSurface()
    except RuntimeError:
        cmds.delete(shape_path)  # never leave a half-built shape behind before a retry
        raise
    return shape_path

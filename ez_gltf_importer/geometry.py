"""Turn decoded glTF primitives into one Maya-ready polygon description.

Pure Python (no Maya). All primitives of a glTF mesh are merged into a single
polygon mesh; each primitive keeps its own face range so it can get its own
material. Vertices sharing the exact same position can be welded so the Maya
mesh is connected (glTF splits vertices at every UV / normal seam).
"""
from typing import Dict, List, Optional, Sequence, Tuple

Vec3 = Tuple[float, float, float]


class MeshData(object):
    """Plain container handed to the Maya mesh builder."""

    def __init__(self) -> None:
        self.points: List[Vec3] = []              # welded, scaled positions
        self.face_connects: List[int] = []         # 3 welded vertex ids per triangle
        self.corner_src: List[int] = []            # source (combined glTF) vertex per face-vertex
        self.uv_sets: List[Tuple[str, List[float], List[float]]] = []  # indexed by source vertex
        self.normals: Optional[List[Optional[Vec3]]] = None  # indexed by source vertex
        self.colors: Optional[List[Optional[Tuple[float, float, float, float]]]] = None
        self.face_ranges: List[Tuple[Optional[int], int, int]] = []  # (material, first, end)
        self.vertex_weights: Optional[List[Dict[int, float]]] = None  # per welded vertex
        self.skipped_faces = 0

    @property
    def face_count(self) -> int:
        return len(self.face_connects) // 3


def _extend_optional(target: list, values: Optional[Sequence], count: int) -> bool:
    if values is None or len(values) < count:
        target.extend([None] * count)
        return False
    target.extend(values[:count])
    return True


def _vertex_weights(prim: dict, count: int) -> List[Dict[int, float]]:
    result: List[Dict[int, float]] = [dict() for _ in range(count)]
    for joints, weights in zip(prim.get("joints", []), prim.get("weights", [])):
        for v in range(min(count, len(joints), len(weights))):
            for joint, weight in zip(joints[v], weights[v]):
                if weight > 0.0:
                    joint = int(joint)
                    result[v][joint] = result[v].get(joint, 0.0) + float(weight)
    return result


def _to_rgba(color: Optional[Sequence[float]]) -> Optional[Tuple[float, float, float, float]]:
    if color is None:
        return None
    if len(color) == 3:
        return (float(color[0]), float(color[1]), float(color[2]), 1.0)
    return (float(color[0]), float(color[1]), float(color[2]), float(color[3]))


class _Combined(object):
    """All primitives concatenated into one source-vertex index space."""

    def __init__(self) -> None:
        self.positions: List[Sequence[float]] = []
        self.normals: List[Optional[Vec3]] = []
        self.uv0: List[Optional[Tuple[float, float]]] = []
        self.uv1: List[Optional[Tuple[float, float]]] = []
        self.colors: List[Optional[Tuple[float, float, float, float]]] = []
        self.weights: List[Dict[int, float]] = []
        self.has = {"normals": False, "uv0": False, "uv1": False, "colors": False, "weights": False}
        self.prim_tris: List[Tuple[Optional[int], List[Tuple[int, int, int]]]] = []

    def add(self, prim: dict) -> None:
        base = len(self.positions)
        count = len(prim["positions"])
        self.positions.extend(prim["positions"])
        self.has["normals"] |= _extend_optional(self.normals, prim.get("normals"), count)
        self.has["uv0"] |= _extend_optional(self.uv0, prim.get("uv0"), count)
        self.has["uv1"] |= _extend_optional(self.uv1, prim.get("uv1"), count)
        colors = prim.get("colors")
        rgba = [_to_rgba(c) for c in colors] if colors is not None else None
        self.has["colors"] |= _extend_optional(self.colors, rgba, count)
        if prim.get("joints"):
            self.has["weights"] = True
        self.weights.extend(_vertex_weights(prim, count))
        tris = [
            (a + base, b + base, c + base)
            for a, b, c in prim["triangles"]
            if 0 <= a < count and 0 <= b < count and 0 <= c < count
        ]
        self.prim_tris.append((prim.get("material"), tris))


def _weld(
    positions: List[Sequence[float]], weights: Optional[List[Dict[int, float]]], scale: float, weld: bool
) -> Tuple[List[Vec3], List[int]]:
    """Merge vertices with identical positions (and identical skin weights, if any)."""
    points: List[Vec3] = []
    remap: List[int] = []
    lookup: Dict[tuple, int] = {}
    for src, pos in enumerate(positions):
        xyz = (float(pos[0]), float(pos[1]), float(pos[2]))
        key = xyz + tuple(sorted(weights[src].items())) if weights is not None else xyz
        index = lookup.get(key) if weld else None
        if index is None:
            index = len(points)
            points.append((xyz[0] * scale, xyz[1] * scale, xyz[2] * scale))
            if weld:
                lookup[key] = index
        remap.append(index)
    return points, remap


def _uv_set(name: str, uvs: List[Optional[Tuple[float, float]]]) -> Tuple[str, List[float], List[float]]:
    us = [uv[0] if uv is not None else 0.0 for uv in uvs]
    vs = [1.0 - uv[1] if uv is not None else 0.0 for uv in uvs]  # glTF origin is top-left
    return name, us, vs


def build_mesh_data(prims: List[dict], scale: float = 1.0, weld: bool = True) -> MeshData:
    """Merge decoded primitives (see GltfDocument.read_primitive) into MeshData."""
    combined = _Combined()
    for prim in prims:
        combined.add(prim)

    data = MeshData()
    skin_weights = combined.weights if combined.has["weights"] else None
    data.points, remap = _weld(combined.positions, skin_weights, scale, weld)

    for material, tris in combined.prim_tris:
        first = data.face_count
        for a, b, c in tris:
            wa, wb, wc = remap[a], remap[b], remap[c]
            if wa == wb or wb == wc or wa == wc:
                data.skipped_faces += 1
                continue
            data.face_connects.extend((wa, wb, wc))
            data.corner_src.extend((a, b, c))
        if data.face_count > first:
            data.face_ranges.append((material, first, data.face_count))

    if combined.has["uv0"]:
        data.uv_sets.append(_uv_set("map1", combined.uv0))
    if combined.has["uv1"]:
        data.uv_sets.append(_uv_set("map2", combined.uv1))
    if combined.has["normals"]:
        data.normals = combined.normals
    if combined.has["colors"]:
        data.colors = combined.colors
    if combined.has["weights"]:
        data.vertex_weights = [dict() for _ in data.points]
        filled = [False] * len(data.points)
        for src, welded in enumerate(remap):
            if not filled[welded]:
                data.vertex_weights[welded] = combined.weights[src]
                filled[welded] = True
    return data

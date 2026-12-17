"""Generate small synthetic glTF/GLB files used by the tests.

Run directly to write samples:  python tests/make_samples.py <out_dir>
"""
import base64
import json
import math
import os
import struct
import sys
import zlib


def make_png(width=4, height=4):
    """Tiny RGBA checkerboard PNG (no third-party deps)."""
    rows = b""
    for y in range(height):
        row = b"\x00"
        for x in range(width):
            row += b"\xff\x80\x20\xff" if (x + y) % 2 else b"\x20\x80\xff\xff"
        rows += row

    def chunk(tag, payload):
        body = tag + payload
        return struct.pack(">I", len(payload)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


class BufferBuilder(object):
    """Accumulates binary data plus bufferViews / accessors for one buffer."""

    def __init__(self, doc):
        self.doc = doc
        self.data = bytearray()
        doc.setdefault("bufferViews", [])
        doc.setdefault("accessors", [])

    def _align(self):
        while len(self.data) % 4:
            self.data += b"\x00"

    def view(self, raw, target=None):
        self._align()
        view = {"buffer": 0, "byteOffset": len(self.data), "byteLength": len(raw)}
        if target:
            view["target"] = target
        self.data += raw
        self.doc["bufferViews"].append(view)
        return len(self.doc["bufferViews"]) - 1

    def accessor(self, values, ctype, atype, fmt, normalized=False, minmax=False):
        flat = [c for v in values for c in (v if isinstance(v, (tuple, list)) else (v,))]
        raw = struct.pack("<%d%s" % (len(flat), fmt), *flat)
        acc = {"bufferView": self.view(raw), "componentType": ctype, "count": len(values), "type": atype}
        if normalized:
            acc["normalized"] = True
        if minmax:
            acc["min"] = [min(v[i] for v in values) for i in range(3)]
            acc["max"] = [max(v[i] for v in values) for i in range(3)]
        self.doc["accessors"].append(acc)
        return len(self.doc["accessors"]) - 1


def _cube():
    faces = [
        ((0, 0, 1), [(-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)]),
        ((0, 0, -1), [(1, -1, -1), (-1, -1, -1), (-1, 1, -1), (1, 1, -1)]),
        ((1, 0, 0), [(1, -1, 1), (1, -1, -1), (1, 1, -1), (1, 1, 1)]),
        ((-1, 0, 0), [(-1, -1, -1), (-1, -1, 1), (-1, 1, 1), (-1, 1, -1)]),
        ((0, 1, 0), [(-1, 1, 1), (1, 1, 1), (1, 1, -1), (-1, 1, -1)]),
        ((0, -1, 0), [(-1, -1, -1), (1, -1, -1), (1, -1, 1), (-1, -1, 1)]),
    ]
    pos, nrm, uvs, idx = [], [], [], []
    for normal, corners in faces:
        base = len(pos)
        for corner, uv in zip(corners, [(0, 1), (1, 1), (1, 0), (0, 0)]):
            pos.append(tuple(c * 0.5 for c in corner))
            nrm.append(normal)
            uvs.append(uv)
        idx += [base, base + 1, base + 2, base, base + 2, base + 3]
    return pos, nrm, uvs, idx


def write_glb(path, doc, binary):
    json_bytes = json.dumps(doc).encode("utf-8")
    json_bytes += b" " * ((4 - len(json_bytes) % 4) % 4)
    binary = bytes(binary) + b"\x00" * ((4 - len(binary) % 4) % 4)
    total = 12 + 8 + len(json_bytes) + 8 + len(binary)
    with open(path, "wb") as handle:
        handle.write(struct.pack("<III", 0x46546C67, 2, total))
        handle.write(struct.pack("<II", len(json_bytes), 0x4E4F534A) + json_bytes)
        handle.write(struct.pack("<II", len(binary), 0x004E4942) + binary)


def make_textured_cube_glb(path):
    doc = {"asset": {"version": "2.0"}, "scene": 0}
    buf = BufferBuilder(doc)
    pos, nrm, uvs, idx = _cube()
    p_acc = buf.accessor(pos, 5126, "VEC3", "f", minmax=True)
    n_acc = buf.accessor(nrm, 5126, "VEC3", "f")
    uv_acc = buf.accessor(uvs, 5126, "VEC2", "f")
    i_acc = buf.accessor(idx, 5123, "SCALAR", "H")
    image_view = buf.view(make_png())
    half = math.sqrt(0.5)
    doc.update({
        "scenes": [{"nodes": [0]}],
        "nodes": [{"name": "Cube", "mesh": 0, "translation": [0, 1, 0], "rotation": [0, half, 0, half]}],
        "meshes": [{"name": "CubeMesh", "primitives": [{
            "attributes": {"POSITION": p_acc, "NORMAL": n_acc, "TEXCOORD_0": uv_acc},
            "indices": i_acc, "material": 0}]}],
        "materials": [{"name": "Checker", "pbrMetallicRoughness": {
            "baseColorTexture": {"index": 0}, "metallicFactor": 0.0, "roughnessFactor": 0.6},
            "emissiveFactor": [0.1, 0.0, 0.0]}],
        "textures": [{"source": 0}],
        "images": [{"name": "checker", "bufferView": image_view, "mimeType": "image/png"}],
        "buffers": [{"byteLength": len(buf.data)}],
    })
    write_glb(path, doc, buf.data)


def _z_quat(degrees):
    half = math.radians(degrees) / 2.0
    return (0.0, 0.0, math.sin(half), math.cos(half))


def make_skinned_gltf(path):
    """Vertical 2-bone strip with a skin and one rotation + translation animation (.gltf + .bin)."""
    doc = {"asset": {"version": "2.0"}, "scene": 0}
    buf = BufferBuilder(doc)
    pos, joints, weights, idx = [], [], [], []
    for row in range(3):
        y = float(row)
        pos += [(-0.25, y, 0.0), (0.25, y, 0.0)]
        joint_weight = [(1.0, 0.0), (0.5, 0.5), (0.0, 1.0)][row]
        joints += [(0, 1, 0, 0)] * 2
        weights += [joint_weight + (0.0, 0.0)] * 2
    for row in range(2):
        b = row * 2
        idx += [b, b + 1, b + 3, b, b + 3, b + 2]
    p_acc = buf.accessor(pos, 5126, "VEC3", "f", minmax=True)
    j_acc = buf.accessor(joints, 5121, "VEC4", "B")
    w_acc = buf.accessor(weights, 5126, "VEC4", "f")
    i_acc = buf.accessor(idx, 5123, "SCALAR", "H")
    identity = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)
    ibm_tip = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, -1, 0, 1)  # joint "Tip" sits at y=1
    ibm_acc = buf.accessor([identity, ibm_tip], 5126, "MAT4", "f")
    times = buf.accessor([0.0, 0.5, 1.0], 5126, "SCALAR", "f")
    rot_acc = buf.accessor([_z_quat(0), _z_quat(45), _z_quat(90)], 5126, "VEC4", "f")
    tr_acc = buf.accessor([(0, 0, 0), (0.5, 0, 0), (1, 0, 0)], 5126, "VEC3", "f")
    doc.update({
        "scenes": [{"nodes": [0, 1]}],
        "nodes": [
            {"name": "Strip", "mesh": 0, "skin": 0},
            {"name": "Root", "children": [2]},
            {"name": "Tip", "translation": [0, 1, 0]},
        ],
        "meshes": [{"primitives": [{"attributes": {
            "POSITION": p_acc, "JOINTS_0": j_acc, "WEIGHTS_0": w_acc}, "indices": i_acc}]}],
        "skins": [{"joints": [1, 2], "inverseBindMatrices": ibm_acc, "skeleton": 1}],
        "animations": [{"name": "Bend", "samplers": [
            {"input": times, "output": rot_acc, "interpolation": "LINEAR"},
            {"input": times, "output": tr_acc, "interpolation": "STEP"}],
            "channels": [
                {"sampler": 0, "target": {"node": 2, "path": "rotation"}},
                {"sampler": 1, "target": {"node": 1, "path": "translation"}}]}],
    })
    bin_name = os.path.splitext(os.path.basename(path))[0] + ".bin"
    doc["buffers"] = [{"uri": bin_name, "byteLength": len(buf.data)}]
    with open(os.path.join(os.path.dirname(path), bin_name), "wb") as handle:
        handle.write(buf.data)
    with open(path, "w") as handle:
        json.dump(doc, handle, indent=1)


def make_strip_sparse_gltf(path):
    """Triangle strip, normalized ubyte colors and a sparse accessor, embedded as a data URI."""
    doc = {"asset": {"version": "2.0"}}
    buf = BufferBuilder(doc)
    pos = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0), (0, 2, 0), (1, 2, 0)]
    p_acc = buf.accessor(pos, 5126, "VEC3", "f", minmax=True)
    c_acc = buf.accessor([(255, 0, 0, 255)] * 6, 5121, "VEC4", "B", normalized=True)
    sparse_idx = buf.view(struct.pack("<H", 5))
    sparse_val = buf.view(struct.pack("<3f", 1.0, 3.0, 0.0))
    doc["accessors"][p_acc]["sparse"] = {
        "count": 1,
        "indices": {"bufferView": sparse_idx, "componentType": 5123},
        "values": {"bufferView": sparse_val},
    }
    doc["accessors"][p_acc]["max"] = [1, 3, 0]
    doc.update({
        "nodes": [{"name": "Strip", "mesh": 0, "scale": [2, 2, 2]}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": p_acc, "COLOR_0": c_acc}, "mode": 5}]}],
        "buffers": [{"byteLength": len(buf.data),
                     "uri": "data:application/octet-stream;base64," + base64.b64encode(bytes(buf.data)).decode()}],
    })
    with open(path, "w") as handle:
        json.dump(doc, handle)


def make_all(out_dir):
    if not os.path.isdir(out_dir):
        os.makedirs(out_dir)
    paths = {
        "cube": os.path.join(out_dir, "textured_cube.glb"),
        "skinned": os.path.join(out_dir, "skinned_anim.gltf"),
        "strip": os.path.join(out_dir, "strip_sparse.gltf"),
    }
    make_textured_cube_glb(paths["cube"])
    make_skinned_gltf(paths["skinned"])
    make_strip_sparse_gltf(paths["strip"])
    return paths


if __name__ == "__main__":
    for key, value in make_all(sys.argv[1] if len(sys.argv) > 1 else "samples").items():
        sys.stdout.write("%s: %s\n" % (key, value))

"""Pure-Python glTF 2.0 / GLB reader.

No Maya dependency, so it can be unit-tested with any Python 3.7+.
Reads JSON, binary buffers (GLB chunk, external .bin, data URIs),
typed accessors (incl. normalized + sparse) and embedded images.
"""
import base64
import json
import os
import struct
from urllib.parse import unquote

GLB_MAGIC = 0x46546C67  # b"glTF"
CHUNK_JSON = 0x4E4F534A
CHUNK_BIN = 0x004E4942

COMPONENT_FORMATS = {
    5120: ("b", 1),
    5121: ("B", 1),
    5122: ("h", 2),
    5123: ("H", 2),
    5125: ("I", 4),
    5126: ("f", 4),
}
NORMALIZE_DIVISORS = {5120: 127.0, 5121: 255.0, 5122: 32767.0, 5123: 65535.0, 5125: 4294967295.0}
TYPE_SIZES = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}

MODE_TRIANGLES = 4
MODE_TRIANGLE_STRIP = 5
MODE_TRIANGLE_FAN = 6

SUPPORTED_EXTENSIONS = {
    "KHR_texture_transform",
    "KHR_materials_emissive_strength",
    "KHR_materials_unlit",
    "KHR_mesh_quantization",
    "EXT_texture_webp",  # decoded to PNG with Maya's Qt (see image_convert.py)
}
UNSUPPORTED_HINTS = {
    "KHR_draco_mesh_compression": "Draco-compressed geometry",
    "EXT_meshopt_compression": "meshopt-compressed geometry",
    "KHR_texture_basisu": "KTX2/Basis textures",
}
MIME_EXTENSIONS = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "image/ktx2": ".ktx2"}


class GltfError(Exception):
    """Raised for unreadable or unsupported glTF content."""


def _decode_data_uri(uri):
    header, _, payload = uri.partition(",")
    mime = header[5:].split(";")[0]
    if ";base64" not in header:
        return unquote(payload).encode("latin-1"), mime
    try:
        return base64.b64decode(payload), mime
    except (ValueError, TypeError) as exc:
        raise GltfError("Invalid base64 data URI: %s" % exc)


def _parse_glb(raw):
    if len(raw) < 12:
        raise GltfError("File is too small to be a GLB.")
    magic, version, length = struct.unpack_from("<III", raw, 0)
    if magic != GLB_MAGIC:
        raise GltfError("Not a GLB file (bad magic header).")
    if version != 2:
        raise GltfError("GLB version %d is not supported (only glTF 2.0)." % version)
    offset, json_chunk, bin_chunk = 12, None, None
    end = min(length, len(raw))
    while offset + 8 <= end:
        chunk_len, chunk_type = struct.unpack_from("<II", raw, offset)
        data = raw[offset + 8: offset + 8 + chunk_len]
        if chunk_type == CHUNK_JSON and json_chunk is None:
            json_chunk = data
        elif chunk_type == CHUNK_BIN and bin_chunk is None:
            bin_chunk = data
        offset += 8 + chunk_len
    if json_chunk is None:
        raise GltfError("GLB has no JSON chunk.")
    return json_chunk, bin_chunk


def _group(flat, size):
    if size == 1:
        return flat
    it = iter(flat)
    return list(zip(*[it] * size))


class GltfDocument(object):
    """A loaded glTF asset: parsed JSON plus resolved binary buffers."""

    def __init__(self, data, buffers, base_dir, source_path=""):
        self.json = data
        self.buffers = buffers
        self.base_dir = base_dir
        self.source_path = source_path
        self._accessor_cache = {}
        self._check_version()
        self._check_extensions()

    # ------------------------------------------------------------------ loading
    @classmethod
    def load(cls, path):
        if not os.path.isfile(path):
            raise GltfError("File not found: %s" % path)
        with open(path, "rb") as handle:
            raw = handle.read()
        base_dir = os.path.dirname(os.path.abspath(path))
        glb_bin = None
        if raw[:4] == b"glTF":
            json_bytes, glb_bin = _parse_glb(raw)
        else:
            json_bytes = raw
        try:
            data = json.loads(json_bytes.decode("utf-8-sig"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise GltfError("Invalid glTF JSON: %s" % exc)
        if not isinstance(data, dict):
            raise GltfError("Invalid glTF JSON: top level is not an object.")
        buffers = cls._load_buffers(data, base_dir, glb_bin)
        return cls(data, buffers, base_dir, path)

    @staticmethod
    def _load_buffers(data, base_dir, glb_bin):
        buffers = []
        for index, buf in enumerate(data.get("buffers", [])):
            uri = buf.get("uri")
            if uri is None:
                if glb_bin is None:
                    raise GltfError("Buffer %d has no uri and there is no GLB binary chunk." % index)
                buffers.append(glb_bin)
            elif uri.startswith("data:"):
                buffers.append(_decode_data_uri(uri)[0])
            else:
                full = os.path.join(base_dir, unquote(uri))
                if not os.path.isfile(full):
                    raise GltfError("Missing buffer file: %s" % full)
                with open(full, "rb") as handle:
                    buffers.append(handle.read())
        return buffers

    def _check_version(self):
        version = str(self.json.get("asset", {}).get("version", "2.0"))
        if not version.startswith("2"):
            raise GltfError("glTF version %s is not supported (only 2.x)." % version)

    def _check_extensions(self):
        missing = [ext for ext in self.json.get("extensionsRequired", []) if ext not in SUPPORTED_EXTENSIONS]
        if missing:
            names = ", ".join("%s (%s)" % (ext, UNSUPPORTED_HINTS.get(ext, "unsupported")) for ext in missing)
            raise GltfError(
                "This file requires extensions the importer cannot decode: %s. "
                "Re-export it without them (e.g. from Blender)." % names
            )

    # ----------------------------------------------------------------- helpers
    def items(self, key):
        return self.json.get(key, [])

    def buffer_view_bytes(self, index):
        view = self.items("bufferViews")[index]
        buf = self.buffers[view["buffer"]]
        start = view.get("byteOffset", 0)
        return buf[start: start + view["byteLength"]]

    def read_accessor(self, index):
        """Return accessor data: list of scalars, or list of tuples for VEC/MAT types."""
        if index in self._accessor_cache:
            return self._accessor_cache[index]
        acc = self.items("accessors")[index]
        try:
            fmt, comp_size = COMPONENT_FORMATS[acc["componentType"]]
            ncomp = TYPE_SIZES[acc["type"]]
        except KeyError:
            raise GltfError("Accessor %d has an unknown component type or type." % index)
        count = acc["count"]
        flat = self._read_flat(acc, fmt, comp_size, ncomp, count)
        if "sparse" in acc:
            self._apply_sparse(acc["sparse"], flat, fmt, ncomp)
        if acc.get("normalized") and acc["componentType"] != 5126:
            divisor = NORMALIZE_DIVISORS[acc["componentType"]]
            flat = [max(v / divisor, -1.0) for v in flat]
        result = _group(flat, ncomp)
        self._accessor_cache[index] = result
        return result

    def _read_flat(self, acc, fmt, comp_size, ncomp, count):
        if "bufferView" not in acc:
            return [0] * (count * ncomp)
        view = self.items("bufferViews")[acc["bufferView"]]
        buf = self.buffers[view["buffer"]]
        start = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
        elem_size = comp_size * ncomp
        stride = view.get("byteStride") or elem_size
        try:
            if stride == elem_size:
                return list(struct.unpack_from("<%d%s" % (count * ncomp, fmt), buf, start))
            elem = struct.Struct("<%d%s" % (ncomp, fmt))
            flat = []
            for i in range(count):
                flat.extend(elem.unpack_from(buf, start + i * stride))
            return flat
        except struct.error as exc:
            raise GltfError("Accessor reads past the end of its buffer: %s" % exc)

    def _apply_sparse(self, sparse, flat, fmt, ncomp):
        count = sparse["count"]
        idx_info, val_info = sparse["indices"], sparse["values"]
        idx_fmt = COMPONENT_FORMATS[idx_info["componentType"]][0]
        idx_bytes = self.buffer_view_bytes(idx_info["bufferView"])
        val_bytes = self.buffer_view_bytes(val_info["bufferView"])
        try:
            indices = struct.unpack_from("<%d%s" % (count, idx_fmt), idx_bytes, idx_info.get("byteOffset", 0))
            values = struct.unpack_from("<%d%s" % (count * ncomp, fmt), val_bytes, val_info.get("byteOffset", 0))
        except struct.error as exc:
            raise GltfError("Sparse accessor reads past the end of its buffer: %s" % exc)
        count_total = len(flat) // ncomp
        for n, target in enumerate(indices):
            if target >= count_total:
                raise GltfError("Sparse accessor index %d is out of range (count %d)." % (target, count_total))
            flat[target * ncomp:(target + 1) * ncomp] = values[n * ncomp:(n + 1) * ncomp]

    # ------------------------------------------------------------------- scene
    def scene_root_nodes(self):
        scenes = self.items("scenes")
        if scenes:
            index = self.json.get("scene", 0)
            scene = scenes[index] if 0 <= index < len(scenes) else scenes[0]
            return list(scene.get("nodes", []))
        children = set()
        for node in self.items("nodes"):
            children.update(node.get("children", []))
        return [i for i in range(len(self.items("nodes"))) if i not in children]

    def joint_node_indices(self):
        joints = set()
        for skin in self.items("skins"):
            joints.update(skin.get("joints", []))
        return joints

    # ---------------------------------------------------------------- geometry
    def read_primitive(self, prim):
        """Decode one mesh primitive into a dict of plain Python lists.

        Returns None for non-triangle primitives (points / lines).
        """
        mode = prim.get("mode", MODE_TRIANGLES)
        if mode not in (MODE_TRIANGLES, MODE_TRIANGLE_STRIP, MODE_TRIANGLE_FAN):
            return None
        attrs = prim.get("attributes", {})
        if "POSITION" not in attrs:
            return None
        positions = self.read_accessor(attrs["POSITION"])
        if "indices" in prim:
            indices = list(self.read_accessor(prim["indices"]))
        else:
            indices = list(range(len(positions)))
        out = {
            "positions": positions,
            "triangles": triangulate(indices, mode),
            "material": prim.get("material"),
        }
        for key, name in (("normals", "NORMAL"), ("uv0", "TEXCOORD_0"), ("uv1", "TEXCOORD_1"), ("colors", "COLOR_0")):
            out[key] = self.read_accessor(attrs[name]) if name in attrs else None
        out["joints"] = [self.read_accessor(attrs[k]) for k in ("JOINTS_0", "JOINTS_1") if k in attrs]
        out["weights"] = [self.read_accessor(attrs[k]) for k in ("WEIGHTS_0", "WEIGHTS_1") if k in attrs]
        return out

    # ------------------------------------------------------------------ images
    def image_source(self, index):
        """Return (bytes_or_None, file_path_or_None, extension) for an image."""
        image = self.items("images")[index]
        uri = image.get("uri")
        if uri is not None and uri.startswith("data:"):
            payload, mime = _decode_data_uri(uri)
            return payload, None, MIME_EXTENSIONS.get(mime, ".png")
        if uri is not None:
            path = os.path.normpath(os.path.join(self.base_dir, unquote(uri)))
            return None, path, os.path.splitext(path)[1] or ".png"
        if "bufferView" in image:
            ext = MIME_EXTENSIONS.get(image.get("mimeType", ""), ".png")
            return bytes(self.buffer_view_bytes(image["bufferView"])), None, ext
        raise GltfError("Image %d has neither a uri nor a bufferView." % index)


def triangulate(indices, mode):
    """Convert an index list of the given primitive mode into triangle triples."""
    if mode == MODE_TRIANGLES:
        usable = len(indices) - len(indices) % 3
        return [tuple(indices[i:i + 3]) for i in range(0, usable, 3)]
    tris = []
    if mode == MODE_TRIANGLE_STRIP:
        for i in range(len(indices) - 2):
            if i % 2 == 0:
                tris.append((indices[i], indices[i + 1], indices[i + 2]))
            else:
                tris.append((indices[i + 1], indices[i], indices[i + 2]))
    elif mode == MODE_TRIANGLE_FAN:
        for i in range(1, len(indices) - 1):
            tris.append((indices[i], indices[i + 1], indices[0]))
    return tris

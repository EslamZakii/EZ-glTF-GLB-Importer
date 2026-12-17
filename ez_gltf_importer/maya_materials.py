"""glTF PBR metallic-roughness materials -> Maya standardSurface shading networks."""
import os
import re
import tempfile

from maya import cmds

from ez_gltf_importer.gltf_reader import GltfError
from ez_gltf_importer.image_convert import CONVERTIBLE, convert_to_png

DEFAULT_SG = "initialShadingGroup"
PLACE2D_ATTRS = (
    "coverage", "translateFrame", "rotateFrame", "mirrorU", "mirrorV", "stagger", "wrapU", "wrapV",
    "repeatUV", "offset", "rotateUV", "noiseUV", "vertexUvOne", "vertexUvTwo", "vertexUvThree",
    "vertexCameraOne",
)
SRGB_CANDIDATES = ("sRGB - Texture", "sRGB Encoded Rec.709 (sRGB)", "sRGB")
RAW_CANDIDATES = ("Raw", "Utility - Raw", "Data")


def safe_name(name, fallback):
    cleaned = re.sub(r"[^0-9A-Za-z_]", "_", name or "")
    if not cleaned or cleaned[0].isdigit():
        cleaned = "%s_%s" % (fallback, cleaned) if cleaned else fallback
    return cleaned


def _same_bytes(path, payload):
    if not os.path.isfile(path) or os.path.getsize(path) != len(payload):
        return False
    with open(path, "rb") as handle:
        return handle.read() == payload


def _pick_color_space(candidates):
    try:
        names = cmds.colorManagementPrefs(query=True, inputSpaceNames=True) or []
    except RuntimeError:
        return None
    for candidate in candidates:
        if candidate in names:
            return candidate
    key = candidates[0].split()[0].lower()
    return next((n for n in names if key in n.lower()), None)


class MaterialBuilder(object):
    """Creates (and caches) one shading group per glTF material."""

    def __init__(self, doc, texture_dir, log):
        self.doc = doc
        self.texture_dir = texture_dir
        self.log = log
        self._shading_groups = {}
        self._image_paths = {}
        self._srgb = _pick_color_space(SRGB_CANDIDATES)
        self._raw = _pick_color_space(RAW_CANDIDATES)

    # ------------------------------------------------------------- textures
    def _writable_texture_dir(self):
        for folder in (self.texture_dir, os.path.join(tempfile.gettempdir(), "ez_gltf_importer_textures")):
            try:
                if not os.path.isdir(folder):
                    os.makedirs(folder)
                return folder
            except OSError:
                continue
        raise GltfError("Cannot create a folder for embedded textures.")

    def image_path(self, image_index):
        if image_index in self._image_paths:
            return self._image_paths[image_index]
        payload, path, ext = self.doc.image_source(image_index)
        if payload is None and ext.lower() in CONVERTIBLE and os.path.isfile(path):
            with open(path, "rb") as handle:  # external .webp: convert it like an embedded one
                payload = handle.read()
        if payload is not None:
            image = self.doc.items("images")[image_index]
            fallback = os.path.splitext(os.path.basename(path))[0] if path else "image"
            # index in the name: exporters often reuse image names inside one file
            stem = "%s_%d" % (safe_name(image.get("name") or fallback, "image"), image_index)
            path = self._store(payload, ext, os.path.join(self._writable_texture_dir(), stem))
        elif not os.path.isfile(path):
            self.log("Warning: texture file not found: %s" % path)
        if path.lower().endswith(".ktx2"):
            self.log("Warning: Maya cannot display KTX2 textures: %s" % path)
        self._image_paths[image_index] = path.replace("\\", "/")
        return self._image_paths[image_index]

    def _store(self, payload, ext, stem):
        """Write image bytes next to the model; formats Maya can't read are converted to PNG."""
        if ext.lower() in CONVERTIBLE:
            png = stem + ".png"
            error = convert_to_png(payload, ext, png)
            if error is None:
                return png
            self.log("Warning: could not convert %s texture to PNG: %s" % (ext, error))
        path = stem + ext
        if not _same_bytes(path, payload):
            with open(path, "wb") as handle:
                handle.write(payload)
        return path

    def _file_node(self, tex_info, name, color_data):
        texture = self.doc.items("textures")[tex_info["index"]]
        source = texture.get("source")
        if source is None:
            source = (texture.get("extensions", {}).get("EXT_texture_webp", {}) or {}).get("source")
        if source is None:
            return None
        file_node = cmds.shadingNode("file", asTexture=True, isColorManaged=True, name=name)
        place = cmds.shadingNode("place2dTexture", asUtility=True, name=name + "_place2d")
        for attr in PLACE2D_ATTRS:
            cmds.connectAttr("%s.%s" % (place, attr), "%s.%s" % (file_node, attr), force=True)
        cmds.connectAttr(place + ".outUV", file_node + ".uvCoord", force=True)
        cmds.connectAttr(place + ".outUvFilterSize", file_node + ".uvFilterSize", force=True)
        cmds.setAttr(file_node + ".fileTextureName", self.image_path(source), type="string")
        space = self._srgb if color_data else self._raw
        if space:
            cmds.setAttr(file_node + ".ignoreColorSpaceFileRules", True)
            cmds.setAttr(file_node + ".colorSpace", space, type="string")
        self._apply_texture_transform(tex_info, place)
        if tex_info.get("texCoord", 0) not in (0, None):
            self.log("Note: %s uses UV set %d (map%d); link it in the UV Linking editor if needed."
                     % (name, tex_info["texCoord"], tex_info["texCoord"] + 1))
        return file_node

    @staticmethod
    def _apply_texture_transform(tex_info, place):
        transform = tex_info.get("extensions", {}).get("KHR_texture_transform")
        if not transform:
            return
        su, sv = transform.get("scale", [1.0, 1.0])
        ou, ov = transform.get("offset", [0.0, 0.0])
        cmds.setAttr(place + ".repeatUV", su, sv, type="double2")
        cmds.setAttr(place + ".offset", ou, 1.0 - sv - ov, type="double2")  # V is flipped in Maya

    # ------------------------------------------------------------ materials
    def shading_group(self, material_index):
        if material_index is None:
            return DEFAULT_SG
        if material_index not in self._shading_groups:
            self._shading_groups[material_index] = self._build(material_index)
        return self._shading_groups[material_index]

    def _build(self, index):
        mat = self.doc.items("materials")[index]
        name = safe_name(mat.get("name"), "gltfMaterial%d" % index)
        try:
            shader = cmds.shadingNode("standardSurface", asShader=True, name=name)
            self._setup_standard_surface(shader, mat, name)
        except RuntimeError:
            shader = cmds.shadingNode("lambert", asShader=True, name=name)
            self._setup_lambert(shader, mat, name)
        sg = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=name + "SG")
        cmds.connectAttr(shader + ".outColor", sg + ".surfaceShader", force=True)
        return sg

    def _setup_standard_surface(self, shader, mat, name):
        pbr = mat.get("pbrMetallicRoughness", {})
        base = pbr.get("baseColorFactor", [1.0, 1.0, 1.0, 1.0])
        exts = mat.get("extensions", {})
        cmds.setAttr(shader + ".base", 1.0)
        cmds.setAttr(shader + ".baseColor", base[0], base[1], base[2], type="double3")
        cmds.setAttr(shader + ".metalness", pbr.get("metallicFactor", 1.0))
        cmds.setAttr(shader + ".specularRoughness", pbr.get("roughnessFactor", 1.0))

        base_tex = None
        if "baseColorTexture" in pbr:
            base_tex = self._file_node(pbr["baseColorTexture"], name + "_baseColor", True)
            if base_tex:
                cmds.setAttr(base_tex + ".colorGain", base[0], base[1], base[2], type="double3")
                cmds.connectAttr(base_tex + ".outColor", shader + ".baseColor", force=True)

        if "metallicRoughnessTexture" in pbr:
            mr = self._file_node(pbr["metallicRoughnessTexture"], name + "_metalRough", False)
            if mr:
                cmds.setAttr(mr + ".colorGain", 1.0, pbr.get("roughnessFactor", 1.0),
                             pbr.get("metallicFactor", 1.0), type="double3")
                cmds.connectAttr(mr + ".outColorG", shader + ".specularRoughness", force=True)
                cmds.connectAttr(mr + ".outColorB", shader + ".metalness", force=True)

        if "normalTexture" in mat:
            normal = self._file_node(mat["normalTexture"], name + "_normal", False)
            if normal:
                bump = cmds.shadingNode("bump2d", asUtility=True, name=name + "_bump")
                cmds.setAttr(bump + ".bumpInterp", 1)  # tangent-space normals
                cmds.setAttr(bump + ".bumpDepth", mat["normalTexture"].get("scale", 1.0))
                cmds.connectAttr(normal + ".outAlpha", bump + ".bumpValue", force=True)
                cmds.connectAttr(bump + ".outNormal", shader + ".normalCamera", force=True)

        self._setup_emission(shader, mat, name, exts)
        self._setup_alpha(shader, mat, base, base_tex)
        if "KHR_materials_unlit" in exts:
            cmds.setAttr(shader + ".base", 0.0)
            cmds.setAttr(shader + ".specular", 0.0)
            cmds.setAttr(shader + ".emission", 1.0)
            if base_tex:
                cmds.connectAttr(base_tex + ".outColor", shader + ".emissionColor", force=True)
            else:
                cmds.setAttr(shader + ".emissionColor", base[0], base[1], base[2], type="double3")

    def _setup_emission(self, shader, mat, name, exts):
        factor = mat.get("emissiveFactor", [0.0, 0.0, 0.0])
        strength = exts.get("KHR_materials_emissive_strength", {}).get("emissiveStrength", 1.0)
        has_texture = "emissiveTexture" in mat
        if not has_texture and not any(factor):
            return
        cmds.setAttr(shader + ".emission", strength)
        cmds.setAttr(shader + ".emissionColor", factor[0], factor[1], factor[2], type="double3")
        if has_texture:
            emissive = self._file_node(mat["emissiveTexture"], name + "_emissive", True)
            if emissive:
                cmds.setAttr(emissive + ".colorGain", factor[0], factor[1], factor[2], type="double3")
                cmds.connectAttr(emissive + ".outColor", shader + ".emissionColor", force=True)

    @staticmethod
    def _setup_alpha(shader, mat, base, base_tex):
        if mat.get("alphaMode", "OPAQUE") == "OPAQUE":
            return
        if base_tex:
            cmds.setAttr(base_tex + ".alphaGain", base[3] if len(base) > 3 else 1.0)
            for channel in "RGB":
                cmds.connectAttr(base_tex + ".outAlpha", "%s.opacity%s" % (shader, channel), force=True)
        elif len(base) > 3:
            cmds.setAttr(shader + ".opacity", base[3], base[3], base[3], type="double3")

    def _setup_lambert(self, shader, mat, name):
        pbr = mat.get("pbrMetallicRoughness", {})
        base = pbr.get("baseColorFactor", [1.0, 1.0, 1.0, 1.0])
        cmds.setAttr(shader + ".color", base[0], base[1], base[2], type="double3")
        if "baseColorTexture" in pbr:
            tex = self._file_node(pbr["baseColorTexture"], name + "_baseColor", True)
            if tex:
                cmds.connectAttr(tex + ".outColor", shader + ".color", force=True)

    # ------------------------------------------------------------ assignment
    def assign(self, shape_path, face_ranges):
        groups = {}
        for material, first, end in face_ranges:
            groups.setdefault(self.shading_group(material), []).append((first, end - 1))
        if len(groups) == 1:
            cmds.sets(shape_path, edit=True, forceElement=next(iter(groups)))
            return
        for sg, ranges in groups.items():
            faces = ["%s.f[%d:%d]" % (shape_path, a, b) for a, b in ranges]
            cmds.sets(faces, edit=True, forceElement=sg)

"""Builds a Maya scene from a glTF document: hierarchy, meshes, materials, skins, animation."""
import os
import time

import maya.api.OpenMaya as om
from maya import cmds

from ez_gltf_importer import maya_anim, maya_mesh, maya_skin
from ez_gltf_importer.geometry import build_mesh_data
from ez_gltf_importer.gltf_reader import GltfDocument
from ez_gltf_importer.maya_materials import MaterialBuilder, safe_name
from ez_gltf_importer.options import ImportOptions

SUPPORTED_SUFFIXES = (".glb", ".gltf")


def default_log(message):
    if message.startswith("Warning:"):
        om.MGlobal.displayWarning("EZ glTF Importer: " + message[len("Warning:"):].strip())
    else:
        om.MGlobal.displayInfo("EZ glTF Importer: " + message)


def _path(obj):
    return om.MDagPath.getAPathTo(obj).fullPathName()


class _SceneBuilder(object):
    def __init__(self, doc, options, log):
        self.doc = doc
        self.options = options
        self.log = log
        self.scale = options.scale
        self.node_objs = {}
        self.joints = doc.joint_node_indices() if options.skins else set()
        self.pending_skins = []
        self.mesh_cache = {}
        self.mesh_count = 0
        self.root_obj = None
        stem = os.path.splitext(os.path.basename(doc.source_path))[0]
        texture_dir = os.path.join(doc.base_dir, safe_name(stem, "gltf") + "_textures")
        self.materials = MaterialBuilder(doc, texture_dir, log) if options.materials else None

    # ---------------------------------------------------------------- nodes
    def build(self, root_name):
        self.root_obj = om.MFnDagNode().create("transform", root_name)
        nodes = self.doc.items("nodes")
        stack = [(index, self.root_obj) for index in reversed(self.doc.scene_root_nodes())]
        while stack:
            index, parent = stack.pop()
            if index in self.node_objs or not 0 <= index < len(nodes):
                continue  # cycles / bad indices
            obj = self._create_node(index, nodes[index], parent)
            stack.extend((child, obj) for child in reversed(nodes[index].get("children", [])))
        self._bind_skins()
        return _path(self.root_obj)

    def _create_node(self, index, node, parent):
        kind = "joint" if index in self.joints else "transform"
        name = safe_name(node.get("name"), "node%d" % index)
        obj = om.MFnDagNode().create(kind, name, parent)
        self.node_objs[index] = obj
        self._set_local_transform(obj, node)
        if kind == "joint":
            om.MFnDependencyNode(obj).findPlug("segmentScaleCompensate", False).setBool(False)
        if "mesh" in node:
            self._create_node_mesh(node, obj, name)
        if "camera" in node:
            self.log("Note: camera on node '%s' skipped (cameras are not imported)." % name)
        return obj

    def _set_local_transform(self, obj, node):
        fn = om.MFnTransform(obj)
        if "matrix" in node:
            values = [float(v) for v in node["matrix"]]
            values[12:15] = [v * self.scale for v in values[12:15]]
            fn.setTransformation(om.MTransformationMatrix(om.MMatrix(values)))
            return
        if "translation" in node:
            fn.setTranslation(om.MVector(*[v * self.scale for v in node["translation"]]), om.MSpace.kTransform)
        if "rotation" in node:
            fn.setRotation(om.MQuaternion(*node["rotation"]).normal(), om.MSpace.kTransform)
        if "scale" in node:
            fn.setScale([float(v) for v in node["scale"]])

    # --------------------------------------------------------------- meshes
    def _create_node_mesh(self, node, node_obj, name):
        skinned = self.options.skins and "skin" in node
        parent = node_obj
        if skinned:
            # glTF ignores a skinned mesh node's own transform: put it at the root, identity.
            parent = om.MFnDagNode().create("transform", name + "_skinned", self.root_obj)
        result = self._create_mesh(node["mesh"], parent, name)
        if result and skinned:
            self.pending_skins.append((node["skin"], _path(parent), result[0], result[1]))

    def _mesh_data(self, mesh_index, weld):
        key = (mesh_index, weld)
        if key not in self.mesh_cache:
            mesh = self.doc.items("meshes")[mesh_index]
            prims = []
            for prim in mesh.get("primitives", []):
                decoded = self.doc.read_primitive(prim)
                if decoded is None:
                    self.log("Note: skipped a non-triangle primitive in mesh %d." % mesh_index)
                    continue
                if prim.get("targets"):
                    self.log("Note: morph targets in mesh %d are not imported." % mesh_index)
                prims.append(decoded)
            self.mesh_cache[key] = build_mesh_data(prims, self.scale, weld)
        return self.mesh_cache[key]

    def _create_mesh(self, mesh_index, parent, name):
        weld = self.options.merge_vertices
        data = self._mesh_data(mesh_index, weld)
        if data.face_count == 0:
            self.log("Warning: mesh '%s' has no triangles; skipped." % name)
            return None
        try:
            shape = maya_mesh.create_mesh(data, parent, name)
        except RuntimeError as exc:
            if not weld:
                self.log("Warning: could not build mesh '%s': %s" % (name, exc))
                return None
            self.log("Mesh '%s' rejected after merging vertices (%s); retrying unmerged." % (name, exc))
            data = self._mesh_data(mesh_index, False)
            try:
                shape = maya_mesh.create_mesh(data, parent, name)
            except RuntimeError as exc2:
                self.log("Warning: could not build mesh '%s': %s" % (name, exc2))
                return None
        if self.materials:
            self.materials.assign(shape, data.face_ranges)
        else:
            cmds.sets(shape, edit=True, forceElement="initialShadingGroup")
        self.mesh_count += 1
        return shape, data

    # ---------------------------------------------------------------- skins
    def _bind_skins(self):
        if not self.pending_skins:
            return
        joint_paths = {i: _path(self.node_objs[i]) for i in self.joints if i in self.node_objs}
        for skin_index, transform, shape, data in self.pending_skins:
            maya_skin.bind_skin(self.doc, skin_index, transform, shape, data, joint_paths, self.scale, self.log)


def _to_frames(seconds):
    return om.MTime(seconds, om.MTime.kSeconds).asUnits(om.MTime.uiUnit())


def _apply_timeline(root, anim_result, options):
    start, end, clips = anim_result
    text = "; ".join("%s: %g-%g" % (name, _to_frames(a), _to_frames(b)) for name, a, b in clips)
    cmds.addAttr(root, longName="gltfClips", dataType="string")
    cmds.setAttr(root + ".gltfClips", text, type="string")
    if options.set_timeline and end > start:
        first, last = _to_frames(start), _to_frames(end)
        cmds.playbackOptions(minTime=first, maxTime=last, animationStartTime=first, animationEndTime=last)
        cmds.currentTime(first)
    return text


def _remove_new_nodes(nodes_before):
    for node in [n for n in cmds.ls(long=True) if n not in nodes_before]:
        if not cmds.objExists(node):  # already removed together with its parent
            continue
        try:
            cmds.delete(node)
        except RuntimeError as exc:
            om.MGlobal.displayWarning("EZ glTF Importer: could not clean up %s: %s" % (node, exc))


def import_gltf(path, options=None, log=None):
    """Import ``path`` (.glb / .gltf). Returns the full path of the created root group."""
    log = log or default_log
    options = (options or ImportOptions()).validated()
    if not path.lower().endswith(SUPPORTED_SUFFIXES):
        raise ValueError("Not a .glb / .gltf file: %s" % path)
    started = time.time()
    doc = GltfDocument.load(path)

    undo_was_on = cmds.undoInfo(query=True, state=True)
    cmds.undoInfo(stateWithoutFlush=False)  # API-created nodes are not undoable; avoid a broken undo queue
    gui = not cmds.about(batch=True)
    if gui:
        cmds.waitCursor(state=True)
    nodes_before = set(cmds.ls(long=True))
    try:
        builder = _SceneBuilder(doc, options, log)
        stem = os.path.splitext(os.path.basename(path))[0]
        root = builder.build(safe_name(stem, "gltf") + "_gltf")
        cmds.addAttr(root, longName="gltfSource", dataType="string")
        cmds.setAttr(root + ".gltfSource", path.replace("\\", "/"), type="string")
        anim_result = maya_anim.import_animations(doc, builder.node_objs, options, log)
        clip_text = _apply_timeline(root, anim_result, options) if anim_result else ""
    except Exception:
        _remove_new_nodes(nodes_before)  # undo is off, so clean up a half-built import ourselves
        raise
    finally:
        if gui:
            cmds.waitCursor(state=False)
        cmds.undoInfo(stateWithoutFlush=undo_was_on)

    cmds.select(root, replace=True)
    log("Imported '%s': %d mesh(es), %d joint(s)%s in %.1fs."
        % (os.path.basename(path), builder.mesh_count, len(builder.joints),
           (", animation " + clip_text) if clip_text else "", time.time() - started))
    return root

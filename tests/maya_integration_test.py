"""End-to-end test inside Maya. Run with mayapy (set MAYA_APP_DIR to a temp folder first):

    mayapy tests/maya_integration_test.py
"""
import base64
import json
import os
import shutil
import struct
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import maya.standalone  # noqa: E402

maya.standalone.initialize(name="python")

from maya import cmds, mel  # noqa: E402

import make_samples  # noqa: E402
from ez_gltf_importer import drop_hook  # noqa: E402
from ez_gltf_importer.importer import import_gltf  # noqa: E402
from ez_gltf_importer.options import ImportOptions  # noqa: E402

LOG = []


def log(message):
    LOG.append(message)


def world_point(mesh, index):
    return cmds.pointPosition("%s.vtx[%d]" % (mesh, index), world=True)


class MayaImportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="gltf_maya_")
        cls.paths = make_samples.make_all(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        cmds.file(new=True, force=True)
        del LOG[:]

    def assertVecAlmostEqual(self, actual, expected, places=3):
        for a, e in zip(actual, expected):
            self.assertAlmostEqual(a, e, places=places, msg="%s != %s" % (actual, expected))

    def test_textured_cube(self):
        root = import_gltf(self.paths["cube"], ImportOptions(), log)
        meshes = cmds.listRelatives(root, allDescendents=True, type="mesh", fullPath=True)
        self.assertEqual(len(meshes), 1)
        self.assertEqual(cmds.polyEvaluate(meshes[0], vertex=True), 8)  # 24 split verts welded
        self.assertEqual(cmds.polyEvaluate(meshes[0], face=True), 12)
        self.assertEqual(cmds.polyEvaluate(meshes[0], uvcoord=True), 24)
        cube = cmds.listRelatives(meshes[0], parent=True, fullPath=True)[0]
        self.assertVecAlmostEqual(cmds.getAttr(cube + ".translate")[0], (0, 100, 0))
        self.assertVecAlmostEqual(cmds.getAttr(cube + ".rotate")[0], (0, 90, 0))
        sg = cmds.listConnections(meshes[0], type="shadingEngine")[0]
        shader = cmds.listConnections(sg + ".surfaceShader")[0]
        self.assertEqual(cmds.nodeType(shader), "standardSurface")
        tex = cmds.listConnections(shader + ".baseColor", type="file")[0]
        tex_path = cmds.getAttr(tex + ".fileTextureName")
        self.assertTrue(os.path.isfile(tex_path), tex_path)
        self.assertIn("textured_cube_textures", tex_path)
        self.assertAlmostEqual(cmds.getAttr(shader + ".specularRoughness"), 0.6, places=4)
        self.assertGreater(cmds.getAttr(shader + ".emission"), 0.0)

    def test_skinned_animation_matches_gltf_math(self):
        root = import_gltf(self.paths["skinned"], ImportOptions(), log)
        joints = cmds.ls(cmds.listRelatives(root, allDescendents=True, fullPath=True), type="joint", long=True)
        self.assertEqual(len(joints), 2)
        mesh = cmds.ls(cmds.listRelatives(root, allDescendents=True, fullPath=True), type="mesh", long=True)[0]
        self.assertTrue(cmds.ls(cmds.listHistory(mesh), type="skinCluster"))
        fps = mel.eval("currentTimeUnitToFPS")
        self.assertAlmostEqual(cmds.playbackOptions(q=True, maxTime=True), fps, places=3)

        cmds.currentTime(0)
        self.assertVecAlmostEqual(world_point(mesh, 4), (-25, 200, 0))  # rest pose untouched
        cmds.currentTime(fps)  # t = 1 s: root moved +1 m in X, tip bent 90 deg about Z
        self.assertVecAlmostEqual(world_point(mesh, 4), (0, 75, 0))
        self.assertVecAlmostEqual(world_point(mesh, 0), (75, 0, 0))

        cmds.currentTime(0)
        cmds.setAttr(root + ".translateZ", 10)  # moving the group moves the character once
        self.assertVecAlmostEqual(world_point(mesh, 4), (-25, 200, 10))

    def test_strip_sparse_colors_and_scale_options(self):
        root = import_gltf(self.paths["strip"], ImportOptions(scale=1.0, materials=False), log)
        mesh = cmds.ls(cmds.listRelatives(root, allDescendents=True, fullPath=True), type="mesh", long=True)[0]
        self.assertEqual(cmds.polyEvaluate(mesh, face=True), 4)
        self.assertTrue(cmds.polyColorSet(mesh, query=True, allColorSets=True))
        self.assertTrue(cmds.getAttr(mesh + ".displayColors"))
        self.assertVecAlmostEqual(world_point(mesh, 5), (2, 6, 0))  # sparse (1,3,0) * node scale 2

    def test_import_twice_and_all_clips_mode(self):
        first = import_gltf(self.paths["skinned"], ImportOptions(animation="all"), log)
        second = import_gltf(self.paths["skinned"], ImportOptions(animation="none"), log)
        self.assertNotEqual(first, second)
        self.assertTrue(cmds.objExists(first + ".gltfClips"))
        self.assertFalse(cmds.objExists(second + ".gltfClips"))

    def test_images_with_same_name_do_not_overwrite_each_other(self):
        tri = base64.b64encode(struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)).decode()
        images = [{"name": "tex", "uri": "data:image/png;base64," + base64.b64encode(make_samples.make_png(w, w)).decode()}
                  for w in (4, 8)]
        doc = {
            "asset": {"version": "2.0"},
            "buffers": [{"byteLength": 36, "uri": "data:application/octet-stream;base64," + tri}],
            "bufferViews": [{"buffer": 0, "byteLength": 36}],
            "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"}],
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "material": m}]} for m in (0, 1)],
            "nodes": [{"mesh": 0}, {"mesh": 1}],
            "images": images,
            "textures": [{"source": 0}, {"source": 1}],
            "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": t}}} for t in (0, 1)],
        }
        path = os.path.join(self.tmp, "dupe_names.gltf")
        with open(path, "w") as handle:
            json.dump(doc, handle)
        import_gltf(path, ImportOptions(), log)
        files = sorted(cmds.getAttr(f + ".fileTextureName") for f in cmds.ls(type="file"))
        self.assertEqual(len(set(files)), 2)
        self.assertNotEqual(os.path.getsize(files[0]), os.path.getsize(files[1]))

    def test_webp_only_textures_are_converted_to_png(self):
        from ez_gltf_importer.image_convert import QtGui
        from PySide6 import QtCore

        def webp_bytes(size):
            image = QtGui.QImage.fromData(make_samples.make_png(size, size), "PNG")
            buffer = QtCore.QBuffer()
            buffer.open(QtCore.QIODevice.WriteOnly)
            self.assertTrue(image.save(buffer, "WEBP"))
            return bytes(buffer.data())

        with open(os.path.join(self.tmp, "external.webp"), "wb") as handle:
            handle.write(webp_bytes(8))
        tri = base64.b64encode(struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)).decode()
        doc = {
            "asset": {"version": "2.0"},
            "extensionsUsed": ["EXT_texture_webp"],
            "extensionsRequired": ["EXT_texture_webp"],
            "buffers": [{"byteLength": 36, "uri": "data:application/octet-stream;base64," + tri}],
            "bufferViews": [{"buffer": 0, "byteLength": 36}],
            "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"}],
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "material": m}]} for m in (0, 1)],
            "nodes": [{"mesh": 0}, {"mesh": 1}],
            "images": [
                {"name": "belt", "uri": "data:image/webp;base64," + base64.b64encode(webp_bytes(4)).decode()},
                {"uri": "external.webp"},
            ],
            "textures": [{"extensions": {"EXT_texture_webp": {"source": i}}} for i in (0, 1)],
            "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": t}}} for t in (0, 1)],
        }
        path = os.path.join(self.tmp, "webp_only.gltf")
        with open(path, "w") as handle:
            json.dump(doc, handle)
        import_gltf(path, ImportOptions(), log)
        files = sorted(cmds.getAttr(f + ".fileTextureName") for f in cmds.ls(type="file"))
        self.assertEqual(len(files), 2)
        sizes = set()
        for tex in files:
            self.assertTrue(tex.endswith(".png"), tex)
            image = QtGui.QImage(tex)
            self.assertFalse(image.isNull(), tex)
            sizes.add(image.width())
        self.assertEqual(sizes, {4, 8})
        self.assertFalse([m for m in LOG if m.startswith("Warning")], LOG)

    def test_failed_import_leaves_scene_clean(self):
        with open(self.paths["strip"]) as handle:
            doc = json.load(handle)
        doc["animations"] = [{"samplers": [{"input": 99, "output": 99}],
                              "channels": [{"sampler": 0, "target": {"node": 0, "path": "translation"}}]}]
        path = os.path.join(self.tmp, "broken_anim.gltf")
        with open(path, "w") as handle:
            json.dump(doc, handle)
        before = set(cmds.ls(long=True))
        with self.assertRaises(IndexError):
            import_gltf(path, ImportOptions(), log)
        self.assertEqual(set(cmds.ls(long=True)), before)

    def test_large_rotation_steps_get_slerp_keys(self):
        root = import_gltf(self.paths["skinned"], ImportOptions(), log)
        tip = [j for j in cmds.ls(cmds.listRelatives(root, allDescendents=True, fullPath=True), type="joint",
                                  long=True) if j.endswith("Tip")][0]
        self.assertGreater(cmds.keyframe(tip + ".rotateZ", query=True, keyframeCount=True), 3)

    def test_rejects_non_gltf(self):
        with self.assertRaises(ValueError):
            import_gltf(os.path.join(self.tmp, "model.fbx"), ImportOptions(), log)


class DropHookTests(unittest.TestCase):
    def test_drop_override_imports_and_keeps_original(self):
        cmds.file(new=True, force=True)
        drop_hook.install_drop_hook()
        self.assertTrue(mel.eval('exists "%s"' % drop_hook.ORIGINAL_PROC))
        paths = make_samples.make_all(tempfile.mkdtemp(prefix="gltf_drop_"))
        result = mel.eval('performFileDropAction "%s"' % paths["cube"].replace("\\", "/"))
        self.assertEqual(result, 1)
        self.assertTrue(cmds.ls("textured_cube_gltf"))
        drop_hook.uninstall_drop_hook()
        source = mel.eval('whatIs "performFileDropAction"')
        self.assertIn("Mel procedure", source)


if __name__ == "__main__":
    outcome = unittest.main(exit=False, verbosity=2).result
    sys.stdout.write("\n".join(["", "Importer log:"] + LOG) + "\n")
    maya.standalone.uninitialize()
    os._exit(0 if outcome.wasSuccessful() else 1)

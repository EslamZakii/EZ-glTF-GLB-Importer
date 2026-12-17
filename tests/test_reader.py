"""Unit tests for the Maya-independent parts (reader + geometry).

Run:  python -m unittest discover -s tests -v     (or: pytest tests)
"""
import json
import math
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from ez_gltf_importer.geometry import build_mesh_data  # noqa: E402
from ez_gltf_importer.gltf_reader import GltfDocument, GltfError, triangulate  # noqa: E402
import make_samples  # noqa: E402


class ReaderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="gltf_test_")
        cls.paths = make_samples.make_all(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_glb_cube_reads_geometry_and_embedded_image(self):
        doc = GltfDocument.load(self.paths["cube"])
        prim = doc.read_primitive(doc.items("meshes")[0]["primitives"][0])
        self.assertEqual(len(prim["positions"]), 24)
        self.assertEqual(len(prim["triangles"]), 12)
        self.assertEqual(prim["material"], 0)
        payload, path, ext = doc.image_source(0)
        self.assertIsNone(path)
        self.assertEqual(ext, ".png")
        self.assertTrue(payload.startswith(b"\x89PNG"))

    def test_external_bin_skin_and_mat4_accessor(self):
        doc = GltfDocument.load(self.paths["skinned"])
        self.assertEqual(doc.joint_node_indices(), {1, 2})
        self.assertEqual(doc.scene_root_nodes(), [0, 1])
        ibms = doc.read_accessor(doc.items("skins")[0]["inverseBindMatrices"])
        self.assertEqual(len(ibms), 2)
        self.assertEqual(len(ibms[1]), 16)
        self.assertAlmostEqual(ibms[1][13], -1.0)
        prim = doc.read_primitive(doc.items("meshes")[0]["primitives"][0])
        self.assertEqual(prim["joints"][0][2], (0, 1, 0, 0))
        self.assertEqual(prim["weights"][0][2][:2], (0.5, 0.5))

    def test_data_uri_sparse_normalized_and_strip(self):
        doc = GltfDocument.load(self.paths["strip"])
        prim = doc.read_primitive(doc.items("meshes")[0]["primitives"][0])
        self.assertEqual(prim["positions"][5], (1.0, 3.0, 0.0))  # sparse override
        self.assertAlmostEqual(prim["colors"][0][0], 1.0)  # normalized ubyte
        self.assertEqual(len(prim["triangles"]), 4)  # 6-vertex strip
        self.assertEqual(doc.scene_root_nodes(), [0])  # no scenes -> parentless nodes

    def test_required_draco_extension_is_rejected_with_clear_message(self):
        path = os.path.join(self.tmp, "draco.gltf")
        with open(path, "w") as handle:
            json.dump({"asset": {"version": "2.0"}, "extensionsRequired": ["KHR_draco_mesh_compression"]}, handle)
        with self.assertRaises(GltfError) as ctx:
            GltfDocument.load(path)
        self.assertIn("Draco", str(ctx.exception))

    def test_required_webp_extension_is_accepted(self):
        path = os.path.join(self.tmp, "webp.gltf")
        with open(path, "w") as handle:
            json.dump({"asset": {"version": "2.0"}, "extensionsRequired": ["EXT_texture_webp"]}, handle)
        GltfDocument.load(path)  # must not raise

    def test_missing_file_and_bad_json_raise_gltf_error(self):
        with self.assertRaises(GltfError):
            GltfDocument.load(os.path.join(self.tmp, "nope.glb"))
        bad = os.path.join(self.tmp, "bad.gltf")
        with open(bad, "w") as handle:
            handle.write("{not json")
        with self.assertRaises(GltfError):
            GltfDocument.load(bad)

    def test_missing_external_buffer_raises(self):
        path = os.path.join(self.tmp, "nobin.gltf")
        with open(path, "w") as handle:
            json.dump({"asset": {"version": "2.0"}, "buffers": [{"uri": "gone.bin", "byteLength": 4}]}, handle)
        with self.assertRaises(GltfError):
            GltfDocument.load(path)


class TriangulateTests(unittest.TestCase):
    def test_strip_alternates_winding(self):
        self.assertEqual(triangulate([0, 1, 2, 3], 5), [(0, 1, 2), (2, 1, 3)])

    def test_fan(self):
        self.assertEqual(triangulate([0, 1, 2, 3], 6), [(1, 2, 0), (2, 3, 0)])

    def test_triangle_list_drops_incomplete_tail(self):
        self.assertEqual(triangulate([0, 1, 2, 3], 4), [(0, 1, 2)])


class GeometryTests(unittest.TestCase):
    def _quad_prims(self):
        # two triangles that share an edge but with split (duplicated) vertices
        positions = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 0, 0), (1, 1, 0), (0, 1, 0)]
        uvs = [(0, 1), (1, 1), (1, 0), (0, 1), (1, 0), (0, 0)]
        return [{"positions": positions, "triangles": [(0, 1, 2), (3, 4, 5)], "uv0": uvs, "material": 3}]

    def test_weld_merges_split_vertices_and_flips_v(self):
        data = build_mesh_data(self._quad_prims(), scale=100.0, weld=True)
        self.assertEqual(len(data.points), 4)
        self.assertEqual(data.points[1], (100.0, 0.0, 0.0))
        self.assertEqual(data.face_count, 2)
        name, us, vs = data.uv_sets[0]
        self.assertEqual(name, "map1")
        self.assertEqual(vs[0], 0.0)  # glTF v=1 -> Maya v=0
        self.assertEqual(data.face_ranges, [(3, 0, 2)])

    def test_without_weld_keeps_all_vertices(self):
        data = build_mesh_data(self._quad_prims(), weld=False)
        self.assertEqual(len(data.points), 6)

    def test_degenerate_and_out_of_range_triangles_are_dropped(self):
        prims = [{"positions": [(0, 0, 0), (0, 0, 0), (1, 0, 0), (0, 1, 0)],
                  "triangles": [(0, 1, 2), (0, 2, 3), (0, 2, 9)]}]
        data = build_mesh_data(prims, weld=True)
        self.assertEqual(data.face_count, 1)
        self.assertEqual(data.skipped_faces, 1)

    def test_multiple_primitives_get_separate_face_ranges(self):
        prims = self._quad_prims() + [{"positions": [(5, 0, 0), (6, 0, 0), (6, 1, 0)],
                                       "triangles": [(0, 1, 2)], "material": None}]
        data = build_mesh_data(prims)
        self.assertEqual(data.face_ranges, [(3, 0, 2), (None, 2, 3)])
        self.assertEqual(len(data.uv_sets[0][1]), 9)  # missing UVs padded

    def test_skin_weights_follow_welded_vertices(self):
        prims = [{"positions": [(0, 0, 0), (1, 0, 0), (0, 1, 0)], "triangles": [(0, 1, 2)],
                  "joints": [[(0, 1, 0, 0)] * 3], "weights": [[(0.25, 0.75, 0, 0)] * 3]}]
        data = build_mesh_data(prims)
        self.assertEqual(data.vertex_weights[0], {0: 0.25, 1: 0.75})

    def test_same_position_with_different_weights_is_not_welded(self):
        positions = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 0), (0, 1, 0), (-1, 0, 0)]
        weights = [(1, 0, 0, 0)] * 3 + [(0, 1, 0, 0)] * 3
        prims = [{"positions": positions, "triangles": [(0, 1, 2), (3, 4, 5)],
                  "joints": [[(0, 1, 0, 0)] * 6], "weights": [weights]}]
        data = build_mesh_data(prims)
        self.assertEqual(len(data.points), 6)
        self.assertEqual(data.vertex_weights[3], {1: 1.0})


class SparseRangeTests(unittest.TestCase):
    def test_out_of_range_sparse_index_raises(self):
        import struct
        raw = struct.pack("<3f", 0, 0, 0) + struct.pack("<H", 7) + b"\x00\x00" + struct.pack("<3f", 1, 1, 1)
        doc = GltfDocument({
            "asset": {"version": "2.0"},
            "buffers": [{"byteLength": len(raw)}],
            "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": 12},
                            {"buffer": 0, "byteOffset": 12, "byteLength": 2},
                            {"buffer": 0, "byteOffset": 16, "byteLength": 12}],
            "accessors": [{"bufferView": 0, "componentType": 5126, "count": 1, "type": "VEC3",
                           "sparse": {"count": 1, "indices": {"bufferView": 1, "componentType": 5123},
                                      "values": {"bufferView": 2}}}],
        }, [raw], ".")
        with self.assertRaises(GltfError):
            doc.read_accessor(0)


class QuaternionTests(unittest.TestCase):
    def test_slerp_midpoint_of_90_degree_turn_is_45(self):
        from ez_gltf_importer.quaternion import angle_degrees, slerp
        a, b = (0, 0, 0, 1), (0, 0, math.sin(math.pi / 4), math.cos(math.pi / 4))
        self.assertAlmostEqual(angle_degrees(a, slerp(a, b, 0.5)), 45.0, places=4)

    def test_densify_splits_large_steps_and_keeps_endpoints(self):
        from ez_gltf_importer.quaternion import densify_rotation_keys
        b = (0, 0, math.sin(math.pi / 4), math.cos(math.pi / 4))  # 90 degrees
        times, quats = densify_rotation_keys([0.0, 1.0], [(0, 0, 0, 1), b], max_step_degrees=10.0)
        self.assertEqual(len(times), 10)
        self.assertAlmostEqual(times[-1], 1.0)
        self.assertAlmostEqual(quats[-1][2], b[2])

    def test_densify_leaves_small_steps_alone(self):
        from ez_gltf_importer.quaternion import densify_rotation_keys
        small = (0, 0, math.sin(math.radians(2.5)), math.cos(math.radians(2.5)))  # 5 degrees
        times, _ = densify_rotation_keys([0.0, 1.0], [(0, 0, 0, 1), small])
        self.assertEqual(times, [0.0, 1.0])


if __name__ == "__main__":
    unittest.main()

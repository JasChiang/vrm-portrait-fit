"""Exercise the standalone section reader on synthetic embedded GLBs, no character assets."""
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

script = (Path(__file__).resolve().parents[1]
          / ".agents/skills/vrm-portrait-fit/scripts/mesh_sections.py")
sys.path.insert(0, str(script.parent))
import mesh_sections as reader

# Four columns with a missing middle panel. Buffer order deliberately includes
# consecutive vertices on opposite sides of the gap. Only indices define faces.
columns = [(x, y, 2*x) for x in range(4) for y in (-1, 1)]
panels = [0, 2, 1, 1, 2, 3, 4, 6, 5, 5, 6, 7]


def fixture(points=columns, ids=panels, kind=5123):
    # Nonzero offsets and a padded position stride exercise embedded, interleaved data.
    vertices = b"".join(struct.pack("<I3f", 5, *p) for p in points)
    payload = bytearray(b"head" + vertices)
    primitive = {"attributes": {"POSITION": 0}}
    doc = {
        "asset": {"version": "2.0"},
        "meshes": [{"name": "panel", "primitives": [primitive]}],
        "bufferViews": [{"buffer": 0, "byteOffset": 4, "byteLength": len(vertices), "byteStride": 16}],
        "accessors": [{"type": "VEC3", "bufferView": 0, "componentType": 5126,
                       "byteOffset": 4, "count": len(points)}],
    }
    if ids is not None:
        fmt = {5121: "B", 5123: "H", 5125: "I"}[kind]
        idx = b"skip" + struct.pack("<" + fmt*len(ids), *ids)
        primitive["indices"] = 1
        doc["accessors"].append({"type": "SCALAR", "bufferView": 1, "componentType": kind,
                                 "byteOffset": 4, "count": len(ids)})
        doc["bufferViews"].append({"buffer": 0, "byteOffset": len(payload), "byteLength": len(idx)})
        payload.extend(idx)
    doc["buffers"] = [{"byteLength": len(payload)}]
    return doc, payload


def encode(doc, payload):
    def chunk(tag, data, pad):
        data = data + pad * (-len(data) % 4)
        return struct.pack("<I4s", len(data), tag) + data

    body = chunk(b"JSON", json.dumps(doc).encode(), b" ") + chunk(b"BIN\0", payload, b"\0")
    return struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body


def cut(doc, payload, height=0):
    return reader.report(encode(doc, payload), "panel", None, [height])["sections"][0]


class MeshSections(unittest.TestCase):
    def test_indices_preserve_gap(self):
        for kind in [5121, 5123, 5125]:
            with self.subTest(kind=kind):
                result = cut(*fixture(kind=kind))
                self.assertEqual(result["issues"], [])
                self.assertEqual(result["segmentCount"], 4)
                self.assertCountEqual(result["openEnds"], [(x, 2*x) for x in range(4)])
                self.assertEqual(result["segments"][0], {"xz": ((0, 0), (0.5, 1)), "faces": [(0, 0)]})
                self.assertTrue(all(b[0] <= 1 or a[0] >= 2 for a, b in
                                    (s["xz"] for s in result["segments"])))
        # Same vertex buffer with new indices really does fill the gap.
        filled = cut(*fixture(ids=panels + [2, 4, 3, 3, 4, 5]))
        self.assertCountEqual(filled["openEnds"], [(0, 0), (3, 6)])
        self.assertEqual(filled["segmentCount"], 6)

    def test_closed_tetrahedron(self):
        xyz = [(0, 1, 0), (2, -1, 0), (0, -1, 2), (-2, -1, 0)]
        result = cut(*fixture(xyz, [0, 1, 2, 0, 2, 3, 0, 3, 1, 1, 3, 2]))
        self.assertEqual(result["segmentCount"], 3)
        self.assertEqual(result["openEnds"], [])
        self.assertEqual(result["issues"], [])

    def test_nonindexed_and_exact_seam(self):
        points = [columns[i] for i in panels]
        result = cut(*fixture(points, None), height=0.71)
        self.assertEqual(len(result["openEnds"]), 4)
        # A real, tiny crack must remain open.
        points[3] = (1e-10, 1, 0)
        self.assertEqual(len(cut(*fixture(points, None), height=0.71)["openEnds"]), 6)

    def test_shared_plane_edge_vertex_and_tangency(self):
        points = [(0, 0, 0), (2, 0, 1), (1, 1, 0), (1, -1, 0), (-1, 1, 0)]
        edge = cut(*fixture(points, [0, 1, 2, 1, 0, 3, 0, 2, 4]))
        self.assertEqual(edge["segments"], [{"xz": ((0, 0), (2, 1)), "faces": [(0, 0), (0, 1)]}])
        self.assertEqual(edge["pointContacts"], 1)
        through = cut(*fixture(points, [0, 2, 3]))
        self.assertEqual(through["segments"][0]["xz"], ((0, 0), (1, 0)))

    def test_multiple_primitives_and_branching(self):
        points = [(0, 0, 0), (2, 0, 1), (1, 1, 0), (1, 0, 0), (0, 0, 2)]
        doc, payload = fixture(points, [0, 1, 2, 0, 3, 2, 0, 4, 2])
        doc["meshes"][0]["primitives"] *= 2
        result = cut(doc, payload)
        self.assertEqual(result["branches"], [(0, 0)])
        self.assertTrue(result["issues"])
        self.assertEqual(result["segments"][0]["faces"], [(0, 0), (1, 0)])

    def test_coplanar_faces_omitted_not_outlined(self):
        result = cut(*fixture([(0, 0, 0), (1, 0, 0), (0, 0, 1)], None))
        self.assertTrue(result["issues"])
        self.assertEqual(result["coplanarFaces"], [(0, 0)])
        self.assertEqual(result["segments"], [])

    def test_selection_and_finite_values(self):
        doc, payload = fixture()
        doc["meshes"] *= 2
        data = encode(doc, payload)
        for name, index, heights in [("panel", None, [0]), ("other", None, [0]),
                                     (None, -1, [0]), (None, 2, [0]), (None, 0, []),
                                     (None, 0, [float("nan")]), (None, 0, [float("inf")])]:
            with self.subTest(name=name, index=index, heights=heights), self.assertRaises(ValueError):
                reader.report(data, name, index, heights)
        self.assertEqual(reader.report(data, None, 1, [0])["meshIndex"], 1)
        with self.assertRaises(ValueError):
            cut(*fixture([(float("nan"), 0, 0)] + columns[1:]))

    def test_malformed_and_unsupported(self):
        for ids in [[0, 1], [0, 1, len(columns)]]:
            with self.assertRaises(ValueError):
                cut(*fixture(ids=ids))
        for key, change in [
            ("primitive", {"mode": 5}), ("primitive", {"indices": -1}),
            ("primitive", {"extensions": {"KHR_draco_mesh_compression": {}}}),
            ("accessors", {"sparse": {}}), ("accessors", {"componentType": 5123}),
            ("accessors", {"count": 0}), ("accessors", {"byteOffset": -4}),
            ("bufferViews", {"buffer": 1}), ("bufferViews", {"byteLength": 12}),
            ("bufferViews", {"byteStride": 8}), ("bufferViews", {"byteOffset": 1000}),
            ("bufferViews", {"extensions": {"EXT_meshopt_compression": {}}}),
            ("buffers", {"uri": "external.bin"}),
        ]:
            doc, payload = fixture()
            item = doc["meshes"][0]["primitives"][0] if key == "primitive" else doc[key][0]
            item.update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                cut(doc, payload)

    def test_cli_hash_and_exit_codes(self):
        data = encode(*fixture())
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "panel.glb"
            path.write_bytes(data)

            def run(code, *args):
                p = subprocess.run([sys.executable, "-B", str(script), str(path), *args],
                                   capture_output=True, text=True)
                self.assertEqual(p.returncode, code, p.stderr)
                self.assertNotIn("Traceback", p.stderr)
                if code == 2:
                    self.assertFalse(p.stdout)
                    self.assertIn("error", p.stderr)
                else:
                    return json.loads(p.stdout)

            good = run(0, "--mesh", "panel", "--height", "-0.5", "--height", "0.5")
            self.assertEqual([s["height"] for s in good["sections"]], [-0.5, 0.5])
            self.assertEqual(good["sha256"], hashlib.sha256(data).hexdigest())
            bad = run(1, "--mesh-index", "0", "--height", "0", "5")
            self.assertEqual(bad["sections"][1]["issues"], ["no segments"])
            run(2, "--height", "0")
            run(2, "--mesh", "panel")
            run(2, "--mesh", "unknown", "--height", "0")
            self.assertEqual(path.read_bytes(), data)
            path.write_bytes(data[:-1])
            run(2, "--mesh", "panel", "--height", "0")
            path.write_bytes(b"short")
            run(2, "--mesh", "panel", "--height", "0")


if __name__ == "__main__":
    unittest.main()

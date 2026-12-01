"""idtech_formats: меш IDBM, сварка и разрезка по 65535 вершин, TGA, текст материала."""
import os
import tempfile
import unittest

import numpy as np

from helpers import addon_module

fmt = addon_module("idtech_formats")


def quad():
    # 2 треугольника, 6 углов, 4 разных вершины
    p = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 0, 0], [1, 1, 0], [0, 1, 0]], np.float32)
    st = np.array([[0, 1], [1, 1], [1, 0], [0, 1], [1, 0], [0, 0]], np.float32)
    n = np.tile(np.array([[0, 0, 1]], np.float32), (6, 1))
    return np.concatenate([p, st, n], axis=1)


class MeshTest(unittest.TestCase):
    def test_weld(self):
        v, inv = fmt.weld(quad())
        self.assertEqual(len(v), 4)
        self.assertTrue(np.array_equal(v[inv], quad()))

    def test_roundtrip(self):
        parts = fmt.split_surface(quad(), np.arange(6))
        self.assertEqual(len(parts), 1)
        data = fmt.mesh([("idb/m_0", parts[0][0], parts[0][1]), ("textures/base_wall/lfwall13f3", parts[0][0], parts[0][1])])
        back = fmt.read_mesh(data)
        self.assertEqual([b[0] for b in back], ["idb/m_0", "textures/base_wall/lfwall13f3"])
        v, i = back[0][1], back[0][2]
        self.assertTrue(np.array_equal(v[i], quad()))
        self.assertEqual(data[:4], b"IDBM")

    def test_split_over_65535(self):
        nt = 30000                                         # 90000 разных углов
        vx = np.zeros((nt * 3, 8), np.float32)
        vx[:, 0] = np.arange(nt * 3)
        parts = fmt.split_surface(vx, np.arange(nt * 3))
        self.assertGreater(len(parts), 1)
        self.assertTrue(all(len(v) <= fmt.MAX_VERTS for v, _ in parts))
        self.assertEqual(sum(len(i) for _, i in parts), nt * 3)
        got = np.concatenate([v[i] for v, i in parts])
        self.assertTrue(np.array_equal(got, vx))


class TgaTest(unittest.TestCase):
    def test_write(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "textures", "idb", "i_x.tga")
            fmt.write_tga(path, 2, 1, bytes([255, 0, 0, 255, 0, 255, 0, 128]))
            data = open(path, "rb").read()
        h = fmt.read_tga_header(data)
        self.assertEqual((h["type"], h["w"], h["h"], h["bpp"], h["desc"]), (2, 2, 1, 32, 8))
        self.assertEqual(data[18:], bytes([0, 0, 255, 255, 0, 255, 0, 128]))     # BGRA


class MaterialTest(unittest.TestCase):
    def test_color_only(self):
        t = fmt.material_text(color=(0.5, 0.25, 1.0))
        self.assertTrue(t.startswith("{") and t.rstrip().endswith("}"))
        self.assertIn("blend diffusemap", t)
        self.assertIn("map _white", t)
        self.assertIn("red 0.5", t)
        self.assertIn("green 0.25", t)
        self.assertNotIn("specularmap", t)

    def test_full(self):
        t = fmt.material_text(diffuse="textures/idb/i_a", bump="textures/idb/n_b", spec=(0.25, 0.25, 0.25),
                              alpha_test=0.5, two_sided=True, emission_color=(1, 0, 0))
        for s in ("twoSided", "qer_editorimage textures/idb/i_a", "map textures/idb/i_a", "bumpmap textures/idb/n_b",
                  "blend specularmap", "alphaTest 0.5", "blend add"):
            self.assertIn(s, t)
        self.assertEqual(t.count("{"), t.count("}"))


if __name__ == "__main__":
    unittest.main()

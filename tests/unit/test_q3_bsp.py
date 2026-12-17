"""q3_bsp: карта BSP46/47 из треугольников (лайтмапы плоских граней, суп с вершинным светом), командная строка хоста."""
import struct
import unittest
from types import SimpleNamespace

import numpy as np

from helpers import addon_module

q = addon_module("q3_bsp")
session = addon_module("session")



def box(lo, hi, inward):
    """12 треугольников коробки, обход Blender (против часовой с лицевой стороны)."""
    x0, y0, z0 = lo
    x1, y1, z1 = hi
    faces = [((x0, y0, z0), (x0, y1, z0), (x1, y1, z0), (x1, y0, z0)), ((x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)),
             ((x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)), ((x0, y1, z0), (x0, y1, z1), (x1, y1, z1), (x1, y1, z0)),
             ((x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0)), ((x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1))]
    tris = []
    for f in faces:
        if inward:
            f = f[::-1]
        tris += [(f[0], f[1], f[2]), (f[0], f[2], f[3])]
    return np.array(tris, np.float64)


def sphere(r, n=12):
    """Гладкая сфера: треугольники, нормали вершин."""
    tris, nrms = [], []
    for i in range(n):
        for j in range(2 * n):
            t0, t1 = np.pi * i / n, np.pi * (i + 1) / n
            p0, p1 = 2 * np.pi * j / (2 * n), 2 * np.pi * (j + 1) / (2 * n)
            def pt(t, p):
                return np.array([np.sin(t) * np.cos(p), np.sin(t) * np.sin(p), np.cos(t)])
            a, b, c, d = pt(t0, p0), pt(t1, p0), pt(t1, p1), pt(t0, p1)
            for tri in ((a, b, c), (a, c, d)):
                if np.linalg.norm(np.cross(tri[1] - tri[0], tri[2] - tri[0])) > 1e-9:
                    tris.append([v * r for v in tri])
                    nrms.append(list(tri))
    return np.array(tris), np.array(nrms)


class Q3BspTest(unittest.TestCase):
    def scene(self):
        room = box((-512, -512, 0), (512, 512, 300), True)
        ball, bn = sphere(60)
        ball = ball + np.array([0, 0, 100])
        tris = np.concatenate([room, ball])
        fn = np.cross(room[:, 1] - room[:, 0], room[:, 2] - room[:, 0])
        fn /= np.linalg.norm(fn, axis=1)[:, None]
        nrms = np.concatenate([np.repeat(fn[:, None, :], 3, axis=1), bn])
        uvs = tris[:, :, :2] / 128.0
        mats = np.array([0] * len(room) + [1] * len(ball))
        objs = np.array([0] * len(room) + [1] * len(ball))
        materials = [q.Material("wall", color=(0.8, 0.7, 0.6)), q.Material("ball", color=(0.2, 0.3, 0.9))]
        lights = [q.Light("point", value=3000.0, origin=(0, 0, 250)), q.Light("ambient", color=(0.1, 0.1, 0.1))]
        return tris, uvs, nrms, mats, objs, materials, lights

    def test_build_and_check(self):
        for version in (46, 47):
            b = q.build(*self.scene(), version=version)
            info = q.check(b.data)
            self.assertEqual(info["version"], version)
            self.assertEqual(info["shaders"], 2)
            self.assertGreaterEqual(info["lightmaps"], 1)
            self.assertEqual(b.stats["planar"] + b.stats["soups"], info["surfaces"])
            self.assertGreater(b.stats["planar"], 0)
            self.assertGreater(b.stats["soups"], 0)
            self.assertIn("textures/idb/wall.tga", b.textures)

    def test_lit_and_dark(self):
        """Лампа под потолком: лайтмапа не чёрная и не белая сплошь; у супа свет в вершинах."""
        b = q.build(*self.scene())
        lump = [struct.unpack_from("<ii", b.data, 8 + 8 * i) for i in range(17)]
        pages = np.frombuffer(b.data, np.uint8, lump[14][1], lump[14][0])
        self.assertGreater(pages.max(), 40)
        verts = np.frombuffer(b.data, q.VERT, lump[10][1] // 44, lump[10][0])
        self.assertGreater(verts["color"][:, :3].max(), 0)
        # суп — LIGHTMAP_BY_VERTEX: ET берёт номер лайтмапы из карты, при -1 меш освещается сеткой света (её нет)
        surf = [struct.unpack_from("<12i", b.data, lump[13][0] + 104 * i) for i in range(lump[13][1] // 104)]
        self.assertTrue(all(sf[7] == -3 for sf in surf if sf[2] == 3))
        self.assertTrue(all(sf[7] >= 0 for sf in surf if sf[2] == 1))

    def test_clockwise(self):
        """Лицевая сторона у Quake III — по часовой (GL_FRONT отсекается при CT_FRONT_SIDED): пол комнаты смотрит вверх,
        его треугольники в карте идут по часовой, если смотреть сверху."""
        tris = box((-64, -64, 0), (64, 64, 64), True)[:2]           # пол, нормаль вверх
        b = q.build(tris, tris[:, :, :2] / 64, np.tile([0, 0, 1.0], (2, 3, 1)), [0, 0], [0, 0], [q.Material("f")])
        lump = [struct.unpack_from("<ii", b.data, 8 + 8 * i) for i in range(17)]
        verts = np.frombuffer(b.data, q.VERT, lump[10][1] // 44, lump[10][0])
        idx = np.frombuffer(b.data, "<i4", lump[11][1] // 4, lump[11][0])
        p = verts["xyz"][idx[:3]]
        self.assertLess(np.cross(p[1] - p[0], p[2] - p[0])[2], 0)

    def test_check_rejects(self):
        b = q.build(*self.scene())
        bad = bytearray(b.data)
        bad[4:8] = struct.pack("<i", 46)
        q.check(bytes(bad))
        with self.assertRaises(q.BspError):
            q.check(b"XBSP" + bytes(b.data[4:]))

    def test_shader_script(self):
        mats = [q.Material("a"), q.Material("leaf", alpha=np.ones((4, 4)), two_sided=True)]
        script = q.shader_script(mats)
        self.assertNotIn("textures/idb/a\n", script)
        self.assertIn("textures/idb/leaf", script)
        self.assertIn("cull none", script)


class Q3CommandTest(unittest.TestCase):
    def cfg(self, profile, game):
        return SimpleNamespace(profile=profile, exe=r"C:\r\%s\bin\%s_idb.exe" % (profile, profile), game_root=game,
                               home=r"C:\r\home", width=800, height=600, show_window=False, cvars={}, extra_args="",
                               renderer="gl")

    def test_command(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as game:
            for profile in ("quake3", "rtcw", "et"):
                ex = session.EXHIBITS[profile]
                os.makedirs(os.path.join(game, ex["game_dir"]), exist_ok=True)
                open(os.path.join(game, ex["game_dir"], ex["marker"]), "wb").close()
                args, cwd, home = session._idtech3_command(self.cfg(profile, game), 47101)
                line = " ".join(args)
                self.assertIn("+set r_customwidth 800", line)
                self.assertIn("+set idb_port 47101", line)
                self.assertIn("+set r_ext_compressed_textures 0", line)
                self.assertIn("+set vm_ui %d" % (1 if profile == "quake3" else 0), line)
                self.assertEqual(cwd, os.path.normpath(game) if profile == "rtcw" else os.path.dirname(args[0]))

    def test_no_game(self):
        with self.assertRaises(Exception):
            session._idtech3_command(self.cfg("quake3", ""), 47101)


if __name__ == "__main__":
    unittest.main()

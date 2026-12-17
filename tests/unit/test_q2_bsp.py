"""quake_bsp (game="quake2"): карта BSP38 для ref_gl, текстуры .wal, цветной свет; командная строка хоста Quake 2."""
import os
import struct
import tempfile
import unittest
from types import SimpleNamespace

import numpy as np

from helpers import addon_module

q = addon_module("quake_bsp")
session = addon_module("session")


def palette():
    p = np.zeros((256, 3), np.uint8)
    p[:, 0] = p[:, 1] = p[:, 2] = np.arange(256)
    return p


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


def lump(data, i):
    return struct.unpack_from("<ii", data, 8 + 8 * i)


class Q2BspTest(unittest.TestCase):
    def build(self, lights=(), ambient=0):
        room = box((-256, -256, 0), (256, 256, 200), True)
        pillar = box((-32, -32, 0), (32, 32, 120), False)
        tris = np.concatenate([room, pillar])
        uv = tris[:, :, :2] / 128.0
        mats = np.array([0] * len(room) + [1] * len(pillar))
        tex = np.full((32, 32, 3), 200, np.uint8)
        tex[::4] = 40
        m = [q.Material("wall", rgb=tex, size0=(32, 32)), q.Material("pillar", color=(0.8, 0.2, 0.1))]
        return q.build(tris, uv, mats, m, palette(), lights=list(lights), ambient=ambient, game="quake2")

    def test_room_builds_and_loads(self):
        b = self.build(lights=[q.Light("point", origin=(-150, -150, 150), light=500)])
        self.assertEqual(b.data[:4], b"IBSP")
        st = q.check2(b.data)
        self.assertEqual(st["version"], 38)
        self.assertGreater(st["faces"], 0)
        # лист 0 — твёрдый, остальные пустые, кластер -1 (без видимости: R_MarkLeaves рисует все листья)
        lo, ln = lump(b.data, 8)
        leafs = [struct.unpack_from("<ih", b.data, lo + 28 * i) for i in range(ln // 28)]
        self.assertEqual(leafs[0][0], 1)
        self.assertTrue(all(c == (0, -1) for c in leafs[1:]))

    def test_wal_textures(self):
        b = self.build()
        self.assertEqual(sorted(b.textures), ["textures/idb/pillar.wal", "textures/idb/wall.wal"])
        w = b.textures["textures/idb/wall.wal"]
        name, width, height = struct.unpack_from("<32sII", w, 0)
        offs = struct.unpack_from("<4I", w, 40)
        self.assertEqual(name.rstrip(b"\0"), b"idb/wall")
        self.assertEqual(offs[0], 100)
        self.assertEqual(len(w), 100 + sum((width >> k) * (height >> k) for k in range(4)))
        px = np.frombuffer(w, np.uint8, width * height, 100)
        self.assertNotIn(255, px)                                 # 255 — прозрачный у GL_Upload8
        # вдвое темнее (ref_gl удваивает цвет текстур: intensity 2)
        self.assertLessEqual(int(px.max()), 101)
        # имя текстуры в texinfo — без textures/ и .wal
        lo, ln = lump(b.data, 5)
        names = {struct.unpack_from("<32s", b.data, lo + 76 * i + 40)[0].rstrip(b"\0") for i in range(ln // 76)}
        self.assertEqual(names, {b"idb/wall", b"idb/pillar"})

    def test_colored_light(self):
        b = self.build(lights=[q.Light("point", origin=(0, 150, 150), light=600, color=(1.0, 0.0, 0.0))])
        lo, ln = lump(b.data, 7)
        self.assertEqual(ln % 3, 0)
        rgb = np.frombuffer(b.data, np.uint8, ln, lo).reshape(-1, 3)
        self.assertGreater(int(rgb[:, 0].max()), 100)
        self.assertEqual(int(rgb[:, 1].max()), 0)
        self.assertEqual(int(rgb[:, 2].max()), 0)
        # смещения граней — в байтах RGB, в пределах лумпа
        fo, fl = lump(b.data, 6)
        ofs = [struct.unpack_from("<i", b.data, fo + 20 * i + 16)[0] for i in range(fl // 20)]
        self.assertTrue(all(0 <= o < ln and o % 3 == 0 for o in ofs))

    def test_check_rejects(self):
        b = self.build()
        with self.assertRaises(q.BspError):
            q.check2(b"IBSP" + struct.pack("<i", 29) + bytes(b.data[8:]))
        with self.assertRaises(q.BspError):
            q.check(b.data)                                      # не BSP29

    def test_pcx_palette(self):
        pal = np.arange(768, dtype=np.uint8).reshape(256, 3) % 251
        data = b"\x0a" * 200 + b"\x0c" + pal.tobytes()
        self.assertTrue(np.array_equal(q.read_pcx_palette(data), pal))
        self.assertIsNone(q.read_pcx_palette(b"\x0a" * 900))


class Q2CommandTest(unittest.TestCase):
    def cfg(self, game, home):
        return SimpleNamespace(profile="quake2", exe=r"C:\r\quake2\bin\quake2_idb.exe", game_root=game, home=home,
                               width=800, height=600, show_window=False, cvars={}, extra_args="", renderer="gl")

    def test_command(self):
        with tempfile.TemporaryDirectory() as game, tempfile.TemporaryDirectory() as home:
            os.makedirs(os.path.join(game, "baseq2"))
            open(os.path.join(game, "baseq2", "pak0.pak"), "wb").close()
            args, cwd, h = session._quake2_command(self.cfg(game, home), 47101)
            line = " ".join(args)
            self.assertIn("+set basedir .", line)
            self.assertIn("+set idb_width 800 +set idb_height 600", line)
            self.assertIn("+set idb_port 47101", line)
            self.assertEqual(args[-2:], ["+echo", "idb"])
            self.assertEqual(cwd, home)
            self.assertLessEqual(len(args), 50)                    # MAX_NUM_ARGVS (qcommon.h)
            self.assertNotIn(" ", session._no_spaces(game) or "")
            session._prepare_quake2_home(self.cfg(game, home), home)
            with open(os.path.join(home, "baseq2", "config.cfg"), encoding="ascii") as f:
                cfg = f.read()
            self.assertIn('set vid_ref "gl"', cfg)
            self.assertIn('set gl_mode "9"', cfg)

    def test_no_game(self):
        with self.assertRaises(Exception):
            session._quake2_command(self.cfg("", tempfile.gettempdir()), 47101)


if __name__ == "__main__":
    unittest.main()

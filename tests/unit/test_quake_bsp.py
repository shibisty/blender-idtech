"""quake_bsp: карта BSP29 из треугольников (пределы движка, плоскости, текстуры, освещение), командная строка хоста."""
import os
import struct
import tempfile
import unittest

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


class QuakeBspTest(unittest.TestCase):
    def scene(self):
        room = box((-512, -512, 0), (512, 512, 300), True)
        pillar = box((-40, -40, 0), (40, 40, 200), False)
        tris = np.concatenate([room, pillar])
        uv = tris[:, :, :2] / 128.0
        mats = np.array([0] * len(room) + [1] * len(pillar))
        tex = np.full((64, 64, 3), 180, np.uint8)
        tex[::8] = 60
        m = [q.Material("wall", rgb=tex, size0=(64, 64)), q.Material("pillar", color=(0.8, 0.2, 0.1))]
        return tris, uv, mats, m

    def test_room_builds_and_loads(self):
        tris, uv, mats, m = self.scene()
        lights = [q.Light("point", origin=(-300, -300, 200), light=600)]
        b = q.build(tris, uv, mats, m, palette(), lights=lights, ambient=8)
        st = q.check(b.data)
        self.assertEqual(st["textures"], 2)
        self.assertLessEqual(st["leafs"], q.MAX_LEAFS)
        self.assertGreaterEqual(st["faces"], len(tris))          # разрезы по 256 текселей и плоскостям дерева
        # лист 0 — твёрдый, остальные пустые, без видимости
        lo, n = struct.unpack_from("<ii", b.data, 4 + 8 * 10)
        contents = [struct.unpack_from("<ii", b.data, lo + 28 * i) for i in range(n // 28)]
        self.assertEqual(contents[0][0], q.CONTENTS_SOLID)
        self.assertTrue(all(c == (q.CONTENTS_EMPTY, -1) for c in contents[1:]))

    def test_light_and_shadow(self):
        # пол 512x512 и плита над частью пола: под плитой тень от лампы сверху
        floor = box((-256, -256, -16), (256, 256, 0), False)
        slab = box((-256, -256, 100), (0, 256, 110), False)
        tris = np.concatenate([floor, slab])
        uv = np.zeros((len(tris), 3, 2))
        mats = np.zeros(len(tris), int)
        m = [q.Material("grey", color=(0.5, 0.5, 0.5))]
        b = q.build(tris, uv, mats, m, palette(), lights=[q.Light("point", origin=(0, 0, 400), light=900)])
        lo, ln = struct.unpack_from("<ii", b.data, 4 + 8 * 8)
        light = np.frombuffer(b.data, np.uint8, ln, lo)
        self.assertGreater(light.max(), 100)
        self.assertEqual(light.min(), 0)                           # в тени и снизу — ничего (окружения нет)

    def test_two_sided_doubles_faces(self):
        quad = np.array([[(0, 0, 0), (64, 0, 0), (64, 64, 0)], [(0, 0, 0), (64, 64, 0), (0, 64, 0)]], float)
        uv = np.zeros((2, 3, 2))
        m = [q.Material("x", color=(1, 1, 1))]
        one = q.check(q.build(quad, uv, [0, 0], m, palette()).data)["faces"]
        two = q.check(q.build(quad, uv, [0, 0], m, palette(), two_sided=[True, True]).data)["faces"]
        self.assertEqual(two, 2 * one)

    def test_axial_planes_are_positive(self):
        n, d, t, flip = q._canonical(np.array([0.0, 0.0, -1.0]), -5.0)
        self.assertEqual((tuple(n), d, t, flip), ((0.0, 0.0, 1.0), 5.0, 2, True))

    def test_subdivide_extents(self):
        big = np.array([[(0, 0, 0), (2000, 0, 0), (2000, 2000, 0)]], float)
        uv = big[:, :, :2] / 64.0
        tex = np.full((64, 64, 3), 128, np.uint8)
        b = q.build(big, uv, [0], [q.Material("t", rgb=tex, size0=(64, 64))], palette(), density=1.0)
        q.check(b.data)                                            # Bad surface extents -> исключение

    def test_dense_uv_extents_after_weld(self):
        # одна грань с развёрткой в 300 раз плотнее остальных: сварка вершин (1/64) — это много текселей
        rng = np.random.default_rng(3)
        tris, uvs = [], []
        for i in range(40):
            o = rng.uniform(-500, 500, 3)
            t = o + rng.uniform(-60, 60, (3, 3))
            tris.append(t)
            uvs.append(t[:, :2] / 64.0 * (300.0 if i == 7 else 1.0))
        tex = np.full((64, 64, 3), 128, np.uint8)
        b = q.build(np.array(tris), np.array(uvs), np.zeros(40, int), [q.Material("t", rgb=tex, size0=(64, 64))],
                    palette())
        q.check(b.data)

    def test_texture_coords_stay_in_engine_range(self):
        # плотная развёртка далеко от начала координат: s, t грани за -99999 (начальное maxs CalcSurfaceExtents)
        t = np.array([[(20000, 20000, 0), (20010, 20000, 0), (20010, 20010, 0)]], float)
        uv = t[:, :, :2] * 0.5
        tex = np.full((64, 64, 3), 128, np.uint8)
        q.check(q.build(t, uv, [0], [q.Material("t", rgb=tex, size0=(64, 64))], palette(), density=64.0).data)

    def test_quantize_skips_fullbrights(self):
        pal = palette()
        idx = q.quantize(np.array([[[255, 255, 255]]], np.uint8), pal)
        self.assertLess(int(idx[0, 0]), q.FULLBRIGHT_FIRST)

    def test_pak_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "pak0.pak")
            q.write_pak(p, {"gfx/palette.lmp": bytes(768), "maps/x.bsp": b"abc"})
            self.assertEqual(q.read_pak(p, "maps/x.bsp"), b"abc")
            self.assertIsNone(q.read_pak(p, "nope"))


def _native_tool():
    """idb_qbsp: из IDB_QBSP или собранный cc из hosts/quake/tools (нет компилятора — тест пропускается)."""
    import shutil
    import subprocess
    exe = os.environ.get("IDB_QBSP", "")
    if exe and os.path.isfile(exe):
        return exe
    cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    src = os.path.join(os.path.dirname(__file__), "..", "..", "hosts", "quake", "tools", "idb_qbsp.c")
    if not cc or not os.path.isfile(src) or os.name == "nt":
        return ""
    exe = os.path.join(tempfile.gettempdir(), "idb_qbsp_test")
    r = subprocess.run([cc, "-O2", "-o", exe, src, "-lm", "-lpthread"], capture_output=True)
    return exe if r.returncode == 0 else ""


class QuakeNativeTest(unittest.TestCase):
    def test_native_matches_limits_and_loads(self):
        exe = _native_tool()
        if not exe:
            self.skipTest("no idb_qbsp and no C compiler")
        room = box((-512, -512, 0), (512, 512, 300), True)
        pillar = box((-40, -40, 0), (40, 40, 200), False)
        tris = np.concatenate([room, pillar])
        uv = tris[:, :, :2] / 128.0
        mats = np.array([0] * len(room) + [1] * len(pillar))
        tex = np.full((64, 64, 3), 180, np.uint8)
        m = [q.Material("wall", rgb=tex, size0=(64, 64)), q.Material("pillar", color=(0.8, 0.2, 0.1))]
        with tempfile.TemporaryDirectory() as d:
            b = q.build_native(exe, d, tris, uv, mats, m, palette(),
                               lights=[q.Light("point", origin=(-300, -300, 200), light=600),
                                       q.Light("sun", direction=(0.3, 0.2, -1), value=100)], ambient=8)
        st = q.check(b.data, q.Limits(bsp2=True))
        self.assertEqual(st["textures"], 2)
        self.assertGreaterEqual(st["faces"], len(tris))
        lo, ln = struct.unpack_from("<ii", b.data, 4 + 8 * 8)
        self.assertGreater(np.frombuffer(b.data, np.uint8, ln, lo).max(), 100)


class QuakeHostCommandTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        r = self.tmp.name
        self.game = os.path.join(r, "Quake")
        os.makedirs(os.path.join(self.game, "id1"))
        open(os.path.join(self.game, "id1", "pak0.pak"), "wb").close()
        b = os.path.join(r, "runtime", "quake", "bin")
        os.makedirs(b)
        open(os.path.join(b, "quake_idb.exe"), "wb").close()
        self.cfg = session.HostConfig()
        self.cfg.profile = "quake"
        self.cfg.renderer = "software"
        self.cfg.exe = os.path.join(b, "quake_idb.exe")
        self.cfg.game_root = self.game
        self.root = r

    def tearDown(self):
        self.tmp.cleanup()

    def test_shareware_is_enough(self):
        # карту грузит мост, мимо файловой системы игры: pak0.pak хватит
        args, _, _ = session.host_command(self.cfg, 47200)
        self.assertEqual(args[-1], "+idb_pump")
        self.assertEqual(args[args.index("-heapsize") + 1], "262144")      # не PE: как 32-битный

    def test_x64_host_gets_large_heap(self):
        import struct
        exe = self.cfg.exe
        head = bytearray(512)
        head[0:2] = b"MZ"
        struct.pack_into("<I", head, 0x3C, 0x80)
        head[0x80:0x84] = b"PE\0\0"
        struct.pack_into("<H", head, 0x84, 0x8664)
        with open(exe, "wb") as f:
            f.write(head)
        args, _, _ = session.host_command(self.cfg, 47200)
        self.assertEqual(session.exe_bits(exe), 64)
        self.assertEqual(args[args.index("+r_maxsurfs") + 1], "2000000")

    def test_registered(self):
        open(os.path.join(self.game, "id1", "pak1.pak"), "wb").close()
        args, cwd, home = session.host_command(self.cfg, 47200)
        self.assertEqual(home, os.path.join(self.root, "runtime", "quake", "home"))
        self.assertEqual(args[args.index("-basedir") + 1], os.path.normpath(home))
        self.assertEqual(args[args.index("+idb_port") + 1], "47200")
        self.assertEqual(args[-1], "+idb_pump")


if __name__ == "__main__":
    unittest.main()

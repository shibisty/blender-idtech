"""host_command: командная строка хоста Doom 3 / BFG, проверки файлов."""
import os
import tempfile
import unittest

from helpers import addon_module

session = addon_module("session")
client = addon_module("client")


class HostCommandTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = self.tmp.name
        self.game = os.path.join(root, "Doom 3")
        os.makedirs(os.path.join(self.game, "base"))
        for prof, exe in (("doom3", "DOOM3.exe"), ("doom3-bfg", "Doom3BFG.exe")):
            d = os.path.join(root, "runtime", prof, "bin")
            os.makedirs(d)
            open(os.path.join(d, exe), "wb").close()
        self.root = root

    def tearDown(self):
        self.tmp.cleanup()

    def cfg(self, profile="doom3", renderer=None):
        c = session.HostConfig()
        c.profile = profile
        c.exe = os.path.join(self.root, "runtime", profile, "bin", session.EXHIBITS[profile]["exe"])
        c.game_root = self.game
        c.renderer = renderer or session.RENDERERS[profile][0]
        return c

    @staticmethod
    def cvars(args):
        out = {}
        for i, a in enumerate(args):
            if a == "+set":
                out[args[i + 1]] = args[i + 2]
        return out

    def test_doom3(self):
        args, cwd, home = session.host_command(self.cfg(renderer="nv20"), 47123)
        cv = self.cvars(args)
        self.assertEqual(cv["fs_basepath"], os.path.normpath(self.game))
        self.assertEqual(cv["fs_savepath"], os.path.normpath(home))
        self.assertEqual(home, os.path.join(self.root, "runtime", "doom3", "home"))
        self.assertEqual(cwd, os.path.join(self.root, "runtime", "doom3", "bin"))
        self.assertEqual((cv["r_renderer"], cv["idb_port"], cv["r_mode"], cv["r_fullscreen"]), ("nv20", "47123", "-1", "0"))
        self.assertEqual(args[-1], "+idb_pump")
        self.assertNotIn("com_smp", cv)

    def test_bfg(self):
        args, _, _ = session.host_command(self.cfg("doom3-bfg"), 47124)
        cv = self.cvars(args)
        self.assertEqual((cv["com_smp"], cv["r_windowWidth"], cv["r_windowHeight"]), ("0", "1280", "720"))
        self.assertNotIn("r_renderer", cv)
        self.assertEqual(args[-1], "+idb_pump")

    def test_errors(self):
        c = self.cfg()
        c.renderer = "glsl"
        with self.assertRaises(client.IdbError):
            session.host_command(c, 1)
        c = self.cfg()
        c.game_root = os.path.join(self.root, "nothing")
        with self.assertRaises(client.IdbError) as cm:
            session.host_command(c, 1)
        self.assertEqual(cm.exception.fmt, "no base folder in the game folder: %s")
        c = self.cfg()
        c.exe = os.path.join(self.root, "missing.exe")
        with self.assertRaises(client.IdbError):
            session.host_command(c, 1)
        c = self.cfg()
        c.profile = "quake3"
        with self.assertRaises(client.IdbError):
            session.host_command(c, 1)

    def test_extra_args_before_pump(self):
        c = self.cfg()
        c.extra_args = "+set r_multiSamples 4"
        args, _, _ = session.host_command(c, 1)
        self.assertEqual(args[-4:], ["+set", "r_multiSamples", "4", "+idb_pump"])


if __name__ == "__main__":
    unittest.main()

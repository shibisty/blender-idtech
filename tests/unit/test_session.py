"""session: сессия с поддельным хостом в режиме attach — карта, рендер, кадры вьюпорта, F12."""
import unittest

from helpers import addon_module, cmds, fake_host, wait_for

session = addon_module("session")

CAM = {"origin": [-256, 0, 96], "axis": [1, 0, 0, 0, 1, 0, 0, 0, 1], "fov_x": 90.0, "fov_y": 60.0, "znear": 3.0}


def config(port, map_name="game/fake"):
    c = session.HostConfig()
    c.mode = "attach"
    c.port = port
    c.map = map_name
    return c


class SessionTest(unittest.TestCase):
    def setUp(self):
        self.port, self.state, self._stop = fake_host()
        self.s = session.Session(config(self.port))

    def tearDown(self):
        self.s.stop()
        self._stop()

    def ready(self):
        self.s.start()
        self.assertTrue(wait_for(lambda: self.s.state in (self.s.READY, self.s.ERROR), 10), self.s.state)
        self.assertEqual(self.s.state, self.s.READY, self.s.message)

    def test_start_loads_map_and_renderer(self):
        self.ready()
        self.assertEqual(self.s.loaded_map, "game/fake")
        self.assertEqual([m["map"] for m in cmds(self.state, "stage")], ["game/fake"])
        cv = cmds(self.state, "cvar")
        self.assertEqual((cv[0]["name"], cv[0]["value"]), ("r_renderer", "best"))

    def test_empty_world(self):
        self.s = session.Session(config(self.port, ""))
        self.ready()
        self.assertEqual([m["map"] for m in cmds(self.state, "stage")], [""])

    def test_change_map_and_renderer_without_restart(self):
        self.ready()
        self.s.set_map("game/other")
        self.assertTrue(wait_for(lambda: self.s.loaded_map == "game/other", 5))
        self.s.set_renderer("arb")
        self.assertTrue(wait_for(lambda: cmds(self.state, "cvar")[-1].get("value") == "arb", 5))
        a, b = config(1, "game/a"), config(1, "game/b")
        b.renderer = "nv20"
        self.assertEqual(a.key(), b.key())

    def test_graphics_cvars(self):
        self.ready()
        self.s.set_cvars({"r_lightScale": "1", "r_multiSamples": "0"})
        self.assertTrue(wait_for(lambda: self.state.get("cvars", {}).get("r_lightScale") == "1", 5))
        self.s.set_cvars({"r_lightScale": "1", "r_multiSamples": "4"})      # смена MSAA -> vid_restart
        self.assertTrue(wait_for(lambda: any(m.get("line") == "vid_restart" for m in cmds(self.state, "console")), 5))
        n = len(cmds(self.state, "cvar"))
        self.s.set_cvars({"r_lightScale": "1", "r_multiSamples": "4"})      # то же — ничего не шлётся
        self.s.invalidate()
        import time
        time.sleep(0.3)
        self.assertEqual(len(cmds(self.state, "cvar")), n)

    def test_missing_map_keeps_session(self):
        self.ready()
        self.s.set_map("missing")
        self.assertTrue(wait_for(lambda: self.s.loaded_map == "missing", 5))
        self.assertEqual(self.s.state, self.s.READY)
        self.assertEqual(self.s.msg[0], "map %s did not load: %s")
        self.s.request_view(32, 16, CAM)                  # кадры идут дальше (пустой мир)
        self.assertTrue(wait_for(lambda: self.s.poll_frame() is not None, 5))
        self.s.release_frame()

    def test_viewport_frame(self):
        self.ready()
        self.s.request_view(80, 40, CAM, env={"time": 1.5})
        self.assertTrue(wait_for(lambda: self.s.poll_frame() is not None, 5))
        w, h, mv = self.s.poll_frame()
        self.assertEqual((w, h, len(mv)), (80, 40, 80 * 40 * 4))
        del mv
        self.s.release_frame()
        self.assertEqual(cmds(self.state, "camera")[-1]["origin"], [-256, 0, 96])
        self.assertEqual(cmds(self.state, "env")[-1]["time"], 1.5)

    def test_render_still(self):
        self.ready()
        w, h, data = self.s.render_still(48, 24, CAM, settle=3, env={"time": -1})
        self.assertEqual((w, h, len(data)), (48, 24, 48 * 24 * 16))
        f = cmds(self.state, "frame")[-1]
        self.assertEqual((f["w"], f["h"], f["settle"]), (48, 24, 3))

    def test_error_message_is_translatable(self):
        orig = session.client.connect
        session.client.connect = lambda port, wait=0, process=None: orig(port, wait=0.3, process=process)
        s = session.Session(config(1))
        s.start()
        try:
            self.assertTrue(wait_for(lambda: s.state == s.ERROR, 5), s.state)
            fmt, args = s.msg
            self.assertEqual(fmt, "can't connect to host on port %d: %s")
            self.assertEqual(args[0], 1)
        finally:
            session.client.connect = orig
            s.stop()


if __name__ == "__main__":
    unittest.main()

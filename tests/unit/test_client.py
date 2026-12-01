"""client: запросы, пачки, ошибки, параллельные команды при ожидании кадра (поддельный хост)."""
import threading
import struct
import time
import unittest

from helpers import addon_module, cmds, fake_host

client = addon_module("client")
MESH = struct.pack("<III", 0x4D424449, 1, 0)


class ClientTest(unittest.TestCase):
    def setUp(self):
        self.port, self.state, self._stop = fake_host()
        self.cli = client.connect(self.port, wait=5)

    def tearDown(self):
        self.cli.close()
        self._stop()

    def test_hello(self):
        r = self.cli.hello()
        self.assertTrue(r["ok"])
        self.assertEqual(r["maps"], ["game/fake"])

    def test_error_keeps_msgid(self):
        with self.assertRaises(client.IdbError) as cm:
            self.cli.request("no_such_cmd")
        self.assertIn("no_such_cmd", str(cm.exception))

    def test_idb_error_format(self):
        e = client.IdbError("loading map %s…", "game/a")
        self.assertEqual(str(e), "loading map game/a…")
        self.assertEqual((e.fmt, e.fargs), ("loading map %s…", ("game/a",)))

    def test_pipeline_sends_all(self):
        reqs = [("object.put", MESH + b"x" * 988, {"oid": i, "origin": [0, 0, 0]}) for i in range(300)]
        self.assertEqual(self.cli.pipeline(reqs), [])
        puts = cmds(self.state, "object.put")
        self.assertEqual([m["oid"] for m in puts], list(range(300)))
        self.assertTrue(all(m["_data"] == 1000 for m in puts))
        self.assertEqual(len(self.state["objects"]), 300)

    def test_pipeline_collects_errors(self):
        errs = self.cli.pipeline([("hello", None, {}), ("bogus", None, {}), ("status", None, {})])
        self.assertEqual(len(errs), 1)

    def test_frame(self):
        w, h, mv, r = self.cli.frame(64, 32)
        self.assertEqual((w, h), (64, 32))
        self.assertEqual(len(mv), 64 * 32 * 4)
        del mv

    def test_send_does_not_wait_for_pending_frame(self):
        self.state["frame_delay"] = 0.6
        done = []
        t = threading.Thread(target=lambda: done.append(self.cli.frame(32, 32)[:2]))
        t.start()
        time.sleep(0.1)                         # кадр уже ждёт ответа
        t0 = time.time()
        self.cli.send("light.put", lid=1, type="point", origin=[0, 0, 0])
        self.assertLess(time.time() - t0, 0.2)
        r = self.cli.request("status")          # ответ придёт после кадра, но без взаимной блокировки
        self.assertTrue(r["ok"])
        t.join(5)
        self.assertEqual(done, [(32, 32)])
        self.assertIn(1, self.state["lights"])

    def test_closed_connection(self):
        self.cli.close()
        with self.assertRaises(client.IdbError):
            self.cli.request("hello", timeout=2)

    def test_connect_timeout(self):
        with self.assertRaises(client.IdbError):
            client.connect(1, wait=0.3)


if __name__ == "__main__":
    unittest.main()

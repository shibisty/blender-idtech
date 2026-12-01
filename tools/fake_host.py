"""Поддельный хост IDB: тот же протокол, что у мостов hosts/doom3 и hosts/doom3-bfg, но без движка.

Рисует небо и сетку пола (шаг 64 единицы, как сетка редактора Doom 3) по камере из Blender — проверить аддон
(камера, кадр, разделяемая память) до того, как собран движок. Windows и Linux (на Linux кадр — файл в /dev/shm).

    python tools/fake_host.py [--port 47101]
"""
import argparse
import json
import math
import mmap
import socket
import struct
import sys
import time

try:
    import numpy as np
except ImportError:      # без numpy — однотонный кадр
    np = None

HEADER = struct.Struct("<5I2I2I2I1I2f2I")
MAGIC = 0x46424449       # 'IDBF'
MESH_MAGIC = 0x4D424449  # 'IDBM'


class Shm:
    def __init__(self, prefix):
        self.prefix = prefix
        self.gen = 0
        self.mm = None
        self.capacity = 0
        self.front = 0
        self.seq = 0
        self.name = ""

    def _open(self, capacity):
        if self.mm is not None:
            self.mm.close()
        self.name = "Local\\%s_%d" % (self.prefix, self.gen)
        self.gen += 1
        size = HEADER.size + 2 * capacity
        if sys.platform == "win32":
            self.mm = mmap.mmap(-1, size, tagname=self.name)
        else:
            path = "/dev/shm/" + self.name.replace("Local\\", "")
            with open(path, "w+b") as f:
                f.truncate(size)
                self.mm = mmap.mmap(f.fileno(), size)
        self.capacity = capacity
        self.front = 0
        self._write_header([0, 0], [0, 0], [0, 0], [0.0, 0.0])

    def _write_header(self, seq, w, h, ms):
        HEADER.pack_into(self.mm, 0, MAGIC, 0, HEADER.size, self.capacity, self.front,
                         seq[0], seq[1], w[0], w[1], h[0], h[1], 1, ms[0], ms[1], 0, 0)

    def publish(self, rgba_f32_bytes, w, h, ms):
        need = w * h * 16
        if need > self.capacity:
            self._open(need + need // 4)
        hdr = list(HEADER.unpack_from(self.mm, 0))
        back = 1 - hdr[4]
        off = HEADER.size + back * self.capacity
        self.mm[off:off + need] = rgba_f32_bytes
        self.seq += 1
        seq, ws, hs, mss = [hdr[5], hdr[6]], [hdr[7], hdr[8]], [hdr[9], hdr[10]], [hdr[12], hdr[13]]
        seq[back], ws[back], hs[back], mss[back] = self.seq, w, h, ms
        self.front = back
        self._write_header(seq, ws, hs, mss)
        return back


def render(cam, w, h, linear=False):
    """Небо-градиент + сетка на плоскости z=0, лучи из камеры (пространство Doom: Z вверх)."""
    if np is None:
        return struct.pack("<4f", 0.3, 0.4, 0.5, 1.0) * (w * h)
    pos = np.array(cam["origin"], np.float32)
    ax = np.array(cam["axis"], np.float32).reshape(3, 3)
    fwd, left, up = ax[0], ax[1], ax[2]
    right = -left
    tx = math.tan(math.radians(cam["fov_x"]) / 2)
    ty = math.tan(math.radians(cam["fov_y"]) / 2)
    ys = ((np.arange(h, dtype=np.float32) + 0.5) / h * 2 - 1) * ty      # строки снизу вверх
    xs = ((np.arange(w, dtype=np.float32) + 0.5) / w * 2 - 1) * tx
    X, Y = np.meshgrid(xs, ys)
    rays = fwd[None, None, :] + X[..., None] * right[None, None, :] + Y[..., None] * up[None, None, :]
    rays /= np.linalg.norm(rays, axis=2, keepdims=True)
    sky = np.stack([0.45 + 0.3 * rays[..., 2], 0.6 + 0.25 * rays[..., 2], 0.85 + 0.1 * rays[..., 2]], axis=2)
    img = np.clip(sky, 0, 1)
    with np.errstate(divide="ignore", invalid="ignore"):
        tt = -pos[2] / rays[..., 2]
    hit = (tt > 0) & np.isfinite(tt)
    gx = (pos[0] + rays[..., 0] * tt) / 64.0
    gy = (pos[1] + rays[..., 1] * tt) / 64.0
    line = (np.abs(gx - np.round(gx)) < 0.03) | (np.abs(gy - np.round(gy)) < 0.03)
    axis_x = np.abs(gy) < 0.06
    axis_y = np.abs(gx) < 0.06
    ground = np.where(line[..., None], 0.75, 0.35) * np.ones(3, np.float32)
    ground = np.where(axis_x[..., None], np.array([0.9, 0.2, 0.2], np.float32), ground)
    ground = np.where(axis_y[..., None], np.array([0.3, 0.8, 0.2], np.float32), ground)
    fog = np.exp(-np.nan_to_num(tt, nan=1e9, posinf=1e9) / 2400.0)[..., None]
    ground = ground * fog + img * (1 - fog)
    img = np.where(hit[..., None], ground, img)
    if linear:
        img = np.where(img <= 0.04045, img / 12.92, ((img + 0.055) / 1.055) ** 2.4)
    rgba = np.concatenate([img, np.ones((h, w, 1), np.float32)], axis=2).astype(np.float32)
    return rgba.tobytes()


def serve(conn, shm, state):
    f = conn.makefile("rb")
    while True:
        line = f.readline()
        if not line:
            return
        msg = json.loads(line)
        data = f.read(msg["bytes"]) if msg.get("bytes") else None
        cmd, rid = msg.get("cmd"), msg.get("id")
        if "log" in state:                                   # тесты: журнал всех команд (без данных)
            state["log"].append(dict(msg, _data=len(data or b"")))
            if data is not None:
                state.setdefault("data", []).append((cmd, data))
        reply = {"id": rid, "ok": True}
        if cmd == "hello":
            reply.update(engine="fake", proto=0, renderer="arb2", map=state["map"], renderers=["arb", "arb2"],
                         maps=state.get("maps", ["game/fake"]), gl_vendor="fake", gl_renderer="fake host",
                         gl_version="0")
        elif cmd == "status":
            reply.update(map=state["map"], map_ready=True, frame=state["frame"], w=state["w"], h=state["h"],
                         objects=len(state["objects"]), lights=len(state.get("lights", {})),
                         start=[0, 0, 0, 90], bounds=[-512, -512, -64, 512, 512, 256])
        elif cmd == "stage":
            if msg.get("map") == "missing":
                reply = {"id": rid, "ok": False, "error": "map missing: no .proc (run dmap?)"}
            else:
                state["map"] = msg.get("map", "")
        elif cmd == "camera":
            for k in ("origin", "axis", "fov_x", "fov_y", "znear"):
                if k in msg:
                    state["cam"][k] = msg[k]
        elif cmd == "frame":
            if state.get("frame_delay"):
                time.sleep(state["frame_delay"])
            t0 = time.time()
            w, h = int(msg.get("w", 640)), int(msg.get("h", 360))
            state["w"], state["h"] = w, h
            state["frame"] += 1
            buf = shm.publish(render(state["cam"], w, h, bool(msg.get("linear", 0))), w, h, 0.0)
            ms = (time.time() - t0) * 1000
            reply.update(shm=shm.name, buf=buf, w=w, h=h, seq=shm.seq, ms=ms, frame=state["frame"])
        elif cmd == "object.put":
            if not data or struct.unpack_from("<I", data, 0)[0] != MESH_MAGIC:
                reply = {"id": rid, "ok": False, "error": "mesh: bad magic"}
            else:
                state["objects"][msg.get("oid")] = len(data)
        elif cmd == "object.remove":
            state["objects"].pop(msg.get("oid"), None)
        elif cmd == "material.put":
            state.setdefault("materials", {})[msg.get("name")] = (data or b"").decode("ascii", "replace")
        elif cmd == "scene.clear":
            state["objects"].clear()
        elif cmd == "quit":
            conn.sendall((json.dumps(reply) + "\n").encode())
            sys.exit(0)
        elif cmd == "light.put":
            state.setdefault("lights", {})[msg.get("lid")] = msg
        elif cmd == "light.remove":
            state.setdefault("lights", {}).pop(msg.get("lid"), None)
        elif cmd == "ambient":
            state["ambient"] = msg
        elif cmd == "cvar":
            state.setdefault("cvars", {})
            if "value" in msg:
                state["cvars"][msg["name"]] = msg["value"]
            reply.update(name=msg.get("name"), value=state["cvars"].get(msg.get("name"), ""),
                         renderer=state["cvars"].get("r_renderer", "arb2"))
        elif cmd == "console":
            reply.update(known=True)
        elif cmd in ("env", "object.xform"):
            pass
        else:
            reply = {"id": rid, "ok": False, "error": "unknown cmd '%s'" % cmd}
        if rid is not None:
            conn.sendall((json.dumps(reply) + "\n").encode())


def new_state(maps=("game/fake",)):
    return {"map": "", "frame": 0, "w": 0, "h": 0, "objects": {}, "maps": list(maps),
            "cam": {"origin": [-256, 0, 96], "axis": [1, 0, 0, 0, 1, 0, 0, 0, 1], "fov_x": 90.0, "fov_y": 73.74}}


def _accept_loop(srv, shm, state):
    while True:
        try:
            conn, _ = srv.accept()
        except OSError:
            return                                           # сокет закрыт (stop)
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        try:
            serve(conn, shm, state)
        except (ConnectionError, OSError, SystemExit):
            pass
        finally:
            conn.close()


def start(port=0):
    """Хост в потоке этого процесса (тесты). Возвращает (порт, state, stop). state["log"] — все команды."""
    import threading
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", port))
    srv.listen(4)
    port = srv.getsockname()[1]
    shm = Shm("idb_test_%d" % port)
    state = new_state()
    state["log"] = []
    threading.Thread(target=_accept_loop, args=(srv, shm, state), daemon=True).start()

    def stop():
        srv.close()
    return port, state, stop


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=47101)
    a = ap.parse_args()
    shm = Shm("idb_%d" % a.port)
    state = new_state()
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", a.port))
    srv.listen(1)
    print("fake IDB host on 127.0.0.1:%d" % a.port, flush=True)
    _accept_loop(srv, shm, state)


if __name__ == "__main__":
    main()

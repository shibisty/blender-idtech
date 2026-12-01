"""Клиент протокола IDB (doc/protocol.md): TCP-команды + кадр в разделяемой памяти.

Без bpy: модуль проверяется вне Blender (tests/unit, tools/fake_host.py). Транспорт тот же, что у X-Ray Bridge
(blender-xray), у кадра своё магическое число 'IDBF'.
"""
import json
import mmap
import os
import socket
import struct
import sys
import threading
import time

HEADER = struct.Struct("<5I2I2I2I1I2f2I")   # idb_frame_header, 64 байта
FRAME_MAGIC = 0x46424449
FORMAT_RGBA32F = 1
assert HEADER.size == 64


class IdbError(RuntimeError):
    """fmt — английская строка-msgid (переводится в интерфейсе, см. i18n.py), args — подстановки."""

    def __init__(self, fmt, *args):
        self.fmt, self.fargs = str(fmt), args
        super().__init__(self.fmt % args if args else self.fmt)


def _open_mapping(name, size):
    """Открыть именованное отображение хоста. Windows: Local\\имя; иначе файл в /dev/shm (fake_host)."""
    if sys.platform == "win32":
        return mmap.mmap(-1, size, tagname=name)
    path = os.path.join("/dev/shm", name.replace("Local\\", ""))
    f = open(path, "r+b")
    try:
        return mmap.mmap(f.fileno(), size)
    finally:
        f.close()


class FrameMapping:
    """Чтение кадра из разделяемой памяти по имени из ответа `frame`."""

    def __init__(self):
        self.name = None
        self.mm = None
        self.capacity = 0

    def close(self):
        if self.mm is not None:
            try:
                self.mm.close()
            except BufferError:
                pass        # на буфер ещё ссылается memoryview — закроется сборщиком
        self.mm = None
        self.name = None

    def _ensure(self, name):
        if name == self.name and self.mm is not None:
            return
        self.close()
        probe = _open_mapping(name, HEADER.size)
        try:
            hdr = HEADER.unpack_from(probe, 0)
        finally:
            probe.close()
        if hdr[0] != FRAME_MAGIC:
            raise IdbError("shared memory: bad magic")
        header_size, capacity = hdr[2], hdr[3]
        self.mm = _open_mapping(name, header_size + 2 * capacity)
        self.name = name
        self.capacity = capacity

    def view(self, name, buf):
        """memoryview на float32 RGBA кадра `buf` (строки снизу вверх) и его размер."""
        self._ensure(name)
        hdr = HEADER.unpack_from(self.mm, 0)
        header_size, capacity, fmt = hdr[2], hdr[3], hdr[11]
        w, h = hdr[7 + buf], hdr[9 + buf]
        if fmt != FORMAT_RGBA32F:
            raise IdbError("shared memory: unsupported format %d", fmt)
        off = header_size + buf * capacity
        mv = memoryview(self.mm)[off:off + w * h * 16].cast("f")
        return w, h, mv


class IdbClient:
    """Одно соединение с хостом, потокобезопасно.

    Ответы читает отдельный поток и раздаёт по id: долгий запрос (кадр с адаптацией R2) не блокирует
    другие команды — сдвиг лампы уходит в хост сразу, а не после готового кадра."""

    def __init__(self, port, host="127.0.0.1", timeout=5.0):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.sock.settimeout(None)
        self._rfile = self.sock.makefile("rb")
        self._wlock = threading.Lock()          # запись в сокет
        self._plock = threading.Lock()          # _pending, _next_id
        self._pending = {}                      # id -> [Event, ответ]
        self._closed = None                     # причина обрыва
        self._next_id = 1
        self.frames = FrameMapping()
        self._reader = threading.Thread(target=self._read_loop, name="idb-reader", daemon=True)
        self._reader.start()

    def close(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)     # будит поток чтения
        except OSError:
            pass
        for f in (self._rfile, self.sock):
            try:
                f.close()
            except OSError:
                pass
        self.frames.close()

    def _read_loop(self):
        try:
            while True:
                line = self._rfile.readline()
                if not line:
                    break
                try:
                    reply = json.loads(line.decode("utf-8", "replace"))
                except ValueError:
                    continue
                with self._plock:
                    slot = self._pending.pop(reply.get("id"), None)
                if slot is not None:
                    slot[1] = reply
                    slot[0].set()
        except OSError:
            pass
        with self._plock:
            self._closed = "host closed connection"
            pending, self._pending = self._pending, {}
        for slot in pending.values():
            slot[0].set()

    def _send(self, msg, data=None):
        if data is not None:
            msg["bytes"] = len(data)
        line = (json.dumps(msg, ensure_ascii=True, separators=(",", ":")) + "\n").encode("ascii")
        with self._wlock:
            self.sock.sendall(line if data is None else line + bytes(data))

    def _register(self):
        with self._plock:
            if self._closed:
                raise IdbError(self._closed)
            rid = self._next_id
            self._next_id += 1
            slot = [threading.Event(), None]
            self._pending[rid] = slot
            return rid, slot

    def send(self, cmd, data=None, **fields):
        """Команда без ответа."""
        fields["cmd"] = cmd
        self._send(fields, data)

    def request(self, cmd, data=None, timeout=30.0, **fields):
        """Команда с ответом; бросает IdbError при ok=false."""
        rid, slot = self._register()
        fields["cmd"] = cmd
        fields["id"] = rid
        try:
            self._send(fields, data)
        except OSError as e:
            with self._plock:
                self._pending.pop(rid, None)
            raise IdbError("host closed connection") from e
        if not slot[0].wait(timeout):
            with self._plock:
                self._pending.pop(rid, None)
            raise IdbError("timeout waiting for '%s'", cmd)
        reply = slot[1]
        if reply is None:
            raise IdbError("host closed connection")
        if not reply.get("ok", False):
            raise IdbError(reply.get("error", "error"))
        return reply

    def pipeline(self, reqs, timeout=300.0):
        """Пачка запросов без ожидания каждого: reqs = [(cmd, data, fields)]. Возвращает список ошибок."""
        slots = []
        for cmd, data, fields in reqs:
            rid, slot = self._register()
            f = dict(fields)
            f["cmd"] = cmd
            f["id"] = rid
            self._send(f, data)
            slots.append((rid, slot))
        t_end = time.time() + timeout
        errors, left = [], 0
        for rid, slot in slots:
            if not slot[0].wait(max(0.0, t_end - time.time())):
                with self._plock:
                    self._pending.pop(rid, None)
                left += 1
                continue
            if slot[1] is None:
                raise IdbError("host closed connection")
            if not slot[1].get("ok", False):
                errors.append(slot[1].get("error", "error"))
        if left:
            raise IdbError("timeout: the host did not answer %d of %d requests", left, len(reqs))
        return errors

    # --- удобные обёртки

    def hello(self):
        return self.request("hello", client="idtech_bridge", proto=0)

    def frame(self, w, h, settle=1, gamma=True, linear=True, timeout=30.0):
        """Запросить кадр; вернуть (w, h, memoryview float32, ответ)."""
        r = self.request("frame", w=int(w), h=int(h), settle=int(settle), gamma=1 if gamma else 0,
                         linear=1 if linear else 0, timeout=timeout)
        fw, fh, mv = self.frames.view(r["shm"], int(r["buf"]))
        return fw, fh, mv, r


def connect(port, wait=60.0, process=None):
    """Подключиться к хосту, ожидая его запуска до `wait` секунд (движок грузится долго)."""
    t_end = time.time() + wait
    last = None
    while time.time() < t_end:
        if process is not None and process.poll() is not None:
            raise IdbError("host exited with code %s", process.returncode)
        try:
            return IdbClient(port, timeout=2.0)
        except OSError as e:
            last = e
            time.sleep(0.25)
    raise IdbError("can't connect to host on port %d: %s", port, last)

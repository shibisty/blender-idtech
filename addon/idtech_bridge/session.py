"""Сессия с хостом idTech: запуск движка, подключение, карта, рендер (r_renderer), кадры в фоне.

Сеть и ожидание — в рабочем потоке; текстуры GPU создаются только в главном потоке Blender (poll_frame).
Без bpy — проверяется вне Blender.
"""
import os
import subprocess
import threading
import time

from . import client


def _print_log(msg):
    print("idTech:", msg)


log = _print_log        # engine.py подменяет на журнал аддона (runtime\<экспонат>\home\idb_addon.log)

# экспонаты музея: исполняемый файл в runtime\<профиль>\bin и рендеры (значения r_renderer)
EXHIBITS = {
    "doom3": {"exe": "DOOM3.exe", "renderers": ("best", "arb", "arb2", "nv10", "nv20", "r200")},
    "doom3-bfg": {"exe": "Doom3BFG.exe", "renderers": ("glsl",)},
}
RENDERERS = {k: v["renderers"] for k, v in EXHIBITS.items()}


class HostConfig:
    """Что и как запускать. Заполняется из настроек аддона и сцены (prefs.py / props.py)."""

    def __init__(self):
        self.profile = "doom3"
        self.mode = "launch"          # launch — запустить хост; attach — подключиться к уже запущенному
        self.exe = ""                 # runtime\<профиль>\bin\DOOM3.exe | Doom3BFG.exe
        self.game_root = ""           # каталог игры (fs_basepath): base\*.pk4 (Doom 3) или base\*.resources (BFG)
        self.home = ""                # fs_savepath хоста: конфиг, логи, картинки сцены (home\base\textures\idb)
        self.port = 47101
        self.run_port = 0             # фактический порт запущенного хоста (не входит в key)
        self.renderer = "best"        # r_renderer (Doom 3) — меняется без перезапуска
        self.map = ""                 # "" — пустой мир под сцену Blender; иначе карта, напр. game/mars_city1
        self.width, self.height = 1280, 720     # начальный размер окна (кадры больше — vid_restart в хосте)
        self.show_window = False
        self.readback = 0             # Doom 3: 0 — передний буфер после обмена, 1 — задний через CaptureRenderToFile
        self.extra_args = ""
        self.cvars = {}               # графика из панели (props.cvars) — меняется без перезапуска

    def key(self):
        # смена рендера и карты — без перезапуска; всё остальное — новый процесс
        return (self.profile, self.mode, self.exe, self.game_root, self.home, self.port, self.show_window,
                self.readback, self.extra_args)


def _free_port(start):
    """Первый свободный порт от start: не подключиться по ошибке к хосту, оставшемуся от прошлого запуска."""
    import socket
    for port in range(start, start + 200):
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", port))
            return port
        except OSError:
            continue
        finally:
            s.close()
    raise client.IdbError("no free port from %d", start)


def default_home(exe):
    """runtime\\<профиль>\\bin\\X.exe -> runtime\\<профиль>\\home."""
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(exe))), "home") if exe else ""


def host_command(cfg, port):
    """(аргументы, рабочий каталог) запуска хоста; проверяет файлы. Без запуска — для тестов."""
    ex = EXHIBITS.get(cfg.profile)
    if ex is None:
        raise client.IdbError("profile %s is not supported yet", cfg.profile)
    if cfg.renderer not in ex["renderers"]:
        raise client.IdbError("renderer %s is not available in %s", cfg.renderer, cfg.profile)
    if not cfg.exe or not os.path.isfile(cfg.exe):
        raise client.IdbError("host executable not found: %s (run build.bat)", cfg.exe or "-")
    game = cfg.game_root
    if not game or not os.path.isdir(os.path.join(game, "base")):
        raise client.IdbError("no base folder in the game folder: %s", game or "-")
    home = cfg.home or default_home(cfg.exe)
    bindir = os.path.dirname(os.path.abspath(cfg.exe))

    def cv(name, value):
        return ["+set", name, str(value)]

    args = [cfg.exe]
    args += cv("fs_basepath", os.path.normpath(game)) + cv("fs_savepath", os.path.normpath(home))
    args += cv("r_fullscreen", 0) + cv("r_swapInterval", 0) + cv("s_noSound", 1) + cv("com_allowConsole", 1)
    args += cv("win_allowMultipleInstances", 1) + cv("logFile", 2)
    args += cv("idb_port", port) + cv("idb_show", 1 if cfg.show_window else 0)
    if cfg.profile == "doom3":
        args += cv("fs_cdpath", "") + cv("r_mode", -1) + cv("r_customWidth", cfg.width) + cv("r_customHeight", cfg.height)
        args += cv("r_renderer", cfg.renderer) + cv("idb_readback", cfg.readback)
        args += cv("win_xpos", 32) + cv("win_ypos", 32)     # мост уводит окно за экран, движок запомнил бы это место
    else:
        args += cv("r_windowWidth", cfg.width) + cv("r_windowHeight", cfg.height)
        args += cv("r_windowX", 32) + cv("r_windowY", 32)
        args += cv("com_skipIntroVideos", 1) + cv("com_smp", 0)
    if "r_multiSamples" in cfg.cvars:
        args += cv("r_multiSamples", cfg.cvars["r_multiSamples"])      # с самого начала: смена потом — vid_restart
    if cfg.extra_args.strip():
        args += cfg.extra_args.split()
    args.append("+idb_pump")
    return args, bindir, home


def _launch_host(cfg):
    cfg.run_port = _free_port(cfg.port)
    args, cwd, home = host_command(cfg, cfg.run_port)
    os.makedirs(os.path.join(home, "base"), exist_ok=True)
    log("запуск: %s" % subprocess.list2cmdline(args))
    return subprocess.Popen(args, cwd=cwd)


class Session:
    STOPPED, STARTING, LOADING, READY, ERROR = "stopped", "starting", "loading", "ready", "error"

    def __init__(self, cfg):
        self.cfg = cfg
        self.state = self.STOPPED
        self.message = ""
        self.msg = ("", ())
        self.info = {}                # ответ hello
        self.loaded_map = None        # карта, загруженная хостом ("" — пустой мир)
        self.renderer = ""            # рендер, который выбрал движок (hello/cvar)
        self.process = None
        self.cli = None
        self._lock = threading.Lock()
        self._frame_lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = False
        self._thread = None
        self._want = None             # dict(w, h, cam, settle, gamma, env)
        self._want_rev = 0
        self._frame = None            # (w, h, memoryview, reply)
        self._frame_rev = 0
        self._consumed = True
        self.on_frame = None          # вызывается из рабочего потока, когда кадр готов
        self._still = False
        self._map_pending = None
        self._renderer_pending = None
        self._cvars_want = {}         # консольные переменные графики (панель), name -> value
        self._cvars_sent = {}

    # --- управление

    def start(self):
        if self._thread:
            return
        self._stop = False
        self._set(self.STARTING, "starting host…")
        self._thread = threading.Thread(target=self._run, name="idb-session", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop = True
        self._wake.set()
        cli = self.cli
        if cli is not None:
            try:
                if self.cfg.mode == "launch":
                    cli.request("quit", timeout=2.0)
            except Exception:       # noqa: BLE001
                pass
            cli.close()
        if self._thread:
            self._thread.join(3.0)
        self._thread = None
        if self.process is not None and self.process.poll() is None:
            try:
                self.process.wait(5.0)
            except subprocess.TimeoutExpired:
                self.process.kill()
        self.process = None
        self.cli = None
        self.state = self.STOPPED

    def alive(self):
        return self._thread is not None and self.state not in (self.STOPPED, self.ERROR)

    # --- главный поток

    def request_view(self, w, h, cam, settle=1, gamma=True, env=None):
        """Запросить кадр с камерой cam (renderView_t: origin, axis, fov_x, fov_y, znear)."""
        want = {"w": int(w), "h": int(h), "cam": cam, "settle": settle, "gamma": bool(gamma), "env": env}
        with self._lock:
            if want != self._want:
                self._want = want
                self._want_rev += 1
        self._wake.set()

    def invalidate(self):
        """Сцена изменилась (не камера): запросить новый кадр."""
        with self._lock:
            self._want_rev += 1
        self._wake.set()

    def poll_frame(self):
        """Новый кадр (w, h, memoryview float32 RGBA) или None. Вызвавший должен вызвать release_frame()."""
        with self._lock:
            if self._frame is None or self._consumed:
                return None
            return self._frame[:3]

    def release_frame(self):
        with self._lock:
            self._consumed = True
        self._wake.set()

    def call(self, cmd, **fields):
        """Синхронная команда из главного потока (кнопки UI)."""
        if not self.cli:
            raise client.IdbError("no connection to the host")
        return self.cli.request(cmd, **fields)

    def set_map(self, name):
        """Сменить карту без перезапуска хоста ("" — пустой мир)."""
        self.cfg.map = name
        with self._lock:
            self._map_pending = name
        self._wake.set()

    def set_renderer(self, name):
        """r_renderer — движок переключает бэкенд со следующего кадра (SetBackEndRenderer)."""
        self.cfg.renderer = name
        with self._lock:
            self._renderer_pending = name
            self._want_rev += 1
        self._wake.set()

    def set_cvars(self, cvars):
        """Графика движка: отправить изменившиеся консольные переменные (r_multiSamples — с vid_restart)."""
        with self._lock:
            if cvars == self._cvars_want:
                return
            self._cvars_want = dict(cvars)
            self._want_rev += 1
        self._wake.set()

    def _apply_cvars(self):
        with self._lock:
            want = dict(self._cvars_want)
        changed = {k: v for k, v in want.items() if self._cvars_sent.get(k) != v}
        if not changed:
            return
        for k, v in changed.items():
            self.cli.request("cvar", name=k, value=v)
        log("графика: %s" % ", ".join("%s %s" % kv for kv in sorted(changed.items())))
        if "r_multiSamples" in changed and "r_multiSamples" in self._cvars_sent:
            self.cli.request("console", line="vid_restart")
        elif self._cvars_sent and any(k.startswith("image_") for k in changed):
            self.cli.request("console", line="reloadImages")            # уже загруженные картинки — заново
        self._cvars_sent.update(changed)

    # --- рабочий поток

    def _set(self, state, fmt="", *args):
        """message — английский текст (журнал); msg — (msgid, args) для перевода в интерфейсе (i18n.session_text)."""
        self.msg = (str(fmt), args)
        self.state = state
        self.message = (fmt % args) if args else str(fmt)

    def _run(self):
        try:
            if self.cfg.mode == "launch":
                self.process = _launch_host(self.cfg)
            self._set(self.STARTING, "connecting…")
            # движок грузит pk4/resources и запускает рендер до первого кадра — долго
            self.cli = client.connect(self.cfg.run_port or self.cfg.port, wait=180.0, process=self.process)
            self.info = self.cli.hello()
            self.renderer = self.info.get("renderer", "")
            log("хост: %s, GL: %s / %s, рендеры %s, выбран %s" % (
                self.info.get("engine"), self.info.get("gl_vendor"), self.info.get("gl_renderer"),
                self.info.get("renderers"), self.renderer))
            if self.cfg.profile == "doom3":
                self._apply_renderer(self.cfg.renderer)
            self._apply_cvars()
            self._load_map(self.cfg.map)
            self._set(self.READY, "")
            self._loop()
        except Exception as e:      # noqa: BLE001 — показываем любую ошибку в UI
            if not self._stop:
                if isinstance(e, client.IdbError):
                    self._set(self.ERROR, e.fmt, *e.fargs)
                else:
                    self._set(self.ERROR, "%s", str(e))
                try:
                    log("хост: ошибка: %s" % e)
                except Exception:   # noqa: BLE001
                    pass

    def _apply_renderer(self, name):
        r = self.cli.request("cvar", name="r_renderer", value=name)
        self.renderer = r.get("renderer", name)
        log("r_renderer %s -> бэкенд %s" % (name, self.renderer))

    def _load_map(self, name):
        if name == self.loaded_map:
            return
        self._set(self.LOADING, "loading map %s…", name or "-")
        t0 = time.time()
        try:
            self.cli.request("stage", map=name, timeout=600.0)
        except client.IdbError as e:
            # нет .proc и т.п.: хост остался с пустым миром — сессия жива, сообщение видно в панели
            self.loaded_map = name
            log("карта %r не загрузилась: %s" % (name, e))
            self._set(self.READY, "map %s did not load: %s", name, str(e))
            return
        self.loaded_map = name
        log("карта %r загружена за %.1f с" % (name, time.time() - t0))
        self._set(self.READY, "")

    def _loop(self):
        sent_rev, sent_env = -1, None
        while not self._stop:
            self._wake.wait(0.1)
            self._wake.clear()
            if self.process is not None and self.process.poll() is not None:
                raise client.IdbError("the host exited (code %s)", self.process.returncode)
            with self._lock:
                want, rev, consumed = self._want, self._want_rev, self._consumed
                mp, self._map_pending = self._map_pending, None
                rp, self._renderer_pending = self._renderer_pending, None
            if mp is not None:
                with self._frame_lock:
                    self._load_map(mp)
                sent_rev = -1
                continue
            if rp is not None:
                self._apply_renderer(rp)
            self._apply_cvars()
            if want is None or not consumed or self._still or rev == sent_rev:
                continue
            with self._frame_lock:                   # кадр вьюпорта и кадр F12 не перебивают друг друга
                if self._still:
                    continue
                if want["env"] is not None and want["env"] != sent_env:
                    self.cli.send("env", **want["env"])
                    sent_env = want["env"]
                self.cli.send("camera", **want["cam"])
                w, h, mv, reply = self.cli.frame(want["w"], want["h"], settle=want["settle"], gamma=want["gamma"])
            with self._lock:
                self._frame = (w, h, mv, reply)
                self._frame_rev += 1
                self._consumed = False
            sent_rev = rev
            cb = self.on_frame
            if cb:
                cb()

    # --- кадр для F12 (синхронно, в потоке рендера Blender)

    def render_still(self, w, h, cam, settle=1, gamma=True, env=None):
        """Кадр для F12 через то же соединение (хост обслуживает одного клиента). Возвращает (w, h, bytes)."""
        if not self.cli or self.state != self.READY:
            raise client.IdbError("host not ready: %s", self.message or self.state)
        self._still = True
        try:
            with self._frame_lock:
                if env:
                    self.cli.send("env", **env)
                self.cli.send("camera", **cam)
                fw, fh, mv, _ = self.cli.frame(w, h, settle=settle, gamma=gamma, timeout=300.0)
                data = bytes(mv)
                del mv
                return fw, fh, data
        finally:
            self._still = False
            self.invalidate()                         # вьюпорт: вернуть свою камеру и размер

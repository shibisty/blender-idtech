"""Сцена Blender -> карта idTech 3 (Quake III Arena, RTCW, Enemy Territory): треугольники, материалы, лампы ->
q3_bsp.build -> <home>/<каталог игры>/maps/idb_scene.bsp, textures/idb/*.tga, scripts/idb_scene.shader -> хост
загружает её как мир рендера (stage).

Как и в Quake, сцена — это карта: свет запекается в лайтмапы (как q3map), поэтому любая правка сцены (кроме
камеры) — новая карта; сборка идёт, только если что-то поменялось (хэш).

Бюджет: рендер 1999 года рисует не больше 65536 поверхностей за кадр, q3map держал до 512K вершин и индексов на
карту. Сцена больше «бюджета треугольников» отбирается целыми объектами (крупные по площади — первыми), как у Quake.
"""
import hashlib
import math
import os
import threading
import time

import mathutils
import numpy as np

from . import coords, q3_bsp
from .scene_sync import _energy, _input, _mean_rgb, _socket_image

DEFAULT_COLOR = (0.8, 0.8, 0.8)
SCENE_MAP = "idb_scene"
GAME_DIRS = {"quake3": "baseq3", "rtcw": "main", "et": "etmain"}
BSP_VERSIONS = {"quake3": 46, "rtcw": 47, "et": 47}
CUTOUT_ALPHA = 0.5              # картинка с пикселями прозрачнее — alphaFunc (листва, решётки)


def _name(s, used):
    base = "".join(c if c.isalnum() or c in "_-" else "_" for c in (s or "mat")).lower()[:40] or "mat"
    n, k = base, 0
    while n in used:
        k += 1
        n = "%s_%d" % (base, k)
    used.add(n)
    return n


class Q3Sync:
    def __init__(self, home, profile, units=coords.UNITS_PER_METER):
        self.home = home
        self.profile = profile
        self.game_dir = GAME_DIRS.get(profile, "baseq3")
        self.version = BSP_VERSIONS.get(profile, 46)
        self.units = float(units)
        self.lock = threading.Lock()
        self.last_hash = None
        self.tri_budget = 200000
        self.sample = q3_bsp.SAMPLE
        self.sun_scale = 0.333
        self.lamp_scale = 1.0
        self.world_ambient = 0.25
        self.sky = 0.35
        self.sky_samples = 12
        self.exposure = 1.0
        self.bounce = 0.0
        self.stats = {}
        self.message = ""
        self.view = None
        self.budget_cut = (0, 0, 0)
        self.objects = {}
        self.n_obj = -1
        self.vert_budget = 0
        self.sent_verts = 0
        self.clear = (0.0, 0.0, 0.0)    # фон кадра (sRGB): цвет мира
        self._img_cache = {}
        self._env_mean = {}

    def game_path(self, rel):
        return os.path.join(self.home, self.game_dir, *rel.split("/"))

    def map_path(self):
        return self.game_path("maps/%s.bsp" % SCENE_MAP)

    # --- сбор сцены -------------------------------------------------------------------------------------

    def _material(self, mat, used):
        if mat is None:
            return ("<none>",), q3_bsp.Material(_name("default", used), color=DEFAULT_COLOR)
        color, img = DEFAULT_COLOR, None
        if mat.use_nodes and mat.node_tree:
            bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
            if bsdf is not None:
                bc = _input(bsdf, "Base Color")
                img = _socket_image(bc)
                if bc is not None and not bc.is_linked:
                    color = tuple(bc.default_value[:3])
        else:
            color = tuple(mat.diffuse_color[:3])
        two = not mat.use_backface_culling
        if img is None:
            return (("c", mat.name, tuple(round(c, 4) for c in color), two),
                    q3_bsp.Material(_name(mat.name, used), color=color, two_sided=two))
        key = (img.name, img.filepath_raw, tuple(img.size))
        cached = self._img_cache.get(key)
        if cached is None or img.is_dirty:
            w, h = img.size
            px = np.empty(w * h * 4, np.float32)
            img.pixels.foreach_get(px)
            px = px.reshape(h, w, 4)[::-1]                              # Blender: снизу вверх; игра: сверху вниз
            step = max(1, max(w, h) // 1024)
            px = px[::step, ::step]
            rgb = (np.clip(px[:, :, :3], 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)
            alpha = None
            if img.channels == 4 and (px[:, :, 3] < CUTOUT_ALPHA).mean() > 0.01:
                alpha = (np.clip(px[:, :, 3], 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)
            cached = (rgb, alpha)
            self._img_cache[key] = cached
        return (("i", mat.name, two) + key,
                q3_bsp.Material(_name(mat.name, used), rgb=cached[0], alpha=cached[1], two_sided=two))

    def _collect(self, depsgraph):
        u = self.units
        objs = []           # (pos (T,3,3), uv (T,3,2), nrm (T,3,3), mat (T,), площадь)
        mats, mat_index, used = [], {}, set()
        lights = []
        lamp_k = self.sun_scale * u * u / (4.0 * math.pi) * self.exposure * self.lamp_scale
        for inst in depsgraph.object_instances:
            ob = inst.object
            mw = inst.matrix_world
            if ob.type == "LIGHT":
                L = ob.data
                col = tuple(float(c) for c in L.color)
                if L.type == "SUN":
                    d = (mw.to_3x3() @ mathutils.Vector((0, 0, -1))).normalized()
                    lights.append(q3_bsp.Light("sun", color=col, value=_energy(L) * self.sun_scale * self.exposure,
                                               direction=tuple(d), shadows=bool(L.use_shadow)))
                    continue
                if L.type not in ("POINT", "SPOT", "AREA"):
                    continue
                # сила как освещённость от лампы Blender (Вт / 4 pi d^2) в тех же единицах, что солнце (sun_scale на
                # Вт/м^2): «текстура как есть» на расстоянии d; q3map: photons / d^2
                lt = q3_bsp.Light("point", color=col, value=_energy(L) * lamp_k,
                                  origin=tuple(coords.vec(mw.translation, u)), shadows=bool(L.use_shadow))
                if L.type == "SPOT":
                    d = (mw.to_3x3().normalized() @ mathutils.Vector((0, 0, -1))).normalized()
                    lt.kind, lt.direction = "spot", tuple(d)
                    lt.cone = min(float(L.spot_size), math.radians(179.0)) * 0.5
                lights.append(lt)
                continue
            if ob.type not in ("MESH", "CURVE", "SURFACE", "META", "FONT"):
                continue
            try:
                me = ob.to_mesh()
            except RuntimeError:
                continue
            if me is None:
                continue
            try:
                me.calc_loop_triangles()
                nt = len(me.loop_triangles)
                if not nt:
                    continue
                nv, nl = len(me.vertices), len(me.loops)
                vco = np.empty(nv * 3, np.float32)
                me.vertices.foreach_get("co", vco)
                m4 = np.array(mw, dtype=np.float64)
                pos = vco.reshape(-1, 3).astype(np.float64) @ m4[:3, :3].T + m4[:3, 3]
                lv = np.empty(nl, np.int32)
                me.loops.foreach_get("vertex_index", lv)
                ln = np.empty(nl * 3, np.float32)
                me.corner_normals.foreach_get("vector", ln) if hasattr(me, "corner_normals") else \
                    me.loops.foreach_get("normal", ln)
                nm = np.linalg.inv(m4[:3, :3]).T
                ln = ln.reshape(-1, 3).astype(np.float64) @ nm.T
                uv = np.zeros((nl, 2), np.float32)
                if me.uv_layers.active:
                    t = np.empty(nl * 2, np.float32)
                    me.uv_layers.active.data.foreach_get("uv", t)
                    uv = t.reshape(-1, 2)
                tl = np.empty(nt * 3, np.int32)
                me.loop_triangles.foreach_get("loops", tl)
                tl = tl.reshape(-1, 3)
                if np.linalg.det(m4[:3, :3]) < 0:
                    tl = tl[:, [0, 2, 1]]
                tm = np.empty(nt, np.int32)
                me.loop_triangles.foreach_get("material_index", tm)
                slots = ob.material_slots
                tmat = np.empty(nt, np.int64)
                for mi in np.unique(tm):
                    mat = slots[mi].material if mi < len(slots) else None
                    key, qm = self._material(mat, used)
                    gi = mat_index.get(key)
                    if gi is None:
                        gi = len(mats)
                        mat_index[key] = gi
                        mats.append(qm)
                    tmat[tm == mi] = gi
                p = pos[lv[tl]] * u
                area = float(np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1).sum() * 0.5)
                objs.append((p, uv[tl], ln[tl], tmat, area))
            finally:
                ob.to_mesh_clear()
        scene = depsgraph.scene
        amb, self.clear = self._world(scene)
        if self.world_ambient > 0.0 and max(amb) > 0.0:
            lights.append(q3_bsp.Light("ambient", color=amb, value=self.world_ambient * 0.25 * self.exposure,
                                       shadows=False))
        if self.sky > 0.0 and max(amb) > 0.0:
            # свет неба с тенями: у Quake III — небесные шейдеры с q3map_surfacelight
            lights.append(q3_bsp.Light("sky", color=amb, value=self.sky * self.exposure, samples=self.sky_samples))
        return objs, mats, lights

    def _world(self, scene):
        """(цвет мира, линейный, для света; фон кадра — sRGB)."""
        w = scene.world
        if w is None:
            return (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)
        c, s = tuple(w.color), 1.0
        if w.use_nodes and w.node_tree:
            bg = next((n for n in w.node_tree.nodes if n.type == "BACKGROUND"), None)
            if bg is not None:
                ci, si = bg.inputs.get("Color"), bg.inputs.get("Strength")
                if ci is not None and not ci.is_linked:
                    c = tuple(ci.default_value[:3])
                elif ci is not None:
                    img = _socket_image(ci)                     # HDRI: средний цвет картинки окружения
                    if img is not None:
                        key = (img.name, img.filepath_raw, tuple(img.size))
                        if key not in self._env_mean:
                            try:
                                self._env_mean[key] = _mean_rgb(img)
                            except Exception:       # noqa: BLE001
                                self._env_mean[key] = (0.05, 0.05, 0.05)
                        c = self._env_mean[key]
                if si is not None:
                    s = float(si.default_value)
        lin = tuple(max(0.0, float(x) * s) for x in c[:3])
        srgb = tuple(min(1.0, x * 12.92 if x <= 0.0031308 else 1.055 * x ** (1 / 2.4) - 0.055) for x in lin)
        return lin, srgb

    # --- сборка -----------------------------------------------------------------------------------------

    def _hash(self, objs, mats, lights):
        h = hashlib.sha1()
        for pos, uv, nrm, tm, _ in objs:
            for a in (pos, uv, nrm):
                h.update(np.ascontiguousarray(a, np.float32).tobytes())
            h.update(tm.tobytes())
        for m in mats:
            h.update(repr((m.name, m.color, m.two_sided)).encode())
            for a in (m.rgb, m.alpha):
                if a is not None:
                    h.update(hashlib.sha1(np.ascontiguousarray(a).tobytes()).digest())
        for L in lights:
            h.update(repr(sorted(vars(L).items())).encode())
        h.update(repr((self.tri_budget, self.sample, self.version, self.clear)).encode())
        return h.hexdigest()

    def _select(self, objs):
        """Целые объекты до бюджета треугольников: крупные по площади на треугольник — первыми."""
        total = sum(len(o[3]) for o in objs)
        if total <= self.tri_budget:
            return objs, 0
        order = sorted(range(len(objs)), key=lambda i: -objs[i][4] / max(len(objs[i][3]), 1) ** 0.5)
        out, tris = [], 0
        for i in order:
            n = len(objs[i][3])
            if tris + n <= self.tri_budget:
                out.append(objs[i])
                tris += n
        return out, len(objs) - len(out)

    def build(self, depsgraph, log=print):
        """Собрать карту, если сцена поменялась. True — новая карта записана."""
        with self.lock:
            t0 = time.perf_counter()
            objs, mats, lights = self._collect(depsgraph)
            hsh = self._hash(objs, mats, lights)
            if hsh == self.last_hash and os.path.isfile(self.map_path()):
                return False
            if not objs:
                raise q3_bsp.BspError("the scene has no geometry")
            total = sum(len(o[3]) for o in objs)
            sel, cut = self._select(objs)
            if cut:
                log("%s: в карту %d объектов из %d (бюджет %d треугольников, в сцене %d)" % (
                    self.profile, len(sel), len(objs), self.tri_budget, total))
            tris = np.concatenate([o[0] for o in sel])
            uvs = np.concatenate([o[1] for o in sel])
            nrms = np.concatenate([o[2] for o in sel])
            tm = np.concatenate([o[3] for o in sel])
            ob = np.concatenate([np.full(len(o[3]), i, np.int64) for i, o in enumerate(sel)])
            visible = _bvh_visible(sel)
            b = q3_bsp.build(tris, uvs, nrms, tm, ob, mats, lights=lights, visible=visible, sample=self.sample,
                             version=self.version, log=log)
            q3_bsp.check(b.data)
            for rel, data in b.textures.items():
                _write(self.game_path(rel), data)
            _write(self.game_path("scripts/idb_scene.shader"), b.shader.encode("latin-1"))
            _write(self.map_path(), b.data)
            self.last_hash = hsh
            self.stats = dict(b.stats, source_triangles=total)
            self.budget_cut = (cut, 0, 0)
            log("%s: карта %s: %s, %.1f с" % (self.profile, self.map_path(), self.stats, time.perf_counter() - t0))
            return True


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def _bvh_visible(objs):
    """Тени лучами по геометрии карты: mathutils.bvhtree."""
    from mathutils.bvhtree import BVHTree
    tris = np.concatenate([o[0] for o in objs]).reshape(-1, 3)
    n = len(tris) // 3
    tree = BVHTree.FromPolygons([tuple(p) for p in tris], [(3 * i, 3 * i + 1, 3 * i + 2) for i in range(n)],
                                all_triangles=True, epsilon=0.0)
    V = mathutils.Vector
    ray = tree.ray_cast

    def visible(starts, ends):
        starts = np.asarray(starts, np.float64)
        d = np.asarray(ends, np.float64) - starts
        ln = np.linalg.norm(d, axis=1)
        dn = d / np.maximum(ln, 1e-9)[:, None]
        lim = ln - 0.5
        out = np.ones(len(starts), dtype=bool)
        for i in range(len(starts)):
            if ray(V(starts[i]), V(dn[i]), float(lim[i]))[0] is not None:
                out[i] = False
        return out
    return visible

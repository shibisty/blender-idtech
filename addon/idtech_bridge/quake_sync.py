"""Сцена Blender -> карта Quake (BSP29) для экспоната Quake: треугольники, материалы, лампы -> quake_bsp.build ->
runtime\\quake\\home\\id1\\maps\\idb_scene.bsp -> хост загружает её своей командой map.

В Quake сцена — это карта: геометрия и свет запекаются (qbsp + light.exe), поэтому любая правка сцены (кроме
камеры) — новая карта. Сборка идёт, только если что-то поменялось (хэш треугольников, материалов и ламп).

Бюджет: у Quake 1996 года карта — тысячи граней; рендер и загрузчик экспоната — оригинальные, с их лимитами
(листьев <= 8192, граней <= 32767, вершин <= 65535). Сложная сцена (Bistro) в них не помещается: в карту идут целые
объекты, пока помещаются (самые крупные по площади), до «бюджета треугольников»; если дерево всё равно не влезает —
бюджет уменьшается и сборка повторяется. Экспонату дают простые сцены: комната, улица из десятков объектов.

Quake 2 (Q2Sync) — то же самое в формате BSP38: карта в runtime\\quake2\\home\\baseq2\\maps, текстуры .wal (палитра
pics/colormap.pcx игры) в baseq2\\textures\\idb, свет цветной; пределы ref_gl больше (65535 листьев и граней).
"""
import hashlib
import math
import os
import threading
import time

import mathutils
import numpy as np

from . import coords, idtech_formats as fmt, quake_bsp
from .scene_sync import _energy, _input, _mean_rgb, _socket_image
from .session import QUAKE_MAP, quake_paks

DEFAULT_COLOR = (0.8, 0.8, 0.8)
DECAL_ALPHA = 0.5               # средняя непрозрачность картинки ниже — наклейка, в карту не идёт
# 128 в карте освещения — текстура как есть, 255 — вдвое ярче (colormap). Свет Doom 3 по умолчанию тоже удвоен
# (r_lightScale 2): солнце силой 3 x 0.333 даёт 256 — как у экспоната Doom 3 (03.12: со 128 улица была тёмной)
LIGHT_SCALE = 2.0


def read_palette(game):
    """gfx/palette.lmp из PAK игры (256 x RGB)."""
    for pak in quake_paks(game):
        data = quake_bsp.read_pak(pak, "gfx/palette.lmp")
        if data and len(data) >= 768:
            return np.frombuffer(data[:768], np.uint8).reshape(256, 3)
    raise quake_bsp.BspError("no gfx/palette.lmp in the Quake paks of %s" % (game or "-"))


class QuakeSync:
    GAME = "quake"

    def __init__(self, home, game, units=coords.UNITS_PER_METER):
        self.home = home
        self.game = game
        self.units = float(units)
        self.lock = threading.Lock()
        self.palette = None
        self.last_hash = None
        self.tri_budget = 30000
        self.density = 0.5
        self.sun_scale = 0.333
        self.lamp_scale = 1.0           # множитель радиуса «light» точечных ламп
        self.world_ambient = 0.25
        self.stats = {}
        self.message = ""
        self.view = None
        self.budget_cut = (0, 0, 0)
        self.objects = {}
        self.n_obj = -1
        self.vert_budget = 0
        self.sent_verts = 0
        self._img_cache = {}
        self._env_mean = {}
        self.bounce = 0.25
        self.sky = 0.35                 # свет неба, доля солнца
        self.sky_samples = 12
        self.exposure = 1.0

    def map_path(self):
        return os.path.join(self.home, "id1", "maps", QUAKE_MAP + ".bsp")

    # --- сбор сцены -------------------------------------------------------------------------------------

    def _material(self, mat):
        """(ключ, quake_bsp.Material без имени-дубля)"""
        if mat is None:
            return ("<none>",), quake_bsp.Material("default", color=DEFAULT_COLOR)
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
        if img is None:
            return ("c", mat.name, tuple(round(c, 4) for c in color)), quake_bsp.Material(mat.name, color=color)
        key = (img.name, img.filepath_raw, tuple(img.size))
        rgb = self._img_cache.get(key)
        if rgb is None or img.is_dirty:
            w, h = img.size
            px = np.empty(w * h * 4, np.float32)
            img.pixels.foreach_get(px)
            px = px.reshape(h, w, 4)[::-1]                              # Blender: снизу вверх; Quake: сверху вниз
            alpha = float(px[::8, ::8, 3].mean()) if img.channels == 4 else 1.0
            rgb = (np.clip(px[:, :, :3], 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)
            # уменьшить заранее: дальше всё равно до 256 и меньше
            step = max(1, max(w, h) // 512)
            if step > 1:
                rgb = rgb[::step, ::step]
            self._img_cache[key] = (rgb, (w, h), alpha)
            rgb = self._img_cache[key]
        qm = quake_bsp.Material(mat.name, rgb=rgb[0], size0=rgb[1])
        # Наклейки (грязь, лужи, мусор поверх мостовой — картинка с альфой, большей частью прозрачная): у мира Quake
        # нет прозрачности, непрозрачная наклейка ложится тёмным пятном на ту же плоскость (03.12). Не в карту.
        qm.skip = rgb[2] < DECAL_ALPHA
        return ("i", mat.name) + key, qm

    def _collect(self, depsgraph):
        u = self.units
        objs = []           # (verts (N,3), uv (N,2) по углам, tris (T,3), mat ключи (T,), closed)
        mats, mat_index = [], {}
        lights, sun = [], None
        cam = None
        for inst in depsgraph.object_instances:
            ob = inst.object
            mw = inst.matrix_world
            if ob.type == "LIGHT":
                L = ob.data
                if L.type == "SUN":
                    if sun is None:
                        d = (mw.to_3x3() @ mathutils.Vector((0, 0, -1))).normalized()
                        k = _energy(L) * self.sun_scale
                        # свет Quake одноцветный: сила по самому яркому каналу (по яркости тёплое солнце теряло
                        # половину, 03.12)
                        peak = max(float(L.color[0]), float(L.color[1]), float(L.color[2]))
                        sun = quake_bsp.Light("sun", direction=tuple(d),
                                              value=min(255.0, 128.0 * LIGHT_SCALE * k * peak * self.exposure),
                                              shadows=bool(L.use_shadow), color=_tint(L.color))
                    continue
                if L.type not in ("POINT", "SPOT", "AREA"):
                    continue
                energy = _energy(L)
                # радиус как у ламп экспоната Doom 3 (scene_sync): 4 м на 100 Вт, растёт как корень мощности
                rng = (float(L.cutoff_distance) if getattr(L, "use_custom_distance", False)
                       else 4.0 * math.sqrt(max(energy, 1.0) / 100.0)) * u * self.lamp_scale
                lt = quake_bsp.Light("point", origin=tuple(coords.vec(mw.translation, u)), light=rng,
                                     shadows=bool(L.use_shadow), color=_tint(L.color))
                if L.type == "SPOT":
                    d = (mw.to_3x3().normalized() @ mathutils.Vector((0, 0, -1))).normalized()
                    lt.kind, lt.direction = "spot", tuple(d)
                    lt.cone = math.cos(min(float(L.spot_size), math.radians(179.0)) * 0.5)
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
                # замкнутый меш (каждое ребро — у двух треугольников): видна только лицевая сторона
                tv = lv[tl]
                e = np.sort(np.concatenate([tv[:, [0, 1]], tv[:, [1, 2]], tv[:, [2, 0]]]), axis=1)
                _, cnt = np.unique(e[:, 0].astype(np.int64) * nv + e[:, 1], return_counts=True)
                closed = bool((cnt == 2).all())
                slots = ob.material_slots
                tmat = np.empty(nt, np.int64)
                cull = np.zeros(nt, bool)
                for mi in np.unique(tm):
                    mat = slots[mi].material if mi < len(slots) else None
                    key, qm = self._material(mat)
                    gi = mat_index.get(key)
                    if gi is None:
                        gi = len(mats)
                        mat_index[key] = gi
                        mats.append(qm)
                    tmat[tm == mi] = gi
                    cull[tm == mi] = bool(mat is not None and mat.use_backface_culling)
                skip = np.array([bool(getattr(m, "skip", False)) for m in mats], dtype=bool)
                keep = ~skip[tmat]
                if not keep.any():
                    continue
                objs.append(((pos[tv] * u)[keep], uv[tl][keep], tmat[keep], ((~cull) & (not closed))[keep]))
            finally:
                ob.to_mesh_clear()
        scene = depsgraph.scene
        if scene.camera is not None:
            cam = tuple(coords.vec(scene.camera.matrix_world.translation, u))
        ambient = self._ambient(scene)
        if sun is not None:
            lights.append(sun)
            if self.bounce > 0.0:
                # отражённый от земли, как у экспоната Doom 3 (у Quake его нет: стороны в тени — чёрные): снизу,
                # напротив солнца по горизонтали, без теней
                d = sun.direction
                b = (-d[0], -d[1], abs(d[2]) + 0.25)
                lights.append(quake_bsp.Light("sun", direction=b, value=sun.value * self.bounce, shadows=False,
                                              color=sun.color))
        if self.sky > 0.0:
            # свет неба: доля видимого неба над точкой, с тенями (поздние утилиты Quake: sunlight2/dirt; у light.exe
            # id не было) — в долях солнца, без солнца — от «текстуры как есть»
            base = sun.value if sun is not None else 128.0 * self.exposure
            lights.append(quake_bsp.Light("sky", light=float(self.sky_samples), value=min(255.0, base * self.sky),
                                          shadows=True))
        return objs, mats, lights, ambient, cam

    def _ambient(self, scene):
        w = scene.world
        if w is None or self.world_ambient <= 0.0:
            return 0.0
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
        lum = 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
        return min(255.0, 128.0 * LIGHT_SCALE * lum * s * self.world_ambient * self.exposure)

    # --- сборка -----------------------------------------------------------------------------------------

    def _hash(self, objs, mats, lights, ambient):
        h = hashlib.sha1()
        for pos, uv, tm, two in objs:
            h.update(np.ascontiguousarray(pos, np.float32).tobytes())
            h.update(np.ascontiguousarray(uv, np.float32).tobytes())
            h.update(tm.tobytes())
            h.update(two.tobytes())
        for m in mats:
            h.update(repr((m.name, m.color, m.size0)).encode())
            if m.rgb is not None:
                h.update(hashlib.sha1(np.ascontiguousarray(m.rgb).tobytes()).digest())
        for L in lights:
            h.update(repr(sorted(vars(L).items())).encode())
        h.update(repr((round(ambient, 3), self.tri_budget, self.density, self.sky,
                       self.sky_samples, self.exposure)).encode())
        return h.hexdigest()

    @staticmethod
    def _plane_keys(pos):
        """Ключи плоскостей треугольников (как quake_bsp._Planes: каноническая нормаль 0.02, расстояние 1),
        площади."""
        n = np.cross(pos[:, 1] - pos[:, 0], pos[:, 2] - pos[:, 0])
        a = np.linalg.norm(n, axis=1)
        ok = a > 1e-4
        n = n[ok] / a[ok, None]
        d = (n * pos[ok, 0]).sum(1)
        i = np.argmax(np.abs(n), axis=1)
        flip = n[np.arange(len(n)), i] < 0
        n[flip] *= -1
        d[flip] *= -1
        k = np.concatenate([np.round(n / 0.02), np.round(d)[:, None]], axis=1).astype(np.int64)
        return set(map(tuple, np.unique(k, axis=0).tolist())), float(a.sum() * 0.5)

    def _face_cost(self, obj, area):
        """Оценка граней карты от объекта: треугольники (двусторонние — вдвое) плюс разрезы по 224 текселя
        (плотность self.density текселей на единицу)."""
        nt = len(obj[2])
        two = int(obj[3].sum())
        return nt + two + area * self.density ** 2 / (quake_bsp.SUBDIVIDE * quake_bsp.SUBDIVIDE)

    def _select(self, objs, plane_budget, tri_cap, info, face_budget):
        """Целые объекты, пока плоскостей <= plane_budget, треугольников <= tri_cap и оценка граней <= face_budget:
        первыми — с наибольшей площадью на плоскость и на грань (стены, мостовая, крыши), мелочь и гладкие меши
        выпадают. Без упрощения: плоские поверхности остаются плоскими (кластеризация вершин делает из них много
        наклонных плоскостей — узлов)."""
        cost = [self._face_cost(objs[i], info[i][1]) for i in range(len(objs))]
        order = sorted(range(len(objs)), key=lambda i: -info[i][1] / (max(len(info[i][0]), 1) * max(cost[i], 1.0)) ** 0.5)
        planes, tris, faces, out = set(), 0, 0.0, []
        for i in order:
            keys, _ = info[i]
            nt = len(objs[i][2])
            if tris + nt > tri_cap or faces + cost[i] > face_budget:
                continue
            new = keys - planes
            if len(planes) + len(new) > plane_budget:
                continue
            planes |= new
            tris += nt
            faces += cost[i]
            out.append(objs[i])
        return out, len(planes)

    @staticmethod
    def _simplify(objs, target):
        """Кластеризация вершин одной сеткой на всю сцену до target треугольников."""
        total = sum(len(o[2]) for o in objs)
        if total <= target:
            return objs
        surf = []           # одна часть на (объект, материал, двусторонность): cluster не смешивает их углы
        for pos, uv, tm, two in objs:
            for key in sorted(set(zip(tm.tolist(), two.tolist()))):
                sel = (tm == key[0]) & (two == key[1])
                n = int(sel.sum())
                vx = np.zeros((n * 3, 8), np.float32)
                vx[:, :3] = pos[sel].reshape(-1, 3)
                vx[:, 3:5] = uv[sel].reshape(-1, 2)
                vx[:, 7] = 1.0
                surf.append((key, vx, np.arange(n * 3, dtype=np.int64)))
        pts = np.concatenate([s[1][:, :3] for s in surf])
        origin = pts.min(0)
        diag = float(np.linalg.norm(pts.max(0) - origin)) or 1.0
        lo, hi, best = diag / 4096.0, diag / 8.0, None

        def run(cell):
            out = []
            for key, vx, idx in surf:
                v, i = fmt.cluster(vx, idx, origin, cell)
                if len(i):
                    out.append((key, v, i))
            return out
        for _ in range(9):
            mid = math.sqrt(lo * hi)
            res = run(mid)
            if sum(len(i) // 3 for _, _, i in res) > target:
                lo = mid
            else:
                hi, best = mid, res
        if best is None:
            best = run(hi)
        out = []
        for key, v, i in best:
            c = v[i.astype(np.int64)].reshape(-1, 3, 8)
            n = len(c)
            out.append((c[:, :, :3].astype(np.float64), c[:, :, 3:5], np.full(n, key[0], np.int64),
                        np.full(n, bool(key[1]))))
        return out

    def build(self, depsgraph, log=print):
        """Собрать карту, если сцена поменялась. True — новая карта записана."""
        with self.lock:
            t0 = time.perf_counter()
            if self.palette is None:
                self.palette = self._read_palette()
            objs, mats, lights, ambient, cam = self._collect(depsgraph)
            hsh = self._hash(objs, mats, lights, ambient)
            if hsh == self.last_hash and os.path.isfile(self.map_path()):
                return False
            if not objs:
                raise quake_bsp.BspError("the scene has no geometry")
            total = sum(len(o[2]) for o in objs)
            # листьев BSP ~3 на плоскость, а движок держит 8192 (буфер видимости): бюджет — плоскости
            lim = self._limits()
            plane_budget = int(lim.leafs * 0.85 / quake_bsp.LEAFS_PER_PLANE)
            tri_cap = self.tri_budget
            face_budget = lim.faces * 0.8                  # оценка уже с разрезами; лишнее — повтор с меньшим
            info = [self._plane_keys(o[0]) for o in objs]
            last = None
            for attempt in range(6):
                simple, np_ = self._select(objs, plane_budget, tri_cap, info, face_budget)
                if not simple:
                    raise quake_bsp.BspError("no object fits the %s map limits" % self.GAME)
                log(self.GAME + ": объектов %d из %d, плоскостей %d (бюджет %d), треугольников %d" % (
                    len(simple), len(objs), np_, plane_budget, sum(len(o[2]) for o in simple)))
                tris = np.concatenate([o[0] for o in simple])
                uvs = np.concatenate([o[1] for o in simple])
                tm = np.concatenate([o[2] for o in simple])
                two = np.concatenate([o[3] for o in simple])
                # тени — по той же геометрии, что в карте
                tracer = _bvh_tracer(simple)
                try:
                    b = quake_bsp.build(tris, uvs, tm, mats, self.palette, lights=lights, ambient=ambient,
                                        two_sided=two, density=self.density, tracer=tracer, player_start=cam,
                                        log=log, limits=lim, game=self.GAME)
                    break
                except quake_bsp.BspError as e:
                    last = e
                    if "too many" not in str(e):
                        raise
                    k = min(0.9, e.scale or 0.6)
                    if "leafs" in str(e) or "nodes" in str(e) or "planes" in str(e):
                        plane_budget = int(plane_budget * k)
                    elif "faces" in str(e) or "marks" in str(e):
                        face_budget *= k
                    else:
                        tri_cap = int(min(tri_cap, len(tris)) * k)
                    log(self.GAME + ": %s — плоскостей %d, треугольников до %d" % (e, plane_budget, tri_cap))
                    target = tri_cap
            else:
                raise last
            # то, на чём движок остановится Sys_Error, — здесь, с понятной ошибкой
            (quake_bsp.check2 if self.GAME == "quake2" else quake_bsp.check)(b.data, lim)
            for name, data in b.textures.items():        # Quake 2: картинки .wal рядом с картой
                tp = os.path.join(os.path.dirname(os.path.dirname(self.map_path())), *name.split("/"))
                os.makedirs(os.path.dirname(tp), exist_ok=True)
                with open(tp, "wb") as f:
                    f.write(data)
            path = self.map_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "wb") as f:
                f.write(b.data)
            os.replace(tmp, path)
            self.last_hash = hsh
            self.stats = dict(b.stats, source_triangles=total, budget=tri_cap, plane_budget=plane_budget)
            self.budget_cut = (0, 0, 1 if len(tris) < total else 0)
            log(self.GAME + ": карта %s: %s, %.1f с" % (path, self.stats, time.perf_counter() - t0))
            return True

    def _read_palette(self):
        return read_palette(self.game)

    def _limits(self):
        return quake_bsp.Limits()


class Q2Sync(QuakeSync):
    """Сцена -> карта Quake 2 (BSP38) для ref_gl: то же дерево и свет, что у Quake, цвет ламп, текстуры .wal."""
    GAME = "quake2"

    def __init__(self, home, game, units=coords.UNITS_PER_METER):
        super().__init__(home, game, units)
        self.tri_budget = 60000
        self.density = 1.0

        self.clear = (0.0, 0.0, 0.0)    # фон кадра (sRGB): цвет мира

    def map_path(self):
        return os.path.join(self.home, "baseq2", "maps", QUAKE_MAP + ".bsp")

    def build(self, depsgraph, log=print):
        w = depsgraph.scene.world
        c = tuple(w.color) if w is not None else (0.0, 0.0, 0.0)
        if w is not None and w.use_nodes and w.node_tree:
            bg = next((n for n in w.node_tree.nodes if n.type == "BACKGROUND"), None)
            ci = bg.inputs.get("Color") if bg is not None else None
            if ci is not None and not ci.is_linked:
                c = tuple(ci.default_value[:3])
        self.clear = tuple(min(1.0, max(0.0, x)) ** (1 / 2.2) for x in c[:3])
        return super().build(depsgraph, log)

    def _read_palette(self):
        """pics/colormap.pcx из PAK Quake 2 (baseq2/pak*.pak игры)."""
        d = os.path.join(self.game or "", "baseq2")
        paks = sorted(f for f in os.listdir(d) if f.lower().startswith("pak") and f.lower().endswith(".pak")) \
            if os.path.isdir(d) else []
        for name in paks:
            pal = quake_bsp.read_pcx_palette(quake_bsp.read_pak(os.path.join(d, name), "pics/colormap.pcx"))
            if pal is not None:
                return pal
        raise quake_bsp.BspError("no pics/colormap.pcx in the Quake 2 paks of %s" % (self.game or "-"))

    def _limits(self):
        return quake_bsp.Limits2()


def _tint(c):
    """Цвет лампы с самым ярким каналом 1 (яркость — в силе света)."""
    c = [max(0.0, float(x)) for x in c[:3]]
    m = max(c) or 1.0
    return tuple(x / m for x in c)


def _bvh_tracer(objs):
    """Тени лучами по исходной (не упрощённой) геометрии: mathutils.bvhtree."""
    from mathutils.bvhtree import BVHTree
    tris = np.concatenate([o[0] for o in objs]).reshape(-1, 3)
    n = len(tris) // 3
    tree = BVHTree.FromPolygons([tuple(p) for p in tris], [(3 * i, 3 * i + 1, 3 * i + 2) for i in range(n)],
                                all_triangles=True, epsilon=0.0)
    V = mathutils.Vector

    def visible(starts, ends):
        out = np.ones(len(starts), dtype=bool)
        d = np.asarray(ends, dtype=np.float64) - np.asarray(starts, dtype=np.float64)
        ln = np.linalg.norm(d, axis=1)
        dn = d / np.maximum(ln, 1e-9)[:, None]
        for i in range(len(starts)):
            hit = tree.ray_cast(V(starts[i]), V(dn[i]), float(ln[i]) - 0.05)
            if hit[0] is not None:
                out[i] = False
        return out
    return visible

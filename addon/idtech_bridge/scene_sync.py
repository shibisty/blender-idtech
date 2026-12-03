"""Сцена Blender -> хост idTech: меши (IDBM из памяти), материалы (текст .mtr + текстуры TGA), лампы, солнце, мир.

Вызывается из главного потока (вьюпорт) и из потока рендера (F12) — оба с depsgraph.

Материалы и текстуры адресуются содержимым: idb/m_<хэш текста>, textures/idb/i_<хэш пикселей>. Изменённый
материал получает новое имя, поэтому движку не нужно перечитывать старый.
"""
import hashlib
import math
import os
import threading
import time
import zlib

import mathutils
import numpy as np

from . import coords, idtech_formats as fmt

DEFAULT_MATERIAL_COLOR = (0.8, 0.8, 0.8)
CLOUDS_MEAN = 0.70                  # средняя яркость lights/asstemp2a.tga (64x64, pak000.pk4)
LOD_MAX_CELL = 0.15                 # м: предел ячейки упрощения (крупнее — комки вместо геометрии)


def _energy(L):
    """Сила лампы с её экспозицией (Blender 4.2+: Light.exposure, множитель 2^exposure)."""
    return float(L.energy) * 2.0 ** float(getattr(L, "exposure", 0.0))


def _oid(name):
    return zlib.crc32(name.encode("utf-8")) & 0x7FFFFFFF


def _socket_image(sock, depth=0):
    """Картинка, подключённая к сокету (через Normal Map, Separate, Mix и т.п. — первая найденная по связям)."""
    if sock is None or not sock.is_linked or depth > 6:
        return None
    node = sock.links[0].from_node
    if node.type == "TEX_IMAGE":
        return node.image if node.image is not None and node.image.size[0] > 0 else None
    for inp in node.inputs:
        img = _socket_image(inp, depth + 1)
        if img is not None:
            return img
    return None


def _input(node, *names):
    for n in names:
        s = node.inputs.get(n)
        if s is not None:
            return s
    return None


class SceneSync:
    def __init__(self, home, units=coords.UNITS_PER_METER):
        self.home = home                # fs_savepath хоста: картинки пишутся в home/base/textures/idb
        self.units = float(units)
        self.lock = threading.Lock()    # F12 (поток рендера) и вьюпорт (главный поток) не синхронизируют вместе
        self.objects = {}               # oid -> (geom_hash, xform, вершин)
        self.lights = {}                # lid -> params
        self.materials = set()          # отправленные имена материалов
        self.images = {}                # (имя, путь, размер) -> имя картинки
        self.cutout = {}                # имя картинки -> есть пиксели с альфой < 0.5 (есть что вырезать alphaTest)
        self.n_obj = -1
        self.light_inst = set()
        self.ambient = None
        self.flip_normal_y = True
        self.world_ambient = 0.0        # множитель цвета мира для ambient (0 — без него)
        self.sun_scale = 0.333          # цвет света движка на единицу силы Sun (Вт/м², с экспозицией лампы)
        self.lamp_scale = 0.001         # цвет света движка на ватт точечных/прожекторов
        self.bounce = 0.25              # заполняющий свет от земли (доля солнца), как ставили дизайнеры Doom 3
        # DOOM — как открытые участки карт игры (commoutside): солнце — огромная точечная лампа-коробка со смещённым
        # вверх light_center и облачной проекцией, небо — коробка lights/ambientLight, отражённый — коробка без теней.
        # PARALLEL — параллельные лампы (parallel 1) и ambient без спада.
        self.sun_style = "DOOM"
        self.sun_clouds = True          # DOOM: проекция lights/asstemp2a (как lights/xray02), иначе ровный свет
        self.clouds_ok = True           # картинка облаков есть у движка (BFG: только если взята из Doom 3)
        self._env_mean = {}             # картинка окружения -> средний цвет
        self.t_tex = 0.0
        self._bounds = None
        self._sun = None
        self._lights_frame = {}
        self._pending_materials = []
        # Бюджет геометрии (вершин; 0 — без ограничения). BFG держит геометрию в постоянных буферах по 31 МБ
        # (renderer/VertexCache.h), движок мы не меняем — значит, отправляем ему сцену, которая туда помещается:
        # объекты упрощаются (кластеризация вершин), крупные и близкие в кадре — меньше, вне кадра (только тени) —
        # сильнее; LOD, как у игр того времени.
        self.vert_budget = 0
        self.lod = False                # упрощать объекты под бюджет; иначе — целиком, по важности, остальное выпадает
        self.only = None                # отладка (debug.py): отправлять только объекты с этими именами
        self.sent_name_list = []
        self.budget_scale = 1.0         # BFG: доля бюджета после подгонки по status хоста (сколько насчитал движок)
        self.sent_verts = 0             # вершин в сцене хоста по счёту аддона
        self.view = None                # (матрица мир -> clip 4x4, позиция камеры) — для порядка объектов
        self.budget_cut = (0, 0, 0)     # (не отправлено объектов, их вершин, упрощено объектов)

    # --- картинки ------------------------------------------------------------------------------

    def _image_path(self, name):
        return os.path.join(self.home, "base", *name.split("/")) + ".tga"

    def _image(self, img, kind="i", flip_green=False):
        key = (img.name, img.filepath_raw, tuple(img.size), kind, flip_green)
        if not img.is_dirty and key in self.images:
            return self.images[key]
        t0 = time.perf_counter()
        w, h = img.size
        px = np.empty(w * h * 4, np.float32)
        img.pixels.foreach_get(px)
        px = (np.clip(px, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)     # снизу вверх — как TGA с началом внизу
        if flip_green:
            px = px.reshape(-1, 4)
            px[:, 1] = 255 - px[:, 1]
            px = px.reshape(-1)
        data = px.tobytes()
        name = "textures/idb/%s_%s" % (kind, hashlib.sha1(data + struct_size(w, h)).hexdigest()[:16])
        self.cutout[name] = bool(img.channels == 4 and px.reshape(-1, 4)[:, 3].min() < 128)
        path = self._image_path(name)
        if not os.path.isfile(path):
            fmt.write_tga(path, w, h, data)
        self.images[key] = name
        self.t_tex += time.perf_counter() - t0
        return name

    # --- материалы -----------------------------------------------------------------------------

    def material_for(self, mat):
        """Имя материала движка для материала Blender; новый текст уходит в _pending_materials."""
        if mat is not None:
            own = mat.get("idtech_material")                      # материал игры, напр. textures/base_wall/lfwall13f3
            if own:
                return str(own)
        text = self._material_text(mat)
        name = "idb/m_" + hashlib.sha1(text.encode("ascii", "replace")).hexdigest()[:16]
        if name not in self.materials:
            self._pending_materials.append((name, text))
            self.materials.add(name)
        return name

    def _material_text(self, mat):
        if mat is None:
            return fmt.material_text(color=DEFAULT_MATERIAL_COLOR, spec=(0.1, 0.1, 0.1))
        color = tuple(mat.diffuse_color[:3])
        diffuse = bump = specular = emission = None
        spec_level, rough = 0.5, 0.5
        emit_color, emit_strength = (0.0, 0.0, 0.0), 0.0
        alpha_test = None
        bsdf = None
        if mat.use_nodes and mat.node_tree:
            bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
            if bsdf is None:
                img_node = next((n for n in mat.node_tree.nodes if n.type == "TEX_IMAGE" and n.image is not None), None)
                if img_node is not None and img_node.image.size[0] > 0:
                    diffuse = self._image(img_node.image)
                    color = (1.0, 1.0, 1.0)
        if bsdf is not None:
            base = _input(bsdf, "Base Color")
            img = _socket_image(base)
            if img is not None:
                diffuse = self._image(img)
                color = (1.0, 1.0, 1.0)
            elif base is not None:
                color = tuple(base.default_value[:3])
            nimg = _socket_image(_input(bsdf, "Normal"))
            if nimg is not None:
                bump = self._image(nimg, "n", flip_green=self.flip_normal_y)
            s = _input(bsdf, "Specular IOR Level", "Specular")
            if s is not None:
                simg = _socket_image(s)
                if simg is not None:
                    specular = self._image(simg, "s")
                else:
                    spec_level = float(s.default_value)
            r = _input(bsdf, "Roughness")
            if r is not None and not r.is_linked:
                rough = float(r.default_value)
            a = _input(bsdf, "Alpha")
            if a is not None and a.is_linked:
                # alphaTest — только если картинке есть что вырезать: Bistro (FBX) подключает альфу базового цвета и
                # у непрозрачных материалов, а alphaTest + twoSided в движке — это ещё и обратные стороны
                # (Material.cpp: shouldCreateBackSides, Model.cpp FinishSurfaces копирует поверхность) — вдвое вершин
                aimg = _socket_image(a)
                if aimg is None or self.cutout.get(self._image(aimg), True):
                    alpha_test = 0.5
            elif a is not None and float(a.default_value) < 1.0:
                alpha_test = 0.5
            ec = _input(bsdf, "Emission Color", "Emission")
            es = _input(bsdf, "Emission Strength")
            emit_strength = float(es.default_value) if es is not None else 1.0
            if ec is not None and emit_strength > 0.0:
                eimg = _socket_image(ec)
                if eimg is not None:
                    emission = self._image(eimg, "e")
                    emit_color = (emit_strength,) * 3
                else:
                    emit_color = tuple(float(c) * emit_strength for c in ec.default_value[:3])
        k = max(0.0, min(1.0, spec_level * (1.0 - rough)))
        spec = (1.0, 1.0, 1.0) if specular else (k, k, k)
        two_sided = not getattr(mat, "use_backface_culling", False)
        return fmt.material_text(diffuse=diffuse, color=color, bump=bump, specular=specular, spec=spec,
                                 alpha_test=alpha_test, two_sided=two_sided and alpha_test is not None,
                                 emission=emission, emission_color=emit_color)

    def _flush_materials(self, cli):
        reqs = [("material.put", text.encode("ascii", "replace"), {"name": name})
                for name, text in self._pending_materials]
        self._pending_materials = []
        return cli.pipeline(reqs, timeout=300.0) if reqs else []

    # --- меши ----------------------------------------------------------------------------------

    def _mesh_surfaces(self, ob, scale):
        """Поверхности объекта в единицах Doom с запечённым масштабом: [(материал, verts, indexes)]."""
        me = ob.to_mesh()
        try:
            me.calc_loop_triangles()
            nt = len(me.loop_triangles)
            if nt == 0:
                return []
            nl = len(me.loops)
            vco = np.empty(len(me.vertices) * 3, np.float32)
            me.vertices.foreach_get("co", vco)
            lv = np.empty(nl, np.int32)
            me.loops.foreach_get("vertex_index", lv)
            pos = vco.reshape(-1, 3)[lv]
            nrm = np.empty(nl * 3, np.float32)
            me.corner_normals.foreach_get("vector", nrm)
            nrm = nrm.reshape(-1, 3)
            uv = np.zeros((nl, 2), np.float32)
            if me.uv_layers.active:
                t = np.empty(nl * 2, np.float32)
                me.uv_layers.active.data.foreach_get("uv", t)
                uv = t.reshape(-1, 2)
            tl = np.empty(nt * 3, np.int32)
            me.loop_triangles.foreach_get("loops", tl)
            # Нормали углов, смотрящие против грани (FBX: Bistro), Blender показывает как есть — он освещает обе
            # стороны; Doom освещает лицевую по нормали, и такая поверхность под солнцем тёмная. Развернуть к грани.
            t3 = tl.reshape(-1, 3)
            fn = np.cross(pos[t3[:, 1]] - pos[t3[:, 0]], pos[t3[:, 2]] - pos[t3[:, 0]])
            for k in range(3):
                c = t3[:, k]
                bad = np.einsum("ij,ij->i", nrm[c], fn) < 0.0
                nrm[c[bad]] *= -1.0
            # Doom: лицевая сторона — по часовой стрелке (как ASE: Model_ase.cpp меняет вершины 1 и 2)
            tl = tl.reshape(-1, 3)[:, [0, 2, 1]]
            sc = np.array(scale, np.float32) * self.units
            if scale[0] * scale[1] * scale[2] < 0.0:
                tl = tl[:, [0, 2, 1]]                               # зеркальный масштаб в вершинах — обход обратно
            tm = np.empty(nt, np.int32)
            me.loop_triangles.foreach_get("material_index", tm)

            n = nrm / np.where(sc == 0.0, 1.0, sc)
            n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
            # st: t сверху вниз (как ASE: 1 - v)
            vx = np.concatenate([pos * sc, np.stack([uv[:, 0], 1.0 - uv[:, 1]], axis=1), n], axis=1).astype(np.float32)
            out = []
            mats = ob.material_slots
            for mi in np.unique(tm):
                corners = tl[tm == mi].reshape(-1)
                mat = mats[mi].material if mi < len(mats) else None
                t0 = time.perf_counter()
                name = self.material_for(mat)
                self.t_tex += time.perf_counter() - t0
                for v, i in fmt.split_surface(vx, corners):
                    out.append((name, v, i))
            return out
        finally:
            ob.to_mesh_clear()

    # --- синхронизация -------------------------------------------------------------------------

    def sync(self, cli, depsgraph, dirty=None):
        with self.lock:
            return self._sync(cli, depsgraph, dirty)

    def _sync(self, cli, depsgraph, dirty=None):
        """Отправить изменившееся. dirty: None — перепроверить геометрию всех объектов; иначе имена объектов
        с изменённой геометрией/материалом, остальным — только матрица, если она поменялась."""
        from .engine import log
        t_all = time.perf_counter()
        self.t_tex = 0.0
        t_mesh = 0.0
        seen, seen_l = set(), set()
        self._sun = None
        self._bounds = None
        puts, by_mesh = [], {}
        tris = 0
        geom = []
        for inst in depsgraph.object_instances:
            ob = inst.object
            key = ("%s/%s/%d" % (inst.parent.name if inst.parent else "", ob.name, inst.random_id)
                   if inst.is_instance else ob.name)
            if ob.type == "LIGHT":
                lid = _oid(key)
                seen_l.add(lid)
                if inst.is_instance:
                    self.light_inst.add(lid)
                self._collect_light(lid, ob, inst.matrix_world)
                continue
            if ob.type not in ("MESH", "CURVE", "SURFACE", "META", "FONT"):
                continue
            if self.only is not None and ob.name not in self.only:
                continue
            geom.append((_oid(key), ob, inst.matrix_world.copy()))
        kept, pend = 0, []
        for oid, ob, mw, weight in self._budget_order(geom):
            loc, rot, sv = mw.decompose()
            scl = (round(float(sv.x), 6), round(float(sv.y), 6), round(float(sv.z), 6))
            xform = (coords.vec(loc, self.units), coords.axis(rot.to_matrix()), scl,
                     1 if getattr(ob, "visible_shadow", True) else 0)
            old = self.objects.get(oid)
            if dirty is not None and old is not None and ob.name not in dirty and old[1][2] == scl:
                if old[1] != xform:
                    cli.send("object.xform", oid=oid, origin=xform[0], axis=xform[1])
                    self.objects[oid] = (old[0], xform, old[2])
                seen.add(oid)
                self._grow_bounds(ob, mw)
                kept += old[2]
                continue
            mkey = (ob.data.as_pointer(), scl) if ob.type == "MESH" and not ob.modifiers else None
            if mkey is not None and mkey in by_mesh:
                surfs = by_mesh[mkey]
            else:
                t0 = time.perf_counter()
                surfs = self._mesh_surfaces(ob, scl)
                t_mesh += time.perf_counter() - t0
                tris += sum(len(s[2]) for s in surfs) // 3
                if mkey is not None:
                    by_mesh[mkey] = surfs
            if surfs:
                pend.append((oid, ob, mw, xform, old, surfs, sum(len(s[1]) for s in surfs), weight))
        # бюджет: что не помещается целиком — упрощается, тем сильнее, чем меньше объект в кадре
        t0 = time.perf_counter()
        used, cut, cut_v, simplified = kept, 0, 0, 0
        dropped, shrunk, sent_names = [], [], []
        for (oid, ob, mw, xform, old, surfs, n, w), target in zip(pend, self._allocate(pend, kept)):
            if target is not None:
                low = fmt.decimate(surfs, target, max_cell=LOD_MAX_CELL * self.units) if target >= 8 else []
                room = self.vert_budget - used
                got = sum(len(s[1]) for s in low)
                if got > target * 1.5 and target >= 8:
                    # предел ячейки не даёт ужать (кипарис: 43 тыс. -> 38 тыс. вместо доли) — грубее, иначе такой
                    # объект съедает бюджет, и выпадают другие
                    low = fmt.decimate(surfs, target)
                elif got > room and room >= 8:
                    # предел ячейки не пускает (мостовая Bistro: сотни тысяч вершин) — грубее, но не выбрасывать
                    low = fmt.decimate(surfs, min(target, room))
                if low or used + n > self.vert_budget:
                    surfs = low                 # иначе (не упрощается, напр. куб) — целиком, раз ещё помещается
                    simplified += 1
            nv = sum(len(s[1]) for s in surfs)
            if not surfs or (self.vert_budget and used + nv > self.vert_budget):
                cut, cut_v = cut + 1, cut_v + n
                dropped.append((n, ob.name, w))
                continue
            used += nv
            sent_names.append("%d\t%d\t%.4f\t%s" % (used, nv, w, ob.name))
            if target is not None:
                shrunk.append((n, nv, ob.name))
            seen.add(oid)
            self._grow_bounds(ob, mw)
            data = fmt.mesh(surfs)
            h = hashlib.sha1(data).digest()
            if old is None or old[0] != h or old[1][3] != xform[3]:
                puts.append(("object.put", data, {"oid": oid, "origin": xform[0], "axis": xform[1], "shadow": xform[3]}))
                self.objects[oid] = (h, xform, nv)
            elif old[1] != xform:
                cli.send("object.xform", oid=oid, origin=xform[0], axis=xform[1])
                self.objects[oid] = (h, xform, nv)
        t_lod = time.perf_counter() - t0
        t_send = time.perf_counter()
        errors = self._flush_materials(cli)
        if puts:
            errors += cli.pipeline(puts, timeout=600.0)
        for e in errors[:5]:
            log("хост: %s" % e)
        for oid in [o for o in self.objects if o not in seen]:
            cli.send("object.remove", oid=oid)
            del self.objects[oid]
        self._send_lights(cli, seen_l)
        self._send_world(cli, depsgraph.scene)
        t_end = time.perf_counter()
        if (cut or simplified) and self.budget_cut != (cut, cut_v, simplified):
            log("бюджет геометрии %d вершин: отправлено %d, упрощено объектов %d (%.1f с), не вошло %d (%d вершин)%s" % (
                self.vert_budget, used, simplified, t_lod, cut, cut_v,
                "; крупнейшие: " + ", ".join("%s %d" % (nm, k) for k, nm, _ in sorted(dropped, reverse=True)[:5]) +
                "; важнейшие в кадре: " + ", ".join("%s %d (вес %.3f)" % (nm, k, ww) for k, nm, ww in
                                                    sorted(dropped, key=lambda d: -d[2])[:8])
                if dropped else ""))
            log("бюджет: крупнейшие упрощённые: " + ", ".join(
                "%s %d->%d" % (nm, k, v) for k, v, nm in sorted(shrunk, reverse=True)[:8]))
        self.budget_cut = (cut, cut_v, simplified)
        self.sent_verts = used
        self.sent_name_list = [line.split("\t", 3)[3] for line in sent_names]
        if dirty is None and self.home:
            # порядок объектов в сцене хоста (накопленные вершины, вершины, вес, имя) — для поиска виновника по бюджету
            try:
                with open(os.path.join(self.home, "idb_scene_objects.txt"), "w", encoding="utf-8") as f:
                    f.write("\n".join(sent_names) + "\n")
            except OSError:
                pass
        if puts or t_end - t_all > 1.0:
            log("sync: объектов %d (отправлено %d, мешей %d, треугольников %d, %.1f МБ); меши %.1f с (картинки %.1f с), "
                "хост %.1f с, всего %.1f с" % (len(seen), len(puts), len(by_mesh), tris,
                                               sum(len(p[1]) for p in puts) / 1048576.0, t_mesh - self.t_tex, self.t_tex,
                                               t_end - t_send, t_end - t_all))
        return len(puts)

    def _budget_order(self, geom):
        """[(oid, ob, mw, вес)]: вес — угловой размер объекта (радиус / расстояние до камеры), вне кадра — x0.15;
        с бюджетом список по убыванию веса."""
        if not self.vert_budget:
            return [(oid, ob, mw, 1.0) for oid, ob, mw in geom]
        vp, eye = self.view if self.view is not None else (None, None)
        scored = []
        for oid, ob, mw in geom:
            pts = [mw @ mathutils.Vector(c) for c in ob.bound_box]
            centre = sum(pts, mathutils.Vector()) / 8.0
            radius = max(max((p - centre).length for p in pts), 1e-6)
            w = radius
            if vp is not None:
                clip = [vp @ p.to_4d() for p in pts]
                inside = not (all(c.w <= 0.0 for c in clip) or all(c.x < -c.w for c in clip) or
                              all(c.x > c.w for c in clip) or all(c.y < -c.w for c in clip) or
                              all(c.y > c.w for c in clip))
                w = radius / max((centre - eye).length, radius * 0.5)
                if not inside:
                    w *= 0.15
            scored.append((oid, ob, mw, w))
        scored.sort(key=lambda r: -r[3])
        return scored

    def _allocate(self, pend, kept):
        """Целевое число вершин на объект (None — целиком): min(1, k x вес) от его вершин, k — чтобы уложиться."""
        if not self.vert_budget or not self.lod:
            return [None] * len(pend)
        room = self.vert_budget - kept
        ns = np.array([p[6] for p in pend], np.float64)
        if ns.sum() <= room:
            return [None] * len(pend)
        if room <= 0:
            return [0] * len(pend)
        ws = np.array([max(p[7], 1e-9) for p in pend], np.float64)
        lo, hi = 0.0, 1.0 / ws.min()
        for _ in range(60):
            k = 0.5 * (lo + hi)
            if (ns * np.minimum(1.0, k * ws)).sum() > room * 0.97:
                hi = k
            else:
                lo = k
        r = np.minimum(1.0, lo * ws)
        return [None if x >= 1.0 else int(n * x) for n, x in zip(ns, r)]

    def sync_lights(self, cli, depsgraph):
        """Быстрый проход, когда поменялись только лампы."""
        with self.lock:
            self._sun = None
            seen = set()
            for ob in depsgraph.objects:
                if ob.type != "LIGHT":
                    continue
                lid = _oid(ob.name)
                seen.add(lid)
                self._collect_light(lid, ob, ob.matrix_world)
            self._send_lights(cli, seen | self.light_inst)

    # --- лампы ---------------------------------------------------------------------------------

    def _grow_bounds(self, ob, mw):
        try:
            pts = [mw @ mathutils.Vector(c) for c in ob.bound_box]
        except (AttributeError, TypeError):
            return
        lo = [min(p[i] for p in pts) for i in range(3)]
        hi = [max(p[i] for p in pts) for i in range(3)]
        if self._bounds is None:
            self._bounds = [lo, hi]
        else:
            b = self._bounds
            self._bounds = [[min(b[0][i], lo[i]) for i in range(3)], [max(b[1][i], hi[i]) for i in range(3)]]

    def scene_box(self):
        """(центр, полуразмеры) сцены в единицах Doom, с запасом: коробка солнца и ambient."""
        if self._bounds is None:
            lo, hi = [-10.0] * 3, [10.0] * 3
        else:
            lo, hi = self._bounds
        c = [(lo[i] + hi[i]) * 0.5 for i in range(3)]
        e = [max((hi[i] - lo[i]) * 0.5 + 2.0, 4.0) for i in range(3)]
        return coords.vec(c, self.units), [x * self.units for x in e]

    def _collect_light(self, lid, ob, mw):
        L = ob.data
        if L.type == "SUN":
            if self._sun is None:                                   # первое видимое солнце сцены
                k = _energy(L) * self.sun_scale
                self._sun = {"dir": coords.direction(mw.to_3x3() @ mathutils.Vector((0, 0, -1))),
                             "color": [float(c) * k for c in L.color], "shadows": 1 if L.use_shadow else 0}
            return
        if L.type not in ("POINT", "SPOT", "AREA"):
            return
        energy = _energy(L)
        k = energy * self.lamp_scale
        rng = (float(L.cutoff_distance) if getattr(L, "use_custom_distance", False)
               else 4.0 * math.sqrt(max(energy, 1.0) / 100.0)) * self.units
        p = {"type": "point", "origin": coords.vec(mw.translation, self.units),
             "color": [float(c) * k for c in L.color], "shadows": 1 if L.use_shadow else 0, "specular": 1}
        if L.type == "SPOT":
            m3 = mw.to_3x3().normalized()
            d = m3 @ mathutils.Vector((0, 0, -1))
            r = m3 @ mathutils.Vector((1, 0, 0))
            u = m3 @ mathutils.Vector((0, 1, 0))
            t = math.tan(min(float(L.spot_size), math.radians(179.0)) * 0.5) * rng
            p.update(type="spot", target=[float(x) * rng for x in d], right=[float(x) * t for x in r],
                     up=[float(x) * t for x in u])
        else:
            p["radius"] = [rng, rng, rng]
        tex = L.get("idtech_texture") if hasattr(L, "get") else None
        if tex:
            p["texture"] = str(tex)                                 # проекция света игры, напр. lights/round
        self._lights_frame[lid] = p

    def _send_lights(self, cli, seen):
        frame = self._lights_frame
        self._lights_frame = {}
        for lid, p in frame.items():
            if self.lights.get(lid) != p:
                cli.send("light.put", lid=lid, **p)
                self.lights[lid] = p
        sun_lid = _oid("<sun>")
        if self._sun is not None and self.sun_style == "DOOM":
            seen = set(seen) | self._send_doom_sun(cli)
        elif self._sun is not None:
            center, ext = self.scene_box()
            d = self._sun["dir"]
            far = max(ext) * 4.0
            p = {"type": "sun", "origin": center, "radius": ext, "center": [-d[0] * far, -d[1] * far, -d[2] * far],
                 "color": self._sun["color"], "shadows": self._sun["shadows"], "specular": 1}
            if self.lights.get(sun_lid) != p:
                cli.send("light.put", lid=sun_lid, **p)
                self.lights[sun_lid] = p
            seen = set(seen) | {sun_lid}
            # отражённый от земли: снизу, напротив солнца по горизонтали, без теней и бликов
            bounce_lid = _oid("<bounce>")
            if self.bounce > 0.0:
                b = coords.direction((-d[0], -d[1], abs(d[2]) + 0.25))
                pb = {"type": "sun", "origin": center, "radius": ext, "center": [-b[0] * far, -b[1] * far, -b[2] * far],
                      "color": [c * self.bounce for c in self._sun["color"]], "shadows": 0, "specular": 0}
                if self.lights.get(bounce_lid) != pb:
                    cli.send("light.put", lid=bounce_lid, **pb)
                    self.lights[bounce_lid] = pb
                seen = seen | {bounce_lid}
        for lid in [l for l in self.lights if l not in seen and l not in frame]:
            cli.send("light.remove", lid=lid)
            del self.lights[lid]

    def outdoor_box(self, xy=1.3):
        """Коробка открытого участка, как у light_outdoor_area* (commoutside). Спад у точечных ламп Doom —
        треугольный (lights/squarelight1a по Z, squarelight1 по XY у defaultPointLight/ambientLight: 1 в центре,
        0 у стенок), поэтому центр коробки — на уровне земли (низ сцены), а полувысота — не меньше 4 высот сцены:
        всё от земли до верха сцены получает >= 0.75. xy — запас по XY (для ламп со спадом по XY — больше)."""
        if self._bounds is None:
            lo, hi = [-10.0] * 3, [10.0] * 3
        else:
            lo, hi = self._bounds
        u = self.units
        height = max(hi[2] - lo[2], 1.0)
        half = [max((hi[i] - lo[i]) * 0.5, 2.0) for i in range(2)]
        ez = max(4.0 * height, 0.75 * max(half), 8.0)
        center = [(lo[0] + hi[0]) * 0.5 * u, (lo[1] + hi[1]) * 0.5 * u, lo[2] * u]
        return center, [(half[0] * xy + 2.0) * u, (half[1] * xy + 2.0) * u, ez * u]

    def _send_doom_sun(self, cli):
        """Солнце как на картах игры: точечная лампа на весь участок, тени — из light_center, поднятого внутри
        коробки в сторону солнца (почти параллельные); отражённый — такая же коробка без теней и бликов, центр
        снизу. Возвращает lid отправленных ламп."""
        center, ext = self.outdoor_box()
        d = self._sun["dir"]                                   # куда светит солнце
        clouds = self.sun_clouds and self.clouds_ok

        def inside(v):                                         # точка в коробке по направлению v, 0.9 до стенки
            t = min(ext[i] / abs(v[i]) for i in range(3) if abs(v[i]) > 1e-6)
            return [-v[i] * t * 0.9 for i in range(3)]

        out = set()
        sun_lid = _oid("<sun>")
        p = {"type": "point", "origin": center, "radius": ext, "center": inside(d),
             # облака (asstemp2a) в среднем 0.70 — делим, чтобы средняя яркость была как у солнца Blender;
             # без облаков — _white по XY (lights/idb_sun_box), только спад по Z
             "color": [c / (CLOUDS_MEAN if clouds else 1.0) for c in self._sun["color"]],
             "shadows": self._sun["shadows"], "specular": 1,
             "texture": "lights/idb_outdoor" if clouds else "lights/idb_sun_box"}
        if self.lights.get(sun_lid) != p:
            cli.send("light.put", lid=sun_lid, **p)
            self.lights[sun_lid] = p
        out.add(sun_lid)
        bounce_lid = _oid("<bounce>")
        if self.bounce > 0.0:
            b = coords.direction((-d[0], -d[1], abs(d[2]) + 0.25))    # светит вверх; источник снизу, за солнцем
            bc, be = self.outdoor_box(xy=3.0)                         # спад по XY: коробка шире сцены втрое
            pb = {"type": "point", "origin": bc, "radius": be, "center": [-b[i] * be[i] * 0.5 for i in range(3)],
                  "color": [c * self.bounce for c in self._sun["color"]], "shadows": 0, "specular": 0,
                  "texture": "lights/defaultPointLight"}
            if self.lights.get(bounce_lid) != pb:
                cli.send("light.put", lid=bounce_lid, **pb)
                self.lights[bounce_lid] = pb
            out.add(bounce_lid)
        return out

    def _image_mean(self, img):
        key = (img.name, img.filepath_raw, tuple(img.size))
        if key not in self._env_mean:
            try:
                self._env_mean[key] = _mean_rgb(img)
            except Exception:       # noqa: BLE001 — картинка не загрузилась: цвет мира по умолчанию
                self._env_mean[key] = (0.05, 0.05, 0.05)
        return self._env_mean[key]

    def _send_world(self, cli, scene):
        """Цвет мира Blender -> ambient-свет на всю сцену (у Doom 3 нет неба, освещающего сцену)."""
        color = [0.0, 0.0, 0.0]
        w = scene.world
        if w is not None and self.world_ambient > 0.0:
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
                            c = self._image_mean(img)
                    if si is not None:
                        s = float(si.default_value)
            color = [float(x) * s * self.world_ambient for x in c[:3]]
        if self.sun_style == "DOOM":
            center, ext = self.outdoor_box(xy=3.0)                    # ambientLight спадает и по XY
            amb = {"color": color, "origin": center, "radius": ext, "texture": "lights/ambientLight"}
        else:
            center, ext = self.scene_box()
            amb = {"color": color, "origin": center, "radius": ext}
        if amb != self.ambient:
            cli.send("ambient", **amb)
            self.ambient = amb


def provide_game_image(home, d3_game, rel="lights/asstemp2a.tga"):
    """BFG: в его ресурсах (.resources) нет lights/asstemp2a. Если указана игра Doom 3, картинка берётся из её
    pak000.pk4 в home\base (BFG читает оттуда TGA, как картинки сцены). True — картинка на месте."""
    import zipfile
    dst = os.path.join(home, "base", *rel.split("/"))
    if os.path.isfile(dst):
        return True
    pak = os.path.join(d3_game or "", "base", "pak000.pk4")
    try:
        with zipfile.ZipFile(pak) as z:
            data = z.read(rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "wb") as f:
            f.write(data)
        return True
    except (OSError, KeyError, zipfile.BadZipFile):
        return False


def _mean_rgb(img):
    w, h = img.size
    px = np.empty(w * h * 4, np.float32)
    img.pixels.foreach_get(px)
    px = px.reshape(-1, 4)[:, :3]
    return tuple(float(x) for x in px.mean(axis=0))


def struct_size(w, h):
    return ("%dx%d" % (w, h)).encode("ascii")

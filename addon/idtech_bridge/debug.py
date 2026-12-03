"""Отладка экспонатов: поиск объекта, который ломает кадр BFG (03.12: мостовая и стены чёрные, когда в сцене больше
~100 объектов Bistro). Оператор сам рендерит несколько маленьких кадров с разными наборами объектов и делением пополам
находит виновника; результат — в idb_addon.log и в отчёте Blender."""
import time

import bpy
import numpy as np

from . import coords, engine
from .session import Session


class IDB_OT_bfg_bisect(bpy.types.Operator):
    bl_idname = "idb.bfg_bisect"
    bl_label = "Find the object that darkens the frame"
    bl_description = ("Debug: renders small frames with different sets of scene objects and finds by halving the one "
                      "whose presence makes the frame dark (see idb_addon.log)")

    good: bpy.props.IntProperty(name="Good budget", default=500000)
    bad: bpy.props.IntProperty(name="Bad budget", default=600000)

    def execute(self, context):
        log = engine.log
        scene = context.scene
        s = scene.idb
        try:
            sess = engine.session(context)
        except Exception as e:      # noqa: BLE001
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        t0 = time.time()
        while sess.state != Session.READY and time.time() - t0 < 600:
            time.sleep(0.5)
        if sess.state != Session.READY or engine._sync is None or scene.camera is None:
            self.report({"ERROR"}, "idTech: host not ready or no camera")
            return {"CANCELLED"}
        sync = engine._sync
        dg = context.evaluated_depsgraph_get()
        cam_ob = scene.camera
        w, h = 640, 360
        proj = cam_ob.calc_matrix_camera(dg, x=w, y=h)
        cam = coords.camera_from_view(cam_ob.matrix_world.inverted(), proj, cam_ob.data.clip_start, s.units_per_meter)
        view = (proj @ cam_ob.matrix_world.inverted(), cam_ob.matrix_world.translation.copy())

        def run(budget, only, label):
            engine._configure_sync(scene)
            sync.view = view
            sync.vert_budget = budget
            sync.only = None if only is None else set(only)
            sync.sync(sess.cli, dg, dirty=None)
            names = list(sync.sent_name_list)
            fw, fh, data = sess.render_still(w, h, cam, settle=2, gamma=s.gamma, env=engine.scene_env(scene))
            lum = float(np.frombuffer(data, np.float32).reshape(-1, 4)[:, :3].mean())
            log("bisect %s: объектов %d, яркость %.4f" % (label, len(names), lum))
            return names, lum

        try:
            good, lum_good = run(self.good, None, "бюджет %d" % self.good)
            bad, lum_bad = run(self.bad, None, "бюджет %d" % self.bad)
            base = set(good)
            cand = [n for n in bad if n not in base]
            if lum_good <= lum_bad * 1.15 or not cand:
                msg = "idTech: no clear difference (%.4f vs %.4f, %d candidates)" % (lum_good, lum_bad, len(cand))
                log("bisect: " + msg)
                self.report({"WARNING"}, msg)
                return {"FINISHED"}
            thr = 0.5 * (lum_good + lum_bad)
            while len(cand) > 1:
                half = cand[:len(cand) // 2]
                _, lum = run(0, list(base) + half, "%d из %d кандидатов" % (len(half), len(cand)))
                cand = half if lum < thr else cand[len(cand) // 2:]
            _, lum_one = run(0, list(base) + cand, "только %s" % cand[0])
            _, lum_wo = run(0, [n for n in bad if n != cand[0]], "все %d без %s" % (len(bad) - 1, cand[0]))
            msg = "idTech: %s (with it %.4f, all others without it %.4f, good %.4f)" % (cand[0], lum_one, lum_wo, lum_good)
            log("bisect: виновник " + msg)
            self.report({"INFO"}, msg)
        except Exception as e:      # noqa: BLE001
            log("bisect: ошибка %s" % e)
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        finally:
            sync.only = None
            engine.mark_full_resync()
        return {"FINISHED"}

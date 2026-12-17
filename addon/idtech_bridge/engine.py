"""RenderEngine «idTech (museum)»: вьюпорт и F12 рисует настоящий рендер Doom 3 / BFG через хост (session.py)."""
import os
import time

import blf
import bpy
import gpu
import numpy as np
from gpu_extras.presets import draw_texture_2d

from . import client, coords, i18n, prefs, props, q3_sync, quake_sync, scene_sync
from . import session as session_mod
from .session import HostConfig, Session

ENGINE_ID = "IDTECH_BRIDGE"
ADDON_VERSION = "0.7.0"

_session = None
_texture = None
_new_frame = False
_sync = None             # SceneSync текущей сессии
_sync_dirty = True
_log_path = None


def log(msg):
    """Журнал аддона: runtime\\<экспонат>\\home\\idb_addon.log (и консоль Blender)."""
    line = "%s %s" % (time.strftime("%H:%M:%S"), msg)
    print("idTech:", line)
    if _log_path:
        try:
            with open(_log_path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass


session_mod.log = log


# --- сессия ------------------------------------------------------------------------------------

def build_config(context):
    return build_config_for(context.scene, prefs.get(context))


def build_config_for(scene, p):
    s = scene.idb
    cfg = HostConfig()
    cfg.profile = s.profile
    cfg.mode = p.mode
    cfg.exe = p.exe_for(s.profile)
    cfg.game_root = p.game_for(s.profile)
    cfg.home = session_mod.default_home(cfg.exe)
    cfg.port = p.port
    cfg.renderer = s.renderer if s.renderer in session_mod.RENDERERS.get(s.profile, ()) else \
        session_mod.RENDERERS.get(s.profile, ("best",))[0]
    cfg.map = s.map if s.stage == "MAP" else ""
    r = scene.render
    cfg.width = max(640, int(r.resolution_x * r.resolution_percentage / 100))
    cfg.height = max(480, int(r.resolution_y * r.resolution_percentage / 100))
    cfg.show_window = p.show_window
    cfg.readback = 1 if p.readback == "BACK" else 0
    cfg.extra_args = p.extra_args
    cfg.cvars = s.cvars()
    cfg.d3_game = p.game_for("doom3")             # BFG: картинка облаков lights/asstemp2a берётся из Doom 3
    return cfg


def _frame_ready():
    global _new_frame
    _new_frame = True


def session(context, start=True):
    return session_for(build_config(context), start)


def session_for(cfg, start=True):
    """Сессия под настройки cfg: другой экспонат/игра — перезапуск хоста; карта и рендер — на лету."""
    global _session, _sync, _sync_dirty, _log_path
    if cfg.home:
        _log_path = os.path.join(cfg.home, "idb_addon.log")
    if _session is not None and _session.cfg.key() != cfg.key():
        log("перезапуск хоста: %r -> %r" % (_session.cfg.key(), cfg.key()))
        stop_session()
    if _session is None and start:
        if cfg.home:
            os.makedirs(cfg.home, exist_ok=True)
        log("аддон %s: запуск %s (%s), рендер %s, карта %r, игра %s" % (
            ADDON_VERSION, cfg.exe, cfg.profile, cfg.renderer, cfg.map, cfg.game_root))
        if cfg.profile == "quake":
            _sync = quake_sync.QuakeSync(cfg.home, cfg.game_root)
        elif cfg.profile == "quake2":
            _sync = quake_sync.Q2Sync(cfg.home, cfg.game_root)
        elif cfg.profile in session_mod.IDTECH3:
            _sync = q3_sync.Q3Sync(cfg.home, cfg.profile)
        else:
            _sync = scene_sync.SceneSync(cfg.home)
        if cfg.profile == "doom3-bfg":
            _sync.clouds_ok = scene_sync.provide_game_image(cfg.home, getattr(cfg, "d3_game", ""))
            if not _sync.clouds_ok:
                log("BFG: нет lights/asstemp2a (не указана игра Doom 3) — солнце без облаков")
        _sync_dirty = True
        _session = Session(cfg)
        _session.on_frame = _frame_ready
        _session.set_cvars(cfg.cvars)
        _session.start()
    elif _session is not None:
        if cfg.map != _session.cfg.map:
            _session.set_map(cfg.map)
            _sync_dirty = True
        if cfg.renderer != _session.cfg.renderer and cfg.profile == "doom3":
            _session.set_renderer(cfg.renderer)
        _session.set_cvars(cfg.cvars)
    return _session


def current_session():
    return _session


def current_sync():
    return _sync


_dirty_full = True
_dirty_geom = set()
_dirty_other = True


def mark_full_resync():
    """Следующая отправка — вся сцена заново (после отладочных наборов объектов)."""
    global _dirty_full, _sync_dirty
    _dirty_full = True
    _sync_dirty = True


def mark_updates(depsgraph):
    """Что поменялось по depsgraph.updates: перемещение — только матрицы, правка меша — только этот объект."""
    global _dirty_full, _sync_dirty, _dirty_other
    _sync_dirty = True
    for u in depsgraph.updates:
        idt = u.id
        if isinstance(idt, bpy.types.Light):
            continue
        if isinstance(idt, bpy.types.Object):
            if idt.type == "LIGHT":
                continue
            _dirty_other = True
            if u.is_updated_geometry:
                _dirty_geom.add(idt.name)
            continue
        if isinstance(idt, (bpy.types.Scene, bpy.types.ViewLayer)):
            continue
        _dirty_other = True
        if isinstance(idt, bpy.types.Mesh):
            orig = idt.original
            _dirty_geom.update(o.name for o in depsgraph.objects if o.type == "MESH" and o.data.original == orig)
        elif isinstance(idt, (bpy.types.Material, bpy.types.Image, bpy.types.NodeTree, bpy.types.World)):
            _dirty_full = True


def _configure_sync(scene):
    s = scene.idb
    _sync.units = float(s.units_per_meter)
    if isinstance(_sync, quake_sync.QuakeSync):
        _sync.tri_budget = int(s.quake_tri_budget)
        _sync.density = float(s.quake_density)
        _sync.sun_scale = float(s.sun_scale)
        _sync.lamp_scale = float(s.quake_light_scale)
        _sync.world_ambient = float(s.world_ambient) if s.use_world_ambient else 0.0
        _sync.bounce = float(s.bounce)
        _sync.sky = float(s.quake_sky)
        _sync.sky_samples = int(s.quake_sky_samples)
        _sync.exposure = float(s.quake_exposure)
        return
    if isinstance(_sync, q3_sync.Q3Sync):
        _sync.tri_budget = int(s.q3_tri_budget)
        _sync.sample = float(s.q3_sample)
        _sync.sun_scale = float(s.sun_scale)
        _sync.lamp_scale = float(s.quake_light_scale)
        _sync.world_ambient = float(s.world_ambient) if s.use_world_ambient else 0.0
        _sync.sky = float(s.quake_sky)
        _sync.sky_samples = int(s.quake_sky_samples)
        _sync.exposure = float(s.quake_exposure)
        return
    _sync.flip_normal_y = bool(s.flip_normal_y)
    _sync.world_ambient = float(s.world_ambient) if s.use_world_ambient else 0.0
    _sync.sun_scale = float(s.sun_scale)
    _sync.lamp_scale = float(s.lamp_scale)
    _sync.bounce = float(s.bounce)
    _sync.lod = bool(s.bfg_lod)
    _sync.sun_style = s.sun_style
    _sync.sun_clouds = bool(s.sun_clouds)
    _sync.vert_budget = int(s.bfg_vertex_budget * _sync.budget_scale) if s.profile == "doom3-bfg" else 0


def _fit_host_budget(sess, depsgraph):
    """BFG: движок считает вершины по-своему (FinishSurfaces добавляет вершины на швах касательных, статические
    буферы делятся с его моделями). По status хоста: если кадровому кэшу достанется больше, чем он вмещает,
    бюджет уменьшается во столько же раз и сцена отправляется заново (до трёх раз)."""
    base = max(int(depsgraph.scene.idb.bfg_vertex_budget), 1)
    for _ in range(3):
        st = sess.cli.request("status")
        if "verts_engine" in st:
            log("BFG: вершин отправлено %d, у движка %d (из них зеркальных дублей %d), статических %d из %d, "
                "в кадровом кэше %d из %d" % (_sync.sent_verts, st["verts_engine"], st.get("verts_mirrored", 0),
                                              st["verts_static"], st["verts_static_max"], st["verts_dynamic"],
                                              st["verts_dynamic_max"]))
        if "index_frame_kb" in st:
            log("BFG: индексы света и теней за кадр ~%d КБ из %d" % (st["index_frame_kb"], st["index_frame_max_kb"]))
        over_v = "verts_dynamic" in st and st["verts_dynamic"] > st["verts_dynamic_max"]
        over_i = "index_frame_kb" in st and st["index_frame_kb"] > st["index_frame_max_kb"]
        if not (over_v or over_i):
            return
        host = st["verts_static"] + st["verts_dynamic"]
        cap = st["verts_static_max"] + st["verts_dynamic_max"]
        expand = max(1.0, host / max(_sync.sent_verts, 1))
        scale = _sync.budget_scale * 0.9
        if over_v:
            scale = min(scale, cap / expand * 0.92 / base)
        if over_i:      # индексы ~ треугольникам ~ вершинам сцены: уменьшить во столько же раз
            scale = min(scale, _sync.budget_scale * st["index_frame_max_kb"] / max(st["index_frame_kb"], 1) * 0.92)
        log("BFG: у движка %d вершин на %d отправленных (x%.2f), вмещает %d; бюджет %d -> %d" % (
            host, _sync.sent_verts, expand, cap, _sync.vert_budget, int(base * scale)))
        _sync.budget_scale = scale
        _configure_sync(depsgraph.scene)
        _sync.sync(sess.cli, depsgraph, dirty=None)


def sync_scene(depsgraph, force=False):
    """Отправить сцену хосту. Только когда хост готов. force — полная перепроверка (F12)."""
    global _sync_dirty, _dirty_full, _dirty_other
    sess = _session
    if sess is None or sess.state != Session.READY or _sync is None or not sess.cli:
        return False
    if not (force or _sync_dirty):
        return False
    scene = depsgraph.scene
    if isinstance(_sync, (quake_sync.QuakeSync, q3_sync.Q3Sync)):
        # Quake, idTech 3: сцена — карта; новая карта только если сцена поменялась (хэш в QuakeSync / Q3Sync)
        _configure_sync(scene)
        _sync_dirty = False
        _dirty_full = _dirty_other = False
        _dirty_geom.clear()
        try:
            changed = _sync.build(depsgraph, log=log)
            _sync.message = ""
        except Exception as e:    # noqa: BLE001
            _sync.message = str(e)
            log("%s: карта не собрана: %s" % (sess.cfg.profile, e))
            raise
        if changed or sess.loaded_map is None:
            extra = {"clear": list(_sync.clear)} if hasattr(_sync, "clear") else {}
            sess.load_map_now(session_mod.QUAKE_MAP, **extra)
        return True
    units_before = _sync.units
    _configure_sync(scene)
    if _sync.units != units_before:
        _dirty_full = True
    dirty = None if (force or _dirty_full or not _sync.objects) else set(_dirty_geom)
    n_obj = sum(1 for o in depsgraph.objects if o.type != "LIGHT")
    if dirty is not None and not dirty and not _dirty_other and n_obj == _sync.n_obj:
        _sync.sync_lights(sess.cli, depsgraph)
    else:
        _sync.sync(sess.cli, depsgraph, dirty=dirty)
        _sync.n_obj = n_obj
        if _sync.vert_budget:
            _fit_host_budget(sess, depsgraph)
    _sync_dirty = False
    _dirty_full = False
    _dirty_other = False
    _dirty_geom.clear()
    return True


def stop_session():
    global _session, _texture
    if _session is not None:
        _session.stop()
    _session = None
    _texture = None


def on_settings_changed(context):
    global _sync_dirty, _dirty_full
    _sync_dirty = True
    _dirty_full = True
    if _session is not None:
        session(context, start=False)
        _session.invalidate()
    _tag_redraw()


def _tag_redraw():
    wm = bpy.context.window_manager
    if not wm:
        return
    for win in wm.windows:
        for area in win.screen.areas:
            if area.type in ("VIEW_3D", "PROPERTIES"):
                area.tag_redraw()


def _timer():
    global _new_frame
    s = _session
    if s is not None and (_new_frame or s.state != Session.READY):
        _new_frame = False
        _tag_redraw()
    return 1.0 / 30.0 if s is not None else 0.25


def scene_env(scene):
    """Время материалов: кадр таймлайна Blender (анимированные материалы идут вместе с ним) или часы движка."""
    s = scene.idb
    if s.time_source == "ENGINE":
        return {"time": -1}
    fps = scene.render.fps / (scene.render.fps_base or 1.0)
    return {"time": round(scene.frame_current / max(fps, 1.0), 4)}


# --- движок ------------------------------------------------------------------------------------

class IDB_RenderEngine(bpy.types.RenderEngine):
    bl_idname = ENGINE_ID
    bl_label = "idTech (museum)"
    bl_use_preview = False
    bl_use_postprocess = False
    bl_use_eevee_viewport = False

    def render(self, depsgraph):
        scene = depsgraph.scene
        s = scene.idb
        r = scene.render
        w = int(r.resolution_x * r.resolution_percentage / 100)
        h = int(r.resolution_y * r.resolution_percentage / 100)
        cam_ob = scene.camera
        if cam_ob is None:
            self.report({"ERROR"}, i18n.tr("The scene has no camera"))
            return
        if s.stage == "MAP" and not s.map:
            self.report({"ERROR"}, i18n.tr("idTech: no map selected (Render > idTech > Map)"))
            return
        try:
            p = bpy.context.preferences.addons[prefs.ADDON_ID].preferences
        except (AttributeError, KeyError):
            self.report({"ERROR"}, i18n.tr("idTech: add-on preferences not found"))
            return
        try:
            cfg = build_config_for(scene, p)
            sess = session_for(cfg)
        except Exception as e:    # noqa: BLE001
            self.report({"ERROR"}, i18n.tr("idTech: %s", i18n.err(e)))
            return
        log("F12: экспонат %s, рендер %s, карта %r, состояние %s" % (cfg.profile, cfg.renderer, cfg.map, sess.state))
        while not (sess.state == Session.READY and (sess.loaded_map == cfg.map or cfg.profile in session_mod.MAP_EXHIBITS)) and \
                sess.state not in (Session.ERROR, Session.STOPPED):
            if self.test_break():
                return
            self.update_stats("", i18n.tr("idTech: %s", i18n.session_text(sess)))
            time.sleep(0.2)
        if sess.state != Session.READY:
            self.report({"ERROR"}, i18n.tr("idTech: %s", i18n.session_text(sess) if sess.message else i18n.tr("the host failed to start")))
            return
        proj = cam_ob.calc_matrix_camera(depsgraph, x=w, y=h, scale_x=r.pixel_aspect_x, scale_y=r.pixel_aspect_y)
        cam = coords.camera_from_view(cam_ob.matrix_world.inverted(), proj, cam_ob.data.clip_start, s.units_per_meter)
        if cam is None:
            self.report({"ERROR"}, i18n.tr("Orthographic camera: idTech renders perspective only"))
            return
        self.update_stats("", i18n.tr("idTech: scene…"))
        if _sync is not None:
            _sync.view = (proj @ cam_ob.matrix_world.inverted(), cam_ob.matrix_world.translation.copy())
        try:
            sync_scene(depsgraph, force=True)
        except Exception as e:    # noqa: BLE001
            log("F12: ошибка отправки сцены: %s" % e)
            self.report({"ERROR"}, i18n.tr("idTech: sending the scene: %s", i18n.err(e)))
            return
        if _sync is not None and (_sync.budget_cut[0] or _sync.budget_cut[2]):
            self.report({"INFO"}, i18n.tr("idTech: geometry budget of %s: %d objects simplified, %d left out",
                                          cfg.profile, _sync.budget_cut[2], _sync.budget_cut[0]))
        self.update_stats("", i18n.tr("idTech: rendering %dx%d…", w, h))
        try:
            fw, fh, data = sess.render_still(w, h, cam, settle=s.settle_final, gamma=s.gamma, env=scene_env(scene))
            try:
                st = sess.cli.request("status")
                log("после кадра: свободно адресов %s из %s МБ, видеопамяти %s МБ, ошибка GL %s" % (
                    st.get("vm_free_mb"), st.get("vm_total_mb"), st.get("gpu_free_mb"), st.get("gl_error")))
            except Exception as e:    # noqa: BLE001
                log("после кадра: status: %s" % e)
        except Exception as e:    # noqa: BLE001
            self.report({"ERROR"}, i18n.tr("idTech: %s", i18n.err(e)))
            return
        px = np.frombuffer(data, np.float32)
        if (fw, fh) != (w, h) and cfg.profile in session_mod.MAP_EXHIBITS:
            # программный рендер Quake — до 1280x1024 (MAXWIDTH/MAXHEIGHT), idTech 3 — до размера окна:
            # увеличить пикселями, как в игре
            ys = (np.arange(h) * fh // h).clip(0, fh - 1)
            xs = (np.arange(w) * fw // w).clip(0, fw - 1)
            px = px.reshape(fh, fw, 4)[ys][:, xs].reshape(-1)
            fw, fh = w, h
        if (fw, fh) != (w, h):
            self.report({"WARNING"}, i18n.tr("idTech: the engine returned a %dx%d frame instead of %dx%d", fw, fh, w, h))
        result = self.begin_result(0, 0, fw, fh)
        result.layers[0].passes["Combined"].rect.foreach_set(px)
        self.end_result(result)

    def view_update(self, context, depsgraph):
        session(context)
        mark_updates(depsgraph)
        try:
            if sync_scene(depsgraph) and _session is not None:
                _session.invalidate()
        except Exception as e:    # noqa: BLE001
            log("отправка сцены: %s" % e)

    def view_draw(self, context, depsgraph):
        global _texture
        region, rv3d, space = context.region, context.region_data, context.space_data
        s = context.scene.idb
        sess = session(context)

        cam = coords.camera_from_view(rv3d.view_matrix, rv3d.window_matrix, space.clip_start, s.units_per_meter)
        if cam is not None and rv3d.view_perspective == "CAMERA" and context.scene.camera:
            cam["znear"] = max(0.1, min(64.0, context.scene.camera.data.clip_start * s.units_per_meter))
        if sess.state == Session.READY:
            if _sync is not None:
                _sync.view = (rv3d.perspective_matrix.copy(), rv3d.view_matrix.inverted().translation.copy())
            try:
                if sync_scene(depsgraph):
                    sess.invalidate()
            except Exception as e:    # noqa: BLE001
                log("отправка сцены: %s" % e)
            if cam is not None:
                w = max(16, int(region.width * s.viewport_scale))
                h = max(16, int(region.height * s.viewport_scale))
                sess.request_view(w, h, cam, settle=1, gamma=s.gamma, env=scene_env(context.scene))
            props.set_host_lists(sess.info)

        f = sess.poll_frame()
        if f is not None:
            fw, fh, mv = f
            try:
                buf = gpu.types.Buffer("FLOAT", fw * fh * 4, mv)
                _texture = gpu.types.GPUTexture((fw, fh), format="RGBA32F", data=buf)
                del buf
            finally:
                del mv
                sess.release_frame()

        if _texture is not None:
            gpu.state.blend_set("NONE")
            self.bind_display_space_shader(context.scene)
            draw_texture_2d(_texture, (0, 0), region.width, region.height)
            self.unbind_display_space_shader()

        text = None
        if sess.state != Session.READY:
            text = i18n.tr("idTech: %s", i18n.session_text(sess))
        elif cam is None:
            text = i18n.tr("idTech: orthographic view is not supported")
        if text:
            _draw_text(text, region)


def _draw_text(text, region):
    font = 0
    blf.size(font, 14 * bpy.context.preferences.system.ui_scale)
    blf.color(font, 1, 1, 1, 1)
    blf.enable(font, blf.SHADOW)
    blf.shadow(font, 3, 0, 0, 0, 0.8)
    blf.position(font, 16, region.height - 60, 0)
    blf.draw(font, text)
    blf.disable(font, blf.SHADOW)


_COMPAT_PANELS = ("RENDER_PT_format", "RENDER_PT_frame_range", "RENDER_PT_output", "RENDER_PT_color_management",
                  "DATA_PT_camera", "DATA_PT_lens", "DATA_PT_camera_display",
                  "DATA_PT_context_light", "DATA_PT_EEVEE_light", "DATA_PT_EEVEE_light_distance",
                  "DATA_PT_EEVEE_light_shadow", "DATA_PT_spot", "DATA_PT_custom_props_light",
                  "WORLD_PT_context_world", "EEVEE_WORLD_PT_surface")


def register():
    import atexit
    atexit.register(stop_session)
    bpy.utils.register_class(IDB_RenderEngine)
    for name in _COMPAT_PANELS:
        cls = getattr(bpy.types, name, None)
        if cls is not None and hasattr(cls, "COMPAT_ENGINES"):
            cls.COMPAT_ENGINES.add(ENGINE_ID)
    bpy.app.timers.register(_timer, persistent=True)


def unregister():
    if bpy.app.timers.is_registered(_timer):
        bpy.app.timers.unregister(_timer)
    stop_session()
    for name in _COMPAT_PANELS:
        cls = getattr(bpy.types, name, None)
        if cls is not None and hasattr(cls, "COMPAT_ENGINES"):
            cls.COMPAT_ENGINES.discard(ENGINE_ID)
    bpy.utils.unregister_class(IDB_RenderEngine)

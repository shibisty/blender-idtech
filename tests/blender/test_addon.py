"""Регистрация аддона в Blender: движок рендера, панели ламп, свойства сцены, переводы."""
import os
import types
import unittest

import bpy

from helpers import addon_module

engine = addon_module("engine")
pkg = __import__("idtech_bridge")
i18n = addon_module("i18n")
prefs = addon_module("prefs")


def setUpModule():
    pkg.register()


def tearDownModule():
    pkg.unregister()


class AddonTest(unittest.TestCase):
    def test_render_engine_selectable(self):
        bpy.context.scene.render.engine = engine.ENGINE_ID
        self.assertEqual(bpy.context.scene.render.engine, engine.ENGINE_ID)

    def test_scene_settings(self):
        s = bpy.context.scene.idb
        self.assertEqual((s.profile, s.renderer, s.stage), ("doom3", "best", "SCENE"))
        self.assertAlmostEqual(s.units_per_meter, 39.3700787, 4)
        for r in ("arb", "arb2", "nv10", "nv20", "r200"):
            s.renderer = r
        s.profile, s.renderer = "doom3-bfg", "glsl"
        s.profile, s.renderer = "doom3", "best"

    def test_env_follows_timeline(self):
        scene = bpy.context.scene
        scene.render.fps, scene.render.fps_base = 24, 1.0
        scene.frame_current = 48
        self.assertEqual(engine.scene_env(scene), {"time": 2.0})
        scene.idb.time_source = "ENGINE"
        self.assertEqual(engine.scene_env(scene), {"time": -1})
        scene.idb.time_source = "TIMELINE"

    def test_config_from_scene(self):
        p = types.SimpleNamespace(mode="attach", port=47555, show_window=False, readback="BACK", extra_args="",
                                  exe_for=lambda prof: os.path.join(os.sep, "r", prof, "bin", "x.exe"),
                                  game_for=lambda prof: os.path.join(os.sep, "games", prof))
        scene = bpy.context.scene
        scene.idb.stage, scene.idb.map = "MAP", "game/mars_city1"
        cfg = engine.build_config_for(scene, p)
        self.assertEqual((cfg.map, cfg.readback, cfg.port), ("game/mars_city1", 1, 47555))
        self.assertEqual(cfg.home, os.path.abspath(os.path.join(os.sep, "r", "doom3", "home")))   # Windows: с диском
        scene.idb.stage = "SCENE"
        self.assertEqual(engine.build_config_for(scene, p).map, "")
        scene.idb.profile = "doom3-bfg"                 # рендер другого экспоната -> его рендер по умолчанию
        self.assertEqual(engine.build_config_for(scene, p).renderer, "glsl")
        scene.idb.profile = "doom3"

    def test_host_paths_per_profile(self):
        d3 = os.path.join(os.sep, "x", "runtime", "doom3", "bin", "DOOM3.exe")
        p = types.SimpleNamespace(doom3_exe=d3, bfg_exe="")
        exe_for = prefs.IDB_Preferences.exe_for
        self.assertEqual(exe_for(p, "doom3"), d3)
        self.assertEqual(exe_for(p, "doom3-bfg"), os.path.join(os.sep, "x", "runtime", "doom3-bfg", "bin", "Doom3BFG.exe"))

    def test_light_and_camera_panels(self):
        for name in ("DATA_PT_EEVEE_light", "DATA_PT_spot", "DATA_PT_camera", "RENDER_PT_format"):
            cls = getattr(bpy.types, name, None)
            if cls is None:
                continue
            self.assertIn(engine.ENGINE_ID, cls.COMPAT_ENGINES, name)

    def test_translation_registered(self):
        v = bpy.context.preferences.view
        if not bpy.app.build_options.international:
            self.skipTest("Blender без переводов")
        old = (v.language, v.use_translate_interface)
        try:
            v.language = "ru_RU"
            v.use_translate_interface = True
            got = bpy.app.translations.pgettext_iface("Viewport scale")
            if got == "Viewport scale" and bpy.app.translations.locale != "ru_RU":
                self.skipTest("локаль ru_RU недоступна в этой сборке")
            self.assertEqual(got, "Масштаб вьюпорта")
            self.assertEqual(i18n.tr("loading map %s…", "game/a"), "загрузка карты game/a…")
        finally:
            v.language, v.use_translate_interface = old


if __name__ == "__main__":
    unittest.main()

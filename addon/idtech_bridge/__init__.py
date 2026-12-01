"""idTech Bridge: вьюпорт и рендер Blender через оригинальные рендеры idTech 4 (музей версий).

Экспонаты — Doom 3 (GPL, 2011: бэкенды ARB, ARB2, NV10, NV20, R200) и Doom 3 BFG Edition (GPL, 2012: GLSL).
Протокол — doc/protocol.md, хосты — hosts/doom3, hosts/doom3-bfg.
"""
import bpy

from . import engine, i18n, prefs, props, ui


def register():
    i18n.register()
    bpy.utils.register_class(prefs.IDB_Preferences)
    props.register()
    engine.register()
    ui.register()


def unregister():
    ui.unregister()
    engine.unregister()
    props.unregister()
    bpy.utils.unregister_class(prefs.IDB_Preferences)
    i18n.unregister()

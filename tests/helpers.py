"""Общее для тестов аддона: импорт модулей аддона без Blender, поддельный хост, заглушка bpy."""
import importlib
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADDON = os.path.join(ROOT, "addon", "idtech_bridge")
TOOLS = os.path.join(ROOT, "tools")
PKG = "idtech_bridge"


def have_bpy():
    """Настоящий bpy (Blender или модуль bpy), а не заглушка из test_i18n."""
    try:
        import bpy
    except ImportError:
        return False
    return not getattr(bpy, "IDB_STUB", False)


def addon_module(name):
    """Модуль аддона (idtech_bridge.<name>). Без Blender пакет создаётся пустым: __init__.py тянет bpy."""
    if PKG not in sys.modules:
        if have_bpy():
            sys.path.insert(0, os.path.dirname(ADDON))
            importlib.import_module(PKG)
        else:
            pkg = types.ModuleType(PKG)
            pkg.__path__ = [ADDON]
            sys.modules[PKG] = pkg
    return importlib.import_module(PKG + "." + name)


def fake_host():
    """(port, state, stop) — tools/fake_host.py в потоке этого процесса; state["log"] — принятые команды."""
    if TOOLS not in sys.path:
        sys.path.insert(0, TOOLS)
    import fake_host as fh
    return fh.start(0)


def cmds(state, name=None):
    log = state["log"]
    return [m for m in log if name is None or m.get("cmd") == name]


def wait_for(pred, timeout=5.0, step=0.02):
    import time
    t_end = time.time() + timeout
    while time.time() < t_end:
        if pred():
            return True
        time.sleep(step)
    return pred()

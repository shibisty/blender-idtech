"""Настройки аддона: где лежат хосты экспонатов и игры к ним."""
import os

import bpy
from bpy.props import BoolProperty, EnumProperty, IntProperty, StringProperty

from . import i18n
from .session import EXHIBITS

ADDON_ID = __package__


def runtime_root():
    """Папка runtime репозитория, откуда build.bat собрал этот zip (runtime_root.txt в пакете аддона): хосты по
    умолчанию, когда пути в настройках не заданы (например, после переустановки аддона настройки пустые)."""
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "runtime_root.txt"), encoding="utf-8-sig") as f:
            return f.read().strip()
    except OSError:
        return ""


class IDB_Preferences(bpy.types.AddonPreferences):
    bl_idname = ADDON_ID

    doom3_exe: StringProperty(
        name="Doom 3 host",
        description="DOOM3.exe in runtime/doom3/bin made by build.bat (next to it: the bridge gamex86.dll)",
        subtype="FILE_PATH")
    doom3_game: StringProperty(
        name="Doom 3 game",
        description="Doom 3 game folder with base/pak000.pk4 (patched to 1.3.1). Empty: runtime/doom3/game_path.txt",
        subtype="DIR_PATH")
    bfg_exe: StringProperty(
        name="BFG host",
        description="Doom3BFG.exe in runtime/doom3-bfg/bin made by build.bat. Empty: next to the Doom 3 host",
        subtype="FILE_PATH")
    bfg_game: StringProperty(
        name="BFG game",
        description="Doom 3 BFG Edition folder with base/*.resources. Empty: runtime/doom3-bfg/game_path.txt",
        subtype="DIR_PATH")
    quake_exe: StringProperty(
        name="Quake host",
        description="quake_idb.exe in runtime/quake/bin made by build.bat. Empty: next to the Doom 3 host",
        subtype="FILE_PATH")
    quake_game: StringProperty(
        name="Quake game",
        description=("Quake folder with id1/pak0.pak (the shareware version is enough: palette and graphics). "
                     "Empty: runtime/quake/game_path.txt"),
        subtype="DIR_PATH")
    mode: EnumProperty(
        name="Host",
        items=[("launch", "Launch", "The add-on starts and closes the host itself"),
               ("attach", "Attach", "The host is already running (debugging, tools/fake_host.py)")],
        default="launch")
    port: IntProperty(name="Port", default=47101, min=1024, max=65535)
    show_window: BoolProperty(name="Show engine window", description="idb_show 1: keep the engine window on the desktop",
                              default=False)
    readback: EnumProperty(
        name="Readback (Doom 3)",
        items=[("FRONT", "Front buffer", "After the swap, like the engine's screenshot command"),
               ("BACK", "Back buffer", "Before the swap through CaptureRenderToFile (if the front buffer comes back black)")],
        default="FRONT")
    extra_args: StringProperty(name="Extra arguments", description="Additional engine command line, e.g. +set r_multiSamples 4")

    def exe_for(self, profile):
        own = {"doom3": self.doom3_exe, "doom3-bfg": self.bfg_exe, "quake": getattr(self, "quake_exe", "")}.get(profile, "")
        if own:
            return bpy.path.abspath(own)
        base = bpy.path.abspath(self.doom3_exe or self.bfg_exe or getattr(self, "quake_exe", ""))
        if base and profile in EXHIBITS:
            return os.path.normpath(os.path.join(os.path.dirname(base), "..", "..", profile, "bin", EXHIBITS[profile]["exe"]))
        root = runtime_root()
        if root and profile in EXHIBITS:
            return os.path.join(root, profile, "bin", EXHIBITS[profile]["exe"])
        return ""

    def game_for(self, profile):
        own = {"doom3": self.doom3_game, "doom3-bfg": self.bfg_game, "quake": getattr(self, "quake_game", "")}.get(profile, "")
        if own:
            return os.path.normpath(bpy.path.abspath(own))
        exe = self.exe_for(profile)
        txt = os.path.join(os.path.dirname(os.path.dirname(exe)), "game_path.txt") if exe else ""
        try:
            with open(txt, encoding="utf-8-sig") as f:
                return f.read().strip()
        except OSError:
            return ""

    def draw(self, context):
        col = self.layout.column()
        col.prop(self, "mode")
        col.prop(self, "port")
        box = col.box()
        box.label(text="Doom 3 (ARB, ARB2, NV10, NV20, R200)")
        box.prop(self, "doom3_exe")
        box.prop(self, "doom3_game")
        if not self.doom3_game:
            box.label(text=i18n.tr("Current: %s", self.game_for("doom3") or "-"), translate=False)
        box.prop(self, "readback")
        box = col.box()
        box.label(text="Doom 3 BFG Edition (GLSL)")
        box.prop(self, "bfg_exe")
        if not self.bfg_exe:
            box.label(text=i18n.tr("Current: %s", self.exe_for("doom3-bfg") or "-"), translate=False)
        box.prop(self, "bfg_game")
        if not self.bfg_game:
            box.label(text=i18n.tr("Current: %s", self.game_for("doom3-bfg") or "-"), translate=False)
        box = col.box()
        box.label(text="Quake (WinQuake, software)")
        box.prop(self, "quake_exe")
        if not self.quake_exe:
            box.label(text=i18n.tr("Current: %s", self.exe_for("quake") or "-"), translate=False)
        box.prop(self, "quake_game")
        if not self.quake_game:
            box.label(text=i18n.tr("Current: %s", self.game_for("quake") or "-"), translate=False)
        col.prop(self, "show_window")
        col.prop(self, "extra_args")


def get(context=None):
    context = context or bpy.context
    return context.preferences.addons[ADDON_ID].preferences

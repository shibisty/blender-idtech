"""Настройки сцены: экспонат музея (движок + рендер), карта, масштаб, время, мир."""
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty, StringProperty

from . import coords

# списки от хоста (ответ hello) — для выпадающих меню
_cache = {"maps": [], "renderers": []}


def set_host_lists(info):
    _cache["maps"] = list(info.get("maps", []))
    _cache["renderers"] = list(info.get("renderers", []))


def _on_change(self, context):
    from . import engine
    engine.on_settings_changed(context)


class IDB_SceneSettings(bpy.types.PropertyGroup):
    profile: EnumProperty(
        name="Engine",
        items=[("doom3", "Doom 3 (idTech 4)", "Doom 3 GPL source release (2011), OpenGL back ends ARB, ARB2, NV10, NV20, R200"),
               ("doom3-bfg", "Doom 3 BFG Edition", "Doom 3 BFG Edition GPL source release (2012), GLSL renderer")],
        default="doom3", update=_on_change)
    renderer: EnumProperty(
        name="Renderer",
        items=[("best", "Best", "What the engine picks itself: ARB2, then R200, NV20, NV10, ARB"),
               ("arb", "ARB", "Fixed function with ARB extensions (GeForce 2 / Radeon 7500 class)"),
               ("arb2", "ARB2", "ARB vertex and fragment programs (GeForce FX / Radeon 9500 and newer)"),
               ("nv10", "NV10", "NVIDIA register combiners, GeForce 2/4 MX"),
               ("nv20", "NV20", "NVIDIA register combiners + vertex programs, GeForce 3/4 Ti"),
               ("r200", "R200", "ATI_fragment_shader, Radeon 8500/9000"),
               ("glsl", "GLSL", "Doom 3 BFG: GLSL interaction shaders")],
        default="best", update=_on_change)
    stage: EnumProperty(
        name="Scene",
        items=[("SCENE", "Blender scene", "Empty world; the frame shows the objects and lights of the Blender scene"),
               ("MAP", "Game map", "A map of the game (its .proc geometry, lights and static models) plus the scene objects")],
        default="SCENE", update=_on_change)
    map: StringProperty(name="Map", description="Map in maps/, without extension, e.g. game/mars_city1", update=_on_change)
    units_per_meter: FloatProperty(
        name="Units per meter", description="Doom 3 units in one Blender meter (a unit is an inch: 39.37)",
        default=coords.UNITS_PER_METER, min=0.01, max=10000.0, update=_on_change)
    time_source: EnumProperty(
        name="Material time",
        items=[("TIMELINE", "Timeline", "Animated materials follow the current frame of the Blender timeline"),
               ("ENGINE", "Engine clock", "Animated materials run on the engine clock")],
        default="TIMELINE", update=_on_change)
    use_world_ambient: BoolProperty(name="World as ambient light",
                                    description="Doom 3 has no sky light: the World colour becomes one ambient light over the scene",
                                    default=True, update=_on_change)
    world_ambient: FloatProperty(name="Ambient strength", default=0.25, min=0.0, max=4.0, update=_on_change)
    flip_normal_y: BoolProperty(name="Flip normal map Y",
                                description="Blender normal maps are OpenGL style (Y up); Doom 3 reads Y down",
                                default=True, update=_on_change)
    gamma: BoolProperty(name="Game gamma", description="Apply r_gamma / r_brightness of the engine (a hardware ramp in the game)",
                        default=True, update=_on_change)
    viewport_scale: FloatProperty(name="Viewport scale", description="Engine frame resolution relative to the viewport",
                                  default=0.5, min=0.1, max=1.0, subtype="FACTOR", update=_on_change)
    settle_final: IntProperty(name="Frames (F12)", description="Frames rendered before the capture", default=2, min=1, max=60)


def register():
    bpy.utils.register_class(IDB_SceneSettings)
    bpy.types.Scene.idb = PointerProperty(type=IDB_SceneSettings)


def unregister():
    del bpy.types.Scene.idb
    bpy.utils.unregister_class(IDB_SceneSettings)

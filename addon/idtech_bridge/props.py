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


# «Максимум» текстур: сцена упрощается (BFG), а картинки, фильтрация и свет остаются на высших настройках.
# Doom 3: как Ultra Quality меню игры — без сжатия DXT и уменьшения, плюс анизотропия; BFG сжимает всегда (бинарные
# картинки), поэтому медленное качественное сжатие, без смещения LOD (по умолчанию 0.5 — мыльнее) и анизотропия 16.
MAX_TEXTURES_D3 = {"image_useCompression": 0, "image_useNormalCompression": 0, "image_downSize": 0,
                   "image_downSizeBump": 0, "image_downSizeSpecular": 0, "image_ignoreHighQuality": 0,
                   "image_anisotropy": 16, "image_lodbias": 0, "image_filter": "GL_LINEAR_MIPMAP_LINEAR"}
MAX_TEXTURES_BFG = {"image_highQualityCompression": 1, "r_maxAnisotropicFiltering": 16, "r_lodBias": 0,
                    "r_useTrilinearFiltering": 1}
IMAGE_CVARS = set(MAX_TEXTURES_D3) | {"image_highQualityCompression"}


class IDB_SceneSettings(bpy.types.PropertyGroup):
    def cvars(self):
        """Консольные переменные экспоната: имя -> строка (только те, что есть у движка)."""
        if self.profile in ("quake", "quake2", "quake3", "rtcw", "et"):
            return {}                                           # графика Quake и idTech 3 — в самой карте
        c = {"r_skipSpecular": int(self.r_skipSpecular), "r_skipBump": int(self.r_skipBump),
             "r_skipAmbient": int(self.r_skipAmbient), "r_multiSamples": int(self.r_multiSamples)}
        if self.r_lightScale > 0.0:
            c["r_lightScale"] = round(float(self.r_lightScale), 4)
        if self.texture_quality == "MAX":
            c.update(MAX_TEXTURES_D3 if self.profile == "doom3" else MAX_TEXTURES_BFG)
        if self.profile == "doom3":
            c["r_shadows"] = int(self.r_shadows)
        else:
            c["r_skipShadows"] = int(not self.r_shadows)        # BFG: та же настройка под другим именем
            c["r_motionBlur"] = int(self.r_motionBlur)
        return {k: str(v) for k, v in c.items()}

    profile: EnumProperty(
        name="Engine",
        items=[("doom3", "Doom 3 (idTech 4)", "Doom 3 GPL source release (2011), OpenGL back ends ARB, ARB2, NV10, NV20, R200"),
               ("doom3-bfg", "Doom 3 BFG Edition", "Doom 3 BFG Edition GPL source release (2012), GLSL renderer"),
               ("quake", "Quake", "WinQuake GPL source release (1999), software renderer; the scene becomes a BSP map "
                                  "with baked lightmaps"),
               ("quake2", "Quake 2", "Quake 2 GPL source release (2001), OpenGL refresh ref_gl; the scene becomes a BSP38 "
                                     "map with coloured lightmaps"),
               ("quake3", "Quake III Arena (idTech 3)", "Quake III Arena GPL source release (2005), OpenGL renderer; the "
                                                        "scene becomes a BSP46 map with lightmaps, as q3map built them"),
               ("rtcw", "Return to Castle Wolfenstein", "RTCW single player GPL source release (2010), idTech 3 OpenGL "
                                                        "renderer; the scene becomes a BSP47 map"),
               ("et", "Wolfenstein: Enemy Territory", "Enemy Territory GPL source release (2010), idTech 3 OpenGL "
                                                      "renderer; the scene becomes a BSP47 map")],
        default="doom3", update=_on_change)
    renderer: EnumProperty(
        name="Renderer",
        items=[("best", "Best", "What the engine picks itself: ARB2, then R200, NV20, NV10, ARB"),
               ("arb", "ARB", "Fixed function with ARB extensions (GeForce 2 / Radeon 7500 class)"),
               ("arb2", "ARB2", "ARB vertex and fragment programs (GeForce FX / Radeon 9500 and newer)"),
               ("nv10", "NV10", "NVIDIA register combiners, GeForce 2/4 MX"),
               ("nv20", "NV20", "NVIDIA register combiners + vertex programs, GeForce 3/4 Ti"),
               ("r200", "R200", "ATI_fragment_shader, Radeon 8500/9000"),
               ("glsl", "GLSL", "Doom 3 BFG: GLSL interaction shaders"),
               ("software", "Software", "Quake: the 8-bit software renderer of WinQuake"),
               ("gl", "OpenGL", "idTech 3: the OpenGL renderer of the game")],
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
    sun_scale: FloatProperty(
        name="Sun", description=("Engine light colour per unit of Blender Sun strength (W/m², with the light's exposure): "
                                 "strength 3 x 0.333 = 1.0, as SUN_UNIT 3 of blender-xray"),
        default=0.333, min=0.0, soft_max=1.0, precision=3, update=_on_change)
    lamp_scale: FloatProperty(
        name="Lamps", description="Engine light colour per watt of Blender point/spot/area lights: 1000 W x 0.001 = 1.0",
        default=0.001, min=0.0, soft_max=0.01, precision=4, update=_on_change)
    bounce: FloatProperty(
        name="Bounce", description=("Doom 3 has no global illumination: designers placed fill lights. This adds one "
                                    "shadowless, specular-free parallel light from below, opposite the sun, at this share "
                                    "of the sun colour"),
        default=0.25, min=0.0, max=2.0, update=_on_change)
    sun_style: EnumProperty(
        name="Outdoor lighting",
        items=[("DOOM", "As in Doom 3 maps",
                "As the game's open areas (commoutside): the sun is one huge point light over the area with its light "
                "centre raised towards the sun and a cloud projection, the sky is a lights/ambientLight box"),
               ("PARALLEL", "Parallel lights", "Parallel lights (the engine's parallel key) and an ambient light without falloff")],
        default="DOOM", update=_on_change)
    sun_clouds: BoolProperty(name="Cloud pattern",
                             description="Sun projection lights/asstemp2a, the image of the game's lights/xray02",
                             default=True, update=_on_change)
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
    # --- графика движка (консольные переменные; 0 у «Масштаб света» — значение движка)
    texture_quality: EnumProperty(
        name="Textures",
        items=[("MAX", "Maximum", "Highest settings of the engine: Doom 3 uncompressed (as Ultra), BFG high quality "
                                  "compression; anisotropy 16, no LOD bias"),
               ("GAME", "Engine defaults", "What the engine sets by default")],
        default="MAX", update=_on_change)
    r_lightScale: FloatProperty(name="Light scale (r_lightScale)",
                                description="Engine multiplier of all lights; 0 = engine default (Doom 3: 2, BFG: 3)",
                                default=0.0, min=0.0, max=8.0, update=_on_change)
    r_shadows: BoolProperty(name="Shadows (r_shadows)", description="Stencil shadow volumes (r_skipShadows in BFG)", default=True,
                            update=_on_change)
    r_skipSpecular: BoolProperty(name="No specular (r_skipSpecular)", default=False, update=_on_change)
    r_skipBump: BoolProperty(name="No bump maps (r_skipBump)", default=False, update=_on_change)
    r_skipAmbient: BoolProperty(name="No ambient lights (r_skipAmbient)", default=False, update=_on_change)
    r_multiSamples: EnumProperty(
        name="Antialiasing (r_multiSamples)", description="MSAA of the engine window; a change restarts the video (vid_restart)",
        items=[("0", "Off", ""), ("2", "2x", ""), ("4", "4x", ""), ("8", "8x", "")], default="0", update=_on_change)
    r_motionBlur: IntProperty(name="Motion blur (r_motionBlur)", description="BFG: motion blur quality, 0 = off",
                              default=0, min=0, max=5, update=_on_change)
    bfg_vertex_budget: IntProperty(
        name="Geometry budget (BFG)",
        description=("BFG keeps geometry in fixed 31 MB vertex caches and the engine is not changed: the scene is "
                     "simplified to this many vertices, large and near objects in view least"),
        default=5000000, min=10000, max=50000000, update=_on_change)
    bfg_lod: BoolProperty(
        name="Simplify to fit",
        description=("Simplify objects (vertex clustering) so more of the scene fits the BFG budget. Off: objects stay "
                     "whole, the ones in view, large and near first; the rest is left out"),
        default=False, update=_on_change)
    quake_tri_budget: IntProperty(
        name="Triangles (Quake)",
        description=("At most this many triangles of the scene go to the Quake map. The engine allows 8192 BSP leafs "
                     "(about 2300 planes): whole objects go in, those with the most area per plane first (walls, "
                     "streets, roofs); small and smooth objects are left out"),
        default=30000, min=500, max=10000000, update=_on_change)
    quake_density: FloatProperty(
        name="Texels per unit (Quake)",
        description=("Texture resolution on the map: Quake textures have about 1 texel per unit (an inch). Faces are "
                     "cut every 224 texels and lit every 16: less resolution leaves room for more of the scene"),
        default=0.5, min=0.125, max=8.0, update=_on_change)
    quake_sky: FloatProperty(
        name="Sky light (Quake)",
        description=("Light of the sky dome as a share of the sun, with shadows: each lightmap sample sees part of "
                     "the sky (as later Quake light tools; id's light.exe had none). 0: no sky light"),
        default=0.35, min=0.0, max=2.0, update=_on_change)
    quake_sky_samples: IntProperty(
        name="Sky samples (Quake)", description="Rays to the sky per lightmap sample: more is smoother and slower",
        default=12, min=4, max=64, update=_on_change)
    quake_exposure: FloatProperty(
        name="Exposure (Quake)",
        description="Multiplier of the sun, sky and ambient light of the map (128 in the lightmap is the texture as is)",
        default=1.0, min=0.1, max=4.0, update=_on_change)
    quake_light_scale: FloatProperty(
        name="Light radius (Quake)",
        description=("Multiplier of the light value of point/spot lights (light.exe: radius and brightness at once); "
                     "1 = the radius of the Doom 3 exhibit (4 m per 100 W)"),
        default=1.0, min=0.05, max=10.0, update=_on_change)
    q3_tri_budget: IntProperty(
        name="Triangles (idTech 3)",
        description=("At most this many triangles of the scene go to the map (q3map held 512K vertices and indexes, the "
                     "renderer draws at most 65536 surfaces a frame): whole objects, the largest first"),
        default=200000, min=1000, max=2000000, update=_on_change)
    q3_sample: FloatProperty(
        name="Lightmap sample (idTech 3)",
        description="Units per lightmap texel (q3map samplesize, 16 by default): less is sharper and slower",
        default=16.0, min=2.0, max=128.0, update=_on_change)
    settle_final: IntProperty(name="Frames (F12)", description="Frames rendered before the capture", default=2, min=1, max=60)


def register():
    bpy.utils.register_class(IDB_SceneSettings)
    bpy.types.Scene.idb = PointerProperty(type=IDB_SceneSettings)


def unregister():
    del bpy.types.Scene.idb
    bpy.utils.unregister_class(IDB_SceneSettings)

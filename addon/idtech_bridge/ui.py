"""Панель «idTech» во вкладке Render и операторы управления хостом."""
import math

import bpy

from . import debug, engine, i18n, props
from .session import MAP_EXHIBITS, RENDERERS, Session

EYE_HEIGHT = 68.0       # pm_normalviewheight Doom 3, единиц над полом


class IDB_OT_start(bpy.types.Operator):
    bl_idname = "idb.start"
    bl_label = "Start host"
    bl_description = "Start the engine of the selected exhibit and load the map"

    def execute(self, context):
        try:
            engine.session(context)
        except Exception as e:      # noqa: BLE001
            self.report({"ERROR"}, i18n.err(e))
            return {"CANCELLED"}
        return {"FINISHED"}


class IDB_OT_stop(bpy.types.Operator):
    bl_idname = "idb.stop"
    bl_label = "Stop"
    bl_description = "Close the engine host"

    def execute(self, context):
        engine.stop_session()
        return {"FINISHED"}


class IDB_OT_restart(bpy.types.Operator):
    bl_idname = "idb.restart"
    bl_label = "Restart"
    bl_description = "Restart the engine host"

    def execute(self, context):
        engine.stop_session()
        try:
            engine.session(context)
        except Exception as e:      # noqa: BLE001
            self.report({"ERROR"}, i18n.err(e))
            return {"CANCELLED"}
        return {"FINISHED"}


class IDB_OT_color_standard(bpy.types.Operator):
    bl_idname = "idb.color_standard"
    bl_label = "Game colors"
    bl_description = "View Transform Standard, Look None, exposure 0, gamma 1: the screen shows exactly the engine's pixels"

    def execute(self, context):
        vs = context.scene.view_settings
        vs.view_transform = "Standard"
        vs.look = "None"
        vs.exposure = 0.0
        vs.gamma = 1.0
        return {"FINISHED"}


class IDB_OT_camera_to_start(bpy.types.Operator):
    bl_idname = "idb.camera_to_start"
    bl_label = "Camera at player start"
    bl_description = ("Place the scene camera at info_player_start of the loaded map, at eye height. "
                      "Blender coordinates are map coordinates divided by Units per meter")

    def execute(self, context):
        sess = engine.current_session()
        if sess is None or sess.state != Session.READY:
            self.report({"ERROR"}, i18n.tr("Host not ready: press Start host and wait for the map to load"))
            return {"CANCELLED"}
        try:
            st = sess.call("status")
        except Exception as e:      # noqa: BLE001
            self.report({"ERROR"}, i18n.err(e))
            return {"CANCELLED"}
        k = 1.0 / context.scene.idb.units_per_meter
        x, y, z, yaw = (st.get("start") or [0.0, 0.0, 0.0, 0.0])[:4]
        b = st.get("bounds")
        if (x, y, z) == (0.0, 0.0, 0.0) and b:
            x, y, z = (b[0] + b[3]) / 2, (b[1] + b[4]) / 2, b[2]
        scene = context.scene
        cam = scene.camera
        if cam is None:
            data = bpy.data.cameras.new("idTech Camera")
            cam = bpy.data.objects.new("idTech Camera", data)
            scene.collection.objects.link(cam)
            scene.camera = cam
        cam.location = (x * k, y * k, (z + EYE_HEIGHT) * k)
        cam.rotation_mode = "XYZ"
        cam.rotation_euler = (math.radians(90.0), 0.0, math.radians(yaw - 90.0))
        cam.data.clip_start = 0.05
        cam.data.clip_end = 1000.0
        self.report({"INFO"}, i18n.tr("Player start: %.0f %.0f %.0f, yaw %.0f", x, y, z, yaw))
        return {"FINISHED"}


class IDB_OT_pick_map(bpy.types.Operator):
    """Pick a map from the list sent by the host"""
    bl_idname = "idb.pick_map"
    bl_label = "Pick map"
    bl_property = "item"

    def _items(self, context):
        names = props._cache["maps"]
        return [(n, n, "") for n in names] or [("", "(start the host to list the maps)", "")]

    item: bpy.props.EnumProperty(items=_items)

    def execute(self, context):
        if self.item:
            context.scene.idb.map = self.item
        return {"FINISHED"}

    def invoke(self, context, event):
        context.window_manager.invoke_search_popup(self)
        return {"RUNNING_MODAL"}


class IDB_PT_render(bpy.types.Panel):
    bl_label = "idTech"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "render"
    COMPAT_ENGINES = {engine.ENGINE_ID}

    @classmethod
    def poll(cls, context):
        return context.engine in cls.COMPAT_ENGINES

    def draw(self, context):
        s = context.scene.idb
        lay = self.layout
        lay.use_property_split = True
        lay.use_property_decorate = False

        sess = engine.current_session()
        col = lay.column()
        col.prop(s, "profile")
        maps = s.profile in MAP_EXHIBITS
        if not maps:                            # Quake, idTech 3: один рендер
            col.prop(s, "renderer")
        if maps:
            pass
        elif s.renderer not in RENDERERS.get(s.profile, ()):
            col.label(text="This renderer is not available in the selected engine", icon="ERROR")
        elif sess is not None and sess.info and s.renderer != "best" and \
                s.renderer not in sess.info.get("renderers", [s.renderer]):
            col.label(text="The GPU has no extensions for this back end: the engine falls back", icon="INFO")
        quake = maps
        if not quake:
            col.prop(s, "stage")
        if s.stage == "MAP" and not quake:
            row = col.row(align=True)
            row.prop(s, "map")
            row.operator("idb.pick_map", text="", icon="VIEWZOOM")
        col.prop(s, "units_per_meter")
        if quake:
            self._draw_quake(lay, s)
        else:
            self._draw_doom(lay, s)
        self._draw_frame(lay, context, s, sess)

    @staticmethod
    def _draw_quake(lay, s):
        col = lay.column(heading="Lighting")
        col.prop(s, "sun_scale")
        col.prop(s, "quake_sky")
        col.prop(s, "quake_sky_samples")
        if s.profile in ("quake", "quake2"):
            col.prop(s, "bounce")
        col.prop(s, "quake_exposure")
        col.prop(s, "quake_light_scale")
        col.prop(s, "use_world_ambient")
        sub = col.column()
        sub.active = s.use_world_ambient
        sub.prop(s, "world_ambient")
        col = lay.column(heading="Map")
        if s.profile in ("quake", "quake2"):
            col.prop(s, "quake_tri_budget")
            col.prop(s, "quake_density")
        else:
            col.prop(s, "q3_tri_budget")
            col.prop(s, "q3_sample")
        sync = engine.current_sync()
        if sync is not None and getattr(sync, "stats", None):
            st = sync.stats
            if s.profile in ("quake", "quake2"):
                col.label(text=i18n.tr("%d of %d triangles, %d faces, %d leafs, %d textures", st.get("triangles", 0),
                                       st.get("source_triangles", 0), st.get("faces", 0), st.get("leafs", 0),
                                       st.get("textures", 0)), translate=False)
            else:
                col.label(text=i18n.tr("%d of %d triangles, %d surfaces, %d lightmaps", st.get("triangles", 0),
                                       st.get("source_triangles", 0), st.get("surfaces", 0), st.get("lightmaps", 0)),
                          translate=False)
        if sync is not None and getattr(sync, "message", ""):
            col.label(text=sync.message, icon="ERROR", translate=False)

    @staticmethod
    def _draw_doom(lay, s):
        col = lay.column()
        col.prop(s, "time_source")
        col = lay.column(heading="Lighting")
        col.prop(s, "sun_style")
        if s.sun_style == "DOOM":
            col.prop(s, "sun_clouds")
        col.prop(s, "sun_scale")
        col.prop(s, "lamp_scale")
        col.prop(s, "bounce")
        col.prop(s, "use_world_ambient")
        sub = col.column()
        sub.active = s.use_world_ambient
        sub.prop(s, "world_ambient")
        col.prop(s, "flip_normal_y")

        col = lay.column(heading="Graphics")
        col.prop(s, "texture_quality")
        col.prop(s, "r_lightScale")
        col.prop(s, "r_shadows")
        if s.profile != "doom3":
            col.prop(s, "r_motionBlur")
            col.prop(s, "bfg_vertex_budget")
            col.prop(s, "bfg_lod")
        col.prop(s, "r_skipSpecular")
        col.prop(s, "r_skipBump")
        col.prop(s, "r_skipAmbient")
        col.prop(s, "r_multiSamples")

    @staticmethod
    def _draw_frame(lay, context, s, sess):
        col = lay.column(heading="Frame")
        col.prop(s, "viewport_scale")
        if s.profile not in MAP_EXHIBITS:
            col.prop(s, "gamma")
        col.prop(s, "settle_final")
        vs = context.scene.view_settings
        if vs.view_transform != "Standard" or vs.look != "None" or vs.exposure != 0.0 or vs.gamma != 1.0:
            box = col.box()
            box.label(text="Colors differ from the game: the view transform is not Standard", icon="INFO")
            box.operator("idb.color_standard", icon="COLOR")

        box = lay.box()
        box.label(text=i18n.tr("add-on %s", engine.ADDON_VERSION), translate=False)
        if sess is None:
            box.label(text="Host not running", icon="RADIOBUT_OFF")
            box.operator("idb.start", icon="PLAY")
        else:
            icon = {"ready": "CHECKMARK", "error": "ERROR"}.get(sess.state, "TIME")
            box.label(text=i18n.session_text(sess), icon=icon, translate=False)
            if sess.info:
                box.label(text=i18n.tr("engine %s, back end %s, map %s", sess.info.get("engine", "?"),
                                       sess.renderer or "?", sess.loaded_map or "—"), translate=False)
                box.label(text=str(sess.info.get("gl_renderer", "")), translate=False)
            if s.stage == "MAP":
                box.operator("idb.camera_to_start", icon="CAMERA_DATA")
            row = box.row(align=True)
            row.operator("idb.restart", icon="FILE_REFRESH")
            row.operator("idb.stop", icon="CANCEL")
            if s.profile == "doom3-bfg":
                box.operator("idb.bfg_bisect", icon="VIEWZOOM")


classes = (IDB_OT_start, IDB_OT_stop, IDB_OT_restart, IDB_OT_color_standard, IDB_OT_camera_to_start, IDB_OT_pick_map,
           debug.IDB_OT_bfg_bisect, IDB_PT_render)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)

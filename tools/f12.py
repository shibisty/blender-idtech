"""F12 экспоната в Blender без окна: проверка «сцена Blender -> хост -> кадр» одной командой.

    blender -b [сцена.blend] --factory-startup --python tools/f12.py -- --profile quake --out quake.png
    blender -b --factory-startup --python tools/f12.py -- --profile quake2 --scene room --out q2.png

Аддон ставится из addon/idtech_bridge во временный профиль Blender (BLENDER_USER_RESOURCES задаёт test.ps1 или
вызывающий; без неё — временная папка), настройки Blender пользователя не меняются. Хосты — runtime\\<экспонат>
(runtime_root.txt пакета, его пишет build.bat). --scene room строит простую сцену (комната, кубы, шар, Сюзанна, лампы,
солнце, камера) — подходит всем экспонатам, в том числе Quake с его лимитами 1996 года. Код выхода 0 — кадр записан.
"""
import argparse
import os
import shutil
import sys
import tempfile
import time
import zipfile

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ADDON = os.path.join(ROOT, "addon", "idtech_bridge")


def args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser(prog="f12.py")
    p.add_argument("--profile", required=True)
    p.add_argument("--renderer", default="")
    p.add_argument("--out", required=True)
    p.add_argument("--scene", default="", help="room: простая тестовая сцена вместо открытой")
    p.add_argument("--width", type=int, default=1280)
    p.add_argument("--height", type=int, default=720)
    p.add_argument("--set", action="append", default=[], help="свойство scene.idb: имя=значение")
    return p.parse_args(argv)


def install_addon():
    """Аддон как расширение (zip папки аддона) в репозиторий user_default временного профиля."""
    tmp = tempfile.mkdtemp(prefix="idb_f12_")
    zpath = os.path.join(tmp, "idtech_bridge.zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for base, dirs, files in os.walk(ADDON):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for f in files:
                full = os.path.join(base, f)
                z.write(full, os.path.relpath(full, ADDON))
    bpy.ops.extensions.package_install_files(filepath=zpath, repo="user_default", enable_on_install=True)
    shutil.rmtree(tmp, ignore_errors=True)
    for name in bpy.context.preferences.addons.keys():
        if name.endswith("idtech_bridge"):
            return name
    raise RuntimeError("the add-on is not enabled after install")


def _mat(name, color, image=None, cull=False):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    bsdf = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Base Color"].default_value = (*color, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.6
    if image is not None:
        tex = m.node_tree.nodes.new("ShaderNodeTexImage")
        tex.image = image
        m.node_tree.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    m.use_backface_culling = cull
    return m


def _checker(name, a, b, size=128, cells=8):
    img = bpy.data.images.new(name, size, size, alpha=False)
    px = []
    step = size // cells
    for y in range(size):
        for x in range(size):
            c = a if ((x // step) + (y // step)) % 2 == 0 else b
            px.extend((*c, 1.0))
    img.pixels = px
    img.pack()
    return img


def _assign(ob, mat):
    ob.data.materials.clear()
    ob.data.materials.append(mat)


def build_room():
    """Комната 8 x 8 x 3.5 м без одной стены (вид на улицу), кубы, шар, Сюзанна; точечная лампа, прожектор, солнце."""
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    scene = bpy.context.scene
    floor_img = _checker("idb_floor", (0.55, 0.5, 0.42), (0.3, 0.27, 0.22))
    wall_img = _checker("idb_wall", (0.75, 0.72, 0.65), (0.62, 0.6, 0.55), cells=4)
    m_floor = _mat("floor", (1, 1, 1), floor_img)
    m_wall = _mat("wall", (1, 1, 1), wall_img)
    m_red = _mat("red", (0.7, 0.08, 0.05), cull=True)
    m_blue = _mat("blue", (0.08, 0.2, 0.7), cull=True)
    m_gold = _mat("gold", (0.8, 0.6, 0.15), cull=True)
    m_grass = _mat("grass", (0.2, 0.45, 0.12))

    # земля на 5 см ниже пола: ближе сборщик карт сливает их плоскости (z-fighting в OpenGL-рендерах)
    bpy.ops.mesh.primitive_plane_add(size=30, location=(0, 0, -0.05))
    _assign(bpy.context.object, m_grass)
    bpy.context.object.name = "ground"
    bpy.ops.mesh.primitive_plane_add(size=8, location=(0, 0, 0))
    _assign(bpy.context.object, m_floor)
    bpy.context.object.name = "floor"
    for name, loc, rot, size in (("wall_n", (0, 4, 1.75), (1.5708, 0, 0), (8, 3.5)),
                                 ("wall_w", (-4, 0, 1.75), (1.5708, 0, 1.5708), (8, 3.5)),
                                 ("wall_e", (4, 0, 1.75), (1.5708, 0, -1.5708), (8, 3.5))):
        bpy.ops.mesh.primitive_plane_add(size=1, location=loc, rotation=rot)
        ob = bpy.context.object
        ob.scale = (size[0], size[1], 1)
        ob.name = name
        _assign(ob, m_wall)
    bpy.ops.mesh.primitive_cube_add(size=1.2, location=(-1.6, 1.2, 0.6), rotation=(0, 0, 0.4))
    _assign(bpy.context.object, m_red)
    bpy.ops.mesh.primitive_cube_add(size=0.7, location=(-1.6, 1.2, 1.55), rotation=(0, 0, 0.9))
    _assign(bpy.context.object, m_blue)
    bpy.ops.mesh.primitive_uv_sphere_add(radius=0.7, location=(1.7, 1.5, 0.7), segments=24, ring_count=12)
    _assign(bpy.context.object, m_blue)
    bpy.ops.object.shade_smooth()
    bpy.ops.mesh.primitive_monkey_add(size=1.2, location=(0.2, -0.3, 0.75), rotation=(0, 0, -0.5))
    _assign(bpy.context.object, m_gold)
    bpy.ops.object.shade_smooth()

    bpy.ops.object.light_add(type="POINT", location=(0.5, 0.5, 2.8))
    bpy.context.object.data.energy = 600
    bpy.context.object.data.color = (1.0, 0.85, 0.65)
    bpy.ops.object.light_add(type="SPOT", location=(3, 3, 3), rotation=(0.8, 0, 2.3))
    bpy.context.object.data.energy = 800
    bpy.context.object.data.spot_size = 1.0
    bpy.ops.object.light_add(type="SUN", location=(0, -6, 6), rotation=(0.9, 0.0, 0.5))
    bpy.context.object.data.energy = 3.0

    bpy.ops.object.camera_add(location=(0.4, -7.2, 2.2), rotation=(1.33, 0, 0.03))
    scene.camera = bpy.context.object
    scene.camera.data.lens = 26
    w = scene.world or bpy.data.worlds.new("World")
    scene.world = w
    w.use_nodes = True
    bg = next(n for n in w.node_tree.nodes if n.type == "BACKGROUND")
    bg.inputs["Color"].default_value = (0.35, 0.45, 0.6, 1.0)
    bg.inputs["Strength"].default_value = 1.0


def main():
    a = args()
    addon_id = install_addon()
    scene = bpy.context.scene
    if a.scene == "room":
        build_room()
    r = scene.render
    r.engine = "IDTECH_BRIDGE"
    r.resolution_x, r.resolution_y, r.resolution_percentage = a.width, a.height, 100
    s = scene.idb
    s.profile = a.profile
    if a.renderer:
        s.renderer = a.renderer
    for kv in a.set:
        k, v = kv.split("=", 1)
        cur = getattr(s, k)
        setattr(s, k, type(cur)(float(v)) if isinstance(cur, (int, float)) and not isinstance(cur, bool)
                else (v.lower() in ("1", "true", "yes") if isinstance(cur, bool) else v))
    r.filepath = os.path.abspath(a.out)
    r.image_settings.file_format = "PNG"
    t0 = time.time()
    print("f12: %s, %s, %dx%d, add-on %s" % (a.profile, s.renderer, a.width, a.height, addon_id))
    try:
        bpy.ops.render.render(write_still=True)
    finally:
        import importlib
        engine = importlib.import_module(addon_id + ".engine")
        engine.stop_session()
    ok = os.path.isfile(r.filepath) and os.path.getmtime(r.filepath) >= t0
    print("f12: %s %s (%.1f s)" % ("written" if ok else "NOT WRITTEN", r.filepath, time.time() - t0))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException as e:      # noqa: BLE001
        import traceback
        traceback.print_exc()
        print("f12: error: %s" % e)
        sys.exit(1)

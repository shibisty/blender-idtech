"""scene_sync в Blender: заводская сцена (куб, лампа, камера) -> команды поддельному хосту."""
import math
import os
import tempfile
import unittest

import bpy
import numpy as np

from helpers import addon_module, cmds, fake_host

client = addon_module("client")
scene_sync = addon_module("scene_sync")
fmt = addon_module("idtech_formats")
U = 1.0 / 0.0254


def depsgraph():
    bpy.context.view_layer.update()
    return bpy.context.evaluated_depsgraph_get()


class SceneSyncTest(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=False)
        self.tmp = tempfile.TemporaryDirectory()
        self.port, self.state, self._stop = fake_host()
        self.cli = client.connect(self.port, wait=5)
        self.sync = scene_sync.SceneSync(self.tmp.name)

    def tearDown(self):
        self.cli.close()
        self._stop()
        self.tmp.cleanup()

    def flush(self):
        self.cli.request("status")          # send() без ответа: дождаться, что хост всё принял

    def meshes(self):
        return [fmt.read_mesh(d) for c, d in self.state.get("data", []) if c == "object.put"]

    def test_factory_scene(self):
        n = self.sync.sync(self.cli, depsgraph())
        self.flush()
        self.assertEqual(n, 1)
        put = cmds(self.state, "object.put")[0]
        self.assertEqual(put["origin"], [0.0, 0.0, 0.0])
        self.assertEqual(put["axis"], [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0])
        (surfs,) = self.meshes()
        self.assertEqual(len(surfs), 1)
        name, verts, idx = surfs[0]
        self.assertTrue(name.startswith("idb/m_"))
        self.assertIn(name, self.state["materials"])                 # материал пришёл раньше меша
        self.assertIn("blend diffusemap", self.state["materials"][name])
        self.assertEqual(len(idx), 36)                                # 12 треугольников
        self.assertEqual(len(verts), 24)                              # 6 граней по 4 вершины (сварка по нормали)
        self.assertAlmostEqual(float(np.abs(verts[:, :3]).max()), U, 3)    # куб 2 м -> ±39.37
        # обход Doom: по часовой стрелке, если смотреть снаружи -> нормаль треугольника внутрь от правила правой руки
        a, b, c = verts[idx[0], :3], verts[idx[1], :3], verts[idx[2], :3]
        face_n = np.cross(b - a, c - a)
        self.assertLess(float(np.dot(face_n, verts[idx[0], 5:8])), 0.0)
        lights = self.state["lights"]
        self.assertEqual(len(lights), 1)
        (l,) = lights.values()
        self.assertEqual(l["type"], "point")
        self.assertGreater(l["radius"][0], 100.0)
        o = bpy.data.objects["Light"].location
        self.assertAlmostEqual(l["origin"][2], o.z * U, 3)

    def test_move_sends_only_origin(self):
        self.sync.sync(self.cli, depsgraph())
        self.flush()
        self.state["log"].clear()
        bpy.data.objects["Cube"].location = (1.0, 2.0, 3.0)
        self.sync.sync(self.cli, depsgraph(), dirty=set())
        self.flush()
        self.assertEqual(cmds(self.state, "object.put"), [])
        x = cmds(self.state, "object.xform")
        self.assertEqual(len(x), 1)
        self.assertEqual([round(v, 3) for v in x[0]["origin"]], [round(U, 3), round(2 * U, 3), round(3 * U, 3)])

    def test_scale_baked_into_vertices(self):
        ob = bpy.data.objects["Cube"]
        ob.scale = (2.0, 1.0, 1.0)
        ob.rotation_euler = (0.0, 0.0, math.radians(90.0))
        self.sync.sync(self.cli, depsgraph())
        self.flush()
        put = cmds(self.state, "object.put")[0]
        self.assertEqual([round(v, 4) + 0.0 for v in put["axis"]], [0.0, 1.0, 0.0, -1.0, 0.0, 0.0, 0.0, 0.0, 1.0])
        (surfs,) = self.meshes()
        v = surfs[0][1]
        self.assertAlmostEqual(float(v[:, 0].max()), 2 * U, 3)
        self.assertAlmostEqual(float(v[:, 1].max()), U, 3)

    def test_vertex_budget(self):
        """BFG: бюджет вершин — сначала объект в кадре, остальное не отправляется (и снимается с хоста)."""
        bpy.ops.mesh.primitive_cube_add(location=(0.0, 0.0, 0.0))
        bpy.ops.mesh.primitive_cube_add(location=(0.0, 0.0, -50.0))          # за камерой
        cam = bpy.data.objects["Camera"]
        proj = cam.calc_matrix_camera(depsgraph(), x=640, y=360)
        self.sync.view = (proj @ cam.matrix_world.inverted(), cam.matrix_world.translation.copy())
        self.sync.vert_budget = 50                                           # куб — 24 вершины: войдут два из трёх
        self.sync.sync(self.cli, depsgraph())
        self.flush()
        self.assertEqual(len(cmds(self.state, "object.put")), 2)
        self.assertEqual(self.sync.budget_cut[0], 1)
        far = scene_sync._oid("Cube.002")
        self.assertNotIn(far, self.sync.objects)
        self.sync.vert_budget = 24
        self.sync.sync(self.cli, depsgraph())
        self.flush()
        self.assertEqual(len(self.sync.objects), 1)
        self.assertEqual(len(cmds(self.state, "object.remove")), 1)

    def test_delete_removes(self):
        self.sync.sync(self.cli, depsgraph())
        bpy.data.objects.remove(bpy.data.objects["Cube"])
        self.sync.sync(self.cli, depsgraph())
        self.flush()
        self.assertEqual(len(cmds(self.state, "object.remove")), 1)
        self.assertEqual(self.state["objects"], {})

    def test_image_texture_written_as_tga(self):
        img = bpy.data.images.new("t", 4, 2)
        img.pixels = [1.0, 0.0, 0.0, 1.0] * 8
        mat = bpy.data.materials.new("m")
        mat.use_nodes = True
        nt = mat.node_tree
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = img
        nt.links.new(tex.outputs["Color"], nt.nodes["Principled BSDF"].inputs["Base Color"])
        bpy.data.objects["Cube"].data.materials.clear()
        bpy.data.objects["Cube"].data.materials.append(mat)
        self.sync.sync(self.cli, depsgraph())
        self.flush()
        (text,) = self.state["materials"].values()
        line = [l for l in text.splitlines() if l.strip().startswith("map textures/idb/i_")][0]
        rel = line.split()[1]
        path = os.path.join(self.tmp.name, "base", *rel.split("/")) + ".tga"
        self.assertTrue(os.path.isfile(path), path)
        h = fmt.read_tga_header(open(path, "rb").read())
        self.assertEqual((h["w"], h["h"], h["bpp"]), (4, 2, 32))

    def test_own_material_name(self):
        mat = bpy.data.materials.new("game")
        mat["idtech_material"] = "textures/base_wall/lfwall13f3"
        bpy.data.objects["Cube"].data.materials.clear()
        bpy.data.objects["Cube"].data.materials.append(mat)
        self.sync.sync(self.cli, depsgraph())
        self.flush()
        (surfs,) = self.meshes()
        self.assertEqual(surfs[0][0], "textures/base_wall/lfwall13f3")
        self.assertNotIn("textures/base_wall/lfwall13f3", self.state.get("materials", {}))

    def test_sun_and_world(self):
        sun = bpy.data.lights.new("Sun", "SUN")
        sun.energy = 4.0
        ob = bpy.data.objects.new("Sun", sun)
        bpy.context.scene.collection.objects.link(ob)
        world = bpy.context.scene.world or bpy.data.worlds.new("W")
        bpy.context.scene.world = world
        world.color = (0.2, 0.2, 0.2)
        if world.node_tree is not None:                             # Blender 5: мир всегда на нодах
            bg = next(n for n in world.node_tree.nodes if n.type == "BACKGROUND")
            bg.inputs["Color"].default_value = (0.2, 0.2, 0.2, 1.0)
            bg.inputs["Strength"].default_value = 1.0
        self.sync.world_ambient = 0.5
        self.sync.sync(self.cli, depsgraph())
        self.flush()
        suns = [l for l in self.state["lights"].values() if l["type"] == "sun" and l["shadows"]]
        self.assertEqual(len(suns), 1)
        self.assertEqual([round(c, 3) for c in suns[0]["color"]], [0.06, 0.06, 0.06])   # сила 4 x 0.015
        bounce = [l for l in self.state["lights"].values() if l["type"] == "sun" and not l["shadows"]]
        self.assertEqual(len(bounce), 1)
        self.assertEqual(bounce[0]["specular"], 0)
        self.assertLess(bounce[0]["center"][2], 0.0)                     # отражённый свет приходит снизу
        self.assertLess(suns[0]["center"][2], 0.0 + 1e9)
        self.assertGreater(suns[0]["center"][2], 0.0)                 # солнце светит вниз -> свет сверху
        amb = self.state["ambient"]
        self.assertAlmostEqual(amb["color"][0], 0.1, 4)
        # солнце убрали -> его лампа удаляется
        bpy.data.objects.remove(ob)
        self.sync.sync(self.cli, depsgraph())
        self.flush()
        self.assertEqual([l for l in self.state["lights"].values() if l["type"] == "sun"], [])

    def test_spot_light(self):
        bpy.data.objects["Light"].data.type = "SPOT"
        L = bpy.data.objects["Light"].data
        L.spot_size = math.radians(90.0)
        L.use_custom_distance = True
        L.cutoff_distance = 10.0
        bpy.data.objects["Light"].rotation_euler = (0.0, 0.0, 0.0)            # светит вниз (-Z)
        self.sync.sync(self.cli, depsgraph())
        self.flush()
        (l,) = self.state["lights"].values()
        self.assertEqual(l["type"], "spot")
        self.assertEqual([round(x, 3) + 0.0 for x in l["target"]], [0.0, 0.0, round(-10 * U, 3)])
        self.assertAlmostEqual(l["right"][0], 10 * U, 3)                         # tan(45°) * 10 м
        self.assertAlmostEqual(l["up"][1], 10 * U, 3)


if __name__ == "__main__":
    unittest.main()

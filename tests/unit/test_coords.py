"""coords: Blender -> Doom 3 (те же оси, единицы — дюймы), камера renderView_t."""
import math
import unittest

import numpy as np

from helpers import addon_module

coords = addon_module("coords")


class _M:
    """Минимальная mathutils.Matrix для тестов: m[r][c], .col[c], .inverted()."""

    def __init__(self, a):
        self.a = np.array(a, dtype=float)

    def __getitem__(self, r):
        return self.a[r]

    @property
    def col(self):
        return [self.a[:, c] for c in range(self.a.shape[1])]

    def inverted(self):
        return _M(np.linalg.inv(self.a))


def perspective(fov_x, aspect):
    p00 = 1.0 / math.tan(math.radians(fov_x) / 2)
    return _M([[p00, 0, 0, 0], [0, p00 * aspect, 0, 0], [0, 0, -1, -0.2], [0, 0, -1, 0]])


class CoordsTest(unittest.TestCase):
    def test_vec_scales_only(self):
        self.assertEqual(coords.vec((1, 2, 3), 10.0), [10.0, 20.0, 30.0])
        self.assertAlmostEqual(coords.vec((1, 0, 0))[0], 39.3700787, 5)

    def test_axis_rows_are_object_axes(self):
        # поворот 90° вокруг Z: ось X объекта -> +Y мира, ось Y -> -X
        r = coords.axis(_M([[0, -1, 0], [1, 0, 0], [0, 0, 1]]))
        self.assertEqual(r, [0.0, 1.0, 0.0, -1.0, 0.0, 0.0, 0.0, 0.0, 1.0])

    def test_axis_drops_scale(self):
        r = coords.axis(_M([[2, 0, 0], [0, 3, 0], [0, 0, 4]]))
        self.assertEqual(r, [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0])

    def test_camera_looking_along_x(self):
        # камера Blender с поворотом (90°, 0, -90°) смотрит по +X: её -Z = +X, её Y = +Z, её X = -Y
        cam_world = _M([[0, 0, -1, 1], [-1, 0, 0, 2], [0, 1, 0, 3], [0, 0, 0, 1]])
        view = cam_world.inverted()
        c = coords.camera_from_view(view, perspective(90.0, 16 / 9), 0.1, 10.0)
        self.assertEqual([round(x, 6) for x in c["origin"]], [10.0, 20.0, 30.0])
        ax = [round(x, 6) + 0.0 for x in c["axis"]]
        self.assertEqual(ax[0:3], [1.0, 0.0, 0.0])        # вперёд
        self.assertEqual(ax[3:6], [0.0, 1.0, 0.0])        # влево = +Y мира
        self.assertEqual(ax[6:9], [0.0, 0.0, 1.0])        # вверх
        self.assertAlmostEqual(c["fov_x"], 90.0, 4)
        self.assertAlmostEqual(c["fov_y"], math.degrees(2 * math.atan(9 / 16)), 4)
        self.assertAlmostEqual(c["znear"], 1.0)

    def test_orthographic_is_none(self):
        ortho = _M([[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, -1, 0], [0, 0, 0, 1]])
        self.assertIsNone(coords.camera_from_view(_M(np.eye(4)), ortho, 0.1))


if __name__ == "__main__":
    unittest.main()

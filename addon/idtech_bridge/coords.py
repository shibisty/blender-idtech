"""Blender -> idTech 4 (Doom 3, BFG): оси те же (Z вверх, правая система), меняется только масштаб.

Единица Doom 3 — дюйм: игрок ростом 74 единицы (~1.88 м), поэтому по умолчанию 1 м = 1 / 0.0254 = 39.37 единиц
(настройка сцены «Единиц на метр»). Ось вида Doom: [0] — вперёд, [1] — влево, [2] — вверх.

Матрицы движок принимает только без масштаба (renderEntity_t::axis — единичные векторы), поэтому масштаб
объекта запекается в вершины (scene_sync), а в хост уходят позиция и поворот.
"""
import math

UNITS_PER_METER = 1.0 / 0.0254


def vec(v, s=UNITS_PER_METER):
    return [float(v[0]) * s, float(v[1]) * s, float(v[2]) * s]


def direction(v):
    """Направление (без масштаба), нормированное."""
    x, y, z = float(v[0]), float(v[1]), float(v[2])
    n = math.sqrt(x * x + y * y + z * z) or 1.0
    return [x / n, y / n, z / n]


def axis(m3):
    """Поворот 3x3 (mathutils, столбцы — оси объекта) -> 9 чисел idMat3 по строкам: ось X, ось Y, ось Z."""
    out = []
    for c in range(3):
        out += direction((m3[0][c], m3[1][c], m3[2][c]))
    return out


def camera_from_view(view_matrix, window_matrix, near, s=UNITS_PER_METER):
    """renderView_t из матриц вида и проекции Blender (вьюпорт или камера сцены). None — ортографический вид."""
    if window_matrix[3][3] != 0.0:
        return None                # у Doom 3 только перспектива (бесконечная дальняя плоскость)
    p00, p11 = window_matrix[0][0], window_matrix[1][1]
    if p00 == 0.0 or p11 == 0.0:
        return None
    inv = view_matrix.inverted()
    pos = inv.col[3]
    right = inv.col[0]
    up = inv.col[1]
    back = inv.col[2]             # камера Blender смотрит по -Z
    fwd = direction((-back[0], -back[1], -back[2]))
    left = direction((-right[0], -right[1], -right[2]))
    return {"origin": vec(pos, s), "axis": fwd + left + direction(up),
            "fov_x": math.degrees(2.0 * math.atan(1.0 / p00)),
            "fov_y": math.degrees(2.0 * math.atan(1.0 / p11)),
            "znear": max(0.1, min(64.0, float(near) * s))}

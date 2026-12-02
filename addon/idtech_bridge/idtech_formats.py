"""Данные, которые аддон пишет для хоста idTech: меш IDBM, текстуры TGA, текст материала (.mtr).

Без bpy (проверяется в tests/unit). Меш разбирает hosts/common/idb_bridge.cpp (idbBridge::BuildModel),
материал — парсер материалов движка (idMaterial::Parse), TGA — загрузчик картинок движка (LoadTGA).
"""
import math
import os
import struct

import numpy as np

MESH_MAGIC = 0x4D424449        # 'IDBM'
MESH_VERSION = 1
MAX_VERTS = 65535              # BFG: индексы 16 бит (triIndex_t); Doom 3 держит больше, но режем одинаково
MAX_TRIS = MAX_VERTS // 3        # кусок по треугольникам, если сварка не уложилась в MAX_VERTS


# --- меш ------------------------------------------------------------------------------------------

def weld(vx):
    """Одинаковые углы (позиция, st, нормаль) -> одна вершина. vx: (N, 8) float32. Возвращает (verts, inverse)."""
    v = np.ascontiguousarray(vx, dtype=np.float32)
    if len(v) == 0:
        return v, np.zeros(0, np.int64)
    rows = v.view(np.dtype((np.void, v.dtype.itemsize * v.shape[1]))).ravel()
    _, first, inv = np.unique(rows, return_index=True, return_inverse=True)
    return v[first], inv.reshape(-1)


def _rows(a):
    a = np.ascontiguousarray(a)
    return a.view(np.dtype((np.void, a.dtype.itemsize * a.shape[1]))).ravel()


def cluster(verts, idx, origin, cell):
    """Упрощение кластеризацией вершин (Rossignac–Borrel). Позиции раскладываются по ячейкам сетки (шаг cell, начало
    origin); вершины одной ячейки с близкими st и нормалью сливаются, позиция у всех вершин ячейки — средняя по ячейке
    (части с разными материалами стыкуются без щелей). Треугольник, у которого две вершины попали в одну ячейку,
    выпадает. verts (N, 8), idx (M,) -> (verts, idx uint32) без неиспользуемых вершин."""
    idx = np.asarray(idx, dtype=np.int64)
    q = np.floor((verts[:, :3] - origin) / cell).astype(np.int64)
    _, cid = np.unique(_rows(q), return_inverse=True)
    cid = cid.reshape(-1)
    t = cid[idx].reshape(-1, 3)
    keep = (t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 0] != t[:, 2])
    if not keep.any():
        return verts[:0], np.zeros(0, np.uint32)
    key = np.concatenate([cid[:, None], np.round(verts[:, 3:5] * 64.0).astype(np.int64),
                          np.round(verts[:, 5:8] * 2.0).astype(np.int64)], axis=1)
    _, gid = np.unique(_rows(key), return_inverse=True)
    gid = gid.reshape(-1)
    ng, nc = int(gid.max()) + 1, int(cid.max()) + 1
    gcnt = np.bincount(gid, minlength=ng).astype(np.float64)
    ccnt = np.bincount(cid, minlength=nc).astype(np.float64)
    out = np.empty((ng, 8), np.float32)
    for c in range(3, 8):
        out[:, c] = np.bincount(gid, weights=verts[:, c], minlength=ng) / gcnt
    cpos = np.stack([np.bincount(cid, weights=verts[:, c], minlength=nc) / ccnt for c in range(3)], axis=1)
    gcell = np.empty(ng, np.int64)
    gcell[gid] = cid
    out[:, :3] = cpos[gcell]
    nrm = out[:, 5:8]
    nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-12)
    tri = gid[idx].reshape(-1, 3)[keep]
    used, inv = np.unique(tri, return_inverse=True)
    return out[used], inv.reshape(-1).astype(np.uint32)


def decimate(surfaces, target, steps=7, max_cell=None):
    """[(имя, verts, idx)] -> не больше target вершин в сумме (одна сетка ячеек на весь объект). Пустые части
    выбрасываются; если объект не упрощается до target, возвращается []. max_cell — предел ячейки: крупнее
    кластеризация стягивает геометрию в комки, которые закрывают свет (тени через пол-улицы, 02.12); с пределом
    возвращается лучшее, что он позволяет, даже больше target."""
    n = sum(len(s[1]) for s in surfaces)
    if n <= target:
        return surfaces
    if target <= 0:
        return []
    pts = np.concatenate([s[1][:, :3] for s in surfaces])
    origin = pts.min(axis=0)
    diag = float(np.linalg.norm(pts.max(axis=0) - origin)) or 1.0

    def run(cell):
        res = [(name,) + cluster(v, i, origin, cell) for name, v, i in surfaces]
        return [r for r in res if len(r[2])]

    hi = diag if max_cell is None else min(diag, float(max_cell))
    lo, best = min(diag / 2048.0, hi * 0.5), None
    for _ in range(steps):
        mid = math.sqrt(lo * hi)
        res = run(mid)
        if sum(len(r[1]) for r in res) > target:
            lo = mid
        else:
            hi, best = mid, res
    if best is None:
        best = run(hi)
        if max_cell is None and sum(len(r[1]) for r in best) > target:
            return []
    return best


def split_surface(vx, corners):
    """vx: (L, 8) атрибуты углов; corners: (T*3,) номера углов по треугольникам (уже в порядке обхода Doom).
    Возвращает [(verts (N, 8) float32, indexes (M,) uint32)], в каждой части не больше MAX_VERTS вершин."""
    corners = np.asarray(corners, dtype=np.int64).reshape(-1)
    verts, inv = weld(vx[corners])
    if len(verts) <= MAX_VERTS:
        return [(verts, inv.astype(np.uint32))]
    out = []
    for t0 in range(0, len(corners), MAX_TRIS * 3):
        part = corners[t0:t0 + MAX_TRIS * 3]
        v, i = weld(vx[part])
        out.append((v, i.astype(np.uint32)))
    return out


def mesh(surfaces):
    """surfaces: [(имя материала, verts (N, 8) float32, indexes (M,) uint32)] -> байты IDBM."""
    out = [struct.pack("<III", MESH_MAGIC, MESH_VERSION, len(surfaces))]
    for name, verts, idx in surfaces:
        nb = name.encode("ascii", "replace")[:65535]
        verts = np.ascontiguousarray(verts, dtype="<f4")
        idx = np.ascontiguousarray(idx, dtype="<u4")
        out.append(struct.pack("<H", len(nb)) + nb + struct.pack("<II", len(verts), len(idx)))
        out.append(verts.tobytes())
        out.append(idx.tobytes())
    return b"".join(out)


def read_mesh(data):
    """Обратное к mesh() — для тестов."""
    magic, ver, n = struct.unpack_from("<III", data, 0)
    assert magic == MESH_MAGIC and ver == MESH_VERSION
    off = 12
    res = []
    for _ in range(n):
        (ln,) = struct.unpack_from("<H", data, off)
        off += 2
        name = data[off:off + ln].decode("ascii")
        off += ln
        nv, ni = struct.unpack_from("<II", data, off)
        off += 8
        verts = np.frombuffer(data, "<f4", nv * 8, off).reshape(nv, 8)
        off += nv * 32
        idx = np.frombuffer(data, "<u4", ni, off)
        off += ni * 4
        res.append((name, verts, idx))
    assert off == len(data)
    return res


# --- TGA ------------------------------------------------------------------------------------------

def write_tga(path, w, h, rgba_bottom_up):
    """32 бита без сжатия, строки снизу вверх (начало слева внизу) — как пиксели Blender, без переворота."""
    px = np.frombuffer(bytes(rgba_bottom_up), np.uint8).reshape(-1, 4)
    bgra = px[:, [2, 1, 0, 3]].tobytes()
    hdr = struct.pack("<BBBHHBHHHHBB", 0, 0, 2, 0, 0, 0, 0, 0, w, h, 32, 0x08)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(hdr)
        f.write(bgra)
    os.replace(tmp, path)


def read_tga_header(data):
    idlen, cmap, itype, _, _, _, _, _, w, h, bpp, desc = struct.unpack_from("<BBBHHBHHHHBB", data, 0)
    return {"type": itype, "w": w, "h": h, "bpp": bpp, "desc": desc}


# --- материал -------------------------------------------------------------------------------------

def _num(x):
    return ("%.4f" % float(x)).rstrip("0").rstrip(".") or "0"


def material_text(diffuse=None, color=(1.0, 1.0, 1.0), bump=None, specular=None, spec=(0.0, 0.0, 0.0),
                  alpha_test=None, two_sided=False, emission=None, emission_color=(0.0, 0.0, 0.0)):
    """Тело материала Doom 3 ({ ... } без имени). Картинки — пути без расширения (движок ищет .tga).

    diffuse/bump/specular/emission — пути картинок или None; color/spec/emission_color — множители стадий."""
    lines = ["{"]
    if two_sided:
        lines.append("\ttwoSided")
    if diffuse:
        lines.append("\tqer_editorimage %s" % diffuse)
    # диффуз: картинка или _white, умноженные на цвет
    st = ["\t{", "\t\tblend diffusemap", "\t\tmap %s" % (diffuse or "_white")]
    if tuple(round(float(c), 4) for c in color) != (1.0, 1.0, 1.0):
        st.append("\t\tred %s\n\t\tgreen %s\n\t\tblue %s" % tuple(_num(c) for c in color))
    if alpha_test is not None:
        st.append("\t\talphaTest %s" % _num(alpha_test))
    st.append("\t}")
    lines += st
    if bump:
        lines.append("\tbumpmap %s" % bump)
    if specular or max(spec) > 0.0:
        lines += ["\t{", "\t\tblend specularmap", "\t\tmap %s" % (specular or "_white")]
        if tuple(round(float(c), 4) for c in spec) != (1.0, 1.0, 1.0):
            lines.append("\t\tred %s\n\t\tgreen %s\n\t\tblue %s" % tuple(_num(c) for c in spec))
        lines.append("\t}")
    if emission or max(emission_color) > 0.0:
        lines += ["\t{", "\t\tblend add", "\t\tmap %s" % (emission or "_white"),
                  "\t\tred %s\n\t\tgreen %s\n\t\tblue %s" % tuple(_num(c) for c in emission_color), "\t}"]
    lines.append("}")
    return "\n".join(lines) + "\n"

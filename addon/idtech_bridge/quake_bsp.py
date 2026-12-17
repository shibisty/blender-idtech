"""Карта Quake (BSP29) из треугольников сцены Blender: экспонат Quake рисует её своим программным рендером.

В Quake сцена — это карта: дерево BSP с гранями на узлах, текстуры с палитрой и запечённые карты освещения.
Здесь делается то же, что qbsp + light.exe для карты из брашей, но для «супа» треугольников:

* плоскости граней (как FindFloatPlane: осевые — со строго положительной нормалью, тип PLANE_X..PLANE_ANYZ);
* дерево: каждая плоскость — узел, грани лежат на узлах и режутся плоскостями выше (рендер Quake рисует грани
  узлов по порядку дерева, перекрытие решает сортировка рёбер по ключу узла);
* листья все пустые (CONTENTS_EMPTY), видимости нет (visofs -1: видны все листья); лист 0 — общий твёрдый;
  в каждом листе — грани ближайшего к нему узла, рамки листьев и узлов охватывают их грани;
* текстуры: картинки материалов, уменьшенные до плотности Quake (≈1 тексель на единицу, кратно 16, до 256),
  в палитре игры (gfx/palette.lmp, без 32 «светящихся» цветов), 4 MIP-уровня;
* грани режутся так, чтобы размах текстурных координат был не больше 256 (SubdivideFace qbsp, шаг 240);
* освещение — формула light.exe: точечная лампа «light» L, (L - расстояние) * (0.5 + 0.5 cos) * 0.5, тени лучами,
  отсчёт через 16 текселей; солнце и окружение — добавки (у id их не было, у поздних утилит — sunlight/minlight).

Ограничения движка (model.c, r_main.c): вершин и граней <= 65535, листьев <= 8192 (MAX_MAP_LEAFS: буфер
видимости), узлов <= 32767, текстурных проекций <= 32767, координаты рамок — short.

Quake 2 (BSP38, ref_gl 1997 года) — то же дерево и те же грани, другая запись: узлы и листья с int-детьми
и кластерами (-1: без видимости, R_MarkLeaves отмечает всё), texinfo с именем внешней текстуры textures/<имя>.wal
(8 бит, палитра pics/colormap.pcx), освещение RGB (байт 128 — текстура как есть: intensity 2 ref_gl и
GL_MODULATE, как у карт qrad3). build(game="quake2").

Без bpy: проверяется вне Blender (tests/unit/test_quake_bsp.py). Трассировку теней даёт вызывающий
(в Blender — mathutils.bvhtree), здесь есть медленная запасная на numpy.
"""
import math
import os
import random
import struct

import numpy as np

BSPVERSION = 29
ON_EPSILON = 0.05               # qbsp: точка ближе — на плоскости
SUBDIVIDE = 224                 # шаг разрезания граней по текстуре (qbsp: 240)
EXTENTS_MAX = 240               # размах после разрезания: на клетку меньше 256 движка — запас на счёт во float
                                # (03.12: грани ровно 256 у нас, у MSVC — 272, «Bad surface extents»)
MAX_LEAFS = 8192
MAX_VERTS = 65535
MAX_FACES = 32767               # model.c читает номера граней (firstface узлов, marksurfaces листьев) через
                                # LittleShort — со знаком: дальше 32767 указатели уходят назад (03.12: падение
                                # в R_RecursiveWorldNode на карте из 43067 граней)
MAX_NODES = 32767
MAX_TEXINFO = 32767


class Limits:
    """Пределы движка для карты — WinQuake 1996 года как есть (рендер и загрузчик не меняются): сцену больше этого
    экспонат не принимает, аддон отбирает объекты под бюджет (quake_sync)."""

    def __init__(self):
        self.leafs = MAX_LEAFS
        self.faces = MAX_FACES
        self.nodes = MAX_NODES
        self.texinfo = MAX_TEXINFO
        self.planes = 32767

BSPVERSION2 = 38


class Limits2:
    """Пределы Quake 2 (qfiles.h, ref_gl): номера граней узлов и листьев — unsigned short, texinfo 8192, модель
    карты — в Hunk_Begin(0x1000000) ref_gl (16 МБ)."""

    def __init__(self):
        self.leafs = 65535
        self.faces = 65535
        self.nodes = 65535
        self.texinfo = 8192
        self.planes = 65535


FULLBRIGHT_FIRST = 224
LEAFS_PER_PLANE = 2.0           # оценка до постройки дерева (Bistro 03.12: 2457 плоскостей -> 7352 листа, шары — 1:1);
                                # больше — дерево всё равно проверяет листья и бюджет уменьшается

CONTENTS_EMPTY = -1
CONTENTS_SOLID = -2

# light.exe (LIGHT.C): scalecos 0.5, rangescale 0.5
SCALECOS = 0.5
RANGESCALE = 0.5


class BspError(Exception):
    def __init__(self, text, scale=None):
        super().__init__(text)
        self.scale = scale      # во сколько раз уменьшить сцену, чтобы влезло (оценка), или None


# --- палитра и текстуры ----------------------------------------------------------------------------------------

def read_pak(path, name):
    """Файл из PAK Quake (id1/pak0.pak) или None."""
    with open(path, "rb") as f:
        head = f.read(12)
        if head[:4] != b"PACK":
            return None
        ofs, size = struct.unpack("<ii", head[4:12])
        f.seek(ofs)
        table = f.read(size)
        for i in range(size // 64):
            n, o, s = struct.unpack("<56sii", table[i * 64:(i + 1) * 64])
            if n.split(b"\0")[0].decode("latin-1").lower() == name:
                f.seek(o)
                return f.read(s)
    return None


def write_pak(path, files):
    """PAK Quake из {имя: байты}. Карту в shareware-версии движок читает только из PAK (COM_FindFile: без
    gfx/pop.lmp файлы с путём из каталога игры не открываются)."""
    body, table = b"", []
    for name, data in files.items():
        table.append((name, 12 + len(body), len(data)))
        body += data
    head = struct.pack("<4sii", b"PACK", 12 + len(body), 64 * len(table))
    dir_ = b"".join(struct.pack("<56sii", n.encode("latin-1")[:55], o, l) for n, o, l in table)
    with open(path, "wb") as f:
        f.write(head + body + dir_)


def quantize(rgb, palette, ncolors=FULLBRIGHT_FIRST):
    """RGB (..., 3) uint8 -> индексы палитры 0..ncolors-1 (ближайший цвет; без светящихся)."""
    pal = np.asarray(palette, dtype=np.float32).reshape(-1, 3)[:ncolors]
    flat = np.asarray(rgb, dtype=np.float32).reshape(-1, 3)
    # глаз чувствительнее к зелёному: веса как у яркости
    w = np.array([0.30, 0.59, 0.11], dtype=np.float32) ** 0.5
    pw = pal * w
    pp = (pw * pw).sum(1)
    out = np.empty(len(flat), dtype=np.uint8)
    for i in range(0, len(flat), 65536):
        c = flat[i:i + 65536] * w
        d = pp[None, :] - 2.0 * (c @ pw.T)
        out[i:i + 65536] = np.argmin(d, axis=1)
    return out.reshape(np.asarray(rgb).shape[:-1])


def _resize(rgb, w, h):
    """Уменьшение/увеличение картинки (h0, w0, 3) до (h, w, 3): среднее по ячейкам (или повтор пикселей)."""
    a = np.asarray(rgb, dtype=np.float32)
    h0, w0 = a.shape[:2]
    ys = (np.arange(h + 1) * h0 / h).astype(int)
    xs = (np.arange(w + 1) * w0 / w).astype(int)
    out = np.empty((h, w, 3), dtype=np.float32)
    # интегральная картинка: среднее по прямоугольнику за O(1)
    s = np.zeros((h0 + 1, w0 + 1, 3), dtype=np.float64)
    s[1:, 1:] = a.cumsum(0).cumsum(1)
    y0, y1 = ys[:-1], np.maximum(ys[1:], ys[:-1] + 1)
    x0, x1 = xs[:-1], np.maximum(xs[1:], xs[:-1] + 1)
    y1 = np.minimum(y1, h0)
    x1 = np.minimum(x1, w0)
    y0 = np.minimum(y0, h0 - 1)
    x0 = np.minimum(x0, w0 - 1)
    tot = (s[y1][:, x1] - s[y0][:, x1] - s[y1][:, x0] + s[y0][:, x0])
    area = ((y1 - y0)[:, None] * (x1 - x0)[None, :])[..., None]
    out[:] = tot / area
    return np.clip(out + 0.5, 0, 255).astype(np.uint8)


def miptex(name, rgb, palette):
    """miptex_t + 4 уровня (индексы палитры). rgb (h, w, 3) uint8, h и w кратны 16."""
    h, w = rgb.shape[:2]
    if w % 16 or h % 16:
        raise BspError("texture %s is %dx%d, must be a multiple of 16" % (name, w, h))
    data = []
    img = rgb
    for level in range(4):
        lw, lh = w >> level, h >> level
        if level:
            img = _resize(rgb, lw, lh)
        data.append(quantize(img, palette).tobytes())
    nm = name.encode("latin-1")[:15].ljust(16, b"\0")
    offs, o = [], 40
    for d in data:
        offs.append(o)
        o += len(d)
    return struct.pack("<16sII4I", nm, w, h, *offs) + b"".join(data)


# --- плоскости -------------------------------------------------------------------------------------------------

def _canonical(n, d):
    """(нормаль, расстояние, тип, перевёрнута) как FindFloatPlane: осевая — строго +ось, иначе наибольшая
    компонента положительна."""
    a = np.abs(n)
    i = int(np.argmax(a))
    flip = n[i] < 0
    if flip:
        n, d = -n, -d
    if a[i] > 1.0 - 1e-6:
        n = np.zeros(3)
        n[i] = 1.0
        return n, d, i, flip
    return n, d, 3 + i, flip


class _Planes:
    def __init__(self, normal_q=1e-3, dist_q=0.05):
        self.normals, self.dists, self.types = [], [], []
        self._index = {}
        self.nq, self.dq = normal_q, dist_q

    def find(self, n, d):
        """(номер плоскости, сторона 0|1) для плоскости грани с нормалью n (единичной) и расстоянием d."""
        cn, cd, t, flip = _canonical(np.asarray(n, dtype=np.float64), float(d))
        key = (tuple(np.round(cn / self.nq).astype(int)), int(round(cd / self.dq)))
        pid = self._index.get(key)
        if pid is None:
            pid = len(self.normals)
            self._index[key] = pid
            self.normals.append(cn)
            self.dists.append(cd)
            self.types.append(t)
        return pid, (1 if flip else 0)


# --- многоугольники ------------------------------------------------------------------------------------------

class Poly:
    __slots__ = ("v", "pid", "side", "tex", "light")

    def __init__(self, v, pid, side, tex, light=True):
        self.v = v              # (k, 3) float64, обход Quake (по часовой, если смотреть с лицевой стороны)
        self.pid = pid
        self.side = side        # 0 — лицо по нормали плоскости, 1 — против
        self.tex = tex          # номер texinfo
        self.light = light


def _split(v, n, d, eps=ON_EPSILON):
    """Разрезать выпуклый многоугольник v (k, 3) плоскостью: (перед, зад), каждая часть — массив или None."""
    dist = v @ n - d
    side = np.where(dist > eps, 1, np.where(dist < -eps, -1, 0))
    if not (side > 0).any():
        return None, v
    if not (side < 0).any():
        return v, None
    front, back = [], []
    k = len(v)
    for i in range(k):
        p, s, dp = v[i], side[i], dist[i]
        if s >= 0:
            front.append(p)
        if s <= 0:
            back.append(p)
        j = (i + 1) % k
        sj = side[j]
        if s == 0 or sj == 0 or s == sj:
            continue
        q = v[j]
        t = dp / (dp - dist[j])
        m = p + (q - p) * t
        front.append(m)
        back.append(m)
    f = np.array(front) if len(front) >= 3 else None
    b = np.array(back) if len(back) >= 3 else None
    return f, b


# --- texinfo ---------------------------------------------------------------------------------------------------

_BASEAXIS = [
    ((0, 0, 1), (1, 0, 0), (0, -1, 0)),     # пол
    ((0, 0, -1), (1, 0, 0), (0, -1, 0)),    # потолок
    ((1, 0, 0), (0, 1, 0), (0, 0, -1)),     # стены
    ((-1, 0, 0), (0, 1, 0), (0, 0, -1)),
    ((0, 1, 0), (1, 0, 0), (0, 0, -1)),
    ((0, -1, 0), (1, 0, 0), (0, 0, -1)),
]


def axial_vecs(normal, scale=1.0):
    """Проекция текстуры по ближайшей оси (TextureAxisFromPlane qbsp): (S, T) — тексели на единицу."""
    best = max(range(6), key=lambda i: float(np.dot(normal, _BASEAXIS[i][0])))
    _, xv, yv = _BASEAXIS[best]
    return np.array(xv, dtype=np.float64) / scale, np.array(yv, dtype=np.float64) / scale


def uv_vecs(p, st, normal):
    """(S, T, s0, t0) такие, что s = S·P + s0 на плоскости треугольника p (3, 3) с текстурными st (3, 2).
    None, если развёртка вырождена."""
    e1, e2 = p[1] - p[0], p[2] - p[0]
    m = np.array([e1, e2, normal])
    if abs(np.linalg.det(m)) < 1e-9:
        return None
    ds = np.array([st[1, 0] - st[0, 0], st[2, 0] - st[0, 0], 0.0])
    dt = np.array([st[1, 1] - st[0, 1], st[2, 1] - st[0, 1], 0.0])
    try:
        S = np.linalg.solve(m, ds)
        T = np.linalg.solve(m, dt)
    except np.linalg.LinAlgError:
        return None
    if np.linalg.norm(np.cross(S, T)) < 1e-6 * max(np.dot(S, S), np.dot(T, T), 1e-12):
        return None
    return S, T, st[0, 0] - S @ p[0], st[0, 1] - T @ p[0]


# --- трассировка (запасная, numpy) --------------------------------------------------------------------------------

def numpy_tracer(tris):
    """visible(starts, ends) -> bool: отрезок не пересекает ни один треугольник (Мёллер — Трумбор). Медленно:
    для проверок и маленьких сцен."""
    t = np.asarray(tris, dtype=np.float64).reshape(-1, 3, 3)
    v0, e1, e2 = t[:, 0], t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]

    def visible(starts, ends):
        starts = np.asarray(starts, dtype=np.float64)
        ends = np.asarray(ends, dtype=np.float64)
        out = np.ones(len(starts), dtype=bool)
        if not len(t):
            return out
        for i in range(0, len(starts), 256):
            o = starts[i:i + 256, None, :]
            d = ends[i:i + 256, None, :] - o
            h = np.cross(d, e2[None])
            a = (e1[None] * h).sum(-1)
            ok = np.abs(a) > 1e-9
            f = np.where(ok, 1.0 / np.where(ok, a, 1.0), 0.0)
            s = o - v0[None]
            u = f * (s * h).sum(-1)
            q = np.cross(s, e1[None])
            v = f * (d * q).sum(-1)
            tt = f * (e2[None] * q).sum(-1)
            hit = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (tt > 1e-4) & (tt < 1 - 1e-4)
            out[i:i + 256] = ~hit.any(1)
        return out
    return visible


# --- сборка ----------------------------------------------------------------------------------------------------

class Material:
    def __init__(self, name, rgb=None, color=(0.8, 0.8, 0.8), size0=None):
        self.name = name          # имя miptex (до 15 символов, уникальное)
        self.rgb = rgb            # (h, w, 3) uint8 или None — сплошной цвет
        self.color = color        # 0..1, для сплошного
        self.size0 = size0        # (w, h) исходной картинки — для плотности текселей


class Light:
    def __init__(self, kind, origin=None, light=300.0, direction=None, cone=None, value=0.0, shadows=True,
                 color=(1.0, 1.0, 1.0)):
        self.kind = kind          # "point" | "spot" | "sun"
        self.color = color        # Quake 2: цвет («_color» qrad3); Quake — только яркость
        self.origin = origin      # единицы Quake
        self.light = light        # «light» light.exe: радиус и сила точечной лампы
        self.direction = direction  # spot: куда светит; sun: куда светит
        self.cone = cone          # spot: cos половины угла конуса
        self.value = value        # sun: прибавка (0..255) к освещённой грани, смотрящей на солнце
        self.shadows = shadows


class Build:
    """Результат: data (байты BSP) и статистика."""

    def __init__(self):
        self.data = b""
        self.stats = {}
        self.textures = {}        # Quake 2: {"textures/idb/<имя>.wal": байты}


def _round16(x):
    return int(max(16, min(256, 16 * round(x / 16.0))))


def build(tris, uvs, mats, materials, palette, lights=(), ambient=0.0, two_sided=None, density=1.0,
          tracer=None, player_start=None, plane_q=(0.02, 1.0), log=None, limits=None, game="quake", gain=1.0):
    """tris (N, 3, 3) — треугольники в единицах Quake (обход Blender: против часовой с лицевой стороны),
    uvs (N, 3, 2), mats (N,) — номер материала, materials — [Material], palette (256, 3) uint8,
    lights — [Light], ambient — добавка 0..255 ко всем граням, two_sided (N,) bool — грань видна с обеих сторон,
    density — текселей на единицу (Quake ≈ 1), tracer — visible(starts, ends) или None (тени numpy).
    game — "quake" (BSP29) или "quake2" (BSP38, текстуры .wal в Build.textures, освещение RGB, ambient — число или
    RGB, gain — множитель света Quake 2; у обоих байт 128 — текстура как есть: ref_gl умножает картинки текстур
    на intensity 2 и лайтмапу на текстуру — GL_MODULATE).
    Возвращает Build."""
    t0 = _now()
    q2 = game == "quake2"
    lim = limits or (Limits2() if q2 else Limits())
    tris = np.asarray(tris, dtype=np.float64).reshape(-1, 3, 3)
    uvs = np.asarray(uvs, dtype=np.float64).reshape(-1, 3, 2)
    mats = np.asarray(mats, dtype=np.int64).reshape(-1)
    two = np.zeros(len(tris), dtype=bool) if two_sided is None else np.asarray(two_sided, dtype=bool).reshape(-1)
    palette = np.asarray(palette, dtype=np.uint8).reshape(256, 3)
    say = log or (lambda m: None)

    # треугольники с площадью
    n = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    area2 = np.linalg.norm(n, axis=1)
    keep = area2 > 1e-4
    tris, uvs, mats, two, n, area2 = tris[keep], uvs[keep], mats[keep], two[keep], n[keep], area2[keep]
    if not len(tris):
        raise BspError("no triangles")
    n = n / area2[:, None]

    tex_rgb, tex_size = texture_sizes(uvs, mats, area2, materials, density)

    # texinfo для каждого треугольника
    texinfo, tex_index = [], {}

    def add_texinfo(S, T, s0, t0, miptex_i, size, center):
        if size is not None:
            # CalcSurfaceExtents начинает с mins 999999, maxs -99999: координаты текстуры грани должны лежать между
            # ними (иначе «Bad surface extents», 03.12: плотная развёртка вдали от начала координат). Сдвиг на целые
            # повторы текстуры — к нулю у центра треугольника; картинка на грани та же.
            s0 -= math.floor((S @ center + s0) / size[0]) * size[0]
            t0 -= math.floor((T @ center + t0) / size[1]) * size[1]
        key = (miptex_i,) + tuple(np.round(np.concatenate([S, T]) * 1e4).astype(int)) + (
            int(round(s0 * 100)), int(round(t0 * 100)))
        k = tex_index.get(key)
        if k is None:
            k = len(texinfo)
            tex_index[key] = k
            texinfo.append((S.copy(), T.copy(), float(s0), float(t0), int(miptex_i)))
        return k

    planes = _Planes(*plane_q)
    polys = []
    for i in range(len(tris)):
        p, nn, mi = tris[i], n[i], int(mats[i])
        size = tex_size[mi]
        vecs = None
        if size is not None:
            st = np.empty((3, 2))
            st[:, 0] = uvs[i, :, 0] * size[0]
            st[:, 1] = (1.0 - uvs[i, :, 1]) * size[1]
            vecs = uv_vecs(p, st, nn)
        if vecs is None:
            S, T = axial_vecs(nn, 1.0 / density if size is None else 1.0)
            vecs = (S, T, 0.0, 0.0)
        ti = add_texinfo(vecs[0], vecs[1], vecs[2], vecs[3], mi, size, p.mean(0))
        d = float(nn @ p[0])
        pid, side = planes.find(nn, d)
        # вершины — на найденную (общую с соседями) плоскость: близкие плоскости сливаются (plane_q), иначе узлов
        # и листьев столько же, сколько треугольников на кривых поверхностях
        pn_, pd_ = planes.normals[pid], planes.dists[pid]
        if side:
            pn_, pd_ = -pn_, -pd_
        p = p - np.outer(p @ pn_ - pd_, pn_)
        q = p[::-1].copy()                          # обход Quake — по часовой с лицевой стороны
        polys.append(Poly(q, pid, side, ti))
        if two[i]:
            polys.append(Poly(p.copy(), pid, 1 - side, ti))
    if len(planes.normals) > lim.planes:
        raise BspError("too many planes: %d (Quake: %d): simplify the scene" % (len(planes.normals), lim.planes))
    if len(texinfo) > lim.texinfo:
        raise BspError("too many texture projections: %d (Quake: %d)" % (len(texinfo), lim.texinfo),
                       scale=lim.texinfo * 0.9 / len(texinfo))
    say("quake bsp: %d triangles, %d planes, %d texinfo" % (len(tris), len(planes.normals), len(texinfo)))
    # листьев = узлов + 1, узлов — плоскости с разрезами: на сценах из треугольников ~3 на плоскость
    est = int(len(planes.normals) * LEAFS_PER_PLANE)
    if est > lim.leafs:
        raise BspError("too many BSP leafs (Quake: %d, ~%d expected): simplify the scene" % (lim.leafs, est),
                       scale=lim.leafs * 0.85 / est)

    # дерево
    pn = np.array(planes.normals)
    pd = np.array(planes.dists)
    nodes = []          # [pid, child0, child1, faces]
    leafs = [None]      # лист 0 — твёрдый
    stack = [(polys, None, 0)]
    rng = random.Random(1)
    while stack:
        lst, parent, which = stack.pop()
        if not lst:
            ref = -len(leafs) - 1
            leafs.append([])
        else:
            pid, mn, mx = _choose(lst, pn, pd, rng)
            nrm, dist = pn[pid], pd[pid]
            on, front, back = [], [], []
            for i, p in enumerate(lst):
                if p.pid == pid:
                    on.append(p)
                elif mn[i] > -ON_EPSILON and mx[i] > ON_EPSILON:
                    front.append(p)
                elif mx[i] < ON_EPSILON and mn[i] < -ON_EPSILON:
                    back.append(p)
                elif mx[i] <= ON_EPSILON and mn[i] >= -ON_EPSILON:
                    # на этой плоскости, но плоскость своя (чуть другая): сторона — по лицу грани
                    facing = (pn[p.pid] @ nrm) * (1.0 if p.side == 0 else -1.0)
                    (front if facing > 0 else back).append(p)
                else:
                    f, b = _split(p.v, nrm, dist)
                    if f is not None:
                        front.append(Poly(f, p.pid, p.side, p.tex))
                    if b is not None:
                        back.append(Poly(b, p.pid, p.side, p.tex))
            ref = len(nodes)
            nodes.append([pid, None, None, on])
            if len(nodes) > lim.nodes:
                raise BspError("too many BSP nodes (Quake: %d): simplify the scene" % lim.nodes, scale=0.75)
            stack.append((back, ref, 1))
            stack.append((front, ref, 0))
        if parent is not None:
            nodes[parent][1 + which] = ref
        if len(leafs) > lim.leafs:
            raise BspError("too many BSP leafs (Quake: %d): simplify the scene" % lim.leafs, scale=0.75)
    say("quake bsp: %d nodes, %d leafs (%.1f s)" % (len(nodes), len(leafs), _now() - t0))

    # грани: разрезать по текстуре, рамки
    faces = []          # (verts, pid, side, tex, node)
    for ni, nd in enumerate(nodes):
        for p in nd[3]:
            for v in _subdivide(p.v, texinfo[p.tex]):
                faces.append((v, p.pid, p.side, p.tex, ni))
    if len(faces) > lim.faces:
        raise BspError("too many faces: %d (Quake: %d)" % (len(faces), lim.faces), scale=lim.faces * 0.9 / len(faces))

    # вершины (общие), рёбра (у каждой грани свои: рендер кэширует рёбра на две грани с разных сторон)
    # Размах текстуры проверяется ещё раз на сваренных float-вершинах тем же счётом, что CalcSurfaceExtents
    # (model.c): сварка сдвигает вершины на 1/64 единицы, на мелкой развёртке это десятки текселей, и движок
    # останавливается Sys_Error «Bad surface extents» (03.12). Такая грань режется ещё раз.
    vindex, verts = {}, []
    fv, out_faces, dropped = [], [], 0
    queue = [(f, 0) for f in faces]
    while queue:
        f, depth = queue.pop()
        ids = []
        for p in f[0]:
            key = tuple(np.round(p * 32).astype(np.int64))
            k = vindex.get(key)
            if k is None:
                k = len(verts)
                vindex[key] = k
                verts.append(p)
            if not ids or ids[-1] != k:
                ids.append(k)
        while len(ids) > 1 and ids[0] == ids[-1]:
            ids.pop()
        if len(ids) < 3:
            continue
        w = np.array([verts[k] for k in ids], dtype=np.float32)
        _, ext = _extents(w, texinfo[f[3]])
        if (ext > EXTENTS_MAX).any():
            if depth >= 6:
                dropped += 1
                continue
            try:
                parts = _subdivide(w.astype(np.float64), texinfo[f[3]], limit=EXTENTS_MAX - 16 * (depth + 1))
            except BspError:
                dropped += 1
                continue
            queue.extend(((pv,) + tuple(f[1:]), depth + 1) for pv in parts)
            continue
        fv.append(ids)
        out_faces.append(f)
    faces = out_faces
    if dropped:
        say("quake bsp: %d tiny faces dropped (texture extents)" % dropped)
    if len(faces) > lim.faces:
        raise BspError("too many faces: %d (Quake: %d)" % (len(faces), lim.faces), scale=lim.faces * 0.9 / len(faces))
    if len(verts) > MAX_VERTS:
        raise BspError("too many vertices: %d (Quake: %d)" % (len(verts), MAX_VERTS), scale=MAX_VERTS * 0.9 / len(verts))
    verts32 = np.array(verts, dtype=np.float32)

    # порядок граней: по узлам (firstface/numfaces узла — подряд)
    order = sorted(range(len(faces)), key=lambda i: faces[i][4])
    faces = [faces[i] for i in order]
    fv = [fv[i] for i in order]
    keepf = [len(ids) >= 3 for ids in fv]
    faces = [f for f, k in zip(faces, keepf) if k]
    fv = [ids for ids, k in zip(fv, keepf) if k]

    # освещение
    t1 = _now()
    light_bytes, light_ofs, extents = _light_faces(faces, fv, verts32, texinfo, pn, pd, lights, ambient,
                                                   tracer or numpy_tracer(tris), rgb=q2, gain=gain if q2 else 1.0)
    say("quake bsp: %d faces lit (%.1f s)" % (len(faces), _now() - t1))

    # листья: грани узла — в ближайший лист по лицевой стороне
    node_faces = [[] for _ in nodes]
    for fi, f in enumerate(faces):
        node_faces[f[4]].append(fi)
    leaf_faces = [[] for _ in leafs]
    for ni, fl in enumerate(node_faces):
        for fi in fl:
            c = nodes[ni][1 + faces[fi][2]]
            while c >= 0:
                c = nodes[c][1]
            leaf_faces[-c - 1].append(fi)

    fmin = np.array([verts32[ids].min(0) for ids in fv]) if fv else np.zeros((0, 3))
    fmax = np.array([verts32[ids].max(0) for ids in fv]) if fv else np.zeros((0, 3))
    BIG = 1e9
    lmin = np.full((len(leafs), 3), BIG)
    lmax = np.full((len(leafs), 3), -BIG)
    for li, fl in enumerate(leaf_faces):
        if fl:
            lmin[li] = fmin[fl].min(0)
            lmax[li] = fmax[fl].max(0)
    nmin = np.full((len(nodes), 3), BIG)
    nmax = np.full((len(nodes), 3), -BIG)
    # узлы снизу вверх: дети создавались после родителя (стек), значит обратный порядок номеров
    for ni in range(len(nodes) - 1, -1, -1):
        lo, hi = nmin[ni], nmax[ni]
        for c in nodes[ni][1:3]:
            if c >= 0:
                lo, hi = np.minimum(lo, nmin[c]), np.maximum(hi, nmax[c])
            else:
                lo, hi = np.minimum(lo, lmin[-c - 1]), np.maximum(hi, lmax[-c - 1])
        fl = node_faces[ni]
        if fl:
            lo, hi = np.minimum(lo, fmin[fl].min(0)), np.maximum(hi, fmax[fl].max(0))
        nmin[ni], nmax[ni] = lo, hi

    def box(lo, hi):
        if lo[0] > hi[0]:
            return (0, 0, 0), (0, 0, 0)
        a = np.clip(np.floor(lo) - 1, -32767, 32767).astype(int)
        b = np.clip(np.ceil(hi) + 1, -32767, 32767).astype(int)
        return tuple(int(x) for x in a), tuple(int(x) for x in b)

    if q2:
        b = _write_q2(nodes, leafs, faces, fv, verts32, texinfo, pn, pd, planes, node_faces, leaf_faces, nmin, nmax,
                      lmin, lmax, box, light_bytes, light_ofs, materials, tex_rgb, palette, player_start)
        b.stats = {"triangles": int(len(tris)), "planes": len(pn), "nodes": len(nodes), "leafs": len(leafs),
                   "faces": len(faces), "vertices": len(verts), "texinfo": len(texinfo), "textures": len(materials),
                   "lightmap_kb": len(light_bytes) >> 10, "seconds": round(_now() - t0, 2)}
        if len(b.data) > 12 * 1024 * 1024:
            raise BspError("the map is %d MB (Quake 2 keeps a map in 16 MB)" % (len(b.data) >> 20), scale=0.6)
        return b

    out = _Writer()
    # entities
    mins, maxs = box(nmin[0], nmax[0]) if nodes else ((0, 0, 0), (0, 0, 0))
    ps = player_start if player_start is not None else (
        (mins[0] + maxs[0]) * 0.5, (mins[1] + maxs[1]) * 0.5, maxs[2] + 64)
    ent = ('{\n"classname" "worldspawn"\n"message" "Blender scene (idTech museum)"\n}\n'
           '{\n"classname" "info_player_start"\n"origin" "%d %d %d"\n}\n' % tuple(int(x) for x in ps))
    lumps = [b""] * 15
    lumps[0] = ent.encode("latin-1") + b"\0"
    lumps[1] = b"".join(struct.pack("<4fi", *pn[i], pd[i], planes.types[i]) for i in range(len(pn)))
    # текстуры
    lumps[2] = texture_lump(materials, tex_rgb, palette)
    lumps[3] = verts32.astype("<f4").tobytes()
    lumps[4] = b""
    # узлы
    nb = []
    for ni, nd in enumerate(nodes):
        lo, hi = box(nmin[ni], nmax[ni])
        fl = node_faces[ni]
        first = fl[0] if fl else 0
        # дети: узел — его номер, лист l — 65535 - l (то же, что short -(l + 1) у карт игры)
        c0 = nd[1] if nd[1] >= 0 else 65535 - (-nd[1] - 1)
        c1 = nd[2] if nd[2] >= 0 else 65535 - (-nd[2] - 1)
        nb.append(struct.pack("<iHH3h3hHH", nd[0], c0, c1, *lo, *hi, first, len(fl)))
    lumps[5] = b"".join(nb)
    lumps[6] = b"".join(struct.pack("<8fii", *ti[0], ti[2], *ti[1], ti[3], ti[4], 0) for ti in texinfo)
    # грани, рёбра
    ef, ff, lf = "<HH", "<HhiHH4Bi", "<ii3h3hHH4B"
    edges = [struct.pack(ef, 0, 0)]
    surfedges = []
    fb = []
    for fi, f in enumerate(faces):
        ids = fv[fi]
        first = len(surfedges)
        for k in range(len(ids)):
            edges.append(struct.pack(ef, ids[k], ids[(k + 1) % len(ids)]))
            surfedges.append(len(edges) - 1)
        fb.append(struct.pack(ff, f[1], f[2], first, len(ids), f[3], 0, 255, 255, 255, light_ofs[fi]))
    lumps[7] = b"".join(fb)
    lumps[8] = light_bytes
    lumps[9] = b""
    # листья
    marks = []
    lb = []
    for li, fl in enumerate(leaf_faces):
        if li == 0:
            lb.append(struct.pack(lf, CONTENTS_SOLID, -1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0))
            continue
        lo, hi = box(lmin[li], lmax[li])
        lb.append(struct.pack(lf, CONTENTS_EMPTY, -1, *lo, *hi, len(marks), len(fl), 0, 0, 0, 0))
        marks.extend(fl)
    if len(marks) > lim.faces:
        raise BspError("too many leaf faces: %d" % len(marks))
    lumps[10] = b"".join(lb)
    lumps[11] = struct.pack("<%dH" % len(marks), *marks)
    lumps[12] = b"".join(edges)
    lumps[13] = struct.pack("<%di" % len(surfedges), *surfedges)
    mlo = nmin[0] if nodes else np.zeros(3)
    mhi = nmax[0] if nodes else np.zeros(3)
    lumps[14] = struct.pack("<9f4iiii", *(mlo - 1), *(mhi + 1), 0, 0, 0, 0, -1, -1, -1, len(leafs) - 1, 0, len(faces))
    out.lumps(lumps, BSPVERSION)

    b = Build()
    b.data = out.data()
    b.stats = {"triangles": int(len(tris)), "planes": len(pn), "nodes": len(nodes), "leafs": len(leafs),
               "faces": len(faces), "vertices": len(verts), "texinfo": len(texinfo), "textures": len(materials),
               "lightmap_kb": len(light_bytes) >> 10, "seconds": round(_now() - t0, 2)}
    return b


def _write_q2(nodes, leafs, faces, fv, verts32, texinfo, pn, pd, planes, node_faces, leaf_faces, nmin, nmax,
              lmin, lmax, box, light_bytes, light_ofs, materials, tex_rgb, palette, player_start):
    """Лумпы BSP38 (qfiles.h Quake 2) и текстуры .wal."""
    names = _unique_names([m.name for m in materials])
    mins, maxs = box(nmin[0], nmax[0]) if nodes else ((0, 0, 0), (0, 0, 0))
    ps = player_start if player_start is not None else (
        (mins[0] + maxs[0]) * 0.5, (mins[1] + maxs[1]) * 0.5, maxs[2] + 64)
    ent = ('{\n"classname" "worldspawn"\n"message" "Blender scene (idTech museum)"\n}\n'
           '{\n"classname" "info_player_start"\n"origin" "%d %d %d"\n}\n' % tuple(int(x) for x in ps))
    lumps = [b""] * 19
    lumps[0] = ent.encode("latin-1") + b"\0"
    lumps[1] = b"".join(struct.pack("<4fi", *pn[i], pd[i], planes.types[i]) for i in range(len(pn)))
    lumps[2] = verts32.astype("<f4").tobytes()
    nb = []
    for ni, nd in enumerate(nodes):
        lo, hi = box(nmin[ni], nmax[ni])
        fl = node_faces[ni]
        nb.append(struct.pack("<iii3h3hHH", nd[0], nd[1], nd[2], *lo, *hi, fl[0] if fl else 0, len(fl)))
    lumps[4] = b"".join(nb)
    lumps[5] = b"".join(struct.pack("<8fii32si", *ti[0], ti[2], *ti[1], ti[3], 0, 0,
                                    ("idb/" + names[ti[4]]).encode("latin-1")[:31], -1) for ti in texinfo)
    edges = [struct.pack("<HH", 0, 0)]
    surfedges, fb = [], []
    for fi, f in enumerate(faces):
        ids = fv[fi]
        first = len(surfedges)
        for k in range(len(ids)):
            edges.append(struct.pack("<HH", ids[k], ids[(k + 1) % len(ids)]))
            surfedges.append(len(edges) - 1)
        fb.append(struct.pack("<HhiHH4Bi", f[1], f[2], first, len(ids), f[3], 0, 255, 255, 255, light_ofs[fi]))
    lumps[6] = b"".join(fb)
    lumps[7] = light_bytes
    marks, lb = [], []
    for li, fl in enumerate(leaf_faces):
        if li == 0:
            lb.append(struct.pack("<ihh3h3hHHHH", 1, -1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0))      # CONTENTS_SOLID
            continue
        lo, hi = box(lmin[li], lmax[li])
        lb.append(struct.pack("<ihh3h3hHHHH", 0, -1, 0, *lo, *hi, len(marks), len(fl), 0, 0))
        marks.extend(fl)
    if len(marks) > 65535:
        raise BspError("too many leaf faces: %d (Quake 2: 65535)" % len(marks), scale=0.75)
    lumps[8] = b"".join(lb)
    lumps[9] = struct.pack("<%dH" % len(marks), *marks)
    lumps[11] = b"".join(edges)
    lumps[12] = struct.pack("<%di" % len(surfedges), *surfedges)
    mlo = nmin[0] if nodes else np.zeros(3)
    mhi = nmax[0] if nodes else np.zeros(3)
    lumps[13] = struct.pack("<9f3i", *(mlo - 1), *(mhi + 1), 0, 0, 0, 0, 0, len(faces))
    lumps[17] = struct.pack("<ii", 0, 0)                    # area 0
    head = 8 + 19 * 8
    body, dir_ = b"", []
    for l in lumps:
        body += b"\0" * ((-len(body)) % 4)
        dir_.append((head + len(body), len(l)))
        body += l
    b = Build()
    b.data = b"IBSP" + struct.pack("<i", BSPVERSION2) + b"".join(struct.pack("<ii", *d) for d in dir_) + body
    b.textures = {"textures/idb/%s.wal" % names[i]: wal("idb/" + names[i], tex_rgb[i], palette)
                  for i in range(len(materials))}
    return b


WAL_SCALE = 0.5     # ref_gl умножает цвет текстур на intensity (2 по умолчанию): текстуры игры — вдвое темнее


def wal(name, rgb, palette):
    """Текстура Quake 2 (.wal: miptex_t qfiles.h + 4 уровня в палитре colormap.pcx). Цвет 255 — прозрачный
    у GL_Upload8, не используется. Цвет — вдвое темнее (WAL_SCALE), как у текстур игры: ref_gl удваивает его
    (intensity 2), и лайтмап 128 даёт исходный цвет, 255 — вдвое ярче."""
    rgb = np.asarray(rgb, dtype=np.float64) * WAL_SCALE
    h, w = rgb.shape[:2]
    data, img = [], rgb
    for level in range(4):
        lw, lh = max(1, w >> level), max(1, h >> level)
        if level:
            img = _resize(rgb, lw, lh)
        data.append(quantize(img, palette, 255).tobytes())
    offs, o = [], 100
    for d in data:
        offs.append(o)
        o += len(d)
    head = struct.pack("<32sII4I32siii", name.encode("latin-1")[:31], w, h, *offs, b"", 0, 0, 0)
    return head + b"".join(data)


def read_pcx_palette(data):
    """Палитра из PCX (pics/colormap.pcx Quake 2: 256 цветов в конце файла)."""
    if not data or len(data) < 769 or data[-769] != 12:
        return None
    return np.frombuffer(data[-768:], np.uint8).reshape(256, 3).copy()


def check2(data, limits=None):
    """Карта BSP38 так, как её читает Mod_LoadBrushModel ref_gl: ссылки граней, узлов и листьев. Статистика."""
    lim = limits or Limits2()
    if data[:4] != b"IBSP" or struct.unpack_from("<i", data, 4)[0] != BSPVERSION2:
        raise BspError("not a Quake 2 map (IBSP 38)")
    lump = [struct.unpack_from("<ii", data, 8 + 8 * i) for i in range(19)]
    if any(o < 0 or o + n > len(data) for o, n in lump):
        raise BspError("lump outside the file")
    sizes = {1: 20, 2: 12, 4: 28, 5: 76, 6: 20, 8: 28, 9: 2, 11: 4, 12: 4, 13: 48}
    for i, sz in sizes.items():
        if lump[i][1] % sz:
            raise BspError("funny lump size %d" % i)
    n = {i: lump[i][1] // sz for i, sz in sizes.items()}
    if not n[4] or not n[13]:
        raise BspError("no nodes or no world model")
    for i in range(n[6]):
        pl, side, fe, ne, ti, s0, s1, s2, s3, lo = struct.unpack_from("<HhiHH4Bi", data, lump[6][0] + 20 * i)
        if pl >= n[1] or ti >= n[5] or fe + ne > n[12] or ne < 3 or lo >= lump[7][1]:
            raise BspError("face %d: bad references" % i)
    for i in range(n[4]):
        v = struct.unpack_from("<iii3h3hHH", data, lump[4][0] + 28 * i)
        if v[0] >= n[1] or v[9] + v[10] > n[6]:
            raise BspError("node %d: bad references" % i)
        for c in v[1:3]:
            if (c >= 0 and c >= n[4]) or (c < 0 and -c - 1 >= n[8]):
                raise BspError("node %d: bad child" % i)
    for i in range(n[8]):
        v = struct.unpack_from("<ihh3h3hHHHH", data, lump[8][0] + 28 * i)
        if v[9] + v[10] > n[9]:
            raise BspError("leaf %d: bad leaf faces" % i)
    if n[4] > lim.nodes or n[8] > lim.leafs or n[6] > lim.faces or n[5] > lim.texinfo:
        raise BspError("over the limits of Quake 2")
    return {"version": BSPVERSION2, "planes": n[1], "nodes": n[4], "leafs": n[8], "faces": n[6], "texinfo": n[5],
            "lighting": lump[7][1]}


def texture_sizes(uvs, mats, area2, materials, density):
    """Картинки материалов в размере по плотности Quake: ([rgb (h, w, 3)], [(w, h) или None — проекция по оси])."""
    tex_rgb, tex_size = [], []
    for mi, m in enumerate(materials):
        sel = mats == mi
        if m.rgb is not None and sel.any():
            h0, w0 = m.rgb.shape[:2]
            ws, hs = m.size0 or (w0, h0)
            a, c = uvs[sel, 1] - uvs[sel, 0], uvs[sel, 2] - uvs[sel, 0]
            uva = 0.5 * np.abs(a[:, 0] * c[:, 1] - a[:, 1] * c[:, 0])
            wa = 0.5 * area2[sel]
            good = (uva > 1e-12) & (wa > 1e-6)
            if good.any():
                dens = np.sqrt(uva[good] * ws * hs / wa[good])          # текселей исходной картинки на единицу
                order = np.argsort(dens)
                cum = np.cumsum(wa[good][order])
                med = dens[order][np.searchsorted(cum, cum[-1] * 0.5)]
                f = density / max(med, 1e-6)
            else:
                f = 1.0
            w, h = _round16(ws * f), _round16(hs * f)
            tex_rgb.append(_resize(m.rgb, w, h))
            tex_size.append((w, h))
        else:
            c = np.clip(np.asarray(m.color[:3], dtype=np.float64) ** (1 / 2.2) * 255 + 0.5, 0, 255).astype(np.uint8)
            tex_rgb.append(np.broadcast_to(c, (16, 16, 3)).copy())
            tex_size.append(None)                                       # проекция по оси, 1/density текселя
    return tex_rgb, tex_size


def texture_lump(materials, tex_rgb, palette):
    """Лумп текстур (dmiptexlump_t + miptex в палитре)."""
    names = _unique_names([m.name for m in materials])
    mts = [miptex(names[i], tex_rgb[i], palette) for i in range(len(materials))]
    head = struct.pack("<i", len(mts))
    o = 4 + 4 * len(mts)
    offs = []
    for m in mts:
        offs.append(o)
        o += len(m)
    return head + struct.pack("<%di" % len(mts), *offs) + b"".join(mts)


def _now():
    import time
    return time.perf_counter()


def _unique_names(names):
    out, seen = [], set()
    for i, n in enumerate(names):
        base = "".join(c if c.isalnum() or c in "_-" else "_" for c in (n or "mat"))[:11].lower() or "mat"
        if base[0] in "*+" or base.startswith("sky"):
            base = "m" + base[:10]
        nm, k = base, 0
        while nm in seen:
            k += 1
            nm = "%s%d" % (base[:15 - len(str(k))], k)
        seen.add(nm)
        out.append(nm)
    return out


def _choose(lst, pn, pd, rng):
    """Плоскость-разделитель: мало разрезов, равновесие сторон, много граней на ней (как ChooseMidPlaneFromList qbsp,
    по выборке кандидатов)."""
    V = np.concatenate([p.v for p in lst])
    starts = np.cumsum([0] + [len(p.v) for p in lst[:-1]])

    def side(pid):
        d = V @ pn[pid] - pd[pid]
        return np.minimum.reduceat(d, starts), np.maximum.reduceat(d, starts)

    if len(lst) <= 2:
        return (lst[0].pid,) + side(lst[0].pid)
    counts = {}
    for p in lst:
        counts[p.pid] = counts.get(p.pid, 0) + 1
    if len(counts) == 1:
        return (lst[0].pid,) + side(lst[0].pid)
    cand = sorted(counts, key=counts.get, reverse=True)[:8]
    rest = [k for k in counts if k not in cand]
    if rest:
        cand += rng.sample(rest, min(8, len(rest)))
    best, best_score = None, None
    for pid in cand:
        mn, mx = side(pid)
        split = int(((mx > ON_EPSILON) & (mn < -ON_EPSILON)).sum())
        front = int((mn >= -ON_EPSILON).sum())
        back = int((mx <= ON_EPSILON).sum())
        score = 8 * split + abs(front - back) - 4 * counts[pid]
        if best_score is None or score < best_score:
            best, best_score = (pid, mn, mx), score
    return best


def _extents(v, ti):
    """(texturemins, extents) как CalcSurfaceExtents (model.c, в float)."""
    vecs = np.array([[*ti[0], ti[2]], [*ti[1], ti[3]]], dtype=np.float32)
    v32 = np.asarray(v, dtype=np.float32)
    val = v32[:, 0:1] * vecs[None, :, 0] + v32[:, 1:2] * vecs[None, :, 1] + v32[:, 2:3] * vecs[None, :, 2] + vecs[None, :, 3]
    mn, mx = np.minimum(val.min(0), 999999), np.maximum(val.max(0), -99999)     # начальные значения model.c
    bmin = np.floor(mn / 16.0)
    bmax = np.ceil(mx / 16.0)
    return (bmin * 16).astype(int), ((bmax - bmin) * 16).astype(int)


def _subdivide(v, ti, limit=EXTENTS_MAX):
    """Части грани с размахом текстуры <= limit (SubdivideFace qbsp)."""
    out = []
    work = [v]
    while work:
        p = work.pop()
        done = True
        for axis in range(2):
            vec = ti[axis]
            val = p @ vec
            lo, hi = val.min(), val.max()
            if hi - lo > SUBDIVIDE:
                ln = float(np.linalg.norm(vec))
                f, b = _split(p, vec / ln, (lo + SUBDIVIDE - 16) / ln, eps=0.001)
                if f is not None and b is not None:
                    work.append(f)
                    work.append(b)
                    done = False
                    break
        if done:
            _, ext = _extents(p, ti)
            if (ext > limit).any():
                axis = 0 if ext[0] > limit else 1
                vec = ti[axis]
                val = p @ vec
                ln = float(np.linalg.norm(vec))
                f, b = _split(p, vec / ln, (val.min() + val.max()) * 0.5 / ln, eps=0.001)
                if f is None or b is None:
                    raise BspError("cannot cut a face to the 256 texel limit")
                work.append(f)
                work.append(b)
                continue
            out.append(p)
    return out


def _light_faces(faces, fv, verts32, texinfo, pn, pd, lights, ambient, visible, rgb=False, gain=1.0):
    """Карты освещения всех граней (стиль 0): байты, смещения, рамки. Формула light.exe + солнце и окружение.
    rgb: Quake 2 — три байта на люксель (цвет ламп), смещения в байтах; gain — множитель (до 255)."""
    pts_all, nrm_all, own = [], [], []
    shapes, mins_l = [], []
    for fi, f in enumerate(faces):
        ti = texinfo[f[3]]
        ids = fv[fi]
        v = verts32[ids].astype(np.float64)
        tmin, ext = _extents(v, ti)
        sm, tm = ext[0] // 16 + 1, ext[1] // 16 + 1
        shapes.append((sm, tm))
        nrm = pn[f[1]] * (1.0 if f[2] == 0 else -1.0)
        dist = pd[f[1]] * (1.0 if f[2] == 0 else -1.0)
        S, T = np.asarray(ti[0]), np.asarray(ti[1])
        m = np.array([S, T, nrm])
        try:
            inv = np.linalg.inv(m)
        except np.linalg.LinAlgError:
            inv = np.linalg.pinv(m)
        ss, tt = np.meshgrid(tmin[0] + 16.0 * np.arange(sm), tmin[1] + 16.0 * np.arange(tm))
        rhs = np.stack([ss.ravel() - ti[2], tt.ravel() - ti[3], np.full(sm * tm, dist)], 1)
        p = rhs @ inv.T
        p = _into_polygon(p, v, nrm)
        pts_all.append(p)
        nrm_all.append(np.broadcast_to(nrm, p.shape))
        own.append(np.full(len(p), fi))
    if not faces:
        return b"", [], []
    P = np.concatenate(pts_all)
    N = np.concatenate(nrm_all)
    if rgb:
        acc = np.zeros((len(P), 3)) + np.asarray(ambient, dtype=np.float64).reshape(-1)[:3] if np.ndim(ambient) \
            else np.full((len(P), 3), float(ambient))
    else:
        acc = np.full(len(P), float(ambient))
    start = P + N * 1.0

    def put(sel, add, L):
        if rgb:
            acc[sel] += add[sel][:, None] * np.asarray(L.color, dtype=np.float64)[None, :3]
        else:
            acc[sel] += add[sel]

    for L in lights:
        if L.kind == "sky":
            # доля видимого неба (как idb_qbsp.c): направления по полусфере, вес — косинус к нормали
            n = max(4, min(64, int(L.light or 16)))
            zz = 1.0 - (np.arange(n) + 0.5) / n
            rr = np.sqrt(1 - zz * zz)
            aa = np.arange(n) * 2.399963229728653
            dirs = np.stack([rr * np.cos(aa), rr * np.sin(aa), zz], 1)
            add = np.zeros(len(P))
            for d in dirs:
                c = N @ d
                sel = c > 0
                if L.shadows and sel.any():
                    idx = np.nonzero(sel)[0]
                    ok = visible(start[idx], start[idx] + d * 65536.0)
                    sel[idx[~ok]] = False
                add[sel] += c[sel]
            put(np.ones(len(P), bool), L.value * 2.0 * add / n, L)
            continue
        if L.kind == "sun":
            d = -np.asarray(L.direction, dtype=np.float64)
            d = d / (np.linalg.norm(d) or 1.0)
            cos = N @ d
            add = L.value * ((1.0 - SCALECOS) + SCALECOS * cos)
            sel = (cos > 0) & (add > 0)
            if L.shadows and sel.any():
                idx = np.nonzero(sel)[0]
                ok = visible(start[idx], start[idx] + d * 65536.0)
                sel[idx[~ok]] = False
            put(sel, add, L)
            continue
        o = np.asarray(L.origin, dtype=np.float64)
        rel = o - P
        dist = np.linalg.norm(rel, axis=1)
        plane_d = (rel * N).sum(1)
        inc = rel / np.maximum(dist, 1e-6)[:, None]
        cos = (inc * N).sum(1)
        add = (L.light - dist) * ((1.0 - SCALECOS) + SCALECOS * cos) * RANGESCALE
        sel = (plane_d > 0) & (add > 0)
        if L.kind == "spot" and L.direction is not None:
            sd = np.asarray(L.direction, dtype=np.float64)
            sd = sd / (np.linalg.norm(sd) or 1.0)
            sel &= (-(inc @ sd)) >= L.cone
        if L.shadows and sel.any():
            idx = np.nonzero(sel)[0]
            ok = visible(start[idx], np.broadcast_to(o, (len(idx), 3)))
            sel[idx[~ok]] = False
        put(sel, add, L)
    if rgb:
        # как FinalLightFace qrad3: ярче 255 — уменьшается весь цвет (оттенок сохраняется)
        acc = acc * gain
        mx = acc.max(1, keepdims=True)
        acc = np.where(mx > 255, acc * 255 / np.maximum(mx, 1e-9), acc)
    lum = np.clip(acc + (0.5 if rgb else 0), 0, 255).astype(np.uint8)
    out, ofs, pos = [], [], 0
    k = 0
    for (sm, tm) in shapes:
        cnt = sm * tm
        out.append(lum[k:k + cnt].tobytes())
        ofs.append(pos)
        pos += cnt * (3 if rgb else 1)
        k += cnt
    return b"".join(out), ofs, shapes


def _into_polygon(p, v, nrm):
    """Точки отсчёта вне грани — на её край (чуть внутрь): иначе тень от соседней стены (как сдвиг к середине грани
    в light.exe)."""
    c = v.mean(0)
    k = len(v)
    inside = np.ones(len(p), dtype=bool)
    edge_n = []
    for i in range(k):
        a, b = v[i], v[(i + 1) % k]
        en = np.cross(b - a, nrm)
        ln = np.linalg.norm(en)
        if ln < 1e-9:
            continue
        en = en / ln
        if (c - a) @ en > 0:            # нормаль ребра — наружу
            en = -en
        edge_n.append((en, a))
        inside &= ((p - a) @ en) <= 0
    if inside.all():
        return p
    q = p.copy()
    for _ in range(3):
        for en, a in edge_n:
            d = (q - a) @ en
            out = d > -0.5
            q[out] -= en * (d[out] + 0.5)[:, None]
    return q


class _Writer:
    def __init__(self):
        self._data = b""

    def lumps(self, lumps, version=BSPVERSION):
        head_size = 4 + 15 * 8
        body = b""
        dir_ = []
        for l in lumps:
            pad = (-len(body)) % 4
            body += b"\0" * pad
            dir_.append((head_size + len(body), len(l)))
            body += l
        self._data = struct.pack("<i", version) + b"".join(struct.pack("<ii", *d) for d in dir_) + body

    def data(self):
        return self._data


# --- проверка (как Mod_LoadBrushModel) -----------------------------------------------------------------------------

def check(data, limits=None):
    """Читает BSP и проверяет то, на чём движок остановится Sys_Error или испортит память. Возвращает статистику."""
    lim = limits or Limits()
    ver = struct.unpack_from("<i", data, 0)[0]
    if ver != BSPVERSION:
        raise BspError("version %d" % ver)
    lump = [struct.unpack_from("<ii", data, 4 + 8 * i) for i in range(15)]

    def L(i, size):
        o, n = lump[i]
        if n % size:
            raise BspError("funny lump size %d" % i)
        return o, n // size
    o, nplanes = L(1, 20)
    o, nverts = L(3, 12)
    vo = lump[3][0]
    verts = np.frombuffer(data, dtype="<f4", count=nverts * 3, offset=vo).reshape(-1, 3)
    to, ntex = L(6, 40)
    tinfo = [struct.unpack_from("<8fii", data, to + 40 * i) for i in range(ntex)]
    eo, nedges = L(12, 4)
    edges = np.frombuffer(data, dtype="<u2", count=nedges * 2, offset=eo).reshape(-1, 2)
    so, nse = L(13, 4)
    se = np.frombuffer(data, dtype="<i4", count=nse, offset=so)
    fsz, ffmt = 20, "<HhiHH4Bi"
    fo, nfaces = L(7, fsz)
    mo = lump[2][0]
    nmip = struct.unpack_from("<i", data, mo)[0]
    sizes = []
    for i in range(nmip):
        ofs = struct.unpack_from("<i", data, mo + 4 + 4 * i)[0]
        _, w, h = struct.unpack_from("<16sII", data, mo + ofs)
        if w % 16 or h % 16:
            raise BspError("texture not 16 aligned")
        sizes.append((w, h))
    lo, nl = L(10, 28)
    nsz = 24
    no, nn = L(5, nsz)
    if nl > lim.leafs or nn > lim.nodes:
        raise BspError("leafs %d, nodes %d: over the engine limits" % (nl, nn))
    if nverts > MAX_VERTS or nfaces > lim.faces or lump[11][1] // 2 > lim.faces or ntex > lim.texinfo:
        raise BspError("verts %d, faces %d, marks %d, texinfo %d: over the engine limits" % (
            nverts, nfaces, lump[11][1] // 2, ntex))
    for i in range(nfaces):
        planenum, side, first, numedges, tex, s0, s1, s2, s3, lofs = struct.unpack_from(ffmt, data, fo + fsz * i)
        if not (0 <= planenum < nplanes) or not (0 <= tex < ntex) or numedges < 3:
            raise BspError("face %d: bad references" % i)
        idx = []
        for k in range(numedges):
            e = int(se[first + k])
            idx.append(edges[e, 0] if e >= 0 else edges[-e, 1])
        v = verts[idx].astype(np.float32)
        t = tinfo[tex]
        vecs = np.array([t[0:4], t[4:8]], dtype=np.float32)
        val = v @ vecs[:, :3].T + vecs[:, 3]
        # как CalcSurfaceExtents: начальные mins 999999, maxs -99999
        bmin = np.floor(np.minimum(val.min(0), 999999) / 16)
        bmax = np.ceil(np.maximum(val.max(0), -99999) / 16)
        ext = (bmax - bmin) * 16
        if (ext > 256).any():
            raise BspError("Bad surface extents (face %d: %s)" % (i, ext))
    for i in range(nn):
        planenum, c0, c1 = struct.unpack_from("<iHH", data, no + nsz * i)
        for c in (c0, c1):
            # short: отрицательные (>= 32768 без знака) — листья, -(номер + 1)
            leaf = (65535 - c) if c >= 32768 else None
            if leaf is None and c >= nn or leaf is not None and leaf >= nl:
                raise BspError("node %d: bad child %d" % (i, c))
    return {"planes": nplanes, "vertices": nverts, "faces": nfaces, "leafs": nl, "nodes": nn, "textures": nmip}

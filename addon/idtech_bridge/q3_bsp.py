"""Карта idTech 3 (BSP46 Quake III Arena, BSP47 RTCW / Enemy Territory) из треугольников сцены Blender.

Уровни Quake III делались так: браши и модели в редакторе -> q3map (поверхности, лайтмапы, свет). Здесь то же для
«супа» треугольников, с теми же правилами, что у q3map и рендера игры (tr_bsp.c):

* плоские группы треугольников одного объекта и материала — поверхности MST_PLANAR с лайтмапой: проекция на
  плоскость, шаг 16 единиц (samplesize q3map), страницы 128 x 128 (LIGHTMAP_WIDTH), не больше 64 вершин
  (MAX_FACE_POINTS рендера);
* гладкие объекты (нормали вершин не совпадают с нормалью грани) — MST_TRIANGLE_SOUP со светом в вершинах, как
  модели misc_model у q3map (у них не было лайтмап), до 1000 вершин и 6000 индексов (SHADER_MAX_VERTEXES);
* свет — формулы q3map (light.c, LightContributionToSample): точечная лампа photons / d^2 * cos (d >= 16),
  прожектор — конус с краем 32 единицы, солнце (q3map_sun) — cos, тени лучами; свет неба — доля видимого неба
  (у q3map его давали небесные шейдеры с q3map_surfacelight); байты лайтмапы — ColorToBytes (нормализация по
  максимуму), рендер умножает их на 4 (r_mapOverBrightBits 2 в окне): 64 — «текстура как есть»;
* дерево: один лист без кластера (-1: видно всё, R_MarkLeaves), все поверхности в нём; рендер отсекает
  поверхности сам (рамки, плоскости), глубину решает z-буфер;
* шейдеры — неявные (картинка textures/idb/<имя>.tga: R_FindShader делает «лайтмапа x текстура» или «цвет вершин
  x текстура»); с альфой и двусторонние — скрипт scripts/idb_scene.shader.

Без bpy: проверяется вне Blender (tests/unit/test_q3_bsp.py). Тени — трассировка вызывающего (в Blender
mathutils.bvhtree).
"""
import math
import struct

import numpy as np

IDENT = b"IBSP"
LIGHTMAP = 128
SAMPLE = 16.0                   # samplesize q3map: единиц на люксель
LIGHTMAP_BY_VERTEX = -3         # tr_local.h: поверхность со светом в вершинах
MAX_FACE_POINTS = 64            # tr_local.h
MAX_SOUP_VERTS = 999            # SHADER_MAX_VERTEXES 1000 (RB_CHECKOVERFLOW: >=)
MAX_SOUP_INDEXES = 5994
MAX_DRAWSURFS = 0x10000         # рендер: поверхностей в кадре (tr_local.h MAX_DRAWSURFS), дальше — по кругу
OVERBRIGHT = 64.0               # байт лайтмапы для «текстура как есть» (x4 в рендере)
SMOOTH_COS = math.cos(math.radians(8.0))   # нормали вершин ближе к нормали грани — грань плоская
CONTENTS_SOLID = 1
LUMPS = 17


class BspError(Exception):
    pass


class Material:
    """name — имя шейдера без пути; rgb (h, w, 3) uint8 сверху вниз или None (цвет color, линейный);
    alpha (h, w) uint8 или None; two_sided."""

    def __init__(self, name, rgb=None, color=(0.8, 0.8, 0.8), alpha=None, two_sided=False):
        self.name = name
        self.rgb = rgb
        self.color = tuple(color)
        self.alpha = alpha
        self.two_sided = bool(two_sided)


class Light:
    """kind: point, spot, sun, sky, ambient. color — линейный RGB, value — сила в единицах «текстура как есть»:
    point/spot — на расстоянии 1 единица (photons / 64), sun/sky/ambient — сама яркость."""

    def __init__(self, kind, color=(1, 1, 1), value=1.0, origin=None, direction=None, cone=None, shadows=True,
                 samples=12):
        self.kind = kind
        self.color = tuple(float(c) for c in color)
        self.value = float(value)
        self.origin = None if origin is None else tuple(float(x) for x in origin)
        self.direction = None if direction is None else tuple(float(x) for x in direction)
        self.cone = cone                # spot: половина угла конуса, радианы
        self.shadows = bool(shadows)
        self.samples = int(samples)


# --- картинки -------------------------------------------------------------------------------------------------

def tga(rgb, alpha=None):
    """TGA без сжатия, строки сверху вниз (бит 5 дескриптора), 24 или 32 бита."""
    h, w = rgb.shape[:2]
    bpp = 32 if alpha is not None else 24
    head = struct.pack("<BBBHHBHHHHBB", 0, 0, 2, 0, 0, 0, 0, 0, w, h, bpp, 0x20 | (8 if alpha is not None else 0))
    px = rgb[:, :, ::-1]                                    # BGR
    if alpha is not None:
        px = np.concatenate([px, alpha[:, :, None]], axis=2)
    return head + np.ascontiguousarray(px, np.uint8).tobytes()


def _pow2_down(n, cap):
    p = 1
    while p * 2 <= min(n, cap):
        p *= 2
    return max(p, 8)


def texture_image(m, max_size=512):
    """(rgb, alpha) картинки материала для игры: степень двойки (рендер 1999 года всё равно приводит к ней),
    не больше max_size; цвет — 8 x 8 в sRGB."""
    if m.rgb is None:
        c = np.clip(np.asarray(m.color[:3], np.float64), 0, 1)
        c = np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055)
        return np.broadcast_to((c * 255 + 0.5).astype(np.uint8), (8, 8, 3)).copy(), None
    h, w = m.rgb.shape[:2]
    tw, th = _pow2_down(w, max_size), _pow2_down(h, max_size)
    ys = (np.arange(th) * h // th).clip(0, h - 1)
    xs = (np.arange(tw) * w // tw).clip(0, w - 1)
    rgb = m.rgb[ys][:, xs]
    alpha = None if m.alpha is None else m.alpha[ys][:, xs]
    return np.ascontiguousarray(rgb), alpha


def shader_name(m):
    return "textures/idb/" + m.name


def shader_script(materials):
    """Скрипт шейдеров для материалов, которым мало неявного шейдера: альфа (alphaFunc, как решётки и листва игры)
    и двусторонние (cull none)."""
    out = []
    for m in materials:
        if m.alpha is None and not m.two_sided:
            continue
        name = shader_name(m)
        lines = [name, "{"]
        if m.two_sided:
            lines.append("\tcull none")
        if m.alpha is not None:
            lines.append("\tsurfaceparm alphashadow")
            lines += ["\t{", "\t\tmap %s.tga" % name, "\t\talphaFunc GE128", "\t\tdepthWrite", "\t\trgbGen identity",
                      "\t}", "\t{", "\t\tmap $lightmap", "\t\tblendFunc GL_DST_COLOR GL_ZERO", "\t\tdepthFunc equal",
                      "\t\trgbGen identity", "\t}"]
        else:
            lines += ["\t{", "\t\tmap $lightmap", "\t\trgbGen identity", "\t}", "\t{", "\t\tmap %s.tga" % name,
                      "\t\tblendFunc GL_DST_COLOR GL_ZERO", "\t\trgbGen identity", "\t}"]
        lines.append("}")
        out.append("\n".join(lines))
    return "\n\n".join(out) + ("\n" if out else "")


# --- свет -----------------------------------------------------------------------------------------------------

def _hemisphere(n, k):
    """k направлений с косинусным весом вокруг нормалей n (N, 3) -> (N, k, 3)."""
    rng = np.random.default_rng(1999)
    u1, u2 = rng.random(k), rng.random(k)
    r, phi = np.sqrt(u1), 2 * np.pi * u2
    local = np.stack([r * np.cos(phi), r * np.sin(phi), np.sqrt(np.maximum(0, 1 - u1))], axis=1)   # (k, 3)
    a = np.where(np.abs(n[:, 2:3]) < 0.9, np.array([[0, 0, 1.0]]), np.array([[1.0, 0, 0]]))
    t = np.cross(n, a)
    t /= np.linalg.norm(t, axis=1, keepdims=True)
    b = np.cross(n, t)
    return local[None, :, 0:1] * t[:, None] + local[None, :, 1:2] * b[:, None] + local[None, :, 2:3] * n[:, None]


def light_points(p, n, lights, visible, reach):
    """Свет в точках p (N, 3) с нормалями n: (N, 3) в единицах «текстура как есть» (до x64)."""
    out = np.zeros((len(p), 3))
    if not len(p):
        return out
    start = p + n * 1.0
    for L in lights:
        col = np.asarray(L.color, np.float64)
        if L.kind == "ambient":
            out += col * L.value
            continue
        if L.kind == "sun":
            d = -np.asarray(L.direction, np.float64)
            d /= np.linalg.norm(d)
            add = np.maximum(n @ d, 0.0) * L.value
            sel = add > 1e-4
            if L.shadows and sel.any():
                ok = visible(start[sel], start[sel] + d * reach)
                add[np.flatnonzero(sel)[~ok]] = 0.0
            out += add[:, None] * col
            continue
        if L.kind == "sky":
            k = max(1, L.samples)
            dirs = _hemisphere(n, k)                                    # (N, k, 3)
            if L.shadows:
                s = np.repeat(start, k, axis=0)
                ok = visible(s, s + dirs.reshape(-1, 3) * reach).reshape(-1, k)
                frac = ok.mean(axis=1)
            else:
                frac = np.ones(len(p))
            out += (frac * L.value)[:, None] * col
            continue
        o = np.asarray(L.origin, np.float64)
        dvec = o - p
        dist = np.linalg.norm(dvec, axis=1)
        dirn = dvec / np.maximum(dist, 1e-6)[:, None]
        dist = np.maximum(dist, 16.0)                                   # q3map: «super hot spots»
        add = L.value / (dist * dist) * np.maximum((n * dirn).sum(1), 0.0)
        if L.kind == "spot":
            axis = np.asarray(L.direction, np.float64)
            axis /= np.linalg.norm(axis)
            by_n = -(dvec * axis).sum(1)                                # расстояние вдоль оси прожектора
            radius = math.tan(min(L.cone, math.radians(89.0))) * by_n
            off = np.linalg.norm(p - (o + axis * by_n[:, None]), axis=1)
            scale = np.clip((radius - off) / 32.0, 0.0, 1.0)
            add = np.where(by_n > 0, add * scale, 0.0)
        sel = add * OVERBRIGHT > 1.0                                    # q3map: add <= 1 не трассируется
        add = np.where(sel, add, 0.0)
        if L.shadows and sel.any():
            idx = np.flatnonzero(sel)
            ok = visible(start[idx], np.broadcast_to(o, (len(idx), 3)))
            add[idx[~ok]] = 0.0
        out += add[:, None] * col
    return out


def color_bytes(c):
    """ColorToBytes q3map: (N, 3) «текстура как есть» = 64 -> байты с нормализацией по максимуму."""
    v = np.asarray(c, np.float64) * OVERBRIGHT
    mx = v.max(axis=1, keepdims=True)
    v = np.where(mx > 255.0, v * (255.0 / np.maximum(mx, 1e-9)), v)
    return np.clip(v + 0.5, 0, 255).astype(np.uint8)


# --- поверхности ------------------------------------------------------------------------------------------------

class _Surface:
    __slots__ = ("kind", "shader", "verts", "indexes", "normal", "lm", "lm_rect", "lm_origin", "lm_vecs")


def _plane_basis(n):
    a = np.array([0.0, 0.0, 1.0]) if abs(n[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    u = np.cross(n, a)
    u /= np.linalg.norm(u)
    return u, np.cross(n, u)


def _weld(pos, uv, nrm):
    """Углы треугольников (T*3) -> уникальные вершины и индексы (сварка по округлённым позиции, UV, нормали)."""
    key = np.concatenate([np.round(pos * 64), np.round(uv * 4096), np.round(nrm * 256)], axis=1).astype(np.int64)
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    return first, inv.reshape(-1)


def _chunks(tri_idx, inv, max_verts, max_indexes):
    """Треугольники поверхности кусками: вершин <= max_verts, индексов <= max_indexes."""
    out, cur, used = [], [], set()
    for t in tri_idx:
        vs = set(inv[3 * t:3 * t + 3].tolist())
        if cur and (len(used | vs) > max_verts or 3 * (len(cur) + 1) > max_indexes):
            out.append(cur)
            cur, used = [], set()
        cur.append(t)
        used |= vs
    if cur:
        out.append(cur)
    return out


class _Packer:
    """Полки в страницах LIGHTMAP x LIGHTMAP."""

    def __init__(self):
        self.pages = []                 # [ (shelves: [y, h, x]) ]

    def place(self, w, h):
        for pi, shelves in enumerate(self.pages):
            for sh in shelves:
                if h <= sh[1] and sh[2] + w <= LIGHTMAP:
                    x = sh[2]
                    sh[2] += w
                    return pi, x, sh[0]
            y = (shelves[-1][0] + shelves[-1][1]) if shelves else 0
            if y + h <= LIGHTMAP:
                shelves.append([y, h, w])
                return pi, 0, y
        self.pages.append([[0, h, w]])
        return len(self.pages) - 1, 0, 0


def _inside(pts, tri2):
    """Точки pts (P, 2) внутри хотя бы одного треугольника tri2 (T, 3, 2): маска (P,)."""
    a, b, c = tri2[:, 0], tri2[:, 1], tri2[:, 2]
    v0, v1 = b - a, c - a
    den = v0[:, 0] * v1[:, 1] - v0[:, 1] * v1[:, 0]
    good = np.abs(den) > 1e-9
    a, v0, v1, den = a[good], v0[good], v1[good], den[good]
    q = pts[:, None, :] - a[None]
    s = (q[..., 0] * v1[None, :, 1] - q[..., 1] * v1[None, :, 0]) / den
    t = (v0[None, :, 0] * q[..., 1] - v0[None, :, 1] * q[..., 0]) / den
    eps = 1e-4
    return ((s >= -eps) & (t >= -eps) & (s + t <= 1 + eps)).any(axis=1)


def _dilate(val, mask):
    """Люксели вне граней — значение ближайшего соседа внутри (фильтрация лайтмапы на краях)."""
    h, w = mask.shape
    if mask.all() or not mask.any():
        return val
    val, mask = val.copy(), mask.copy()
    for _ in range(max(h, w)):
        if mask.all():
            break
        acc = np.zeros_like(val)
        cnt = np.zeros((h, w))
        for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)):
            sv = np.zeros_like(val)
            sm = np.zeros((h, w), bool)
            ys, yd = (slice(0, h - dy), slice(dy, h)) if dy >= 0 else (slice(-dy, h), slice(0, h + dy))
            xs, xd = (slice(0, w - dx), slice(dx, w)) if dx >= 0 else (slice(-dx, w), slice(0, w + dx))
            sv[yd, xd] = val[ys, xs]
            sm[yd, xd] = mask[ys, xs]
            acc += sv * sm[..., None]
            cnt += sm
        grow = (~mask) & (cnt > 0)
        val[grow] = acc[grow] / cnt[grow][:, None]
        mask |= grow
    return val


class Build:
    def __init__(self):
        self.data = b""
        self.textures = {}              # путь в каталоге игры -> байты (textures/idb/*.tga)
        self.shader = ""                # scripts/idb_scene.shader
        self.stats = {}


def build(tris, uvs, nrms, mats, objs, materials, lights=(), visible=None, sample=SAMPLE, version=46, log=None):
    """Карта из треугольников: tris (T, 3, 3) в единицах игры, uvs (T, 3, 2) (Blender: v вверх), nrms (T, 3, 3) —
    нормали вершин, mats (T,) — номер материала, objs (T,) — номер объекта (поверхности не смешивают объекты).
    visible(starts, ends) -> (N,) bool: луч без препятствий (тени); None — без теней."""
    import time
    t0 = time.perf_counter()
    say = log or (lambda m: None)
    tris = np.asarray(tris, np.float64).reshape(-1, 3, 3)
    uvs = np.asarray(uvs, np.float64).reshape(-1, 3, 2)
    nrms = np.asarray(nrms, np.float64).reshape(-1, 3, 3)
    mats = np.asarray(mats, np.int64).reshape(-1)
    objs = np.asarray(objs, np.int64).reshape(-1)
    if visible is None:
        visible = lambda s, e: np.ones(len(s), bool)        # noqa: E731
    if not len(tris):
        raise BspError("the scene has no geometry")

    # двусторонние материалы — шейдер cull none (скрипт), треугольники не удваиваются
    fn = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    area2 = np.linalg.norm(fn, axis=1)
    keep = area2 > 1e-6
    tris, uvs, nrms, mats, objs, fn, area2 = tris[keep], uvs[keep], nrms[keep], mats[keep], objs[keep], fn[keep], area2[keep]
    fn = fn / area2[:, None]
    nl = np.linalg.norm(nrms, axis=2, keepdims=True)
    nrms = np.where(nl > 1e-6, nrms / np.maximum(nl, 1e-9), fn[:, None, :])
    smooth = ((nrms * fn[:, None, :]).sum(2) < SMOOTH_COS).any(axis=1)
    lo, hi = tris.reshape(-1, 3).min(0), tris.reshape(-1, 3).max(0)
    reach = float(np.linalg.norm(hi - lo)) * 2.0 + 1024.0

    surfaces = []
    packer = _Packer()
    luxels = []                         # (page, x, y, rgb (h, w, 3))
    n_planar = n_soup = 0

    # --- плоские: группы (объект, материал, плоскость)
    flat = np.flatnonzero(~smooth)
    if len(flat):
        n = fn[flat]
        d = (n * tris[flat, 0]).sum(1)
        key = np.concatenate([objs[flat, None], mats[flat, None], np.round(n * 500), np.round(d * 4)[:, None]],
                             axis=1).astype(np.int64)
        _, ginv = np.unique(key, axis=0, return_inverse=True)
        order = np.argsort(ginv.reshape(-1), kind="stable")
        bounds = np.flatnonzero(np.diff(ginv.reshape(-1)[order])) + 1
        for grp in np.split(flat[order], bounds):
            normal = fn[grp].mean(0)
            normal /= np.linalg.norm(normal)
            pos = tris[grp].reshape(-1, 3)
            first, inv = _weld(pos, uvs[grp].reshape(-1, 2), np.broadcast_to(normal, pos.shape))
            for chunk in _chunks(range(len(grp)), inv, MAX_FACE_POINTS, 3 * 4096):
                tri_ids = grp[chunk]
                surfaces.append(_planar(tris[tri_ids], uvs[tri_ids], normal, int(mats[tri_ids[0]]), sample, packer,
                                        luxels))
                n_planar += 1
    # --- гладкие: суп треугольников со светом в вершинах (misc_model q3map)
    soft = np.flatnonzero(smooth)
    if len(soft):
        key = objs[soft] * (len(materials) + 1) + mats[soft]
        for k in np.unique(key):
            grp = soft[key == k]
            pos = tris[grp].reshape(-1, 3)
            first, inv = _weld(pos, uvs[grp].reshape(-1, 2), nrms[grp].reshape(-1, 3))
            for chunk in _chunks(range(len(grp)), inv, MAX_SOUP_VERTS, MAX_SOUP_INDEXES):
                tri_ids = grp[chunk]
                surfaces.append(_soup(tris[tri_ids], uvs[tri_ids], nrms[tri_ids], int(mats[tri_ids[0]])))
                n_soup += 1
    if len(surfaces) > MAX_DRAWSURFS:
        raise BspError("too many surfaces: %d (Quake III draws at most %d a frame)" % (len(surfaces), MAX_DRAWSURFS))
    say("q3 bsp: %d triangles -> %d lightmapped faces, %d vertex-lit soups (%.1f s)" % (
        len(tris), n_planar, n_soup, time.perf_counter() - t0))

    # --- свет: люксели лайтмап и вершины супов
    t1 = time.perf_counter()
    n_lux = 0
    for s in surfaces:
        if s.kind == 1:
            n_lux += _light_chart(s, lights, visible, reach)
        else:
            pv = s.verts["xyz"]
            s.verts["color"][:, :3] = color_bytes(light_points(pv, s.verts["normal"], lights, visible, reach))
    say("q3 bsp: light %d luxels, %d vertices (%.1f s)" % (n_lux, sum(len(s.verts) for s in surfaces if s.kind == 3),
                                                           time.perf_counter() - t1))
    pages = np.zeros((max(1, len(packer.pages)), LIGHTMAP, LIGHTMAP, 3), np.uint8)
    for s in surfaces:
        if s.kind == 1:
            pi, x, y, w, h = s.lm_rect
            pages[pi, y:y + h, x:x + w] = s.lm

    b = Build()
    b.data = _write(surfaces, materials, pages, lo, hi, version)
    for m in materials:
        rgb, alpha = texture_image(m)
        b.textures["textures/idb/%s.tga" % m.name] = tga(rgb, alpha)
    b.shader = shader_script(materials)
    b.stats = {"triangles": int(len(tris)), "surfaces": len(surfaces), "planar": n_planar, "soups": n_soup,
               "lightmaps": int(len(packer.pages)), "luxels": int(n_lux),
               "vertices": int(sum(len(s.verts) for s in surfaces)), "seconds": round(time.perf_counter() - t0, 2)}
    return b


VERT = np.dtype([("xyz", "<f4", 3), ("st", "<f4", 2), ("lm", "<f4", 2), ("normal", "<f4", 3), ("color", "u1", 4)])


def _planar(tri, uv, normal, mat, sample, packer, luxels):
    s = _Surface()
    s.kind = 1
    s.shader = mat
    u, v = _plane_basis(normal)
    pos = tri.reshape(-1, 3)
    first, inv = _weld(pos, uv.reshape(-1, 2), np.broadcast_to(normal, pos.shape))
    pts = pos[first]
    su, sv = pts @ u, pts @ v
    smin, tmin = su.min(), sv.min()
    ext = max(su.max() - smin, sv.max() - tmin)
    ss = max(sample, ext / (LIGHTMAP - 3))                  # грань больше страницы — крупнее люксель
    w = int(math.floor((su.max() - smin) / ss)) + 2
    h = int(math.floor((sv.max() - tmin) / ss)) + 2
    page, x, y = packer.place(w, h)
    vt = np.zeros(len(first), VERT)
    vt["xyz"] = pts
    st = uv.reshape(-1, 2)[first]
    vt["st"][:, 0] = st[:, 0]
    vt["st"][:, 1] = 1.0 - st[:, 1]
    vt["lm"][:, 0] = (x + (su - smin) / ss + 0.5) / LIGHTMAP
    vt["lm"][:, 1] = (y + (sv - tmin) / ss + 0.5) / LIGHTMAP
    vt["normal"] = normal
    vt["color"] = 255
    s.verts = vt
    s.indexes = _cw(inv)
    s.normal = normal
    s.lm_rect = (page, x, y, w, h)
    d = float(normal @ pts[0])
    s.lm_origin = (smin * u + tmin * v + d * normal, ss, u, v)
    s.lm_vecs = (u / ss, v / ss, normal)
    s.lm = None
    return s


def _light_chart(s, lights, visible, reach):
    """Лайтмапа плоской поверхности: люксели в центрах клеток, внутри треугольников (или в четверти клетки от
    них); остальные — от соседей."""
    page, x, y, w, h = s.lm_rect
    origin, ss, u, v = s.lm_origin
    n = s.normal
    pts = s.verts["xyz"].astype(np.float64)
    st = np.stack([(pts - origin) @ u, (pts - origin) @ v], axis=1) / ss          # в люкселях
    tri2 = st[s.indexes.reshape(-1, 3)]
    jj, ii = np.mgrid[0:h, 0:w]
    best = np.full((h, w, 2), np.nan)
    mask = np.zeros((h, w), bool)
    for ox, oy in ((0, 0), (-0.25, -0.25), (0.25, -0.25), (-0.25, 0.25), (0.25, 0.25)):
        p = np.stack([ii.ravel() + ox, jj.ravel() + oy], axis=1)
        inside = _inside(p, tri2).reshape(h, w) & ~mask
        best[inside] = p.reshape(h, w, 2)[inside]
        mask |= inside
    val = np.zeros((h, w, 3))
    if mask.any():
        q = best[mask]
        world = origin + q[:, 0:1] * ss * u + q[:, 1:2] * ss * v
        val[mask] = light_points(world, np.broadcast_to(n, world.shape).copy(), lights, visible, reach)
    val = _dilate(val, mask)
    s.lm = color_bytes(val.reshape(-1, 3)).reshape(h, w, 3)
    return int(mask.sum())


def _cw(inv):
    """Индексы треугольников по часовой стрелке: лицевая сторона у Quake III — CW (GL_Cull: CT_FRONT_SIDED отсекает
    GL_FRONT при glFrontFace по умолчанию), у Blender — против часовой."""
    return np.ascontiguousarray(inv.reshape(-1, 3)[:, [0, 2, 1]].reshape(-1), np.int32)


def _soup(tri, uv, nrm, mat):
    s = _Surface()
    s.kind = 3
    s.shader = mat
    pos = tri.reshape(-1, 3)
    first, inv = _weld(pos, uv.reshape(-1, 2), nrm.reshape(-1, 3))
    vt = np.zeros(len(first), VERT)
    vt["xyz"] = pos[first]
    st = uv.reshape(-1, 2)[first]
    vt["st"][:, 0] = st[:, 0]
    vt["st"][:, 1] = 1.0 - st[:, 1]
    vt["normal"] = nrm.reshape(-1, 3)[first]
    vt["color"] = 255
    s.verts = vt
    s.indexes = _cw(inv)
    s.lm_rect = None
    return s


def _write(surfaces, materials, pages, lo, hi, version):
    lumps = [b""] * LUMPS
    lumps[0] = b'{\n"classname" "worldspawn"\n"message" "Blender scene (idTech museum)"\n}\n\0'
    lumps[1] = b"".join(struct.pack("<64sii", shader_name(m).encode("latin-1")[:63], 0, CONTENTS_SOLID)
                        for m in materials)
    lumps[2] = struct.pack("<4f", 0, 0, 1, 0)
    lumps[3] = b""                                           # узлов нет: мир — один лист
    mn = np.floor(lo).astype(int) - 1
    mx = np.ceil(hi).astype(int) + 1
    lumps[4] = struct.pack("<ii3i3iiiii", -1, 0, *mn, *mx, 0, len(surfaces), 0, 0)
    lumps[5] = struct.pack("<%di" % len(surfaces), *range(len(surfaces)))
    lumps[7] = struct.pack("<3f3fiiii", *lo, *hi, 0, len(surfaces), 0, 0)
    verts, idx, sb = [], [], []
    nv = ni = 0
    for s in surfaces:
        if s.kind == 1:
            page, x, y, w, h = s.lm_rect
            org = s.lm_origin[0]
            vec = s.lm_vecs
            sb.append(struct.pack("<12i3f9f2i", s.shader, -1, 1, nv, len(s.verts), ni, len(s.indexes), page, x, y, w, h,
                                  *org, *vec[0], *vec[1], *vec[2], 0, 0))
        else:
            vlo, vhi = s.verts["xyz"].min(0), s.verts["xyz"].max(0)
            # LIGHTMAP_BY_VERTEX (-3), как пишет q3map: ET берёт номер из карты (Q3 и RTCW ставят его сами), а -1
            # (LIGHTMAP_NONE) у ET — свет по сетке света, которой в карте нет: меш чёрный
            sb.append(struct.pack("<12i3f9f2i", s.shader, -1, 3, nv, len(s.verts), ni, len(s.indexes), LIGHTMAP_BY_VERTEX, 0, 0, 0, 0,
                                  0, 0, 0, *vlo, *vhi, 0, 0, 0, 0, 0))
        verts.append(s.verts.tobytes())
        idx.append(s.indexes.astype("<i4").tobytes())
        nv += len(s.verts)
        ni += len(s.indexes)
    lumps[10] = b"".join(verts)
    lumps[11] = b"".join(idx)
    lumps[13] = b"".join(sb)
    lumps[14] = pages.tobytes()
    out = bytearray(IDENT + struct.pack("<i", version) + b"\0" * (8 * LUMPS))
    for i, data in enumerate(lumps):
        while len(out) % 4:
            out.append(0)
        struct.pack_into("<ii", out, 8 + 8 * i, len(out), len(data))
        out += data
    return bytes(out)


def check(data):
    """Читает BSP так же, как R_LoadWorldMap, и проверяет то, на чём рендер остановится ошибкой. Статистика."""
    if data[:4] != IDENT:
        raise BspError("not an IBSP file")
    version = struct.unpack_from("<i", data, 4)[0]
    lump = [struct.unpack_from("<ii", data, 8 + 8 * i) for i in range(LUMPS)]
    if any(o + n > len(data) or o < 0 for o, n in lump):
        raise BspError("lump outside the file")
    for i, size in ((1, 72), (2, 16), (3, 36), (4, 48), (5, 4), (7, 40), (10, 44), (11, 4), (13, 104)):
        if lump[i][1] % size:
            raise BspError("funny lump size %d" % i)
    nshaders = lump[1][1] // 72
    nverts = lump[10][1] // 44
    nidx = lump[11][1] // 4
    nsurf = lump[13][1] // 104
    npages = lump[14][1] // (LIGHTMAP * LIGHTMAP * 3)
    idx = np.frombuffer(data, "<i4", nidx, lump[11][0])
    for i in range(nsurf):
        v = struct.unpack_from("<12i", data, lump[13][0] + 104 * i)
        shader, fog, kind, fv, nvs, fi, nis, lm = v[:8]
        if not (0 <= shader < nshaders) or fv + nvs > nverts or fi + nis > nidx or nis % 3:
            raise BspError("surface %d: bad references" % i)
        if kind == 1 and (nvs > MAX_FACE_POINTS or not (0 <= lm < npages)):
            raise BspError("surface %d: %d points (at most %d), lightmap %d" % (i, nvs, MAX_FACE_POINTS, lm))
        if kind == 3 and (nvs > MAX_SOUP_VERTS or nis > MAX_SOUP_INDEXES):
            raise BspError("surface %d: %d vertices, %d indexes" % (i, nvs, nis))
        if nis and (idx[fi:fi + nis].min() < 0 or idx[fi:fi + nis].max() >= nvs):
            raise BspError("surface %d: index out of range" % i)
    return {"version": version, "shaders": nshaders, "surfaces": nsurf, "vertices": nverts, "indexes": nidx,
            "lightmaps": npages}

/*
 * idb_qbsp: the Quake map (BSP2) of a Blender scene, for the Quake exhibit of the idTech museum.
 *
 * The same steps as addon/idtech_bridge/quake_bsp.py (which stays the reference and builds small maps), for scenes
 * of millions of triangles: texture projections from the UVs, planes, a BSP tree with the faces on the nodes,
 * faces cut to the texture extents of the renderer, empty leafs without visibility, lightmaps with the formula of
 * light.exe (Quake-Tools) and shadow rays through a BVH, on all cores. The textures lump comes ready from the add-on
 * (palette quantisation in numpy).
 *
 *   idb_qbsp <input.idbq> <output.bsp>
 *
 * Input (little endian):
 *   "IDBQ" int version(1) int ntris int nmats int nlights
 *   float density float ambient float player_start[3] int flags
 *   nmats  x { int w, h }                       (0, 0: projection along the nearest axis, 1/density texel per unit)
 *   float pos[ntris][3][3]  float uv[ntris][3][2]  int mat[ntris]  byte two[ntris] (padded to 4)
 *   nlights x { int kind (0 point, 1 spot, 2 sun) float origin[3] float light float dir[3] float cone float value
 *               int shadows }
 *   int texlump_size  byte texlump[texlump_size]
 * Output: BSP2 (QuakeSpasm layout, patch 0003 of hosts/quake). Progress and the final "stats {...}" go to stdout.
 *
 * C99, no dependencies; Windows (MSVC) and POSIX threads.
 */
#define _CRT_SECURE_NO_WARNINGS
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <stdint.h>
#include <time.h>

#ifdef _WIN32
#include <windows.h>
#else
#include <pthread.h>
#include <unistd.h>
#endif

#define ON_EPSILON		0.05
#define SUBDIVIDE		224.0
#define EXTENTS_MAX		240
#define SCALECOS		0.5
#define RANGESCALE		0.5
#define CONTENTS_EMPTY	-1
#define CONTENTS_SOLID	-2
#define MAX_TEXELS		8.0		/* texels per unit on a face at most */

typedef struct { double x, y, z; } vec3;

static vec3 v3 (double x, double y, double z) { vec3 r = { x, y, z }; return r; }
static vec3 vadd (vec3 a, vec3 b) { return v3 (a.x + b.x, a.y + b.y, a.z + b.z); }
static vec3 vsub (vec3 a, vec3 b) { return v3 (a.x - b.x, a.y - b.y, a.z - b.z); }
static vec3 vmul (vec3 a, double s) { return v3 (a.x * s, a.y * s, a.z * s); }
static double vdot (vec3 a, vec3 b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
static vec3 vcross (vec3 a, vec3 b) { return v3 (a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x); }
static double vlen (vec3 a) { return sqrt (vdot (a, a)); }
static double vcomp (vec3 a, int i) { return i == 0 ? a.x : i == 1 ? a.y : a.z; }

static double now_s (void)
{
#ifdef _WIN32
	LARGE_INTEGER f, c;
	QueryPerformanceFrequency (&f);
	QueryPerformanceCounter (&c);
	return (double)c.QuadPart / (double)f.QuadPart;
#else
	struct timespec t;
	clock_gettime (CLOCK_MONOTONIC, &t);
	return t.tv_sec + t.tv_nsec * 1e-9;
#endif
}

#include <stdarg.h>

/* one line to stdout, flushed: the add-on shows the progress (MSVC has no line buffering) */
static void msg (const char *fmt, ...)
{
	va_list a;
	va_start (a, fmt);
	vprintf (fmt, a);
	va_end (a);
	fflush (stdout);
}

static void fail (const char *msg)
{
	printf ("error %s\n", msg);
	fflush (stdout);
	exit (1);
}

static void *xmalloc (size_t n)
{
	void *p = malloc (n ? n : 1);
	if (!p)
		fail ("out of memory");
	return p;
}

static void *xrealloc (void *p, size_t n)
{
	p = realloc (p, n ? n : 1);
	if (!p)
		fail ("out of memory");
	return p;
}

#define GROW(arr, cnt, cap, type) do { if ((cnt) >= (cap)) { (cap) = (cap) ? (cap) * 2 : 1024; \
	(arr) = (type *)xrealloc ((arr), sizeof (type) * (size_t)(cap)); } } while (0)

/* ---------------------------------------------------------------------------------------------------------------- */
/* threads */

typedef void (*job_fn) (void *ctx, long long begin, long long end);

typedef struct
{
	job_fn		fn;
	void		*ctx;
	long long	begin, end;
} job_part;

#ifdef _WIN32
static DWORD WINAPI job_thread (LPVOID p)
{
	job_part *j = (job_part *)p;
	j->fn (j->ctx, j->begin, j->end);
	return 0;
}
static int ncpu (void)
{
	SYSTEM_INFO si;
	GetSystemInfo (&si);
	return si.dwNumberOfProcessors > 0 ? (int)si.dwNumberOfProcessors : 1;
}
#else
static void *job_thread (void *p)
{
	job_part *j = (job_part *)p;
	j->fn (j->ctx, j->begin, j->end);
	return NULL;
}
static int ncpu (void)
{
	long n = sysconf (_SC_NPROCESSORS_ONLN);
	return n > 0 ? (int)n : 1;
}
#endif

/* runs fn over [0, n) in chunks on all cores */
static void parallel (job_fn fn, void *ctx, long long n)
{
	int			i, t = ncpu ();
	job_part	parts[256];
	long long	chunk;

	if (t > 64)
		t = 64;
	if (n < 4096 || t == 1)
	{
		fn (ctx, 0, n);
		return;
	}
	/* more parts than threads: uneven work balances */
	{
		int		np = t * 4;
		long long done = 0;
		chunk = (n + np - 1) / np;
		while (done < n)
		{
			int k = 0;
#ifdef _WIN32
			HANDLE h[64];
#else
			pthread_t h[64];
#endif
			for (i = 0; i < t && done < n; i++, done += chunk)
			{
				parts[i].fn = fn;
				parts[i].ctx = ctx;
				parts[i].begin = done;
				parts[i].end = done + chunk < n ? done + chunk : n;
#ifdef _WIN32
				h[i] = CreateThread (NULL, 0, job_thread, &parts[i], 0, NULL);
#else
				pthread_create (&h[i], NULL, job_thread, &parts[i]);
#endif
				k++;
			}
			for (i = 0; i < k; i++)
			{
#ifdef _WIN32
				WaitForSingleObject (h[i], INFINITE);
				CloseHandle (h[i]);
#else
				pthread_join (h[i], NULL);
#endif
			}
		}
	}
}

/* ---------------------------------------------------------------------------------------------------------------- */
/* input */

typedef struct { int w, h; } material_t;
typedef struct { int kind; vec3 origin; double light; vec3 dir; double cone, value; int shadows; } light_t;

static int			ntris, nmats, nlights, in_flags;
static int			bmodel;				/* flags & 2: the scene as brush model 1 (default of the add-on) */
static float		model_lo[3], model_hi[3];
static float		density, ambient, player_start[3];
static material_t	*mats;
static float		*tri_pos, *tri_uv;
static int			*tri_mat;
static unsigned char *tri_two;
static light_t		*lights;
static unsigned char *texlump;
static int			texlump_size;

static void read_input (const char *path)
{
	FILE	*f = fopen (path, "rb");
	char	magic[4];
	int		version, i, pad;

	if (!f)
		fail ("cannot open the input");
#define RD(p, n) do { if (fread ((p), 1, (n), f) != (size_t)(n)) fail ("short input"); } while (0)
	RD (magic, 4);
	if (memcmp (magic, "IDBQ", 4))
		fail ("not an IDBQ file");
	RD (&version, 4);
	if (version != 1)
		fail ("IDBQ version");
	RD (&ntris, 4); RD (&nmats, 4); RD (&nlights, 4);
	RD (&density, 4); RD (&ambient, 4); RD (player_start, 12); RD (&in_flags, 4);
	mats = (material_t *)xmalloc (sizeof (material_t) * (nmats + 1));
	RD (mats, 8 * (size_t)nmats);
	tri_pos = (float *)xmalloc ((size_t)ntris * 36);
	tri_uv = (float *)xmalloc ((size_t)ntris * 24);
	tri_mat = (int *)xmalloc ((size_t)ntris * 4);
	tri_two = (unsigned char *)xmalloc ((size_t)ntris + 4);
	RD (tri_pos, (size_t)ntris * 36);
	RD (tri_uv, (size_t)ntris * 24);
	RD (tri_mat, (size_t)ntris * 4);
	RD (tri_two, (size_t)ntris);
	pad = (4 - (ntris & 3)) & 3;
	if (pad)
	{
		char tmp[4];
		RD (tmp, pad);
	}
	lights = (light_t *)xmalloc (sizeof (light_t) * (nlights + 1));
	for (i = 0; i < nlights; i++)
	{
		int		k, s;
		float	o[3], l, d[3], c, v;
		RD (&k, 4); RD (o, 12); RD (&l, 4); RD (d, 12); RD (&c, 4); RD (&v, 4); RD (&s, 4);
		lights[i].kind = k;
		lights[i].origin = v3 (o[0], o[1], o[2]);
		lights[i].light = l;
		lights[i].dir = v3 (d[0], d[1], d[2]);
		lights[i].cone = c;
		lights[i].value = v;
		lights[i].shadows = s;
	}
	RD (&texlump_size, 4);
	texlump = (unsigned char *)xmalloc (texlump_size);
	RD (texlump, texlump_size);
#undef RD
	fclose (f);
}

/* ---------------------------------------------------------------------------------------------------------------- */
/* hash map: 64-bit keys -> int */

typedef struct { uint64_t *keys; int *vals; size_t cap, count; } hmap;

static uint64_t mix64 (uint64_t x)
{
	x ^= x >> 33; x *= 0xff51afd7ed558ccdULL; x ^= x >> 33; x *= 0xc4ceb9fe1a85ec53ULL; x ^= x >> 33;
	return x;
}

static void hmap_init (hmap *m, size_t cap)
{
	size_t c = 1024;
	while (c < cap * 2)
		c <<= 1;
	m->cap = c;
	m->count = 0;
	m->keys = (uint64_t *)xmalloc (c * 8);
	m->vals = (int *)xmalloc (c * 4);
	memset (m->vals, 0xff, c * 4);
}

static void hmap_free (hmap *m) { free (m->keys); free (m->vals); }

/* returns the value for key, inserting val if absent */
static int hmap_get (hmap *m, uint64_t key, int val)
{
	size_t i;
	if (m->count * 2 >= m->cap)
	{
		hmap n;
		size_t j;
		hmap_init (&n, m->cap);
		for (j = 0; j < m->cap; j++)
			if (m->vals[j] >= 0)
				hmap_get (&n, m->keys[j], m->vals[j]);
		hmap_free (m);
		*m = n;
	}
	i = mix64 (key) & (m->cap - 1);
	while (m->vals[i] >= 0)
	{
		if (m->keys[i] == key)
			return m->vals[i];
		i = (i + 1) & (m->cap - 1);
	}
	m->keys[i] = key;
	m->vals[i] = val;
	m->count++;
	return val;
}

static uint64_t hash_ints (const long long *v, int n)
{
	uint64_t h = 1469598103934665603ULL;
	int i;
	for (i = 0; i < n; i++)
		h = mix64 (h ^ (uint64_t)v[i]) + 0x9e3779b97f4a7c15ULL;
	return h;
}

/* ---------------------------------------------------------------------------------------------------------------- */
/* texinfo, planes */

typedef struct { vec3 S, T; double s0, t0; int miptex; } texinfo_t;
typedef struct { vec3 n; double d; int type; } plane_t;

static texinfo_t	*texinfos;
static int			ntexinfo, captexinfo;
static hmap			texmap;
static plane_t		*planes;
static int			nplanes, capplanes;
static hmap			planemap;

static const double baseaxis[6][3][3] = {
	{{0,0,1},{1,0,0},{0,-1,0}}, {{0,0,-1},{1,0,0},{0,-1,0}},
	{{1,0,0},{0,1,0},{0,0,-1}}, {{-1,0,0},{0,1,0},{0,0,-1}},
	{{0,1,0},{1,0,0},{0,0,-1}}, {{0,-1,0},{1,0,0},{0,0,-1}}};

static void axial_vecs (vec3 n, double scale, vec3 *S, vec3 *T)
{
	int		i, best = 0;
	double	bd = -1e9;
	for (i = 0; i < 6; i++)
	{
		double d = n.x * baseaxis[i][0][0] + n.y * baseaxis[i][0][1] + n.z * baseaxis[i][0][2];
		if (d > bd) { bd = d; best = i; }
	}
	*S = vmul (v3 (baseaxis[best][1][0], baseaxis[best][1][1], baseaxis[best][1][2]), 1.0 / scale);
	*T = vmul (v3 (baseaxis[best][2][0], baseaxis[best][2][1], baseaxis[best][2][2]), 1.0 / scale);
}

/* solve the 3x3 system with rows a, b, c: x such that a.x = r0, b.x = r1, c.x = r2 */
static int solve3 (vec3 a, vec3 b, vec3 c, double r0, double r1, double r2, vec3 *x)
{
	vec3	bc = vcross (b, c), ca = vcross (c, a), ab = vcross (a, b);
	double	det = vdot (a, bc);
	if (fabs (det) < 1e-12)
		return 0;
	*x = vmul (vadd (vadd (vmul (bc, r0), vmul (ca, r1)), vmul (ab, r2)), 1.0 / det);
	return 1;
}

static int add_texinfo (vec3 S, vec3 T, double s0, double t0, int mi, int w, int h, vec3 center)
{
	long long	k[9];
	int			idx;
	if (w > 0)
	{
		/* CalcSurfaceExtents starts with mins 999999 and maxs -99999: shift by whole repeats to zero at the centre */
		s0 -= floor ((vdot (S, center) + s0) / w) * w;
		t0 -= floor ((vdot (T, center) + t0) / h) * h;
	}
	k[0] = mi;
	k[1] = llround (S.x * 1e4); k[2] = llround (S.y * 1e4); k[3] = llround (S.z * 1e4);
	k[4] = llround (T.x * 1e4); k[5] = llround (T.y * 1e4); k[6] = llround (T.z * 1e4);
	k[7] = llround (s0 * 100); k[8] = llround (t0 * 100);
	idx = hmap_get (&texmap, hash_ints (k, 9), ntexinfo);
	if (idx == ntexinfo)
	{
		GROW (texinfos, ntexinfo, captexinfo, texinfo_t);
		texinfos[ntexinfo].S = S;
		texinfos[ntexinfo].T = T;
		texinfos[ntexinfo].s0 = s0;
		texinfos[ntexinfo].t0 = t0;
		texinfos[ntexinfo].miptex = mi;
		ntexinfo++;
	}
	return idx;
}

/* canonical plane (axial: exactly +axis; else the largest component positive), merged at 0.02 / 1 unit */
static int find_plane (vec3 n, double d, int *side)
{
	double	a[3] = { fabs (n.x), fabs (n.y), fabs (n.z) };
	int		i = a[0] >= a[1] && a[0] >= a[2] ? 0 : a[1] >= a[2] ? 1 : 2, type;
	long long k[4];
	int		idx;

	*side = vcomp (n, i) < 0;
	if (*side)
	{
		n = vmul (n, -1);
		d = -d;
	}
	if (a[i] > 1.0 - 1e-6)
	{
		n = v3 (i == 0, i == 1, i == 2);
		type = i;
	}
	else
		type = 3 + i;
	k[0] = llround (n.x / 0.02); k[1] = llround (n.y / 0.02); k[2] = llround (n.z / 0.02); k[3] = llround (d);
	idx = hmap_get (&planemap, hash_ints (k, 4), nplanes);
	if (idx == nplanes)
	{
		GROW (planes, nplanes, capplanes, plane_t);
		planes[nplanes].n = n;
		planes[nplanes].d = d;
		planes[nplanes].type = type;
		nplanes++;
	}
	return idx;
}

/* ---------------------------------------------------------------------------------------------------------------- */
/* polygons */

typedef struct { int first, n, plane, side, tex; } poly_t;

static vec3		*pverts;
static long long npverts, cappverts;
static poly_t	*polys;
static int		npolys, cappolys;

static int new_poly (const vec3 *v, int n, int plane, int side, int tex)
{
	int i;
	while (npverts + n >= cappverts)
	{
		cappverts = cappverts ? cappverts * 2 : 1 << 20;
		pverts = (vec3 *)xrealloc (pverts, sizeof (vec3) * (size_t)cappverts);
	}
	for (i = 0; i < n; i++)
		pverts[npverts + i] = v[i];
	GROW (polys, npolys, cappolys, poly_t);
	polys[npolys].first = (int)(npverts >> 0);
	polys[npolys].n = n;
	polys[npolys].plane = plane;
	polys[npolys].side = side;
	polys[npolys].tex = tex;
	npverts += n;
	return npolys++;
}

/* polygons keep vertex offsets as long long through first + (high bits): pverts can exceed 2^31 entries only with
   absurd inputs; the offset of a polygon is stored in first (int) and checked here */
static vec3 *poly_v (const poly_t *p) { return pverts + (unsigned int)p->first; }

#define MAXPV 64

/* split a convex polygon by the plane n.x = d: front / back counts (0: no part) */
static void split_poly (const vec3 *v, int n, vec3 pn, double pd, double eps, vec3 *fv, int *fn, vec3 *bv, int *bn)
{
	double	dist[MAXPV + 1];
	int		side[MAXPV + 1], i, anyf = 0, anyb = 0;

	*fn = *bn = 0;
	for (i = 0; i < n; i++)
	{
		dist[i] = vdot (v[i], pn) - pd;
		side[i] = dist[i] > eps ? 1 : dist[i] < -eps ? -1 : 0;
		anyf |= side[i] > 0;
		anyb |= side[i] < 0;
	}
	if (!anyb)
	{
		memcpy (fv, v, sizeof (vec3) * n);
		*fn = n;
		return;
	}
	if (!anyf)
	{
		memcpy (bv, v, sizeof (vec3) * n);
		*bn = n;
		return;
	}
	for (i = 0; i < n; i++)
	{
		int j = (i + 1) % n;
		if (side[i] >= 0 && *fn < MAXPV) fv[(*fn)++] = v[i];
		if (side[i] <= 0 && *bn < MAXPV) bv[(*bn)++] = v[i];
		if (side[i] == 0 || side[j] == 0 || side[i] == side[j])
			continue;
		{
			double	t = dist[i] / (dist[i] - dist[j]);
			vec3	m = vadd (v[i], vmul (vsub (v[j], v[i]), t));
			if (*fn < MAXPV) fv[(*fn)++] = m;
			if (*bn < MAXPV) bv[(*bn)++] = m;
		}
	}
	if (*fn < 3) *fn = 0;
	if (*bn < 3) *bn = 0;
}

/* ---------------------------------------------------------------------------------------------------------------- */
/* tree */

typedef struct { int plane, child[2]; int *on, non; } node_t;	/* child: >= 0 node, < 0 -(leaf + 1) */

static node_t	*nodes;
static int		nnodes, capnodes;
static int		nleafs = 1;		/* leaf 0: the solid leaf */

typedef struct { int *list, n, parent, which; } work_t;

static unsigned int rng_state = 12345;
static unsigned int rnd (void) { rng_state = rng_state * 1664525u + 1013904223u; return rng_state >> 8; }

/* min / max of the plane distance of a polygon */
static void poly_range (const poly_t *p, vec3 n, double d, double *mn, double *mx)
{
	const vec3	*v = poly_v (p);
	int			i;
	*mn = 1e30; *mx = -1e30;
	for (i = 0; i < p->n; i++)
	{
		double t = vdot (v[i], n) - d;
		if (t < *mn) *mn = t;
		if (t > *mx) *mx = t;
	}
}

/* large lists: an axial plane through the gaps of the scene (kd split, like the block grid of q3map), so the splits of
   one part do not run through the others: picked by sampled straddles and balance; a plane without faces on it is a
   valid node. Returns -1 if no axial plane separates the sample. */
#define KD_LIMIT	1024
static int choose_axial (const int *list, int n)
{
	int		sample = n < 4096 ? n : 4096, i, b, axis, best_axis = -1;
	double	best_pos = 0, best_score = 1e300;
	static double	cmin[4096][3], cmax[4096][3];

	for (i = 0; i < sample; i++)
	{
		const poly_t	*p = &polys[list[n == sample ? i : rnd () % n]];
		const vec3		*v = poly_v (p);
		int				k;
		cmin[i][0] = cmin[i][1] = cmin[i][2] = 1e30;
		cmax[i][0] = cmax[i][1] = cmax[i][2] = -1e30;
		for (k = 0; k < p->n; k++)
		{
			double c[3] = { v[k].x, v[k].y, v[k].z };
			int a;
			for (a = 0; a < 3; a++)
			{
				if (c[a] < cmin[i][a]) cmin[i][a] = c[a];
				if (c[a] > cmax[i][a]) cmax[i][a] = c[a];
			}
		}
	}
	for (axis = 0; axis < 3; axis++)
	{
		double lo = 1e30, hi = -1e30;
		for (i = 0; i < sample; i++)
		{
			double c = (cmin[i][axis] + cmax[i][axis]) * 0.5;
			if (c < lo) lo = c;
			if (c > hi) hi = c;
		}
		if (hi - lo < 1)
			continue;
		for (b = 1; b < 32; b++)
		{
			double	pos = floor (lo + (hi - lo) * b / 32.0 + 0.5);
			int		l = 0, r = 0, st = 0;
			double	score;
			for (i = 0; i < sample; i++)
			{
				if (cmax[i][axis] <= pos + ON_EPSILON) l++;
				else if (cmin[i][axis] >= pos - ON_EPSILON) r++;
				else st++;
			}
			/* both sides must get a real share and few polygons may straddle, or the split makes no progress */
			if (l < sample / 8 || r < sample / 8 || st > sample / 4)
				continue;
			score = 8.0 * st + fabs ((double)l - r);
			if (score < best_score)
			{
				best_score = score;
				best_axis = axis;
				best_pos = pos;
			}
		}
	}
	if (best_axis < 0)
		return -1;
	{
		int side;
		return find_plane (v3 (best_axis == 0, best_axis == 1, best_axis == 2), best_pos, &side);
	}
}

static int choose_plane (const int *list, int n, int allow_axial)
{
	if (n > KD_LIMIT && allow_axial)
	{
		int pl = choose_axial (list, n);
		if (pl >= 0)
			return pl;
	}
	int		cand[24], nc = 0, i, k, best = polys[list[0]].plane;
	double	best_score = 1e300;
	int		sample = n < 1024 ? n : 1024;

	if (n <= 2)
		return best;
	for (i = 0; i < 24 && i < n; i++)
	{
		int c = polys[list[n <= 24 ? i : rnd () % n]].plane, dup = 0;
		for (k = 0; k < nc; k++)
			dup |= cand[k] == c;
		if (!dup)
			cand[nc++] = c;
	}
	for (k = 0; k < nc; k++)
	{
		vec3	pn = planes[cand[k]].n;
		double	pd = planes[cand[k]].d, score;
		int		split = 0, front = 0, back = 0, on = 0;
		for (i = 0; i < sample; i++)
		{
			const poly_t *p = &polys[list[n == sample ? i : rnd () % n]];
			double mn, mx;
			if (p->plane == cand[k]) { on++; continue; }
			poly_range (p, pn, pd, &mn, &mx);
			if (mn > -ON_EPSILON && mx > ON_EPSILON) front++;
			else if (mx < ON_EPSILON && mn < -ON_EPSILON) back++;
			else if (mx > ON_EPSILON && mn < -ON_EPSILON) split++;
			else on++;
		}
		score = 8.0 * split + fabs ((double)front - back) - 4.0 * on;
		if (score < best_score)
		{
			best_score = score;
			best = cand[k];
		}
	}
	return best;
}

static void build_tree (void)
{
	work_t	*stack = NULL;
	int		nstack = 0, capstack = 0, i;
	int		*all = (int *)xmalloc (sizeof (int) * (size_t)npolys);
	double	t0 = now_s (), tlast = t0;
	long long done = 0;

	for (i = 0; i < npolys; i++)
		all[i] = i;
	GROW (stack, nstack, capstack, work_t);
	stack[nstack].list = all; stack[nstack].n = npolys; stack[nstack].parent = -1; stack[nstack].which = 0;
	nstack++;

	while (nstack)
	{
		work_t	w = stack[--nstack];
		int		ref;
		if (!w.n)
		{
			ref = -nleafs - 1;
			nleafs++;
			free (w.list);
		}
		else
		{
			int		pl, *front = NULL, *back, *on = NULL, nf = 0, nb = 0, no = 0, attempt;
			vec3	pn;
			double	pd;
			for (attempt = 0; attempt < 2; attempt++)
			{
			pl = choose_plane (w.list, w.n, attempt == 0);
			pn = planes[pl].n;
			pd = planes[pl].d;
			nf = nb = no = 0;
			front = (int *)xmalloc (sizeof (int) * (size_t)w.n * 2 + 16);
			back = front + w.n + 4;
			on = (int *)xmalloc (sizeof (int) * (size_t)w.n + 4);
			for (i = 0; i < w.n; i++)
			{
				int		pi = w.list[i];
				poly_t	*p = &polys[pi];
				double	mn, mx;
				if (p->plane == pl) { on[no++] = pi; continue; }
				poly_range (p, pn, pd, &mn, &mx);
				if (mn > -ON_EPSILON && mx > ON_EPSILON) front[nf++] = pi;
				else if (mx < ON_EPSILON && mn < -ON_EPSILON) back[nb++] = pi;
				else if (mx <= ON_EPSILON && mn >= -ON_EPSILON)
				{
					double facing = vdot (planes[p->plane].n, pn) * (p->side ? -1 : 1);
					if (facing > 0) front[nf++] = pi; else back[nb++] = pi;
				}
				else
				{
					vec3	fv[MAXPV], bv[MAXPV];
					int		fn, bn, plane = p->plane, side = p->side, tex = p->tex, cnt = p->n;
					vec3	v[MAXPV];
					memcpy (v, poly_v (p), sizeof (vec3) * cnt);
					split_poly (v, cnt, pn, pd, ON_EPSILON, fv, &fn, bv, &bn);
					/* front and back lists may grow past w.n: reallocate the shared block */
					if (fn) { int q = new_poly (fv, fn, plane, side, tex); front[nf++] = q; }
					if (bn) { int q = new_poly (bv, bn, plane, side, tex); back[nb++] = q; }
					if (nf > w.n + 3 || nb > w.n + 3)
						fail ("split overflow");
				}
			}
			/* an axial split that leaves a side as large as the list makes no progress: a plane of a polygon */
			if (attempt == 0 && !no && (nf >= w.n || nb >= w.n))
			{
				free (front);
				free (on);
				continue;
			}
			break;
			}
			free (w.list);
			on = (int *)xrealloc (on, sizeof (int) * (size_t)no + 4);	/* sized for the whole list: keep only the faces */
			ref = nnodes;
			GROW (nodes, nnodes, capnodes, node_t);
			nodes[nnodes].plane = pl;
			nodes[nnodes].child[0] = nodes[nnodes].child[1] = 0;
			nodes[nnodes].on = on;
			nodes[nnodes].non = no;
			nnodes++;
			done += no;
			{
				int *b = (int *)xmalloc (sizeof (int) * (size_t)nb + 4), *f2;
				memcpy (b, back, sizeof (int) * (size_t)nb);
				f2 = (int *)xrealloc (front, sizeof (int) * (size_t)nf + 4);
				GROW (stack, nstack, capstack, work_t);
				stack[nstack].list = b; stack[nstack].n = nb; stack[nstack].parent = ref; stack[nstack].which = 1;
				nstack++;
				GROW (stack, nstack, capstack, work_t);
				stack[nstack].list = f2; stack[nstack].n = nf; stack[nstack].parent = ref; stack[nstack].which = 0;
				nstack++;
			}
		}
		if (w.parent >= 0)
			nodes[w.parent].child[w.which] = ref;
		if (now_s () - tlast > 2.0)
		{
			tlast = now_s ();
			msg ("progress tree %lld faces on %d nodes, %d leafs, %.0f s\n", done, nnodes, nleafs, tlast - t0);
		}
	}
	free (stack);
}

/* ---------------------------------------------------------------------------------------------------------------- */
/* faces: texture extents, vertices */

typedef struct { int node, plane, side, tex; int firstv, nv; int light_ofs, sm, tm; int tmin[2]; } face_t;

static face_t	*faces;
static int		nfaces, capfaces;
static int		*fvi;			/* vertex indices of faces */
static long long nfvi, capfvi;
static float	*verts;			/* welded vertices (x, y, z) */
static int		nverts, capverts;
static hmap		vertmap;

/* CalcSurfaceExtents of model.c, in float, with its start values */
static void extents_f (const float *xyz, int n, const texinfo_t *ti, int tmin[2], int ext[2])
{
	float	vec[2][4] = { { (float)ti->S.x, (float)ti->S.y, (float)ti->S.z, (float)ti->s0 },
						  { (float)ti->T.x, (float)ti->T.y, (float)ti->T.z, (float)ti->t0 } };
	float	mins[2] = { 999999, 999999 }, maxs[2] = { -99999, -99999 };
	int		i, j;
	for (i = 0; i < n; i++)
		for (j = 0; j < 2; j++)
		{
			float val = xyz[i * 3] * vec[j][0] + xyz[i * 3 + 1] * vec[j][1] + xyz[i * 3 + 2] * vec[j][2] + vec[j][3];
			if (val < mins[j]) mins[j] = val;
			if (val > maxs[j]) maxs[j] = val;
		}
	for (j = 0; j < 2; j++)
	{
		int bmin = (int)floor (mins[j] / 16), bmax = (int)ceil (maxs[j] / 16);
		tmin[j] = bmin * 16;
		ext[j] = (bmax - bmin) * 16;
	}
}

static int weld_vertex (vec3 p)
{
	long long	k[3] = { llround (p.x * 32), llround (p.y * 32), llround (p.z * 32) };
	int			idx = hmap_get (&vertmap, hash_ints (k, 3), nverts);
	if (idx == nverts)
	{
		if (nverts >= capverts)
		{
			capverts = capverts ? capverts * 2 : 1 << 20;
			verts = (float *)xrealloc (verts, sizeof (float) * 3 * (size_t)capverts);
		}
		verts[nverts * 3] = (float)p.x;
		verts[nverts * 3 + 1] = (float)p.y;
		verts[nverts * 3 + 2] = (float)p.z;
		nverts++;
	}
	return idx;
}

static int dropped_faces, dropped_small, dense_tris;

/* cut a polygon to texture extents <= limit and emit the parts as faces of the node (recursive through a stack) */
static void emit_face (int node, const poly_t *src, const vec3 *v0, int n0)
{
	typedef struct { vec3 v[MAXPV]; int n, depth; } item;
	item		*st = (item *)xmalloc (sizeof (item) * 64);
	int			ns = 1, cap = 64;
	const texinfo_t *ti = &texinfos[src->tex];

	memcpy (st[0].v, v0, sizeof (vec3) * n0);
	st[0].n = n0;
	st[0].depth = 0;
	while (ns)
	{
		item	it = st[--ns];
		int		axis, cut = 0, i;
		double	limit = EXTENTS_MAX - 16 * it.depth;
		for (axis = 0; axis < 2 && !cut; axis++)
		{
			vec3	vec = axis ? ti->T : ti->S;
			double	lo = 1e30, hi = -1e30, ln = vlen (vec);
			for (i = 0; i < it.n; i++)
			{
				double t = vdot (it.v[i], vec);
				if (t < lo) lo = t;
				if (t > hi) hi = t;
			}
			if (hi - lo > SUBDIVIDE && ln > 0)
			{
				item	a, b;
				split_poly (it.v, it.n, vmul (vec, 1 / ln), (lo + SUBDIVIDE - 16) / ln, 0.001, a.v, &a.n, b.v, &b.n);
				if (a.n && b.n)
				{
					a.depth = b.depth = it.depth;
					if (ns + 2 > cap) { cap *= 2; st = (item *)xrealloc (st, sizeof (item) * cap); }
					st[ns++] = a;
					st[ns++] = b;
					cut = 1;
				}
			}
		}
		if (cut)
			continue;
		/* weld, then check the extents on the float vertices the engine will see */
		{
			int		ids[MAXPV], k = 0, tmin[2], ext[2];
			float	xyz[MAXPV * 3];
			for (i = 0; i < it.n; i++)
			{
				int id = weld_vertex (it.v[i]);
				if (!k || ids[k - 1] != id)
					ids[k++] = id;
			}
			while (k > 1 && ids[0] == ids[k - 1])
				k--;
			if (k < 3)
			{
				dropped_small++;
				continue;
			}
			for (i = 0; i < k; i++)
				memcpy (xyz + i * 3, verts + (size_t)ids[i] * 3, 12);
			extents_f (xyz, k, ti, tmin, ext);
			if (ext[0] > limit || ext[1] > limit)
			{
				item	a, b;
				int		ax = ext[0] > limit ? 0 : 1;
				vec3	vec = ax ? ti->T : ti->S;
				double	lo = 1e30, hi = -1e30, ln = vlen (vec);
				if (it.depth >= 6 || ln <= 0) { dropped_faces++; continue; }
				for (i = 0; i < it.n; i++)
				{
					double t = vdot (it.v[i], vec);
					if (t < lo) lo = t;
					if (t > hi) hi = t;
				}
				split_poly (it.v, it.n, vmul (vec, 1 / ln), (lo + hi) * 0.5 / ln, 0.001, a.v, &a.n, b.v, &b.n);
				if (!a.n || !b.n) { dropped_faces++; continue; }
				a.depth = b.depth = it.depth + 1;
				if (ns + 2 > cap) { cap *= 2; st = (item *)xrealloc (st, sizeof (item) * cap); }
				st[ns++] = a;
				st[ns++] = b;
				continue;
			}
			GROW (faces, nfaces, capfaces, face_t);
			faces[nfaces].node = node;
			faces[nfaces].plane = src->plane;
			faces[nfaces].side = src->side;
			faces[nfaces].tex = src->tex;
			faces[nfaces].firstv = (int)nfvi;
			faces[nfaces].nv = k;
			faces[nfaces].tmin[0] = tmin[0];
			faces[nfaces].tmin[1] = tmin[1];
			faces[nfaces].sm = ext[0] / 16 + 1;
			faces[nfaces].tm = ext[1] / 16 + 1;
			while (nfvi + k >= capfvi)
			{
				capfvi = capfvi ? capfvi * 2 : 1 << 20;
				fvi = (int *)xrealloc (fvi, sizeof (int) * (size_t)capfvi);
			}
			memcpy (fvi + nfvi, ids, sizeof (int) * k);
			nfvi += k;
			nfaces++;
		}
	}
	free (st);
}

/* ---------------------------------------------------------------------------------------------------------------- */
/* bmodel layout: every face in submodel 1, the world is a kd tree of axial planes without faces.

   A tree of the faces themselves (the faces on the nodes, as qbsp) splits a scene of millions of unstructured triangles
   into tens of millions of pieces (Bistro 03.12: 5.6M polygons -> over 20M faces and out of memory). The engine draws
   brush models (doors, lifts) differently: R_DrawSolidClippedSubmodelPolygons clips each face of the model into the
   leafs of the world tree every frame, the pieces take the key of their leaf (front to back between leafs), and
   within a leaf R_LeadingEdge sorts them on 1/z. That is exact for faces that do not cross each other, so the scene
   becomes one brush model and the world only cuts space into leafs (keys) and culls. The renderer is unchanged:
   the bridge draws the model as an entity. */

#define KD_LEAF		256

static float	*cell;			/* 6 floats (lo, hi) per node, then per leaf: the space of the cell */
static long long capcell;
static float	*fcen;			/* face centroids */
static int		nfcen;

static void cell_set (long long slot, const float lo[3], const float hi[3])
{
	while (slot >= capcell)
	{
		capcell = capcell ? capcell * 2 : 1 << 16;
		cell = (float *)xrealloc (cell, sizeof (float) * 6 * (size_t)capcell);
	}
	memcpy (cell + slot * 6, lo, 12);
	memcpy (cell + slot * 6 + 3, hi, 12);
}

/* quickselect: idx[lo..hi) by centroid along axis, k-th in place */
static void kd_select (int *idx, int n, int k, int axis)
{
	int lo = 0, hi = n - 1;
	while (hi > lo)
	{
		float	pivot = fcen[(size_t)idx[(lo + hi) / 2] * 3 + axis];
		int		i = lo, j = hi;
		while (i <= j)
		{
			while (fcen[(size_t)idx[i] * 3 + axis] < pivot) i++;
			while (fcen[(size_t)idx[j] * 3 + axis] > pivot) j--;
			if (i <= j) { int t = idx[i]; idx[i] = idx[j]; idx[j] = t; i++; j--; }
		}
		if (k <= j) hi = j;
		else if (k >= i) lo = i;
		else break;
	}
}

/* leaf cells: index nnodes-independent: leaf l -> cell slot (capnodes_cells + l); stored separately */
static float	*lcell;
static int		caplcell;

static int kd_build (int *idx, int n, const float lo[3], const float hi[3], int depth)
{
	float	clo[3] = { 1e30f, 1e30f, 1e30f }, chi[3] = { -1e30f, -1e30f, -1e30f }, pos;
	int		i, axis, k, me, side;

	for (i = 0; i < n; i++)
		for (k = 0; k < 3; k++)
		{
			float c = fcen[(size_t)idx[i] * 3 + k];
			if (c < clo[k]) clo[k] = c;
			if (c > chi[k]) chi[k] = c;
		}
	axis = (chi[0] - clo[0] >= chi[1] - clo[1] && chi[0] - clo[0] >= chi[2] - clo[2]) ? 0 :
		   (chi[1] - clo[1] >= chi[2] - clo[2]) ? 1 : 2;
	if (n <= KD_LEAF || depth > 60 || chi[axis] - clo[axis] < 2.0f)
	{
		int l = nleafs++;
		if (l >= caplcell)
		{
			caplcell = caplcell ? caplcell * 2 : 1 << 16;
			lcell = (float *)xrealloc (lcell, sizeof (float) * 6 * (size_t)caplcell);
		}
		memcpy (lcell + (size_t)l * 6, lo, 12);
		memcpy (lcell + (size_t)l * 6 + 3, hi, 12);
		return -l - 1;
	}
	kd_select (idx, n, n / 2, axis);
	pos = floorf (fcen[(size_t)idx[n / 2] * 3 + axis] + 0.5f);
	if (pos <= lo[axis] + 1 || pos >= hi[axis] - 1)
		pos = floorf ((clo[axis] + chi[axis]) * 0.5f + 0.5f);
	{
		/* children by the side of the centroid: front (> pos) is child 0 */
		int nf = 0, j;
		for (j = 0; j < n; j++)
			if (fcen[(size_t)idx[j] * 3 + axis] > pos)
			{
				int t = idx[nf]; idx[nf] = idx[j]; idx[j] = t;
				nf++;
			}
		if (!nf || nf == n)		/* all centroids on one side of a rounded plane: a leaf */
		{
			int l = nleafs++;
			if (l >= caplcell)
			{
				caplcell = caplcell ? caplcell * 2 : 1 << 16;
				lcell = (float *)xrealloc (lcell, sizeof (float) * 6 * (size_t)caplcell);
			}
			memcpy (lcell + (size_t)l * 6, lo, 12);
			memcpy (lcell + (size_t)l * 6 + 3, hi, 12);
			return -l - 1;
		}
		GROW (nodes, nnodes, capnodes, node_t);
		me = nnodes++;
		nodes[me].plane = find_plane (v3 (axis == 0, axis == 1, axis == 2), pos, &side);
		nodes[me].on = NULL;
		nodes[me].non = 0;
		cell_set (me, lo, hi);
		{
			float flo[3], fhi[3], blo[3], bhi[3];
			int c0, c1;
			memcpy (flo, lo, 12); memcpy (fhi, hi, 12); memcpy (blo, lo, 12); memcpy (bhi, hi, 12);
			flo[axis] = pos;
			bhi[axis] = pos;
			c0 = kd_build (idx, nf, flo, fhi, depth + 1);
			c1 = kd_build (idx + nf, n - nf, blo, bhi, depth + 1);
			nodes[me].child[0] = c0;
			nodes[me].child[1] = c1;
		}
		return me;
	}
}

/* ---------------------------------------------------------------------------------------------------------------- */
/* BVH over the map triangles (shadow rays) */

typedef struct { float lo[3], hi[3]; int left, count; } bvhnode;	/* count > 0: leaf of tris[left .. left+count) */

static bvhnode	*bvh;
static int		nbvh, capbvh;
static float	*btri;		/* 9 floats per triangle */
static int		*bidx;
static int		nbtri;

static void bvh_bounds (int first, int count, float lo[3], float hi[3], float clo[3], float chi[3])
{
	int i, j, k;
	for (j = 0; j < 3; j++) { lo[j] = clo[j] = 1e30f; hi[j] = chi[j] = -1e30f; }
	for (i = first; i < first + count; i++)
	{
		const float *t = btri + (size_t)bidx[i] * 9;
		for (j = 0; j < 3; j++)
		{
			float c = (t[j] + t[3 + j] + t[6 + j]) / 3;
			for (k = 0; k < 3; k++)
			{
				if (t[k * 3 + j] < lo[j]) lo[j] = t[k * 3 + j];
				if (t[k * 3 + j] > hi[j]) hi[j] = t[k * 3 + j];
			}
			if (c < clo[j]) clo[j] = c;
			if (c > chi[j]) chi[j] = c;
		}
	}
}

static int bvh_build (int first, int count)
{
	int		me, axis, i, j, mid;
	float	lo[3], hi[3], clo[3], chi[3], split;
	GROW (bvh, nbvh, capbvh, bvhnode);
	me = nbvh++;
	bvh_bounds (first, count, lo, hi, clo, chi);
	memcpy (bvh[me].lo, lo, 12);
	memcpy (bvh[me].hi, hi, 12);
	if (count <= 4)
	{
		bvh[me].left = first;
		bvh[me].count = count;
		return me;
	}
	axis = (chi[0] - clo[0] >= chi[1] - clo[1] && chi[0] - clo[0] >= chi[2] - clo[2]) ? 0 :
		   (chi[1] - clo[1] >= chi[2] - clo[2]) ? 1 : 2;
	split = (clo[axis] + chi[axis]) * 0.5f;
	i = first;
	j = first + count - 1;
	while (i <= j)
	{
		const float *t = btri + (size_t)bidx[i] * 9;
		float c = (t[axis] + t[3 + axis] + t[6 + axis]) / 3;
		if (c < split) i++;
		else { int s = bidx[i]; bidx[i] = bidx[j]; bidx[j] = s; j--; }
	}
	mid = i;
	if (mid == first || mid == first + count)
		mid = first + count / 2;
	{
		int l = bvh_build (first, mid - first);
		int r = bvh_build (mid, first + count - mid);
		(void)l;
		bvh[me].left = r;		/* left child is me + 1 */
		bvh[me].count = 0;
	}
	return me;
}

static int ray_box (const float lo[3], const float hi[3], const double o[3], const double inv[3], double tmax)
{
	double t0 = 0, t1 = tmax;
	int i;
	for (i = 0; i < 3; i++)
	{
		double a = (lo[i] - o[i]) * inv[i], b = (hi[i] - o[i]) * inv[i];
		if (a > b) { double s = a; a = b; b = s; }
		if (a > t0) t0 = a;
		if (b < t1) t1 = b;
		if (t0 > t1) return 0;
	}
	return 1;
}

/* the segment o + d * t, t in (0, tmax) hits a triangle */
static int occluded (vec3 ov, vec3 dv, double tmax)
{
	int		stack[128], ns = 0, i;
	double	o[3] = { ov.x, ov.y, ov.z }, d[3] = { dv.x, dv.y, dv.z }, inv[3];
	for (i = 0; i < 3; i++)
		inv[i] = fabs (d[i]) > 1e-12 ? 1.0 / d[i] : 1e30;
	if (!nbvh)
		return 0;
	stack[ns++] = 0;
	while (ns)
	{
		const bvhnode *n = &bvh[stack[--ns]];
		if (!ray_box (n->lo, n->hi, o, inv, tmax))
			continue;
		if (n->count)
		{
			for (i = n->left; i < n->left + n->count; i++)
			{
				const float *t = btri + (size_t)bidx[i] * 9;
				double e1[3] = { t[3] - t[0], t[4] - t[1], t[5] - t[2] }, e2[3] = { t[6] - t[0], t[7] - t[1], t[8] - t[2] };
				double h[3] = { d[1] * e2[2] - d[2] * e2[1], d[2] * e2[0] - d[0] * e2[2], d[0] * e2[1] - d[1] * e2[0] };
				double a = e1[0] * h[0] + e1[1] * h[1] + e1[2] * h[2], f, s[3], u, q[3], v, tt;
				if (fabs (a) < 1e-12)
					continue;
				f = 1 / a;
				s[0] = o[0] - t[0]; s[1] = o[1] - t[1]; s[2] = o[2] - t[2];
				u = f * (s[0] * h[0] + s[1] * h[1] + s[2] * h[2]);
				if (u < 0 || u > 1)
					continue;
				q[0] = s[1] * e1[2] - s[2] * e1[1]; q[1] = s[2] * e1[0] - s[0] * e1[2]; q[2] = s[0] * e1[1] - s[1] * e1[0];
				v = f * (d[0] * q[0] + d[1] * q[1] + d[2] * q[2]);
				if (v < 0 || u + v > 1)
					continue;
				tt = f * (e2[0] * q[0] + e2[1] * q[1] + e2[2] * q[2]);
				if (tt > 1e-4 && tt < tmax)
					return 1;
			}
		}
		else if (ns < 126)
		{
			stack[ns++] = (int)(n - bvh) + 1;		/* left child follows its parent */
			stack[ns++] = n->left;					/* right child */
		}
	}
	return 0;
}

/* ---------------------------------------------------------------------------------------------------------------- */
/* lighting */

static unsigned char	*lightdata;

/* directions over the upper hemisphere (Fibonacci), turned per luxel: the samples of the sky light */
#define SKY_MAX		64
static vec3		sky_dir[SKY_MAX];
static int		sky_n;

static void sky_setup (void)
{
	int i, n = 0;
	for (i = 0; i < nlights; i++)
		if (lights[i].kind == 3 && lights[i].light > n)
			n = (int)lights[i].light;
	if (n > SKY_MAX) n = SKY_MAX;
	if (n < 4) n = 4;
	sky_n = n;
	for (i = 0; i < n; i++)
	{
		double z = 1.0 - (i + 0.5) / n, r = sqrt (1 - z * z), a = i * 2.399963229728653;
		sky_dir[i] = v3 (r * cos (a), r * sin (a), z);
	}
}
static long long		lightsize;

static void light_job (void *ctx, long long begin, long long end)
{
	long long fi;
	(void)ctx;
	for (fi = begin; fi < end; fi++)
	{
		face_t			*f = &faces[fi];
		const texinfo_t	*ti = &texinfos[f->tex];
		vec3			nrm = planes[f->plane].n;
		double			dist = planes[f->plane].d;
		unsigned char	*out = lightdata + f->light_ofs;
		vec3			pv[MAXPV], c = v3 (0, 0, 0), en[MAXPV], ea[MAXPV];
		int				nv = f->nv, ne = 0, s, t, i;

		if (f->side) { nrm = vmul (nrm, -1); dist = -dist; }
		for (i = 0; i < nv; i++)
		{
			const float *p = verts + (size_t)fvi[f->firstv + i] * 3;
			pv[i] = v3 (p[0], p[1], p[2]);
			c = vadd (c, pv[i]);
		}
		c = vmul (c, 1.0 / nv);
		for (i = 0; i < nv; i++)		/* inward edge planes: luxels outside the face go onto its edge */
		{
			vec3	a = pv[i], b = pv[(i + 1) % nv], n = vcross (vsub (b, a), nrm);
			double	ln = vlen (n);
			if (ln < 1e-9)
				continue;
			n = vmul (n, 1 / ln);
			if (vdot (vsub (c, a), n) > 0)
				n = vmul (n, -1);
			en[ne] = n;
			ea[ne] = a;
			ne++;
		}
		for (t = 0; t < f->tm; t++)
			for (s = 0; s < f->sm; s++)
			{
				vec3	p, start;
				double	acc = ambient, ss = f->tmin[0] + 16.0 * s, tt = f->tmin[1] + 16.0 * t;
				int		it, li;
				if (!solve3 (ti->S, ti->T, nrm, ss - ti->s0, tt - ti->t0, dist, &p))
					p = c;
				for (it = 0; it < 3; it++)
					for (i = 0; i < ne; i++)
					{
						double d = vdot (vsub (p, ea[i]), en[i]);
						if (d > -0.5)
							p = vsub (p, vmul (en[i], d + 0.5));
					}
				start = vadd (p, nrm);
				for (li = 0; li < nlights; li++)
				{
					const light_t *L = &lights[li];
					if (L->kind == 3)
					{
						/* sky: the share of the sky dome seen from the luxel, cosine weighted (light from the sky of
						   later Quake tools; id's light.exe had none) */
						int		ns = sky_n, q, seen = 0;
						double	sum = 0, rot = (double)((((unsigned)fi * 2654435761u) ^ ((unsigned)(t * 131 + s) * 40503u))
										& 0xffff) / 65536.0 * 6.283185307;
						double	cr = cos (rot), sr = sin (rot);
						for (q = 0; q < ns; q++)
						{
							vec3	d = v3 (sky_dir[q].x * cr - sky_dir[q].y * sr, sky_dir[q].x * sr + sky_dir[q].y * cr,
											sky_dir[q].z);
							double	c = vdot (d, nrm);
							if (c <= 0)
								continue;
							if (occluded (start, d, 65536.0))
								continue;
							sum += c;
							seen++;
						}
						acc += L->value * 2.0 * sum / ns;
						continue;
					}
					if (L->kind == 2)
					{
						vec3	d = vmul (L->dir, -1);
						double	ln = vlen (d), cs, add;
						if (ln <= 0) continue;
						d = vmul (d, 1 / ln);
						cs = vdot (nrm, d);
						if (cs <= 0) continue;
						add = L->value * ((1 - SCALECOS) + SCALECOS * cs);
						if (add <= 0) continue;
						if (L->shadows && occluded (start, d, 65536.0)) continue;
						acc += add;
					}
					else
					{
						vec3	rel = vsub (L->origin, p);
						double	dl = vlen (rel), cs, add;
						vec3	inc;
						if (vdot (rel, nrm) <= 0 || dl <= 0) continue;
						inc = vmul (rel, 1 / dl);
						cs = vdot (inc, nrm);
						add = (L->light - dl) * ((1 - SCALECOS) + SCALECOS * cs) * RANGESCALE;
						if (add <= 0) continue;
						if (L->kind == 1)
						{
							vec3 sd = L->dir;
							double sl = vlen (sd);
							if (sl > 0 && -vdot (inc, vmul (sd, 1 / sl)) < L->cone) continue;
						}
						if (L->shadows)
						{
							vec3 to = vsub (L->origin, start);
							double tl = vlen (to);
							if (tl > 0 && occluded (start, vmul (to, 1 / tl), tl - 0.05)) continue;
						}
						acc += add;
					}
				}
				out[t * f->sm + s] = (unsigned char)(acc < 0 ? 0 : acc > 255 ? 255 : acc + 0.0);
			}
	}
}

/* ---------------------------------------------------------------------------------------------------------------- */
/* output */

typedef struct { unsigned char *d; size_t n, cap; } buf_t;

static void put (buf_t *b, const void *p, size_t n)
{
	if (b->n + n > b->cap)
	{
		while (b->n + n > b->cap)
			b->cap = b->cap ? b->cap * 2 : 1 << 16;
		b->d = (unsigned char *)xrealloc (b->d, b->cap);
	}
	memcpy (b->d + b->n, p, n);
	b->n += n;
}
static void put_i (buf_t *b, int v) { put (b, &v, 4); }
static void put_f (buf_t *b, float v) { put (b, &v, 4); }

int main (int argc, char **argv)
{
	double		T0 = now_s (), t;
	int			i, j;
	float		*nmin, *nmax, *lmin, *lmax;
	int			**leaf_faces = NULL, *leaf_count, *leaf_cap, *node_first, *node_count;

	if (argc < 3)
	{
		printf ("usage: idb_qbsp <input.idbq> <output.bsp>\n");
		return 2;
	}
	read_input (argv[1]);
	bmodel = (in_flags & 2) != 0;
	msg ("progress input %d triangles, %d materials, %d lights, %d threads\n", ntris, nmats, nlights, ncpu ());

	/* triangles -> polygons with texinfo and plane */
	hmap_init (&texmap, (size_t)ntris);
	hmap_init (&planemap, (size_t)ntris / 4 + 1024);
	for (i = 0; i < ntris; i++)
	{
		const float	*P = tri_pos + (size_t)i * 9, *U = tri_uv + (size_t)i * 6;
		vec3		p[3] = { v3 (P[0], P[1], P[2]), v3 (P[3], P[4], P[5]), v3 (P[6], P[7], P[8]) };
		vec3		n = vcross (vsub (p[1], p[0]), vsub (p[2], p[0])), S, T, q[3], pn;
		double		ln = vlen (n), s0 = 0, t0 = 0, pd;
		int			mi = tri_mat[i], w = mats[mi].w, h = mats[mi].h, ok = 0, side, pl, tex, k;
		if (ln < 1e-4)
			continue;
		n = vmul (n, 1 / ln);
		if (w > 0)
		{
			double st[3][2];
			for (k = 0; k < 3; k++) { st[k][0] = U[k * 2] * w; st[k][1] = (1.0 - U[k * 2 + 1]) * h; }
			if (solve3 (vsub (p[1], p[0]), vsub (p[2], p[0]), n, st[1][0] - st[0][0], st[2][0] - st[0][0], 0, &S) &&
				solve3 (vsub (p[1], p[0]), vsub (p[2], p[0]), n, st[1][1] - st[0][1], st[2][1] - st[0][1], 0, &T))
			{
				double cs = vlen (vcross (S, T)), mx = vdot (S, S) > vdot (T, T) ? vdot (S, S) : vdot (T, T);
				if (cs >= 1e-6 * (mx > 1e-12 ? mx : 1e-12))
				{
					ok = 1;
					s0 = st[0][0] - vdot (S, p[0]);
					t0 = st[0][1] - vdot (T, p[0]);
				}
			}
		}
		if (!ok)
		{
			axial_vecs (n, w > 0 ? 1.0 : 1.0 / density, &S, &T);
			s0 = t0 = 0;
		}
		else
		{
			/* a projection far denser than the texture of the material (a small part of an atlas, a decal):
			   texels smaller than the welding of the vertices (1/64 unit) make the extents of the engine unstable
			   (Bistro 03.12: 2M faces failed the 240 texel limit after welding) — at most MAX_TEXELS per unit */
			double ls = vlen (S), lt = vlen (T), k = 1.0;
			if (ls > MAX_TEXELS) k = MAX_TEXELS / ls;
			if (lt * k > MAX_TEXELS) k = MAX_TEXELS / lt;
			if (k < 1.0)
			{
				vec3 c = vmul (vadd (vadd (p[0], p[1]), p[2]), 1.0 / 3);
				double sc = vdot (S, c) + s0, tc = vdot (T, c) + t0;
				S = vmul (S, k);
				T = vmul (T, k);
				s0 = sc - vdot (S, c);		/* the same texel at the centre */
				t0 = tc - vdot (T, c);
				dense_tris++;
			}
		}
		tex = add_texinfo (S, T, s0, t0, mi, w, h, vmul (vadd (vadd (p[0], p[1]), p[2]), 1.0 / 3));
		pl = find_plane (n, vdot (n, p[0]), &side);
		pn = side ? vmul (planes[pl].n, -1) : planes[pl].n;
		pd = side ? -planes[pl].d : planes[pl].d;
		for (k = 0; k < 3; k++)		/* onto the merged plane */
			p[k] = vsub (p[k], vmul (pn, vdot (p[k], pn) - pd));
		q[0] = p[2]; q[1] = p[1]; q[2] = p[0];		/* Quake winding: clockwise from the front */
		new_poly (q, 3, pl, side, tex);
		if (tri_two[i])
			new_poly (p, 3, pl, !side, tex);
	}
	msg ("progress polygons %d, planes %d, texinfo %d, dense projections %d (%.1f s)\n", npolys, nplanes, ntexinfo,
		 dense_tris, now_s () - T0);

	/* shadow rays: BVH over the map triangles */
	t = now_s ();
	nbtri = ntris;
	btri = (float *)xmalloc ((size_t)ntris * 36);
	bidx = (int *)xmalloc (sizeof (int) * (size_t)ntris + 4);
	memcpy (btri, tri_pos, (size_t)ntris * 36);
	for (i = 0; i < ntris; i++)
		bidx[i] = i;
	if (ntris)
		bvh_build (0, ntris);
	msg ("progress bvh %d nodes (%.1f s)\n", nbvh, now_s () - t);

	if (bmodel)
	{
		/* every polygon is a face of submodel 1; the world is a kd tree of their centroids */
		float	lo[3] = { 1e30f, 1e30f, 1e30f }, hi[3] = { -1e30f, -1e30f, -1e30f };
		int		*idx;
		t = now_s ();
		hmap_init (&vertmap, (size_t)npolys);
		for (i = 0; i < npolys; i++)
			emit_face (-1, &polys[i], poly_v (&polys[i]), polys[i].n);
		msg ("progress faces %d, vertices %d, dropped %d (extents) %d (smaller than the weld) (%.1f s)\n", nfaces, nverts,
			 dropped_faces, dropped_small, now_s () - t);
		t = now_s ();
		fcen = (float *)xmalloc (sizeof (float) * 3 * (size_t)nfaces + 12);
		for (i = 0; i < nfaces; i++)
		{
			float c[3] = { 0, 0, 0 };
			int k, a;
			for (k = 0; k < faces[i].nv; k++)
				for (a = 0; a < 3; a++)
					c[a] += verts[(size_t)fvi[faces[i].firstv + k] * 3 + a];
			for (a = 0; a < 3; a++)
			{
				fcen[(size_t)i * 3 + a] = c[a] / faces[i].nv;
				if (c[a] / faces[i].nv < lo[a]) lo[a] = c[a] / faces[i].nv;
				if (c[a] / faces[i].nv > hi[a]) hi[a] = c[a] / faces[i].nv;
			}
		}
		for (i = 0; i < nverts; i++)
		{
			int a;
			for (a = 0; a < 3; a++)
			{
				if (verts[(size_t)i * 3 + a] - 16 < lo[a]) lo[a] = verts[(size_t)i * 3 + a] - 16;
				if (verts[(size_t)i * 3 + a] + 16 > hi[a]) hi[a] = verts[(size_t)i * 3 + a] + 16;
			}
		}
		if (!nfaces)
			lo[0] = lo[1] = lo[2] = -16, hi[0] = hi[1] = hi[2] = 16;
		idx = (int *)xmalloc (sizeof (int) * (size_t)nfaces + 4);
		for (i = 0; i < nfaces; i++)
			idx[i] = i;
		nleafs = 1;
		lcell = (float *)xmalloc (sizeof (float) * 6);
		caplcell = 1;
		memset (lcell, 0, sizeof (float) * 6);
		if (kd_build (idx, nfaces, lo, hi, 0) < 0 || !nnodes)
		{
			/* one leaf only: the engine needs a node (Mod_PointInLeaf, R_RecursiveWorldNode) */
			int side, l;
			GROW (nodes, nnodes, capnodes, node_t);
			nodes[0].plane = find_plane (v3 (0, 0, 1), floorf ((lo[2] + hi[2]) * 0.5f), &side);
			nodes[0].on = NULL; nodes[0].non = 0;
			nnodes = 1;
			cell_set (0, lo, hi);
			l = nleafs++;
			if (l >= caplcell) { caplcell *= 4; lcell = (float *)xrealloc (lcell, sizeof (float) * 6 * caplcell); }
			memcpy (lcell + (size_t)l * 6, lo, 12);
			memcpy (lcell + (size_t)l * 6 + 3, hi, 12);
			nodes[0].child[0] = -(l - 1) - 1;		/* the leaf made by kd_build */
			nodes[0].child[1] = -l - 1;
		}
		free (idx);
		node_first = (int *)calloc ((size_t)nnodes + 4, sizeof (int));
		node_count = (int *)calloc ((size_t)nnodes + 4, sizeof (int));
		msg ("progress kd %d nodes, %d leafs (%.1f s)\n", nnodes, nleafs, now_s () - t);
		memcpy (model_lo, lo, 12);
		memcpy (model_hi, hi, 12);
	}
	else
	{
	t = now_s ();
	build_tree ();
	msg ("progress tree %d nodes, %d leafs (%.1f s)\n", nnodes, nleafs, now_s () - t);

	/* faces node by node (firstface/numfaces of a node are contiguous) */
	t = now_s ();
	hmap_init (&vertmap, (size_t)npolys);
	node_first = (int *)xmalloc (sizeof (int) * (size_t)nnodes + 4);
	node_count = (int *)xmalloc (sizeof (int) * (size_t)nnodes + 4);
	for (i = 0; i < nnodes; i++)
	{
		node_first[i] = nfaces;
		for (j = 0; j < nodes[i].non; j++)
		{
			const poly_t *p = &polys[nodes[i].on[j]];
			emit_face (i, p, poly_v (p), p->n);
		}
		node_count[i] = nfaces - node_first[i];
		free (nodes[i].on);
	}
	msg ("progress faces %d, vertices %d, dropped %d (%.1f s)\n", nfaces, nverts, dropped_faces, now_s () - t);
	}

	/* lightmaps */
	t = now_s ();
	for (i = 0; i < nfaces; i++)
	{
		faces[i].light_ofs = (int)lightsize;
		lightsize += (long long)faces[i].sm * faces[i].tm;
		if (lightsize > 0x7fffffffLL)
			fail ("lightmaps over 2 GB");
	}
	lightdata = (unsigned char *)xmalloc ((size_t)lightsize);
	sky_setup ();
	parallel (light_job, NULL, nfaces);
	msg ("progress light %lld luxels (%.1f s)\n", lightsize, now_s () - t);

	/* leafs: the faces of a node go to the nearest leaf on their front side */
	leaf_count = (int *)calloc ((size_t)nleafs, sizeof (int));
	leaf_cap = (int *)calloc ((size_t)nleafs, sizeof (int));
	leaf_faces = (int **)calloc ((size_t)nleafs, sizeof (int *));
	for (i = 0; i < nfaces && !bmodel; i++)
	{
		int c = nodes[faces[i].node].child[faces[i].side ? 1 : 0], li;
		while (c >= 0)
			c = nodes[c].child[0];
		li = -c - 1;
		if (leaf_count[li] >= leaf_cap[li])
		{
			leaf_cap[li] = leaf_cap[li] ? leaf_cap[li] * 2 : 4;
			leaf_faces[li] = (int *)xrealloc (leaf_faces[li], sizeof (int) * leaf_cap[li]);
		}
		leaf_faces[li][leaf_count[li]++] = i;
	}
	/* bounds: leafs from their faces, nodes bottom up (children have larger numbers) */
	lmin = (float *)xmalloc (sizeof (float) * 3 * (size_t)nleafs);
	lmax = (float *)xmalloc (sizeof (float) * 3 * (size_t)nleafs);
	nmin = (float *)xmalloc (sizeof (float) * 3 * (size_t)nnodes + 12);
	nmax = (float *)xmalloc (sizeof (float) * 3 * (size_t)nnodes + 12);
	for (i = 0; i < nleafs * 3; i++) { lmin[i] = 1e30f; lmax[i] = -1e30f; }
	for (i = 0; i < nnodes * 3; i++) { nmin[i] = 1e30f; nmax[i] = -1e30f; }
	for (i = 0; i < nleafs; i++)
		for (j = 0; j < leaf_count[i]; j++)
		{
			const face_t *f = &faces[leaf_faces[i][j]];
			int k, a;
			for (k = 0; k < f->nv; k++)
				for (a = 0; a < 3; a++)
				{
					float v = verts[(size_t)fvi[f->firstv + k] * 3 + a];
					if (v < lmin[i * 3 + a]) lmin[i * 3 + a] = v;
					if (v > lmax[i * 3 + a]) lmax[i * 3 + a] = v;
				}
		}
	for (i = nnodes - 1; i >= 0; i--)
	{
		int k, a, c;
		for (k = 0; k < 2; k++)
		{
			c = nodes[i].child[k];
			for (a = 0; a < 3; a++)
			{
				float lo = c >= 0 ? nmin[c * 3 + a] : lmin[(-c - 1) * 3 + a];
				float hi = c >= 0 ? nmax[c * 3 + a] : lmax[(-c - 1) * 3 + a];
				if (lo < nmin[i * 3 + a]) nmin[i * 3 + a] = lo;
				if (hi > nmax[i * 3 + a]) nmax[i * 3 + a] = hi;
			}
		}
		for (k = node_first[i]; k < node_first[i] + node_count[i]; k++)
		{
			const face_t *f = &faces[k];
			int q;
			for (q = 0; q < f->nv; q++)
				for (a = 0; a < 3; a++)
				{
					float v = verts[(size_t)fvi[f->firstv + q] * 3 + a];
					if (v < nmin[i * 3 + a]) nmin[i * 3 + a] = v;
					if (v > nmax[i * 3 + a]) nmax[i * 3 + a] = v;
				}
		}
	}

	if (bmodel)
	{
		/* bounds of the cells: R_RecursiveWorldNode culls by them, and a piece of a face in a leaf is inside its cell */
		for (i = 0; i < nnodes; i++)
		{
			memcpy (nmin + (size_t)i * 3, cell + (size_t)i * 6, 12);
			memcpy (nmax + (size_t)i * 3, cell + (size_t)i * 6 + 3, 12);
		}
		for (i = 1; i < nleafs; i++)
		{
			memcpy (lmin + (size_t)i * 3, lcell + (size_t)i * 6, 12);
			memcpy (lmax + (size_t)i * 3, lcell + (size_t)i * 6 + 3, 12);
			leaf_count[i] = 0;
		}
	}

	/* write BSP2 */
	{
		buf_t	L[15];
		FILE	*f;
		int		dir[30], ofs, k;
		char	ent[512];
		float	bmin[3], bmax[3];

		memset (L, 0, sizeof (L));
		for (k = 0; k < 3; k++)
		{
			bmin[k] = nnodes ? nmin[k] : 0;
			bmax[k] = nnodes ? nmax[k] : 0;
			if (bmin[k] > bmax[k]) bmin[k] = bmax[k] = 0;
		}
		sprintf (ent, "{\n\"classname\" \"worldspawn\"\n\"message\" \"Blender scene (idTech museum)\"\n}\n"
				 "{\n\"classname\" \"info_player_start\"\n\"origin\" \"%d %d %d\"\n}\n",
				 (int)player_start[0], (int)player_start[1], (int)player_start[2]);
		put (&L[0], ent, strlen (ent) + 1);
		for (i = 0; i < nplanes; i++)
		{
			put_f (&L[1], (float)planes[i].n.x); put_f (&L[1], (float)planes[i].n.y); put_f (&L[1], (float)planes[i].n.z);
			put_f (&L[1], (float)planes[i].d); put_i (&L[1], planes[i].type);
		}
		put (&L[2], texlump, texlump_size);
		put (&L[3], verts, (size_t)nverts * 12);
		for (i = 0; i < nnodes; i++)
		{
			int a;
			put_i (&L[5], nodes[i].plane);
			put_i (&L[5], nodes[i].child[0]);
			put_i (&L[5], nodes[i].child[1]);
			for (a = 0; a < 3; a++) put_f (&L[5], nmin[i * 3 + a] < nmax[i * 3 + a] + 1 ? floorf (nmin[i * 3 + a]) - 1 : 0);
			for (a = 0; a < 3; a++) put_f (&L[5], nmin[i * 3 + a] < nmax[i * 3 + a] + 1 ? ceilf (nmax[i * 3 + a]) + 1 : 0);
			put_i (&L[5], node_first[i]);
			put_i (&L[5], node_count[i]);
		}
		for (i = 0; i < ntexinfo; i++)
		{
			const texinfo_t *ti = &texinfos[i];
			put_f (&L[6], (float)ti->S.x); put_f (&L[6], (float)ti->S.y); put_f (&L[6], (float)ti->S.z); put_f (&L[6], (float)ti->s0);
			put_f (&L[6], (float)ti->T.x); put_f (&L[6], (float)ti->T.y); put_f (&L[6], (float)ti->T.z); put_f (&L[6], (float)ti->t0);
			put_i (&L[6], ti->miptex);
			put_i (&L[6], 0);
		}
		{
			unsigned int	e0[2] = { 0, 0 };
			int				se = 0;
			unsigned char	styles[4] = { 0, 255, 255, 255 };
			put (&L[12], e0, 8);
			for (i = 0; i < nfaces; i++)
			{
				const face_t *fc = &faces[i];
				put_i (&L[7], fc->plane);
				put_i (&L[7], fc->side);
				put_i (&L[7], se);
				put_i (&L[7], fc->nv);
				put_i (&L[7], fc->tex);
				put (&L[7], styles, 4);
				put_i (&L[7], fc->light_ofs);
				for (k = 0; k < fc->nv; k++)
				{
					unsigned int e[2] = { (unsigned int)fvi[fc->firstv + k], (unsigned int)fvi[fc->firstv + (k + 1) % fc->nv] };
					put (&L[12], e, 8);
					se++;
					put_i (&L[13], se);
				}
			}
		}
		put (&L[8], lightdata, (size_t)lightsize);
		{
			unsigned int marks = 0;
			for (i = 0; i < nleafs; i++)
			{
				int a;
				unsigned char amb[4] = { 0, 0, 0, 0 };
				put_i (&L[10], i == 0 ? CONTENTS_SOLID : CONTENTS_EMPTY);
				put_i (&L[10], -1);
				for (a = 0; a < 3; a++) put_f (&L[10], (i && (leaf_count[i] || bmodel)) ? floorf (lmin[i * 3 + a]) - 1 : 0);
				for (a = 0; a < 3; a++) put_f (&L[10], (i && (leaf_count[i] || bmodel)) ? ceilf (lmax[i * 3 + a]) + 1 : 0);
				put_i (&L[10], i ? (int)marks : 0);
				put_i (&L[10], i ? leaf_count[i] : 0);
				put (&L[10], amb, 4);
				if (i)
				{
					put (&L[11], leaf_faces[i], sizeof (int) * (size_t)leaf_count[i]);
					marks += leaf_count[i];
				}
			}
		}
		for (k = 0; k < 3; k++) put_f (&L[14], bmin[k] - 1);
		for (k = 0; k < 3; k++) put_f (&L[14], bmax[k] + 1);
		for (k = 0; k < 3; k++) put_f (&L[14], 0);
		put_i (&L[14], 0); put_i (&L[14], -1); put_i (&L[14], -1); put_i (&L[14], -1);
		put_i (&L[14], nleafs - 1);
		put_i (&L[14], 0);
		put_i (&L[14], bmodel ? 0 : nfaces);
		if (bmodel)
		{
			/* model 1 (*1): all faces; the bridge draws it as an entity */
			for (k = 0; k < 3; k++) put_f (&L[14], model_lo[k]);
			for (k = 0; k < 3; k++) put_f (&L[14], model_hi[k]);
			for (k = 0; k < 3; k++) put_f (&L[14], 0);
			put_i (&L[14], 0); put_i (&L[14], -1); put_i (&L[14], -1); put_i (&L[14], -1);
			put_i (&L[14], 0);
			put_i (&L[14], 0);
			put_i (&L[14], nfaces);
		}

		f = fopen (argv[2], "wb");
		if (!f)
			fail ("cannot write the map");
		{
			int version = ('B') | ('S' << 8) | ('P' << 16) | ('2' << 24);
			long long pos = 4 + 15 * 8;
			fwrite (&version, 4, 1, f);
			for (k = 0; k < 15; k++)
			{
				pos = (pos + 3) & ~3LL;
				if (pos > 0x7fffffffLL)
					fail ("map over 2 GB");
				dir[k * 2] = (int)pos;
				dir[k * 2 + 1] = (int)L[k].n;
				pos += L[k].n;
			}
			fwrite (dir, 4, 30, f);
			pos = 4 + 15 * 8;
			for (k = 0; k < 15; k++)
			{
				static const char zero[4] = { 0, 0, 0, 0 };
				ofs = (int)(((pos + 3) & ~3LL) - pos);
				fwrite (zero, 1, ofs, f);
				pos += ofs;
				fwrite (L[k].d, 1, L[k].n, f);
				pos += L[k].n;
			}
		}
		fclose (f);
	}
	msg ("stats {\"triangles\": %d, \"planes\": %d, \"nodes\": %d, \"leafs\": %d, \"faces\": %d, \"vertices\": %d, "
			"\"texinfo\": %d, \"lightmap_kb\": %lld, \"dropped\": %d, \"seconds\": %.1f}\n",
			ntris, nplanes, nnodes, nleafs, nfaces, nverts, ntexinfo, lightsize >> 10, dropped_faces, now_s () - T0);
	return 0;
}

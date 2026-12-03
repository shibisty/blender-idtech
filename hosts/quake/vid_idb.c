/*
 * IDB bridge for the Quake exhibit: video driver of the software renderer without a window.
 *
 * WinQuake's own driver (vid_win.c) needs SciTech MGL 1996 and DirectDraw and shows a window; the renderer itself only
 * needs viddef_t: an 8-bit frame buffer, a z-buffer and the surface cache. This driver keeps them in memory at the size
 * the bridge asks for (vid_null.c, the engine's driver "to aid porting efforts", does the same at a fixed 320x200),
 * and keeps the palette the engine sets (with its gamma and the bonus/pain/underwater shifts) for the bridge to turn
 * the frame into RGB. The renderer code is unchanged.
 */

#include "quakedef.h"
#include "d_local.h"
#ifdef _WIN32
#include "winquake.h"
#endif

viddef_t	vid;
unsigned short	d_8to16table[256];
unsigned	d_8to24table[256];
void		(*vid_menudrawfn)(void);
void		(*vid_menukeyfn)(int key);

qboolean	block_drawing = false;		// screen.c (vid_win.c sets it while the window is minimized)
#ifdef _WIN32
// menu.c of the Windows build: video options of vid_win.c / in_win.c
modestate_t	modestate = MS_WINDOWED;
cvar_t		_windowed_mouse = {"_windowed_mouse", "0", true};
#endif

void	idbq_register (void);

unsigned char	idb_vid_palette[768];
int				idb_vid_palette_rev;

static byte		*idb_frame;
static short	*idb_zbuffer;
static byte		*idb_surfcache;

void	VID_SetPalette (unsigned char *palette)
{
	int i;
	memcpy (idb_vid_palette, palette, 768);
	for (i = 0; i < 256; i++)
		d_8to24table[i] = palette[i*3] | (palette[i*3+1] << 8) | (palette[i*3+2] << 16) | 0xff000000;
	idb_vid_palette_rev++;
}

void	VID_ShiftPalette (unsigned char *palette)
{
	VID_SetPalette (palette);
}

// (re)allocate the buffers for a frame of w x h (MAXWIDTH x MAXHEIGHT at most, r_shared.h)
qboolean idb_vid_resize (int w, int h)
{
	int csize;

	if (w > MAXWIDTH) w = MAXWIDTH;
	if (h > MAXHEIGHT) h = MAXHEIGHT;
	if (w < 64) w = 64;
	if (h < 64) h = 64;
	if (idb_frame && vid.width == (unsigned)w && vid.height == (unsigned)h)
		return true;

	D_FlushCaches ();
	free (idb_frame);
	free (idb_zbuffer);
	free (idb_surfcache);
	csize = D_SurfaceCacheForRes (w, h);
	idb_frame = (byte *)malloc (w * h);
	idb_zbuffer = (short *)malloc (w * h * sizeof (short));
	idb_surfcache = (byte *)malloc (csize);
	if (!idb_frame || !idb_zbuffer || !idb_surfcache)
		Sys_Error ("idb_vid_resize: out of memory for %dx%d", w, h);

	vid.maxwarpwidth = WARP_WIDTH;
	vid.maxwarpheight = WARP_HEIGHT;
	vid.width = vid.conwidth = w;
	vid.height = vid.conheight = h;
	vid.aspect = ((float)h / (float)w) * (320.0 / 240.0);
	vid.numpages = 1;
	vid.buffer = vid.conbuffer = idb_frame;
	vid.rowbytes = vid.conrowbytes = w;
	vid.direct = NULL;
	vid.recalc_refdef = 1;

	d_pzbuffer = idb_zbuffer;
	D_InitCaches (idb_surfcache, csize);
	return true;
}

void	VID_Init (unsigned char *palette)
{
	vid.colormap = host_colormap;
	vid.fullbright = 256 - LittleLong (*((int *)vid.colormap + 2048));
	idb_vid_resize (640, 480);
	VID_SetPalette (palette);
	idbq_register ();		// the bridge: command idb_pump, cvar idb_port (idb_quake_glue.c)
}

void	VID_Shutdown (void) {}
void	VID_Update (vrect_t *rects) {}
int		VID_SetMode (int modenum, unsigned char *palette) { VID_SetPalette (palette); return true; }
void	VID_HandlePause (qboolean pause) {}
#ifdef _WIN32
void	VID_LockBuffer (void) {}		// other platforms: empty macros in quakedef.h
void	VID_UnlockBuffer (void) {}
#endif
void	D_BeginDirectRect (int x, int y, byte *pbitmap, int width, int height) {}
void	D_EndDirectRect (int x, int y, int width, int height) {}

/*
 * IDB bridge for the Quake III Arena exhibit, engine side: everything that touches the game's headers.
 *
 * How the bridge gets into the engine without changing its code: win32/win_main.c is compiled with two names
 * replaced (quake3_idb.vcxproj, per file): its main loop calls idb_com_frame instead of Com_Frame, and its
 * Sys_Error (a dialog that waits for the user) is renamed, so the engine's error calls come here. idb_com_frame
 * registers the console command idb_pump and runs it through the command buffer: the bridge then works inside
 * Com_Frame, where an ERR_DROP of the engine (Com_Error -> longjmp) lands the way the game expects.
 *
 * The scene is a map: the add-on writes maps/idb_scene.bsp (BSP46 with lightmaps) and its textures into the game
 * folder of the host's home (fs_homepath). The bridge loads it as the client does when it enters a level
 * (CL_FlushMemory, re.LoadWorld) without a server or game code, and renders a view the way cgame does
 * (re.BeginFrame, re.RenderScene), executing the renderer's command list (R_SyncRenderThread) before the frame is
 * read back with glReadPixels and swapped (re.EndFrame). The renderer is the game's, unchanged.
 */

#include "../client/client.h"
#include "../win32/win_local.h"
#include "idb_map.h"

#ifdef IDB_GAME_RTCW
#define IDB_ENGINE	"rtcw"
#elif defined(IDB_GAME_ET)
#define IDB_ENGINE	"et"
#else
#define IDB_ENGINE	"quake3"
#endif

void			R_SyncRenderThread (void);		/* renderer/tr_cmds.c: issue the queued commands, no swap */
void			CL_FlushMemory (void);			/* client/cl_main.c */
void			Com_Frame (void);				/* qcommon/common.c (win_main.c calls idb_com_frame) */
void			Com_Quit_f (void);

/* opengl32: the context of the renderer is current on this thread (r_smp 0) */
#define GL_COLOR_BUFFER_BIT	0x00004000
#define GL_SCISSOR_TEST		0x0C11
#define GL_RGBA				0x1908
#define GL_UNSIGNED_BYTE	0x1401
#define GL_BACK				0x0405
#define GL_PACK_ALIGNMENT	0x0D05
void __stdcall glClearColor (float r, float g, float b, float a);
void __stdcall glClear (unsigned int mask);
void __stdcall glScissor (int x, int y, int w, int h);
void __stdcall glEnable (unsigned int cap);
void __stdcall glReadBuffer (unsigned int mode);
void __stdcall glPixelStorei (unsigned int pname, int param);
void __stdcall glReadPixels (int x, int y, int w, int h, unsigned int format, unsigned int type, void *pixels);
void __stdcall glFinish (void);

/* The GL_EXTENSIONS string of a driver of today is several kilobytes longer than the buffers of 1999-2003:
   win_glimp.c copies it into glConfig.extensions_string (4096 bytes in RTCW and ET) and tr_init.c prints it through
   a 4096-byte vsprintf buffer, which overflows the stack (RTCW dies in R_Init). As the drivers' "extension limit"
   for old games does, the engine is given a short string: the extensions its code looks for (all of them, those the
   driver has) and nothing else. Only the copy of that string goes through here (win_glimp.c is compiled with
   Q_strncpyz=idb_Q_strncpyz); every other copy is Q_strncpyz itself. */
extern glconfig_t	glConfig;
static const char	*idb_known_ext[] = {
	"GL_ARB_multitexture", "GL_EXT_texture_env_add", "GL_EXT_compiled_vertex_array", "GL_EXT_texture_compression_s3tc",
	"GL_S3_s3tc", "GL_EXT_texture_filter_anisotropic", "GL_NV_fog_distance", "GL_ATI_pn_triangles",
	"WGL_3DFX_gamma_control", "WGL_EXT_swap_control", NULL
};

static qboolean idb_has_ext (const char *list, const char *name)
{
	size_t		n = strlen (name);
	const char	*p = list;

	while ((p = strstr (p, name)) != NULL) {
		if ((p == list || p[-1] == ' ') && (p[n] == 0 || p[n] == ' '))
			return qtrue;
		p += n;
	}
	return qfalse;
}

void idb_Q_strncpyz (char *dest, const char *src, int destsize)
{
	int		i, len = 0;

	if (dest != glConfig.extensions_string || !src) {
		Q_strncpyz (dest, src, destsize);
		return;
	}
	dest[0] = 0;
	for (i = 0; idb_known_ext[i]; i++) {
		int n = (int)strlen (idb_known_ext[i]);
		if (!idb_has_ext (src, idb_known_ext[i]) || len + n + 2 > destsize)
			continue;
		if (len)
			dest[len++] = ' ';
		memcpy (dest + len, idb_known_ext[i], n + 1);
		len += n;
	}
}

static qboolean	idb_registered;
static qboolean	idb_world_ready;
static char		idb_world_name[64];

static void idb_pump_f (void)
{
	idbm_bridge_pump ();
	Cbuf_AddText ("wait\nidb_pump\n");
}

/* win_main.c's main loop calls this instead of Com_Frame (quake3_idb.vcxproj: /DCom_Frame=idb_com_frame) */
void idb_com_frame (void)
{
	if (!idb_registered)
	{
		idb_registered = qtrue;
		Cvar_Get ("idb_port", "47101", 0);
		Cmd_AddCommand ("idb_pump", idb_pump_f);
		Cbuf_AddText ("idb_pump\n");
	}
	Com_Frame ();
}

/* the engine's fatal errors (Com_Error ERR_FATAL and friends): win_main.c's own Sys_Error opens a dialog and waits for
   the user; a host started by Blender tells the client, writes idb_error.txt in its home and exits */
void QDECL Sys_Error (const char *error, ...)
{
	va_list		argptr;
	char		text[4096];
	char		path[MAX_OSPATH];
	FILE		*f;
	const char	*home;

	va_start (argptr, error);
#ifdef IDB_GAME_ET
	Q_vsnprintf (text, sizeof (text) - 1, error, argptr);	/* ET's q_shared.h forbids _vsnprintf */
#else
	_vsnprintf (text, sizeof (text) - 1, error, argptr);
#endif
	va_end (argptr);
	text[sizeof (text) - 1] = 0;

	home = Cvar_VariableString ("fs_homepath");
	Com_sprintf (path, sizeof (path), "%s%sidb_error.txt", home, home[0] ? "/" : "");
	f = fopen (path, "w");
	if (f)
	{
		fprintf (f, "%s\n", text);
		fclose (f);
	}
	idbm_bridge_fatal (text);
	idbm_bridge_shutdown ();
	timeEndPeriod (1);
	exit (1);
}

const char *idbm_engine_name (void)		{ return IDB_ENGINE; }
const char *idbm_renderer_name (void)	{ return "gl"; }
int idbm_bsp_version (void)				{ return BSP_VERSION; }

const char *idbm_gl_string (int which)
{
	switch (which)
	{
	case 0:		return cls.glconfig.vendor_string;
	case 1:		return cls.glconfig.renderer_string;
	default:	return cls.glconfig.version_string;
	}
}

const char *idbm_gamedir (void)
{
	static char	dir[MAX_OSPATH];
	const char	*game = Cvar_VariableString ("fs_game");
	Com_sprintf (dir, sizeof (dir), "%s/%s", Cvar_VariableString ("fs_homepath"), game[0] ? game : BASEGAME);
	return dir;
}

void idbm_console (const char *line)
{
	Cbuf_AddText ((char *)line);
	Cbuf_AddText ("\n");
}

void idbm_cvar_set (const char *name, const char *value)
{
	Cvar_Set (name, value);
}

const char *idbm_cvar_get (const char *name)
{
	return Cvar_VariableString (name);
}

void idbm_print (const char *text)
{
	Com_Printf ("%s", text);
}

/* The map is loaded as the client loads its level (CL_FlushMemory: the renderer, sound and UI restart on a clear
   hunk; re.LoadWorld), without a server: nothing but the renderer needs it. An error of the loader is an ERR_DROP of
   the engine: Com_Error records it in com_errorMessage and returns to Com_Frame; the bridge reports it next frame. */
const char *idbm_load_world (const char *name)
{
	static char	err[512];
	char		path[MAX_QPATH];

	Com_sprintf (path, sizeof (path), "maps/%s.bsp", name);
	if (FS_ReadFile (path, NULL) <= 0)
	{
		Com_sprintf (err, sizeof (err), "no map %s in %s", path, idbm_gamedir ());
		return err;
	}
	idb_world_ready = qfalse;
	idb_world_name[0] = 0;
	Cvar_Set ("com_errorMessage", "");
	CL_FlushMemory ();
	re.LoadWorld (path);
	Q_strncpyz (idb_world_name, name, sizeof (idb_world_name));
	idb_world_ready = qtrue;
	return NULL;
}

const char *idbm_last_error (void)
{
	return Cvar_VariableString ("com_errorMessage");
}

int idbm_map_ready (void)
{
	return idb_world_ready && cls.rendererStarted;
}

const char *idbm_map_name (void)
{
	return idb_world_ready ? idb_world_name : "";
}

void idbm_window_size (int *w, int *h)
{
	*w = cls.glconfig.vidWidth;
	*h = cls.glconfig.vidHeight;
}

/* a larger frame than the window: r_mode -1 with r_customwidth/height and vid_restart (the renderer starts again
   with a new window), then the world is loaded again */
int idbm_set_window_size (int w, int h)
{
	char	name[64];

	w = (w + 63) & ~63;
	h = (h + 63) & ~63;
	Com_Printf ("[idb] window %dx%d -> %dx%d (vid_restart)\n", cls.glconfig.vidWidth, cls.glconfig.vidHeight, w, h);
	Cvar_Set ("r_mode", "-1");
	Cvar_Set ("r_customwidth", va ("%d", w));
	Cvar_Set ("r_customheight", va ("%d", h));
	Cbuf_ExecuteText (EXEC_NOW, "vid_restart\n");
	if (idb_world_ready)
	{
		Q_strncpyz (name, idb_world_name, sizeof (name));
		idbm_load_world (name);
	}
	return cls.glconfig.vidWidth >= w && cls.glconfig.vidHeight >= h;
}

void idbm_quit (void)
{
	Com_Quit_f ();
}

/* The engine window must stay a visible window (a hidden one has no pixels to read back on some drivers): moved off
   the desktop, out of the taskbar, as the Doom 3 host does. +set idb_show 1 keeps it where it is (debugging). */
void idbm_hide_window (void)
{
	HWND	hwnd = g_wv.hWnd;
	RECT	r;
	int		vx;
	LONG	ex;

	if (!hwnd || !IsWindow (hwnd) || Cvar_VariableIntegerValue ("idb_show"))
		return;
	GetWindowRect (hwnd, &r);
	vx = GetSystemMetrics (SM_XVIRTUALSCREEN) + GetSystemMetrics (SM_CXVIRTUALSCREEN);
	if (r.left >= vx)
		return;
	ex = GetWindowLong (hwnd, GWL_EXSTYLE);
	if (!(ex & WS_EX_TOOLWINDOW))
	{
		ShowWindow (hwnd, SW_HIDE);
		SetWindowLong (hwnd, GWL_EXSTYLE, (ex | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW);
		ShowWindow (hwnd, SW_SHOWNOACTIVATE);
	}
	SetWindowPos (hwnd, HWND_BOTTOM, vx + 64, GetSystemMetrics (SM_YVIRTUALSCREEN), 0, 0, SWP_NOSIZE | SWP_NOACTIVATE);
}

int idbm_render (int w, int h, const float origin[3], const float axis[9], float fov_x, const float clear[3],
				 int time_ms, unsigned char *rgba)
{
	refdef_t	rd;
	float		x;
	int			H = cls.glconfig.vidHeight;

	if (!idbm_map_ready () || w > cls.glconfig.vidWidth || h > H)
		return 0;
	if (fov_x < 1)		fov_x = 1;
	if (fov_x > 170)	fov_x = 170;

	R_SyncRenderThread ();			/* nothing of the engine's own frame is left in the queue */
	re.BeginFrame (STEREO_CENTER);
	re.ClearScene ();
	Com_Memset (&rd, 0, sizeof (rd));
	rd.x = 0;
	rd.y = 0;
	rd.width = w;
	rd.height = h;
	rd.fov_x = fov_x;
	x = w / tan (fov_x / 360 * M_PI);			/* as CG_CalcFov */
	rd.fov_y = atan2 (h, x) * 360 / M_PI;
	VectorCopy (origin, rd.vieworg);
	VectorCopy (axis + 0, rd.viewaxis[0]);
	VectorCopy (axis + 3, rd.viewaxis[1]);
	VectorCopy (axis + 6, rd.viewaxis[2]);
	rd.time = time_ms;
	re.RenderScene (&rd);

	/* the levels of the game cover the whole view (or a sky does), so the back end clears only depth: where the scene
	   has nothing, the background colour of the Blender world (the bridge clears, the renderer is not changed) */
	glScissor (0, H - h, w, h);
	glClearColor (clear[0], clear[1], clear[2], 1.0f);
	glClear (GL_COLOR_BUFFER_BIT);
	R_SyncRenderThread ();			/* the queued view: RB_DrawSurfs into the back buffer */

	glFinish ();
	glPixelStorei (GL_PACK_ALIGNMENT, 1);
	glReadBuffer (GL_BACK);
	glReadPixels (0, H - h, w, h, GL_RGBA, GL_UNSIGNED_BYTE, rgba);
	re.EndFrame (NULL, NULL);
	return 1;
}

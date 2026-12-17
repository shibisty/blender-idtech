/*
 * idb_q2_glue.c - the engine side of the idTech museum bridge for Quake 2 (GPL release 2001, 3.21): quake2_idb.exe
 * with the game's own OpenGL refresh, ref_gl.dll, built from its sources unchanged.
 *
 * The bridge comes into quake2.exe through names replaced when two files of the engine are compiled
 * (quake2_idb.vcxproj), the engine's code is not changed:
 *   win32\sys_win.c  Qcommon_Init -> idb_qcommon_init, Qcommon_Frame -> idb_qcommon_frame, Sys_Error -> idb_win_Sys_Error
 *   win32\vid_dll.c  GetProcAddress -> idb_GetProcAddress (the refresh's GetRefAPI goes through the bridge)
 * idb_qcommon_frame queues the idb_pump console command, so the protocol (hosts\common\idb_map_bridge.cpp) runs
 * inside Qcommon_Frame, under its setjmp: an ERR_DROP of the map loader returns there as for the game's own maps.
 * The scene is the map maps/idb_scene.bsp written by the add-on; it is loaded the way the client loads a level
 * (re.BeginRegistration) without a server and drawn the way V_RenderView draws one (re.RenderFrame), the back buffer
 * read before re.EndFrame swaps it.
 */
#include "../client/client.h"
#include "../win32/winquake.h"
#include "idb_map.h"

void	Qcommon_Init (int argc, char **argv);
void	Qcommon_Frame (int msec);
void	VID_CheckChanges (void);

/* vid_dll.c: the table of the gl_mode window sizes; the bridge writes its last entry (the size of the F12 frame) */
typedef struct vidmode_s
{
	const char	*description;
	int			width, height;
	int			mode;
} vidmode_t;
extern vidmode_t	vid_modes[];
#define IDB_MODE	9

/* opengl32: the context of the refresh is current on this thread */
#define GL_COLOR_BUFFER_BIT	0x00004000
#define GL_SCISSOR_TEST		0x0C11
#define GL_RGBA				0x1908
#define GL_UNSIGNED_BYTE	0x1401
#define GL_BACK				0x0405
#define GL_PACK_ALIGNMENT	0x0D05
#define GL_VENDOR			0x1F00
#define GL_RENDERER			0x1F01
#define GL_VERSION			0x1F02
void __stdcall glClearColor (float r, float g, float b, float a);
void __stdcall glClear (unsigned int mask);
void __stdcall glScissor (int x, int y, int w, int h);
void __stdcall glEnable (unsigned int cap);
void __stdcall glDisable (unsigned int cap);
void __stdcall glReadBuffer (unsigned int mode);
void __stdcall glPixelStorei (unsigned int pname, int param);
void __stdcall glReadPixels (int x, int y, int w, int h, unsigned int format, unsigned int type, void *pixels);
void __stdcall glFinish (void);
const unsigned char * __stdcall glGetString (unsigned int name);

static qboolean		idb_registered;
static qboolean		idb_world_ready;
static char			idb_world_name[64];
static lightstyle_t	idb_styles[MAX_LIGHTSTYLES];

/* ------------------------------------------------------------------------------------------------------------- */

/* The window of the refresh is made at the size of gl_mode's entry of vid_modes, which comes before the first
   frame: the size asked on the command line (+set idb_width W +set idb_height H, gl_mode 9) goes into the table
   before Qcommon_Init starts the refresh. */
void idb_qcommon_init (int argc, char **argv)
{
	int		i;

	for (i = 0; i < argc - 2; i++)
	{
		if (!Q_stricmp (argv[i], "+set") && !Q_stricmp (argv[i + 1], "idb_width") && i + 2 < argc)
			vid_modes[IDB_MODE].width = atoi (argv[i + 2]);
		if (!Q_stricmp (argv[i], "+set") && !Q_stricmp (argv[i + 1], "idb_height") && i + 2 < argc)
			vid_modes[IDB_MODE].height = atoi (argv[i + 2]);
	}
	vid_modes[IDB_MODE].description = "Mode 9: idTech museum frame";
	Qcommon_Init (argc, argv);
}

static void idb_pump_f (void)
{
	idbm_bridge_pump ();
}

/* sys_win.c's main loop calls this instead of Qcommon_Frame */
void idb_qcommon_frame (int msec)
{
	if (!idb_registered)
	{
		int i;

		idb_registered = true;
		Cvar_Get ("idb_port", "47101", 0);
		Cvar_Get ("idb_show", "0", 0);
		Cmd_AddCommand ("idb_pump", idb_pump_f);
		for (i = 0; i < MAX_LIGHTSTYLES; i++)
		{
			idb_styles[i].rgb[0] = idb_styles[i].rgb[1] = idb_styles[i].rgb[2] = 1.0f;
			idb_styles[i].white = 3.0f;
		}
	}
	Cbuf_AddText ("idb_pump\n");
	Qcommon_Frame (msec);
}

/* The refresh prints GL_EXTENSIONS through ri.Con_Printf, which vid_dll.c formats with vsprintf into a 4096-byte
   buffer: the string of a driver of today is longer and the stack is overwritten. Con_Printf of the refresh is given
   a printf that cuts the text at the size of that buffer (the refresh itself and its use of the string are as they
   are). vid_dll.c is compiled with GetProcAddress=idb_GetProcAddress for this: GetRefAPI is the only name it asks. */
static void		(*idb_con_printf) (int print_level, char *str, ...);
static GetRefAPI_t	idb_get_ref_api;

static void idb_ref_printf (int print_level, char *fmt, ...)
{
	va_list		argptr;
	char		msg[4000];

	va_start (argptr, fmt);
	_vsnprintf (msg, sizeof (msg) - 1, fmt, argptr);
	va_end (argptr);
	msg[sizeof (msg) - 1] = 0;
	idb_con_printf (print_level, "%s", msg);
}

static refexport_t idb_ref_api (refimport_t rimp)
{
	idb_con_printf = rimp.Con_Printf;
	rimp.Con_Printf = idb_ref_printf;
	return idb_get_ref_api (rimp);
}

FARPROC WINAPI idb_GetProcAddress (HMODULE module, LPCSTR name)
{
	FARPROC	p = GetProcAddress (module, name);

	if (p && !strcmp (name, "GetRefAPI"))
	{
		idb_get_ref_api = (GetRefAPI_t)p;
		return (FARPROC)idb_ref_api;
	}
	return p;
}

/* the engine's fatal errors: sys_win.c's own Sys_Error opens a dialog and waits for the user; a host started by
   Blender tells the client, writes idb_error.txt in its game folder and exits */
void Sys_Error (char *error, ...)
{
	va_list		argptr;
	char		text[4096];
	char		path[MAX_OSPATH];
	FILE		*f;

	va_start (argptr, error);
	_vsnprintf (text, sizeof (text) - 1, error, argptr);
	va_end (argptr);
	text[sizeof (text) - 1] = 0;

	Com_sprintf (path, sizeof (path), "%s/idb_error.txt", FS_Gamedir ());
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

/* ------------------------------------------------------------------------------------------------------------- */

const char *idbm_engine_name (void)		{ return "quake2"; }
const char *idbm_renderer_name (void)	{ return "gl"; }
int idbm_bsp_version (void)				{ return BSPVERSION; }

const char *idbm_gl_string (int which)
{
	const unsigned char	*s = glGetString (which == 0 ? GL_VENDOR : which == 1 ? GL_RENDERER : GL_VERSION);
	return s ? (const char *)s : "";
}

const char *idbm_gamedir (void)
{
	return FS_Gamedir ();
}

void idbm_console (const char *line)
{
	Cbuf_AddText ((char *)line);
	Cbuf_AddText ("\n");
}

void idbm_cvar_set (const char *name, const char *value)
{
	Cvar_Set ((char *)name, (char *)value);
}

const char *idbm_cvar_get (const char *name)
{
	return Cvar_VariableString ((char *)name);
}

void idbm_print (const char *text)
{
	Com_Printf ("%s", text);
}

/* The map is loaded as the client loads its level (CL_PrepRefresh: re.BeginRegistration, re.RegisterModel of the
   world, its configstring CS_MODELS+1, which keeps it and its images through re.EndRegistration),
   without a server: nothing but the refresh needs it. flushmap 1: the map of the same name is read again (the add-on
   rewrites it). An error of the loader is an ERR_DROP: it returns to Qcommon_Frame and the bridge reports it. */
const char *idbm_load_world (const char *name)
{
	static char	err[512];
	char		path[MAX_QPATH];

	Com_sprintf (path, sizeof (path), "maps/%s.bsp", name);
	if (FS_LoadFile (path, NULL) <= 0)
	{
		Com_sprintf (err, sizeof (err), "no map %s in %s", path, FS_Gamedir ());
		return err;
	}
	idb_world_ready = false;
	idb_world_name[0] = 0;
	Cvar_Set ("flushmap", "1");
	re.BeginRegistration ((char *)name);
	{
		char	full[MAX_QPATH];
		Com_sprintf (full, sizeof (full), "maps/%s.bsp", name);
		re.RegisterModel (full);
	}
	re.EndRegistration ();
	strncpy (idb_world_name, name, sizeof (idb_world_name) - 1);
	idb_world_ready = true;
	return NULL;
}

const char *idbm_last_error (void)
{
	return "the refresh dropped the map (ERR_DROP): see baseq2/qconsole.log in runtime/quake2/home";
}

int idbm_map_ready (void)
{
	return idb_world_ready;
}

const char *idbm_map_name (void)
{
	return idb_world_ready ? idb_world_name : "";
}

void idbm_window_size (int *w, int *h)
{
	*w = viddef.width;
	*h = viddef.height;
}

/* a larger frame than the window: the entry of gl_mode 9 gets the size and the refresh starts again (vid_ref
   modified, VID_CheckChanges: a new window), then the world is loaded again */
int idbm_set_window_size (int w, int h)
{
	char	name[64];

	w = (w + 63) & ~63;
	h = (h + 63) & ~63;
	Com_Printf ("[idb] window %dx%d -> %dx%d (refresh restart)\n", viddef.width, viddef.height, w, h);
	vid_modes[IDB_MODE].width = w;
	vid_modes[IDB_MODE].height = h;
	Cvar_Set ("gl_mode", va ("%d", IDB_MODE));
	Cvar_Get ("vid_ref", "gl", CVAR_ARCHIVE)->modified = true;
	VID_CheckChanges ();
	if (idb_world_ready)
	{
		strncpy (name, idb_world_name, sizeof (name) - 1);
		name[sizeof (name) - 1] = 0;
		idbm_load_world (name);
	}
	return viddef.width >= w && viddef.height >= h;
}

void idbm_quit (void)
{
	Com_Quit ();
}

/* The engine window must stay a visible window (a hidden one has no pixels to read back on some drivers): moved off
   the desktop, out of the taskbar, as the other hosts do. +set idb_show 1 keeps it where it is (debugging). */
void idbm_hide_window (void)
{
	HWND	hwnd = cl_hwnd;
	RECT	r;
	int		vx;
	LONG	ex;

	if (!hwnd || !IsWindow (hwnd) || Cvar_VariableValue ("idb_show"))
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

/* the view axes of the add-on (forward, left, up) -> the angles of Quake 2 (AngleVectors: pitch down, yaw, roll) */
static void idb_axis_to_angles (const float axis[9], float angles[3])
{
	const float	*f = axis, *l = axis + 3, *u = axis + 6;
	float		fz = f[2];

	if (fz > 1)		fz = 1;
	if (fz < -1)	fz = -1;
	angles[PITCH] = (float)(-asin (fz) * 180 / M_PI);
	angles[YAW] = (float)(atan2 (f[1], f[0]) * 180 / M_PI);
	angles[ROLL] = (float)(atan2 (l[2], u[2]) * 180 / M_PI);
}

int idbm_render (int w, int h, const float origin[3], const float axis[9], float fov_x, const float clear[3],
				 int time_ms, unsigned char *rgba)
{
	refdef_t	rd;
	float		x;
	int			H = viddef.height;

	if (!idbm_map_ready () || w > viddef.width || h > H)
		return 0;
	if (fov_x < 1)		fov_x = 1;
	if (fov_x > 170)	fov_x = 170;

	re.BeginFrame (0);
	/* where the scene has nothing, the background colour of the Blender world (R_Clear of the refresh clears depth
	   only: gl_clear 0) */
	glEnable (GL_SCISSOR_TEST);
	glScissor (0, H - h, w, h);
	glClearColor (clear[0], clear[1], clear[2], 1.0f);
	glClear (GL_COLOR_BUFFER_BIT);
	glDisable (GL_SCISSOR_TEST);

	memset (&rd, 0, sizeof (rd));
	rd.x = 0;
	rd.y = 0;
	rd.width = w;
	rd.height = h;
	rd.fov_x = fov_x;
	x = w / (float)tan (fov_x / 360 * M_PI);			/* as CalcFov of cl_view.c */
	rd.fov_y = (float)(atan (h / x) * 360 / M_PI);
	VectorCopy (origin, rd.vieworg);
	idb_axis_to_angles (axis, rd.viewangles);
	rd.time = time_ms * 0.001f;
	rd.lightstyles = idb_styles;
	re.RenderFrame (&rd);

	glFinish ();
	glPixelStorei (GL_PACK_ALIGNMENT, 1);
	glReadBuffer (GL_BACK);
	glReadPixels (0, H - h, w, h, GL_RGBA, GL_UNSIGNED_BYTE, rgba);
	re.EndFrame ();
	return 1;
}

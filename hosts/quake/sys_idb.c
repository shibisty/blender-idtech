/*
 * IDB bridge for the Quake exhibit: system driver without a window, a console or dialogs (instead of sys_win.c).
 *
 * sys_win.c of WinQuake shows a splash dialog, caps the heap at 16 MB, answers Sys_Error with a message box and needs
 * the assembler FPU helpers (sys_wina.s). A host started by Blender needs none of that: errors go to the bridge's
 * client and to idb_error.txt, the heap is -heapsize (KB, 256 MB by default) and the main loop is the engine's
 * Host_Frame. The file functions are the ones of sys_win.c. The renderer and the game code are unchanged.
 */

#include "quakedef.h"
#include <windows.h>
#include <direct.h>
#include <errno.h>
#include "idb_quake.h"

#if defined(_WIN64)
#define IDB_DEFAULT_HEAP	(1024 * 1024 * 1024)	/* x64: the renderer's surfaces and edges of large maps */
#else
#define IDB_DEFAULT_HEAP	(256 * 1024 * 1024)
#endif
#define IDB_MIN_HEAP		(16 * 1024 * 1024)

qboolean	isDedicated = false;

static double	idb_pfreq;
static LONGLONG	idb_pstart;
static qboolean	idb_in_error;

/*
===============================================================================
FILE IO (as sys_win.c)
===============================================================================
*/

#define	MAX_HANDLES		32
static FILE	*sys_handles[MAX_HANDLES];

static int findhandle (void)
{
	int		i;

	for (i = 1; i < MAX_HANDLES; i++)
		if (!sys_handles[i])
			return i;
	Sys_Error ("out of handles");
	return -1;
}

static int idb_filelength (FILE *f)
{
	int		pos, end;

	pos = ftell (f);
	fseek (f, 0, SEEK_END);
	end = ftell (f);
	fseek (f, pos, SEEK_SET);
	return end;
}

int Sys_FileOpenRead (char *path, int *hndl)
{
	FILE	*f;
	int		i;

	i = findhandle ();
	f = fopen (path, "rb");
	if (!f)
	{
		*hndl = -1;
		return -1;
	}
	sys_handles[i] = f;
	*hndl = i;
	return idb_filelength (f);
}

int Sys_FileOpenWrite (char *path)
{
	FILE	*f;
	int		i;

	i = findhandle ();
	f = fopen (path, "wb");
	if (!f)
		Sys_Error ("Error opening %s: %s", path, strerror (errno));
	sys_handles[i] = f;
	return i;
}

void Sys_FileClose (int handle)
{
	fclose (sys_handles[handle]);
	sys_handles[handle] = NULL;
}

void Sys_FileSeek (int handle, int position)
{
	fseek (sys_handles[handle], position, SEEK_SET);
}

int Sys_FileRead (int handle, void *dest, int count)
{
	return (int)fread (dest, 1, count, sys_handles[handle]);
}

int Sys_FileWrite (int handle, void *data, int count)
{
	return (int)fwrite (data, 1, count, sys_handles[handle]);
}

int	Sys_FileTime (char *path)
{
	FILE	*f = fopen (path, "rb");

	if (!f)
		return -1;
	fclose (f);
	return 1;
}

void Sys_mkdir (char *path)
{
	_mkdir (path);
}

/*
===============================================================================
SYSTEM IO
===============================================================================
*/

void Sys_MakeCodeWriteable (unsigned long startaddr, unsigned long length)
{
	/* only the assembler span drawers patch themselves; this build has none */
}

/* FPU precision and exception helpers: assembler in sys_wina.s; the C path of the renderer does not need them */
void Sys_SetFPCW (void) {}
void Sys_PushFPCW_SetHigh (void) {}
void Sys_PopFPCW (void) {}
void Sys_LowFPPrecision (void) {}
void Sys_HighFPPrecision (void) {}
void MaskExceptions (void) {}

static void idb_write_error (const char *text)
{
	FILE *f = fopen ("idb_error.txt", "w");		/* in the working directory: runtime\quake\home */

	if (f)
	{
		fprintf (f, "%s\n", text);
		fclose (f);
	}
}

void Sys_Error (char *error, ...)
{
	va_list		argptr;
	char		text[1024];

	va_start (argptr, error);
	_vsnprintf (text, sizeof (text) - 1, error, argptr);
	va_end (argptr);
	text[sizeof (text) - 1] = 0;

	idb_write_error (text);
	OutputDebugStringA (text);
	if (!idb_in_error)
	{
		idb_in_error = true;
		idbq_bridge_fatal (text);
		Host_Shutdown ();
	}
	exit (1);
}

void Sys_Printf (char *fmt, ...)
{
	va_list		argptr;
	char		text[1024];

	va_start (argptr, fmt);
	_vsnprintf (text, sizeof (text) - 1, fmt, argptr);
	va_end (argptr);
	text[sizeof (text) - 1] = 0;
	OutputDebugStringA (text);
}

void Sys_Quit (void)
{
	Host_Shutdown ();
	idbq_bridge_shutdown ();
	exit (0);
}

double Sys_FloatTime (void)
{
	LARGE_INTEGER	t;

	QueryPerformanceCounter (&t);
	return (double)(t.QuadPart - idb_pstart) / idb_pfreq + 1.0;
}

char *Sys_ConsoleInput (void)
{
	return NULL;
}

void Sys_Sleep (void)
{
	Sleep (1);
}

void Sys_SendKeyEvents (void)
{
	MSG		msg;

	while (PeekMessage (&msg, NULL, 0, 0, PM_REMOVE))
	{
		TranslateMessage (&msg);
		DispatchMessage (&msg);
	}
}

void Sys_Init (void)
{
}

/*
===============================================================================
MAIN
===============================================================================
*/

static quakeparms_t	parms;
static char			idb_cwd[MAX_OSPATH];

int WINAPI WinMain (HINSTANCE hInstance, HINSTANCE hPrevInstance, LPSTR lpCmdLine, int nCmdShow)
{
	LARGE_INTEGER	f;
	double			time, oldtime, newtime;
	int				t;

	SetErrorMode (SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX);
	QueryPerformanceFrequency (&f);
	idb_pfreq = (double)f.QuadPart;
	QueryPerformanceCounter (&f);
	idb_pstart = f.QuadPart;

	if (!GetCurrentDirectoryA (sizeof (idb_cwd), idb_cwd))
		Sys_Error ("Couldn't determine current directory");
	if (idb_cwd[strlen (idb_cwd) - 1] == '\\' || idb_cwd[strlen (idb_cwd) - 1] == '/')
		idb_cwd[strlen (idb_cwd) - 1] = 0;

	memset (&parms, 0, sizeof (parms));
	parms.basedir = idb_cwd;		/* -basedir: the game folder with id1\pak0.pak (COM_InitFilesystem) */
	parms.cachedir = NULL;
	parms.argc = __argc;
	parms.argv = __argv;
	COM_InitArgv (parms.argc, parms.argv);
	parms.argc = com_argc;
	parms.argv = com_argv;

	parms.memsize = IDB_DEFAULT_HEAP;
	t = COM_CheckParm ("-heapsize");
	if (t && t < com_argc - 1)
		parms.memsize = Q_atoi (com_argv[t + 1]) * 1024;
	if (parms.memsize > 0x7f000000 || parms.memsize < 0)		/* the hunk counts in int */
		parms.memsize = 0x7f000000;
	if (parms.memsize < IDB_MIN_HEAP)
		parms.memsize = IDB_MIN_HEAP;
	/* one contiguous block in a 32-bit process: the address space can be fragmented (DLLs, ASLR), so a smaller
	   heap is tried before giving up (03.12: 256 MB failed once and worked on the next start) */
	parms.membase = NULL;
	while (!parms.membase && parms.memsize >= IDB_MIN_HEAP)
	{
		parms.membase = VirtualAlloc (NULL, parms.memsize, MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE);
		if (!parms.membase)
			parms.memsize -= 32 * 1024 * 1024;
	}
	if (!parms.membase)
		Sys_Error ("Not enough memory free (-heapsize %d)", parms.memsize >> 10);

	Sys_Init ();
	Host_Init (&parms);

	oldtime = Sys_FloatTime ();
	for (;;)
	{
		newtime = Sys_FloatTime ();
		time = newtime - oldtime;
		if (time < 1.0 / 250.0)
		{
			Sleep (1);
			continue;
		}
		Host_Frame (time);
		oldtime = newtime;
	}
	return 0;
}

/*
 * IDB bridge for the exhibits whose scene is a map (Quake 2, Quake III Arena, RTCW, Enemy Territory): the boundary
 * between the engine (C, the game's headers) and the bridge server (C++, idb_map_bridge.cpp, hosts/common).
 * The game's headers do not compile as C++ (qboolean, enum {qfalse, qtrue} and friends), so the C++ side sees only
 * these functions; each exhibit implements them in its glue file (hosts/<exhibit>/idb_*_glue.c).
 *
 * The add-on writes the scene as a map of the game (<gamedir>/maps/idb_scene.bsp, textures next to it) and sends
 * "stage"; the glue loads it as the renderer's world, the way the client does when it enters a level (no server,
 * no game code), and renders views of it with the game's renderer.
 */
#ifndef IDB_MAP_H
#define IDB_MAP_H

#ifdef __cplusplus
extern "C" {
#endif

/* ---- engine side (glue), called by the bridge on the engine thread ---- */

const char *	idbm_engine_name (void);			/* "quake3", "rtcw", "et", "quake2" */
const char *	idbm_renderer_name (void);			/* "gl" */
const char *	idbm_gl_string (int which);			/* 0 vendor, 1 renderer, 2 version */
const char *	idbm_gamedir (void);				/* where maps/<name>.bsp is written by the add-on */
int				idbm_bsp_version (void);			/* 46, 47, 38 */
void			idbm_console (const char *line);	/* Cbuf_AddText + "\n" */
void			idbm_cvar_set (const char *name, const char *value);
const char *	idbm_cvar_get (const char *name);	/* "" if there is no such cvar */
void			idbm_print (const char *text);
const char *	idbm_load_world (const char *name);	/* maps/<name>.bsp as the world; NULL or an error */
int				idbm_map_ready (void);
const char *	idbm_map_name (void);
void			idbm_window_size (int *w, int *h);	/* the frame can be at most this (the window) */
int				idbm_set_window_size (int w, int h);	/* grow the window (vid_restart, the world is reloaded) */
void			idbm_quit (void);
/* the frame: the loaded world from origin with axis (rows forward, left, up; Z up, as in the game), fov_x degrees,
   into the top-left w x h of the window; clear: background colour (RGB 0..1) where the world has nothing.
   rgba: w * h * 4 bytes, rows bottom-up (glReadPixels). Returns 0 on error. */
int				idbm_render (int w, int h, const float origin[3], const float axis[9], float fov_x,
							 const float clear[3], int time_ms, unsigned char *rgba);
void			idbm_hide_window (void);
/* the last error of the engine (ERR_DROP: com_errorMessage), "" if none: a command that never returned (the engine
   jumped back to its frame loop) is answered with it on the next pump */
const char *	idbm_last_error (void);

/* ---- bridge side (idb_map_bridge.cpp), called by the glue ---- */

void			idbm_bridge_pump (void);			/* once a frame, from a console command run by the engine */
void			idbm_bridge_fatal (const char *text);	/* Sys_Error: tell the client before the process exits */
void			idbm_bridge_shutdown (void);
int				idbm_bridge_port (void);			/* idb_port, default 47101 */

#ifdef __cplusplus
}
#endif

#endif

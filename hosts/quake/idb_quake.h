/*
 * IDB bridge for the Quake exhibit: the boundary between the engine (C, quakedef.h) and the bridge server (C++,
 * hosts/common). quakedef.h does not compile as C++ (enum {false, true}), so the C++ side sees only these functions.
 * Engine side: idb_quake_glue.c; bridge side: idb_quake_bridge.cpp.
 */
#ifndef IDB_QUAKE_H
#define IDB_QUAKE_H

#ifdef __cplusplus
extern "C" {
#endif

/* ---- engine side (idb_quake_glue.c), called by the bridge on the engine thread ---- */

const char *	idbq_engine_name (void);			/* "quake" */
const char *	idbq_gamedir (void);				/* com_gamedir: where maps/idb_scene.bsp is read from */
void			idbq_console (const char *line);	/* Cbuf_AddText + "\n" */
void			idbq_cvar_set (const char *name, const char *value);
const char *	idbq_cvar_get (const char *name);	/* "" if there is no such cvar */
void			idbq_print (const char *text);		/* Con_Printf */
const char *	idbq_load_world (const char *name);	/* <gamedir>/maps/<name>.bsp as the world; NULL or an error */
int				idbq_map_ready (void);				/* a world is loaded */
const char *	idbq_map_name (void);				/* sv.name or "" */
int				idbq_max_width (void);				/* MAXWIDTH of the renderer */
int				idbq_max_height (void);
int				idbq_max_leafs (void);				/* MAX_MAP_LEAFS: 8192 */
int				idbq_pointer_bits (void);			/* 32 (the game is a 32-bit program) */
void			idbq_quit (void);					/* Host_Shutdown, exit */
/* renders one view of the loaded world with r_refdef at w x h (clamped to the renderer's limits, the actual size
   is returned in *w, *h) and copies it as 8-bit RGB, rows top-down, through the palette pal (768 bytes; NULL: the
   base palette gfx/palette.lmp). Returns 0 if no world is loaded. */
int				idbq_render (int *w, int *h, const float origin[3], const float angles[3], float fov_x,
							 unsigned char *rgb, int rgb_size);

/* ---- bridge side (idb_quake_bridge.cpp), called by the engine ---- */

void			idbq_bridge_pump (void);			/* console command idb_pump: serve the queued messages */
void			idbq_bridge_fatal (const char *text);	/* Sys_Error: tell the client before the process exits */
void			idbq_bridge_shutdown (void);

#ifdef __cplusplus
}
#endif

#endif

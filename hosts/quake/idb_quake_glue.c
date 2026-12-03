/*
 * IDB bridge for the Quake exhibit, engine side: everything that touches quakedef.h. The renderer is called the way
 * SCR_UpdateScreen / V_RenderView call it (r_refdef, R_ViewChanged, R_RenderView); nothing in it is changed.
 */

#include "quakedef.h"
#include "r_local.h"
#include "idb_quake.h"

extern float	CalcFov (float fov_x, float width, float height);		/* screen.c */
extern qboolean	idb_vid_resize (int w, int h);						/* vid_idb.c */
extern cvar_t	scr_viewsize;											/* screen.c */
extern byte		*r_stack_start;											/* r_main.c */

cvar_t	idb_port = {"idb_port", "47101"};

static qboolean	idb_first_pump = true;

static void idb_pump_f (void)
{
	if (idb_first_pump)
	{
		/* quake.rc runs stuffcmds (this command) and then startdemos: the demo loop would take the client */
		idb_first_pump = false;
		cls.demonum = -1;
	}
	idbq_bridge_pump ();
	Cbuf_AddText ("wait\nidb_pump\n");
}

/* VID_Init (vid_idb.c) calls this: commands and cvars exist by then, the command line is not executed yet */
void idbq_register (void)
{
	Cvar_RegisterVariable (&idb_port);
	Cmd_AddCommand ("idb_pump", idb_pump_f);
}

const char *idbq_engine_name (void)
{
	return "quake";
}

const char *idbq_gamedir (void)
{
	return com_gamedir;
}

void idbq_console (const char *line)
{
	Cbuf_AddText ((char *)line);
	Cbuf_AddText ("\n");
}

void idbq_cvar_set (const char *name, const char *value)
{
	if (Cvar_FindVar ((char *)name))
		Cvar_Set ((char *)name, (char *)value);
}

const char *idbq_cvar_get (const char *name)
{
	return Cvar_FindVar ((char *)name) ? Cvar_VariableString ((char *)name) : "";
}

void idbq_print (const char *text)
{
	Con_Printf ("%s", text);
}

int idbq_map_ready (void)
{
	return sv.active && cls.state == ca_connected && cls.signon == SIGNONS && !cls.demoplayback
		&& cl.worldmodel != NULL;
}

const char *idbq_map_name (void)
{
	return sv.active ? sv.name : "";
}

int idbq_max_width (void)
{
	return MAXWIDTH;
}

int idbq_max_height (void)
{
	return MAXHEIGHT;
}

int idbq_max_leafs (void)
{
	return MAX_MAP_LEAFS;
}

void idbq_quit (void)
{
	Sys_Quit ();
}

int idbq_render (int *w, int *h, const float origin[3], const float angles[3], float fov_x,
				 unsigned char *rgb, int rgb_size)
{
	int		W = *w, H = *h, x, y;
	float	viewsize;
	byte	*stack_start;
	vrect_t	vr;
	byte	*pal = host_basepal;

	if (!idbq_map_ready ())
		return 0;

	/* the renderer's tables are sized MAXWIDTH x MAXHEIGHT: a bigger frame keeps its aspect */
	if (W > MAXWIDTH)	{ H = H * MAXWIDTH / W;		W = MAXWIDTH; }
	if (H > MAXHEIGHT)	{ W = W * MAXHEIGHT / H;	H = MAXHEIGHT; }
	if (W < 320) W = 320;
	if (H < 200) H = 200;
	if (W * H * 3 > rgb_size)
		return 0;
	if (W != (int)vid.width || H != (int)vid.height)
		if (!idb_vid_resize (W, H))
			return 0;

	if (fov_x < 1)		fov_x = 1;
	if (fov_x > 170)	fov_x = 170;
	r_refdef.fov_x = fov_x;
	r_refdef.fov_y = CalcFov (fov_x, (float)W, (float)H);
	sb_lines = 0;
	vr.x = vr.y = 0;
	vr.width = W;
	vr.height = H;
	viewsize = scr_viewsize.value;		/* R_SetVrect shrinks the view below 100 (the player's "screen size") */
	scr_viewsize.value = 100;
	R_ViewChanged (&vr, 0, vid.aspect);
	VectorCopy (origin, r_refdef.vieworg);
	VectorCopy (angles, r_refdef.viewangles);

	/* the renderer draws only what the map covers (no clear: maps of the game are closed); the rest — colour 0 */
	for (y = 0; y < H; y++)
		memset (vid.buffer + y * vid.rowbytes, 0, W);
	/* R_RenderView checks that it runs within 10000 bytes of the stack depth of R_Init (as from Host_Frame);
	   the bridge calls it from a console command, deeper: the check gets this depth */
	stack_start = r_stack_start;
	r_stack_start = (byte *)&viewsize;
	R_RenderView ();
	r_stack_start = stack_start;		/* the engine's own view (SCR_UpdateScreen) checks against its depth again */
	scr_viewsize.value = viewsize;

	for (y = 0; y < H; y++)
	{
		const byte	*src = vid.buffer + y * vid.rowbytes;
		byte		*dst = rgb + y * W * 3;
		for (x = 0; x < W; x++, dst += 3)
		{
			const byte *c = pal + src[x] * 3;
			dst[0] = c[0];
			dst[1] = c[1];
			dst[2] = c[2];
		}
	}
	vid.recalc_refdef = 1;		/* the engine's own view (SCR_CalcRefdef) next frame */
	*w = W;
	*h = H;
	return 1;
}

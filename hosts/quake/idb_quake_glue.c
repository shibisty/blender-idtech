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

/* The map of the scene is loaded by the bridge itself, the way the client gets its world (CL_ParseServerInfo:
   Mod_ForName, cl_entities[0], R_NewMap), without a server, progs.dat or a connection: the exhibit is the renderer.
   BSP2 maps (patch 0003) keep their arrays out of the hunk; the rest of the map (textures, the renderer's
   surfaces and edges of R_NewMap) is on the hunk above idb_hunk_mark and is freed by the next load. */
static int		idb_hunk_mark = -1;
static qboolean	idb_world_ready;
static char		idb_world_name[64];
static model_t	*idb_bmodel;		/* submodel *1 of idb_qbsp maps: the scene as a brush model, drawn as an entity */
static entity_t	idb_bmodel_ent;

extern model_t	*loadmodel;
extern char		loadname[32];
extern model_t	*Mod_FindName (char *name);
extern void		Mod_LoadBrushModel (model_t *mod, void *buffer);

const char *idbq_load_world (const char *name)
{
	static char	err[512];
	char		path[MAX_OSPATH + 64];
	FILE		*f;
	long		size;
	byte		*buf;
	model_t		*mod;

	_snprintf (path, sizeof (path) - 1, "%s/maps/%s.bsp", com_gamedir, name);
	path[sizeof (path) - 1] = 0;
	f = fopen (path, "rb");
	if (!f)
	{
		_snprintf (err, sizeof (err) - 1, "no map %s", path);
		return err;
	}
	fseek (f, 0, SEEK_END);
	size = ftell (f);
	fseek (f, 0, SEEK_SET);
	buf = (byte *)malloc (size > 0 ? size : 1);
	if (!buf || (long)fread (buf, 1, size, f) != size)
	{
		fclose (f);
		free (buf);
		_snprintf (err, sizeof (err) - 1, "cannot read %s", path);
		return err;
	}
	fclose (f);

	idb_world_ready = false;
	cl.worldmodel = NULL;
	cl_entities[0].model = NULL;
	idb_bmodel = NULL;
	cl_numvisedicts = 0;
	D_FlushCaches ();
	Mod_ClearAll ();
	if (idb_hunk_mark < 0)
		idb_hunk_mark = Hunk_LowMark ();
	else
		Hunk_FreeToLowMark (idb_hunk_mark);

	mod = Mod_FindName ("maps/idb_scene.bsp");
	loadmodel = mod;
	strcpy (loadname, "idb_scene");
	Mod_LoadBrushModel (mod, buf);		/* errors end in Sys_Error: the bridge tells the client */
	mod->needload = 0;					/* NL_PRESENT */
	free (buf);

	idb_bmodel = mod->numsubmodels > 1 ? Mod_FindName ("*1") : NULL;
	cl.worldmodel = mod;
	cl.model_precache[1] = mod;
	cl_entities[0].model = mod;
	R_NewMap ();
	strncpy (idb_world_name, name, sizeof (idb_world_name) - 1);
	idb_world_ready = true;
	return NULL;
}

int idbq_map_ready (void)
{
	return idb_world_ready && cl.worldmodel != NULL;
}

const char *idbq_map_name (void)
{
	return idb_world_ready ? idb_world_name : "";
}

int idbq_pointer_bits (void)
{
	return (int)sizeof (void *) * 8;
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
	/* the scene of idb_qbsp maps: brush model *1 (R_DrawBEntitiesOnList clips it into the leafs of the world, 1/z
	   sorts it within a leaf) */
	cl_numvisedicts = 0;
	if (idb_bmodel)
	{
		memset (&idb_bmodel_ent, 0, sizeof (idb_bmodel_ent));
		idb_bmodel_ent.model = idb_bmodel;
		cl_visedicts[cl_numvisedicts++] = &idb_bmodel_ent;
	}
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

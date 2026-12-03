// IDB bridge: Blender <-> idTech 4 renderer (Doom 3 GPL, Doom 3 BFG). See doc/protocol.md.
//
// The bridge never touches renderer code. It talks to the engine only through the public interfaces a game
// module gets (renderSystem, renderModelManager, declManager, cmdSystem, cvarSystem, fileSystem):
//   - a console command `idb_pump` runs once per engine frame (it re-queues itself behind `wait`), outside
//     BeginFrame/EndFrame, exactly where console commands such as `screenshot` run;
//   - the scene lives in its own idRenderWorld (empty, or a map's .proc plus the lights and models of its .map);
//   - Blender meshes become static idRenderModels built in memory (AllocSurfaceTriangles + FinishSurfaces: the
//     same cleanup, tangents and silhouette edges as map models), materials are decls created from text;
//   - a frame is rendered into a crop of the window and read back with glReadPixels, the way the engine's own
//     screenshot code does it.
//
// Compiled into gamex86.dll (Doom 3, hosts/doom3) or into the executable (BFG, hosts/doom3-bfg, IDB_BFG).
// The engine's precompiled.h is included by the including translation unit before this file.

#include "idb_proto.h"
#include "idb_json.h"
#include "idb_server.h"
#include "idb_frame_shm.h"

#include <math.h>

#ifdef IDB_BFG
// BFG keeps all geometry in fixed vertex/index caches (renderer/VertexCache.h): 31 MB of static buffers made at level
// load and 31 MB per frame for everything else; running out is idLib::Error/FatalError. The engine is not changed:
// the bridge puts Blender meshes into the static buffers the way level loading does (R_CreateStaticBuffersForTri,
// ModelManager.cpp EndLevelLoad), keeps whatever does not fit there per-frame, and refuses a frame that would not fit
// rather than letting the renderer die. The add-on sends BFG a scene within that budget (scene_sync.py).
#include "renderer/tr_local.h"
static void idb_presize_interactions( idRenderWorld *world, int entities, int lights );
#endif

#ifdef IDB_BFG
#define IDB_ENGINE				"doom3-bfg"
#else
#define IDB_ENGINE				"doom3"
#endif
#define IDB_DEFAULT_PORT		47101
#define IDB_MESH_MAGIC			0x4D424449u		// 'IDBM'

// GL entry points: the engine resolves its own (qgl*), the bridge links opengl32 directly (same context, same thread)
#ifndef GL_FRONT
#define GL_FRONT				0x0404
#define GL_BACK					0x0405
#endif
#ifndef GL_PACK_ALIGNMENT
#define GL_PACK_ALIGNMENT		0x0D05
#endif
#ifndef GL_MAX_TEXTURE_UNITS_ARB
#define GL_MAX_TEXTURE_UNITS_ARB	0x84E2
#endif

static unsigned int idb_ms() { return (unsigned int)GetTickCount(); }

// ---------------------------------------------------------------------------------------------
// Crash report: first fatal exception anywhere in the process -> <fs_savepath>\idb_crash.txt with the stack
// (symbols from the .pdb next to the exe / gamex86.dll). The engine still crashes as before; this only writes.

#include <dbghelp.h>
#pragma comment( lib, "dbghelp.lib" )

static char				idb_crash_path[MAX_PATH];
static volatile LONG	idb_crash_done = 0;
static char				idb_last_cmd[64] = "";

static void idb_crash_write( EXCEPTION_POINTERS *ep )
{
	FILE *f = fopen( idb_crash_path, "w" );
	if ( !f ) {
		return;
	}
	EXCEPTION_RECORD *er = ep->ExceptionRecord;
	fprintf( f, "exception 0x%08X at 0x%p, last IDB command: %s\n", (unsigned)er->ExceptionCode, er->ExceptionAddress, idb_last_cmd );
	if ( er->ExceptionCode == EXCEPTION_ACCESS_VIOLATION && er->NumberParameters >= 2 ) {
		fprintf( f, "%s address 0x%p\n", er->ExceptionInformation[0] ? "write to" : "read from", (void *)er->ExceptionInformation[1] );
	}
	HANDLE proc = GetCurrentProcess();
	SymSetOptions( SYMOPT_UNDNAME | SYMOPT_LOAD_LINES | SYMOPT_DEFERRED_LOADS );
	SymInitialize( proc, NULL, TRUE );
	CONTEXT ctx = *ep->ContextRecord;
	STACKFRAME64 sf;
	memset( &sf, 0, sizeof( sf ) );
#ifdef _M_IX86
	DWORD machine = IMAGE_FILE_MACHINE_I386;
	sf.AddrPC.Offset = ctx.Eip; sf.AddrFrame.Offset = ctx.Ebp; sf.AddrStack.Offset = ctx.Esp;
#else
	DWORD machine = IMAGE_FILE_MACHINE_AMD64;
	sf.AddrPC.Offset = ctx.Rip; sf.AddrFrame.Offset = ctx.Rbp; sf.AddrStack.Offset = ctx.Rsp;
#endif
	sf.AddrPC.Mode = sf.AddrFrame.Mode = sf.AddrStack.Mode = AddrModeFlat;
	for ( int n = 0; n < 48; n++ ) {
		if ( !StackWalk64( machine, proc, GetCurrentThread(), &sf, &ctx, NULL, SymFunctionTableAccess64, SymGetModuleBase64, NULL ) || !sf.AddrPC.Offset ) {
			break;
		}
		DWORD64 addr = sf.AddrPC.Offset;
		char modName[MAX_PATH] = "?";
		HMODULE mod = NULL;
		if ( GetModuleHandleExA( GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT, (LPCSTR)(UINT_PTR)addr, &mod ) ) {
			GetModuleFileNameA( mod, modName, sizeof( modName ) );
		}
		const char *base = strrchr( modName, '\\' );
		base = base ? base + 1 : modName;
		char symBuf[sizeof( SYMBOL_INFO ) + 256];
		SYMBOL_INFO *sym = (SYMBOL_INFO *)symBuf;
		memset( symBuf, 0, sizeof( symBuf ) );
		sym->SizeOfStruct = sizeof( SYMBOL_INFO );
		sym->MaxNameLen = 255;
		DWORD64 disp = 0;
		IMAGEHLP_LINE64 line;
		memset( &line, 0, sizeof( line ) );
		line.SizeOfStruct = sizeof( line );
		DWORD ldisp = 0;
		bool haveSym = SymFromAddr( proc, addr, &disp, sym ) != FALSE;
		bool haveLine = SymGetLineFromAddr64( proc, addr, &ldisp, &line ) != FALSE;
		fprintf( f, "%2d %s+0x%X %s+0x%X", n, base, (unsigned)( addr - (DWORD64)(UINT_PTR)mod ), haveSym ? sym->Name : "?", (unsigned)disp );
		if ( haveLine ) {
			fprintf( f, "  %s(%u)", line.FileName, (unsigned)line.LineNumber );
		}
		fprintf( f, "\n" );
	}
	fclose( f );
}

static LONG CALLBACK idb_crash_handler( EXCEPTION_POINTERS *ep )
{
	DWORD code = ep->ExceptionRecord->ExceptionCode;
	if ( code != EXCEPTION_ACCESS_VIOLATION && code != EXCEPTION_ILLEGAL_INSTRUCTION && code != EXCEPTION_INT_DIVIDE_BY_ZERO &&
		 code != EXCEPTION_STACK_OVERFLOW && code != EXCEPTION_PRIV_INSTRUCTION && code != 0xC0000409 /* STATUS_STACK_BUFFER_OVERRUN */ ) {
		return EXCEPTION_CONTINUE_SEARCH;
	}
	if ( InterlockedExchange( &idb_crash_done, 1 ) == 0 ) {
		idb_crash_write( ep );
	}
	return EXCEPTION_CONTINUE_SEARCH;
}

static void idb_install_crash_handler()
{
	const char *home = cvarSystem->GetCVarString( "fs_savepath" );
	idStr::snPrintf( idb_crash_path, sizeof( idb_crash_path ), "%s\\idb_crash.txt", home );
	AddVectoredExceptionHandler( 1, idb_crash_handler );
}

static float idb_srgb_to_linear(float c)
{
	return c <= 0.04045f ? c / 12.92f : (float)pow((c + 0.055f) / 1.055f, 2.4f);
}

// ---------------------------------------------------------------------------------------------
// Scene items

struct idbObject
{
	unsigned int	oid;
	qhandle_t		handle;
	idRenderModel *	model;
	renderEntity_t	re;
	int				dynamicVerts;	// BFG: vertices that did not fit the static buffers and go through the frame cache
	int				tris;			// BFG: triangles, for the per-frame index cache estimate
};

struct idbLight
{
	unsigned int	lid;
	qhandle_t		handle;
	renderLight_t	rl;
};

// ---------------------------------------------------------------------------------------------

class idbBridge
{
public:
					idbBridge();
					~idbBridge();
	void			Pump();
	void			StopServer() { m_srv.stop(); }

private:
	idb_server		m_srv;
	idb_frame_shm	m_shm;
	bool			m_started;
	bool			m_show;
	HWND			m_hwnd;
	idRenderWorld *	m_world;
	idStr			m_map;				// "" = empty world
	idStr			m_pendingMap;
	bool			m_mapPending;
	bool			m_mapReady;
	idStr			m_mapError;
	idVec3			m_start;			// info_player_start
	float			m_startYaw;
	idBounds		m_mapBounds;

	idList<idbObject>	m_objects;
	idList<idbLight>	m_lights;
	idList<qhandle_t>	m_mapEntities;
	idList<qhandle_t>	m_mapLights;
	qhandle_t		m_ambient;
	renderLight_t	m_ambientParms;
	bool			m_staticDirty;		// BFG: a model with static buffers was freed, its share is still taken

	renderView_t	m_view;
	bool			m_timeFrozen;
	int				m_timeMs;
	unsigned int	m_t0;
	unsigned int	m_modelRev;
	unsigned int	m_frames;
	int				m_lastW, m_lastH;
	byte *			m_pixels;
	int				m_pixelsSize;

	// server
	void			Start();
	void			HideWindow();
	void			Dispatch( idb_server::message *m );
	void			Reply( idb_json_writer &w ) { m_srv.send_line( w.line() ); }
	void			ReplyOk( int id );
	void			ReplyError( int id, const char *text );

	// commands
	void			CmdHello( int id );
	void			CmdStatus( int id );
	void			CmdCamera( const idb_json &j );
	void			CmdFrame( int id, const idb_json &j );
	void			CmdMaterial( int id, const idb_json &j, const unsigned char *data, unsigned int size );
	void			CmdObjectPut( int id, const idb_json &j, const unsigned char *data, unsigned int size );
	void			CmdObjectXform( int id, const idb_json &j );
	void			CmdObjectRemove( int id, unsigned int oid );
	void			CmdLightPut( int id, const idb_json &j );
	void			CmdLightRemove( int id, unsigned int lid );
	void			CmdAmbient( int id, const idb_json &j );
	void			CmdCvar( int id, const idb_json &j );

	// scene
	void			LoadMap( const char *name );
	void			ClearMapEntities();
	void			ClearScene();
#ifdef IDB_BFG
	void			RefreshStatic();
	int				DynamicVerts() const;
	int				FrameIndexBytes() const;
#endif
	int				FindObject( unsigned int oid ) const;
	int				FindLight( unsigned int lid ) const;
	void			FreeObject( idbObject &o );
	idRenderModel *	BuildModel( unsigned int oid, const unsigned char *data, unsigned int size, idStr &error );
	void			DefineBuiltinMaterials();

	// frame
	bool			EnsureWindowSize( int w, int h );
	bool			RenderTo( int w, int h );
	void			Publish( int w, int h, bool gamma, bool linear, float ms, unsigned int &buf );
	void			BuildGammaTable( float table[256], bool gamma ) const;
	void			RendererInfo( idStr &current, idStrList &available ) const;
};

static idbBridge *	g_idb = NULL;

// ---------------------------------------------------------------------------------------------

idbBridge::idbBridge()
	: m_started( false ), m_show( false ), m_hwnd( NULL ), m_world( NULL ), m_mapPending( false ), m_mapReady( false ),
	  m_startYaw( 0.0f ), m_ambient( -1 ), m_timeFrozen( false ), m_timeMs( 0 ), m_t0( idb_ms() ), m_modelRev( 0 ),
	  m_frames( 0 ), m_lastW( 0 ), m_lastH( 0 ), m_pixels( NULL ), m_pixelsSize( 0 ), m_staticDirty( false )
{
	m_start.Zero();
	m_mapBounds.Clear();
	memset( &m_view, 0, sizeof( m_view ) );
	m_view.fov_x = 90.0f;
	m_view.fov_y = 73.74f;
	m_view.vieworg.Set( -256.0f, 0.0f, 96.0f );
	m_view.viewaxis.Identity();
	memset( &m_ambientParms, 0, sizeof( m_ambientParms ) );
}

idbBridge::~idbBridge()
{
	ClearScene();
	ClearMapEntities();
	if ( m_world ) {
		renderSystem->FreeRenderWorld( m_world );
		m_world = NULL;
	}
	m_srv.stop();
	if ( m_pixels ) {
		free( m_pixels );
	}
}

void idbBridge::Start()
{
	m_started = true;
	idb_install_crash_handler();
	int port = cvarSystem->GetCVarInteger( "idb_port" );
	if ( port <= 0 ) {
		port = IDB_DEFAULT_PORT;
	}
	m_show = cvarSystem->GetCVarBool( "idb_show" );
	char prefix[64];
	sprintf( prefix, "idb_%d", port );
	m_shm.set_prefix( prefix );
	if ( m_srv.start( (unsigned short)port ) ) {
		common->Printf( "[idb] %s bridge listening on 127.0.0.1:%d\n", IDB_ENGINE, port );
	} else {
		common->Warning( "[idb] can't listen on 127.0.0.1:%d", port );
	}
	m_world = renderSystem->AllocRenderWorld();
	m_world->InitFromMap( NULL );
	// the game calls this after every map load; BFG's front end reads the light/entity interaction table without a
	// NULL check (R_AddSingleLight, tr_frontend_addlights.cpp 271: crash on the first frame, 02.12). It grows by itself.
	m_world->GenerateAllInteractions();
#ifdef IDB_BFG
	idb_presize_interactions( m_world, cvarSystem->GetCVarInteger( "idb_interactionEntities" ), 256 );
#endif
	m_mapReady = true;
	DefineBuiltinMaterials();
	common->Printf( "[idb] world and materials ready\n" );
}

// The engine window must stay a normal visible window (a hidden window has no pixels to read back), so it is moved
// off the desktop and out of the taskbar. -idb_show 1 keeps it where it is (debugging).
static BOOL CALLBACK idb_find_window( HWND hwnd, LPARAM lp )
{
	char cls[64];
	GetClassNameA( hwnd, cls, sizeof( cls ) );
	if ( !idStr::Icmp( cls, WIN32_WINDOW_CLASS_NAME ) && GetParent( hwnd ) == NULL ) {
		*(HWND *)lp = hwnd;
		return FALSE;
	}
	return TRUE;
}

void idbBridge::HideWindow()
{
	if ( m_show ) {
		return;
	}
	if ( m_hwnd == NULL || !IsWindow( m_hwnd ) ) {
		m_hwnd = NULL;
		EnumThreadWindows( GetCurrentThreadId(), idb_find_window, (LPARAM)&m_hwnd );
		if ( m_hwnd == NULL ) {
			return;
		}
	}
	RECT r;
	GetWindowRect( m_hwnd, &r );
	int vx = GetSystemMetrics( SM_XVIRTUALSCREEN ) + GetSystemMetrics( SM_CXVIRTUALSCREEN );
	if ( r.left < vx ) {
		LONG ex = GetWindowLongA( m_hwnd, GWL_EXSTYLE );
		if ( !( ex & WS_EX_TOOLWINDOW ) ) {
			ShowWindow( m_hwnd, SW_HIDE );
			SetWindowLongA( m_hwnd, GWL_EXSTYLE, ( ex | WS_EX_TOOLWINDOW ) & ~WS_EX_APPWINDOW );
			ShowWindow( m_hwnd, SW_SHOWNOACTIVATE );
		}
		SetWindowPos( m_hwnd, HWND_BOTTOM, vx + 64, GetSystemMetrics( SM_YVIRTUALSCREEN ), 0, 0, SWP_NOSIZE | SWP_NOACTIVATE );
	}
}

void idbBridge::Pump()
{
	if ( !m_started ) {
		Start();
	}
	HideWindow();

	idb_server::message *m;
	while ( ( m = m_srv.pop() ) != NULL ) {
		Dispatch( m );
		idb_server::free_message( m );
	}
}

// ---------------------------------------------------------------------------------------------

void idbBridge::ReplyOk( int id )
{
	if ( id < 0 ) {
		return;
	}
	idb_json_writer w;
	w.i( "id", id ).b( "ok", true );
	Reply( w );
}

void idbBridge::ReplyError( int id, const char *text )
{
	if ( id < 0 ) {
		common->Warning( "[idb] %s", text );
		return;
	}
	idb_json_writer w;
	w.i( "id", id ).b( "ok", false ).s( "error", text );
	Reply( w );
}

static void idb_vec3( const idb_json &j, const char *key, idVec3 &v )
{
	float f[3];
	if ( j.arr( key, f, 3 ) == 3 ) {
		v.Set( f[0], f[1], f[2] );
	}
}

// axis: 9 numbers, rows = forward (x), left (y), up (z) in Doom world space
static bool idb_axis( const idb_json &j, const char *key, idMat3 &m )
{
	float f[9];
	if ( j.arr( key, f, 9 ) != 9 ) {
		return false;
	}
	m[0].Set( f[0], f[1], f[2] );
	m[1].Set( f[3], f[4], f[5] );
	m[2].Set( f[6], f[7], f[8] );
	return true;
}

void idbBridge::Dispatch( idb_server::message *m )
{
	idb_json j;
	if ( !j.parse( m->json ) ) {
		ReplyError( -1, "bad json" );
		return;
	}
	const char *cmd = j.str( "cmd" );
	int id = j.has( "id" ) ? (int)j.num( "id" ) : -1;
	idStr::Copynz( idb_last_cmd, cmd, sizeof( idb_last_cmd ) );
	// протокол в журнале консоли (logFile 2 пишет сразу): всё, кроме потока объектов и камеры
	if ( cvarSystem->GetCVarBool( "idb_trace" ) || ( m_frames < 3 && idStr::Cmpn( cmd, "object.", 7 ) && idStr::Cmp( cmd, "camera" ) && idStr::Cmp( cmd, "material.put" ) ) ) {
		common->Printf( "[idb] <- %s\n", cmd );
	}

	if ( !idStr::Cmp( cmd, "hello" ) ) {
		CmdHello( id );
	} else if ( !idStr::Cmp( cmd, "status" ) ) {
		CmdStatus( id );
	} else if ( !idStr::Cmp( cmd, "stage" ) ) {
		// loaded right here (between frames); the reply comes after the load, status.map_ready says the same
		LoadMap( j.str( "map" ) );
		if ( m_mapError.Length() ) {
			ReplyError( id, m_mapError.c_str() );
		} else {
			ReplyOk( id );
		}
	} else if ( !idStr::Cmp( cmd, "camera" ) ) {
		CmdCamera( j );
		ReplyOk( id );
	} else if ( !idStr::Cmp( cmd, "env" ) ) {
		double t = j.num( "time", -1.0 );
		m_timeFrozen = t >= 0.0;
		m_timeMs = m_timeFrozen ? (int)( t * 1000.0 ) : 0;
		ReplyOk( id );
	} else if ( !idStr::Cmp( cmd, "frame" ) ) {
		CmdFrame( id, j );
	} else if ( !idStr::Cmp( cmd, "material.put" ) ) {
		CmdMaterial( id, j, m->data, m->data_size );
	} else if ( !idStr::Cmp( cmd, "object.put" ) ) {
		CmdObjectPut( id, j, m->data, m->data_size );
	} else if ( !idStr::Cmp( cmd, "object.xform" ) ) {
		CmdObjectXform( id, j );
	} else if ( !idStr::Cmp( cmd, "object.remove" ) ) {
		CmdObjectRemove( id, (unsigned int)j.num( "oid" ) );
	} else if ( !idStr::Cmp( cmd, "light.put" ) ) {
		CmdLightPut( id, j );
	} else if ( !idStr::Cmp( cmd, "light.remove" ) ) {
		CmdLightRemove( id, (unsigned int)j.num( "lid" ) );
	} else if ( !idStr::Cmp( cmd, "ambient" ) ) {
		CmdAmbient( id, j );
	} else if ( !idStr::Cmp( cmd, "scene.clear" ) ) {
		ClearScene();
		ReplyOk( id );
	} else if ( !idStr::Cmp( cmd, "cvar" ) ) {
		CmdCvar( id, j );
	} else if ( !idStr::Cmp( cmd, "console" ) ) {
		idStr line = j.str( "line" );
		line += "\n";
		cmdSystem->BufferCommandText( CMD_EXEC_APPEND, line.c_str() );
		idb_json_writer w;
		w.i( "id", id ).b( "ok", true ).b( "known", true );
		if ( id >= 0 ) {
			Reply( w );
		}
	} else if ( !idStr::Cmp( cmd, "quit" ) ) {
		ReplyOk( id );
		cmdSystem->BufferCommandText( CMD_EXEC_APPEND, "quit\n" );
	} else {
		ReplyError( id, va( "unknown cmd '%s'", cmd ) );
	}
}

// ---------------------------------------------------------------------------------------------

static bool idb_has_ext( const char *ext, const char *name )
{
	if ( !ext ) {
		return false;
	}
	int n = (int)strlen( name );
	for ( const char *p = strstr( ext, name ); p; p = strstr( p + 1, name ) ) {
		if ( ( p == ext || p[-1] == ' ' ) && ( p[n] == ' ' || p[n] == 0 ) ) {
			return true;
		}
	}
	return false;
}

// The back ends this exhibit has and which of them the GPU allows: the same tests as R_ARB2_Init, R_NV10_Init,
// R_NV20_Init, R_R200_Init; "current" = what SetBackEndRenderer picks for r_renderer (with its fallback order).
void idbBridge::RendererInfo( idStr &current, idStrList &available ) const
{
	available.Clear();
#ifdef IDB_BFG
	available.Append( "glsl" );
	current = "glsl";
#else
	const char *ext = (const char *)glGetString( GL_EXTENSIONS );
	int tmu = 0;
	glGetIntegerv( GL_MAX_TEXTURE_UNITS_ARB, &tmu );
	bool vp = idb_has_ext( ext, "GL_ARB_vertex_program" );
	bool fp = idb_has_ext( ext, "GL_ARB_fragment_program" );
	bool rc = idb_has_ext( ext, "GL_NV_register_combiners" );
	bool ati = idb_has_ext( ext, "GL_ATI_fragment_shader" ) || idb_has_ext( ext, "GL_ATI_text_fragment_shader" );
	bool vbo = idb_has_ext( ext, "GL_ARB_vertex_buffer_object" );
	bool arb2 = vp && fp;
	bool nv10 = rc;
	bool nv20 = rc && vp && tmu >= 4;
	bool r200 = ati && vp && vbo;

	available.Append( "arb" );
	if ( arb2 ) available.Append( "arb2" );
	if ( nv10 ) available.Append( "nv10" );
	if ( nv20 ) available.Append( "nv20" );
	if ( r200 ) available.Append( "r200" );

	const char *want = cvarSystem->GetCVarString( "r_renderer" );
	if ( !idStr::Icmp( want, "arb" ) ) current = "arb";
	else if ( !idStr::Icmp( want, "arb2" ) && arb2 ) current = "arb2";
	else if ( !idStr::Icmp( want, "nv10" ) && nv10 ) current = "nv10";
	else if ( !idStr::Icmp( want, "nv20" ) && nv20 ) current = "nv20";
	else if ( !idStr::Icmp( want, "r200" ) && r200 ) current = "r200";
	else if ( arb2 ) current = "arb2";
	else if ( r200 ) current = "r200";
	else if ( nv20 ) current = "nv20";
	else if ( nv10 ) current = "nv10";
	else current = "arb";
#endif
}

void idbBridge::CmdHello( int id )
{
	idStr current;
	idStrList avail;
	RendererInfo( current, avail );

	idb_json_writer w;
	w.i( "id", id ).b( "ok", true ).s( "engine", IDB_ENGINE ).i( "proto", IDB_PROTO_VERSION )
	 .s( "renderer", current.c_str() ).s( "map", m_map.c_str() )
	 .s( "gl_vendor", (const char *)glGetString( GL_VENDOR ) )
	 .s( "gl_renderer", (const char *)glGetString( GL_RENDERER ) )
	 .s( "gl_version", (const char *)glGetString( GL_VERSION ) );
	w.begin_arr( "renderers" );
	for ( int i = 0; i < avail.Num(); i++ ) {
		w.item( avail[i].c_str() );
	}
	w.end_arr();
	w.begin_arr( "maps" );
	idFileList *files = fileSystem->ListFilesTree( "maps", ".proc", true );
	if ( files ) {
		for ( int i = 0; i < files->GetNumFiles(); i++ ) {
			idStr n = files->GetFile( i );
			n.StripFileExtension();
			if ( n.Icmpn( "maps/", 5 ) == 0 ) {
				n = n.Right( n.Length() - 5 );
			}
			w.item( n.c_str() );
		}
		fileSystem->FreeFileList( files );
	}
	w.end_arr();
	Reply( w );
}

#ifdef IDB_BFG
static int idb_static_buffers( idRenderModel *model );

// Static buffers are released only all at once (idVertexCache::FreeStaticData, normally at map load), and written
// in one mapping: idVertexBuffer::MapBuffer invalidates the whole buffer (GL_MAP_INVALIDATE_RANGE_BIT), so meshes
// written in earlier mappings could vanish (02.12: ground and walls missing, small late objects drawn). With the
// empty world the bridge clears the static buffers and writes all current meshes in one go before a frame. With a
// game map (its area models live there) Blender meshes stay per-frame.
static const int IDB_VERT_BYTES = (int)( sizeof( idDrawVert ) + 2 * sizeof( idShadowVert ) );
static const int IDB_DYNAMIC_MAX = VERTCACHE_VERTEX_MEMORY_PER_FRAME / 4 * 3 / IDB_VERT_BYTES;

void idbBridge::RefreshStatic()
{
	if ( !m_staticDirty || m_map.Length() ) {
		return;
	}
	vertexCache.FreeStaticData();
	// idb_staticOrder 1: last object first (diagnostics: which end of the buffer survives)
	const bool reverse = cvarSystem->GetCVarInteger( "idb_staticOrder" ) == 1;
	for ( int k = 0; k < m_objects.Num(); k++ ) {
		const int i = reverse ? m_objects.Num() - 1 - k : k;
		m_objects[i].dynamicVerts = m_objects[i].model ? idb_static_buffers( m_objects[i].model ) : 0;
	}
	m_staticDirty = false;
	// Update bound the static buffers behind the back end's state cache
	backEnd.glState.currentVertexBuffer = 0;
	backEnd.glState.currentIndexBuffer = 0;
	backEnd.glState.vertexLayout = LAYOUT_UNKNOWN;
	common->Printf( "[idb] static buffers rebuilt: %d of %d KB\n", vertexCache.staticData.vertexMemUsed.GetValue() >> 10,
					STATIC_VERTEX_MEMORY >> 10 );
}

// Per frame each light writes index lists into the frame index cache (31 MB): the lit triangles of every surface it
// touches (R_AddSingleLight, culled lists of up to 3 indexes a triangle) and, if it casts shadows, a shadow volume of
// every shadow-casting surface (front and back caps plus silhouette quads; ~6 indexes a triangle is the safe side).
// The sun, bounce and sky boxes cover the whole scene; lamps of the scene only what is inside their box. Overflow is idLib::Error in a job.
static const int IDB_INDEX_MAX = VERTCACHE_INDEX_MEMORY_PER_FRAME / 4 * 3;

int idbBridge::FrameIndexBytes() const
{
	// per light only the objects inside its box (a lamp of the scene lights a few metres; the sun, bounce and sky
	// boxes cover everything); an object is its bounding sphere
	int64 tris = 0;
	idList<const renderLight_t *> lights;
	for ( int i = 0; i < m_lights.Num(); i++ ) {
		lights.Append( &m_lights[i].rl );
	}
	if ( m_ambient >= 0 ) {
		lights.Append( &m_ambientParms );
	}
	for ( int l = 0; l < lights.Num(); l++ ) {
		const renderLight_t &rl = *lights[l];
		const bool box = rl.pointLight && !rl.parallel;
		const idBounds lb( rl.origin - rl.lightRadius, rl.origin + rl.lightRadius );
		for ( int i = 0; i < m_objects.Num(); i++ ) {
			const idbObject &o = m_objects[i];
			if ( box ) {
				const idVec3 c = o.re.origin + o.re.axis * o.re.bounds.GetCenter();
				const float r = o.re.bounds.GetRadius( o.re.bounds.GetCenter() );
				if ( c.x + r < lb[0].x || c.x - r > lb[1].x || c.y + r < lb[0].y || c.y - r > lb[1].y ||
					 c.z + r < lb[0].z || c.z - r > lb[1].z ) {
					continue;
				}
			}
			tris += o.tris * 3;							// lit triangles
			if ( !rl.noShadows && !o.re.noShadow ) {
				tris += o.tris * 6;						// shadow volume
			}
		}
	}
	return (int)Min( tris * (int64)sizeof( triIndex_t ), (int64)0x7fffffff );
}

int idbBridge::DynamicVerts() const
{
	int n = 0;
	for ( int i = 0; i < m_objects.Num(); i++ ) {
		n += m_objects[i].dynamicVerts;
	}
	return n;
}
#endif

void idbBridge::CmdStatus( int id )
{
	idb_json_writer w;
	{
		// memory of the 32-bit host: address space left (textures, vertex caches and the GL driver share it) and,
		// on NVIDIA, free video memory (GL_NVX_gpu_memory_info); the last GL error
		MEMORYSTATUSEX ms;
		ms.dwLength = sizeof( ms );
		if ( GlobalMemoryStatusEx( &ms ) ) {
			w.i( "vm_free_mb", (int)( ms.ullAvailVirtual >> 20 ) ).i( "vm_total_mb", (int)( ms.ullTotalVirtual >> 20 ) );
		}
		if ( renderSystem->IsOpenGLRunning() ) {
			int kb = 0;
			glGetIntegerv( 0x9049 /* GL_GPU_MEMORY_INFO_CURRENT_AVAILABLE_VIDMEM_NVX */, &kb );
			w.i( "gpu_free_mb", kb >> 10 ).i( "gl_error", (int)glGetError() );
			glGetError();
		}
	}
#ifdef IDB_BFG
	RefreshStatic();
	// geometry budget as the engine counts it: the add-on fits the scene to it
	w.i( "verts_static", vertexCache.staticData.vertexMemUsed.GetValue() / IDB_VERT_BYTES )
	 .i( "verts_static_max", STATIC_VERTEX_MEMORY / IDB_VERT_BYTES )
	 .i( "verts_dynamic", DynamicVerts() ).i( "verts_dynamic_max", IDB_DYNAMIC_MAX )
	 .i( "index_frame_kb", FrameIndexBytes() >> 10 ).i( "index_frame_max_kb", IDB_INDEX_MAX >> 10 );
	{
		// where the engine's vertices come from: as sent, and added by FinishSurfaces (R_DuplicateMirroredVertexes
		// splits vertices shared by triangles of both texture polarities)
		int all = 0, mirrored = 0;
		for ( int i = 0; i < m_objects.Num(); i++ ) {
			idRenderModel *model = m_objects[i].model;
			for ( int s = 0; model && s < model->NumSurfaces(); s++ ) {
				const srfTriangles_t *tri = model->Surface( s )->geometry;
				if ( tri ) {
					all += tri->numVerts;
					mirrored += tri->numMirroredVerts;
				}
			}
		}
		w.i( "verts_engine", all ).i( "verts_mirrored", mirrored );
	}
#endif
	w.i( "id", id ).b( "ok", true ).s( "map", m_map.c_str() ).b( "map_ready", m_mapReady )
	 .i( "frame", (int)m_frames ).i( "w", m_lastW ).i( "h", m_lastH )
	 .i( "objects", m_objects.Num() ).i( "lights", m_lights.Num() )
	 .i( "map_entities", m_mapEntities.Num() ).i( "map_lights", m_mapLights.Num() );
	float s[4] = { m_start.x, m_start.y, m_start.z, m_startYaw };
	w.nums( "start", s, 4 );
	if ( !m_mapBounds.IsCleared() ) {
		float b[6] = { m_mapBounds[0].x, m_mapBounds[0].y, m_mapBounds[0].z, m_mapBounds[1].x, m_mapBounds[1].y, m_mapBounds[1].z };
		w.nums( "bounds", b, 6 );
	}
	Reply( w );
}

void idbBridge::CmdCamera( const idb_json &j )
{
	idb_vec3( j, "origin", m_view.vieworg );
	idb_axis( j, "axis", m_view.viewaxis );
	m_view.fov_x = (float)j.num( "fov_x", m_view.fov_x );
	m_view.fov_y = (float)j.num( "fov_y", m_view.fov_y );
	if ( j.has( "znear" ) ) {
		float zn = idMath::ClampFloat( 0.1f, 64.0f, (float)j.num( "znear" ) );
		if ( cvarSystem->GetCVarFloat( "r_znear" ) != zn ) {
			cvarSystem->SetCVarFloat( "r_znear", zn );
		}
	}
}

void idbBridge::CmdCvar( int id, const idb_json &j )
{
	const char *name = j.str( "name" );
	if ( !name[0] ) {
		ReplyError( id, "cvar: no name" );
		return;
	}
	if ( j.has( "value" ) ) {
		cvarSystem->SetCVarString( name, j.str( "value" ) );
	}
	idStr current;
	idStrList avail;
	RendererInfo( current, avail );
	idb_json_writer w;
	w.i( "id", id ).b( "ok", true ).s( "name", name ).s( "value", cvarSystem->GetCVarString( name ) ).s( "renderer", current.c_str() );
	Reply( w );
}

// ---------------------------------------------------------------------------------------------
// Materials

// A material decl from text. Not CreateNewDecl: in both GPL trees idDeclLocal's constructor leaves `self`
// uninitialised and CreateNewDecl (an editor path) calls AllocateSelf on it -> crash (BFG, DeclManager.cpp 1415).
// FindType with makeDefault is the path every missing material takes (implicit decl, self = NULL); its text is then
// replaced and the decl re-parsed on the next FindMaterial.
static void idb_define_material( const char *name, const idStr &body )
{
	idStr text = va( "material %s ", name );
	text += body;
	idDecl *decl = const_cast<idDecl *>( declManager->FindType( DECL_MATERIAL, name, true ) );
	if ( decl ) {
		decl->SetText( text.c_str() );
		decl->Invalidate();
	}
}

// Lights for the Blender sun and world colour: projection _white, no falloff (the engine's own images).
// lights/idb_outdoor: the sun of the game's open areas (commoutside: light_outdoor_area1_1 = lights/xray02): the same
// cloud image lights/asstemp2a, without xray02's flicker table, and the default point light falloff along Z.
void idbBridge::DefineBuiltinMaterials()
{
	const char *defs[][2] = {
		{ "lights/idb_sun",		"{\n\tlightFalloffImage _noFalloff\n\t{\n\t\tmap _white\n\t\tcolored\n\t\tzeroClamp\n\t}\n}\n" },
		{ "lights/idb_ambient",	"{\n\tambientLight\n\tlightFalloffImage _noFalloff\n\t{\n\t\tmap _white\n\t\tcolored\n\t\tzeroClamp\n\t}\n}\n" },
		{ "lights/idb_outdoor",	"{\n\t{\n\t\tforceHighQuality\n\t\tmap lights/asstemp2a.tga\n\t\tcolored\n\t\tzeroClamp\n\t}\n}\n" },
		// the same box without clouds: flat across, the default point light falloff along Z only
		{ "lights/idb_sun_box",	"{\n\t{\n\t\tmap _white\n\t\tcolored\n\t\tzeroClamp\n\t}\n}\n" },
	};
	for ( int i = 0; i < 4; i++ ) {
		idb_define_material( defs[i][0], defs[i][1] );
	}
}

void idbBridge::CmdMaterial( int id, const idb_json &j, const unsigned char *data, unsigned int size )
{
	idStr name = j.str( "name" );
	if ( !name.Length() || !data || !size ) {
		ReplyError( id, "material.put: name and text required" );
		return;
	}
	idStr body;
	body.Append( (const char *)data, (int)size );
	idb_define_material( name.c_str(), body );
	const idMaterial *mat = declManager->FindMaterial( name.c_str() );
	if ( !mat || !mat->IsValid() ) {
		ReplyError( id, va( "material %s did not parse", name.c_str() ) );
		return;
	}
	ReplyOk( id );
}

// ---------------------------------------------------------------------------------------------
// Objects: mesh IDBM -> static render model

/*
	IDBM, little-endian (written by the add-on, idtech_formats.py):
		u32 magic 'IDBM', u32 version (1), u32 numSurfaces
		per surface:
			u16 nameLength, char name[nameLength]			material name
			u32 numVerts, u32 numIndexes
			f32 verts[numVerts][8]							xyz, st, normal (Doom units, axes as in Doom)
			u32 indexes[numIndexes]							triangles, Doom winding (clockwise from the front)
*/
class idbReader
{
	const unsigned char *	p;
	const unsigned char *	end;
public:
	bool ok;
	idbReader( const unsigned char *d, unsigned int n ) : p( d ), end( d + n ), ok( true ) {}
	bool need( unsigned int n ) { if ( !ok || (unsigned int)( end - p ) < n ) { ok = false; } return ok; }
	unsigned int u32() { if ( !need( 4 ) ) return 0; unsigned int v; memcpy( &v, p, 4 ); p += 4; return v; }
	unsigned int u16() { if ( !need( 2 ) ) return 0; unsigned short v; memcpy( &v, p, 2 ); p += 2; return v; }
	const unsigned char *take( unsigned int n ) { if ( !need( n ) ) return NULL; const unsigned char *r = p; p += n; return r; }
};

idRenderModel *idbBridge::BuildModel( unsigned int oid, const unsigned char *data, unsigned int size, idStr &error )
{
	idbReader r( data, size );
	if ( r.u32() != IDB_MESH_MAGIC ) {
		error = "mesh: bad magic";
		return NULL;
	}
	if ( r.u32() != 1 ) {
		error = "mesh: unsupported version";
		return NULL;
	}
	unsigned int numSurfaces = r.u32();
	if ( !r.ok || numSurfaces == 0 || numSurfaces > 4096 ) {
		error = "mesh: bad surface count";
		return NULL;
	}

	idRenderModel *model = renderModelManager->AllocModel();
	model->InitEmpty( va( "_idb_%u_%u", oid, ++m_modelRev ) );

	for ( unsigned int s = 0; s < numSurfaces; s++ ) {
		unsigned int nameLen = r.u16();
		const unsigned char *name = r.take( nameLen );
		unsigned int numVerts = r.u32();
		unsigned int numIndexes = r.u32();
		const unsigned char *verts = r.take( numVerts * 32 );
		const unsigned char *indexes = r.take( numIndexes * 4 );
		if ( !r.ok || numVerts == 0 || numIndexes < 3 || numIndexes % 3 ) {
			error = "mesh: truncated or empty surface";
			break;
		}
#ifdef IDB_BFG
		if ( numVerts > 0xFFFF ) {		// triIndex_t is 16 bit in BFG
			error = "mesh: more than 65535 vertices in one surface";
			break;
		}
#endif
		idStr matName;
		matName.Append( (const char *)name, (int)nameLen );
		const idMaterial *shader = declManager->FindMaterial( matName.c_str() );

		srfTriangles_t *tri = model->AllocSurfaceTriangles( (int)numVerts, (int)numIndexes );
		tri->numVerts = (int)numVerts;
		tri->numIndexes = (int)numIndexes;
		tri->generateNormals = false;		// keep Blender's split normals; tangents are derived by FinishSurfaces
		const float *src = (const float *)verts;
		for ( unsigned int v = 0; v < numVerts; v++, src += 8 ) {
			idDrawVert &dv = tri->verts[v];
			memset( &dv, 0, sizeof( dv ) );
			dv.xyz.Set( src[0], src[1], src[2] );
#ifdef IDB_BFG
			dv.SetTexCoord( src[3], src[4] );
			dv.SetNormal( src[5], src[6], src[7] );
			dv.SetColor( 0xFFFFFFFF );
			dv.ClearColor2();
#else
			dv.st.Set( src[3], src[4] );
			dv.normal.Set( src[5], src[6], src[7] );
			dv.color[0] = dv.color[1] = dv.color[2] = dv.color[3] = 255;
#endif
		}
		const unsigned int *idx = (const unsigned int *)indexes;
		for ( unsigned int i = 0; i < numIndexes; i++ ) {
			unsigned int k = idx[i];
			if ( k >= numVerts ) {
				k = 0;
			}
#ifdef IDB_BFG
			tri->indexes[i] = (triIndex_t)k;
#else
			tri->indexes[i] = (glIndex_t)k;
#endif
		}

		modelSurface_t surf;
		surf.id = (int)s;
		surf.shader = shader;
		surf.geometry = tri;
		model->AddSurface( surf );
	}

	if ( error.Length() ) {
		renderModelManager->FreeModel( model );
		return NULL;
	}
	model->FinishSurfaces();
	return model;
}

#ifdef IDB_BFG
// Static buffers for the model's surfaces while they fit (an overflow would be FatalError). Returns the vertices left to
// the per-frame cache. Static memory is released only by the next map load, so replaced meshes keep their share.
// Reserve a static block without the engine's copy (ActuallyAlloc maps the whole static buffer with
// GL_MAP_INVALIDATE_RANGE_BIT for every write; with ~200 MB of Blender geometry that lost the early meshes:
// street and walls missing above ~32 MB, 03.12) and fill it with glBufferSubData through the engine's own
// idVertexBuffer/idIndexBuffer::Update, which the engine uses for the same thing elsewhere.
static vertCacheHandle_t idb_static_upload( const void *data, int bytes, bool index )
{
	if ( index ) {
		const vertCacheHandle_t h = vertexCache.AllocStaticIndex( NULL, bytes );
		idIndexBuffer ib;
		if ( vertexCache.GetIndexBuffer( h, &ib ) ) {
			ib.Update( data, bytes );
		}
		return h;
	}
	const vertCacheHandle_t h = vertexCache.AllocStaticVertex( NULL, bytes );
	idVertexBuffer vb;
	if ( vertexCache.GetVertexBuffer( h, &vb ) ) {
		vb.Update( data, bytes );
	}
	return h;
}

// R_CreateStaticBuffersForTri (tr_trisurf.cpp) with idb_static_upload in place of the mapped copies
static void idb_static_tri( srfTriangles_t &tri )
{
	tri.indexCache = idb_static_upload( tri.indexes, ALIGN( tri.numIndexes * (int)sizeof( tri.indexes[0] ), INDEX_CACHE_ALIGN ), true );
	tri.ambientCache = idb_static_upload( tri.verts, ALIGN( tri.numVerts * (int)sizeof( tri.verts[0] ), VERTEX_CACHE_ALIGN ), false );
	const int shadowSize = ALIGN( tri.numVerts * 2 * (int)sizeof( idShadowVert ), VERTEX_CACHE_ALIGN );
	idShadowVert *shadow = (idShadowVert *)Mem_Alloc16( shadowSize, TAG_TEMP );
	idShadowVert::CreateShadowCache( shadow, tri.verts, tri.numVerts );
	tri.shadowCache = idb_static_upload( shadow, shadowSize, false );
	Mem_Free( shadow );
}

static int idb_static_buffers( idRenderModel *model )
{
	int dynamicVerts = 0;
	for ( int s = 0; s < model->NumSurfaces(); s++ ) {
		srfTriangles_t *tri = model->Surface( s )->geometry;
		if ( tri == NULL || tri->verts == NULL || tri->indexes == NULL ) {
			continue;
		}
		const int vbytes = ALIGN( tri->numVerts * (int)sizeof( idDrawVert ), VERTEX_CACHE_ALIGN )
						 + ALIGN( tri->numVerts * 2 * (int)sizeof( idShadowVert ), VERTEX_CACHE_ALIGN );
		const int ibytes = ALIGN( tri->numIndexes * (int)sizeof( triIndex_t ), INDEX_CACHE_ALIGN );
		if ( vertexCache.staticData.vertexMemUsed.GetValue() + vbytes > STATIC_VERTEX_MEMORY ||
			 vertexCache.staticData.indexMemUsed.GetValue() + ibytes > STATIC_INDEX_MEMORY ) {
			dynamicVerts += tri->numVerts;
			tri->indexCache = tri->ambientCache = tri->shadowCache = 0;		// stale after a rebuild: per frame
			continue;
		}
		idb_static_tri( *tri );
	}
	return dynamicVerts;
}
#endif

#ifdef IDB_BFG
// The light/entity interaction table is made for the entities present at GenerateAllInteractions + 100 and regrown
// one entity at a time (ResizeInteractionTable). The scene breaks exactly past the first regrow (03.12: 85 objects
// drawn, 130 objects: street and walls black, with or without the static buffer changes, shadows and per-frame
// light triangle lists). Size it once for a Blender scene, keeping what is in it, like ResizeInteractionTable does.
static void idb_presize_interactions( idRenderWorld *world, int entities, int lights )
{
	idRenderWorldLocal *w = static_cast<idRenderWorldLocal *>( world );
	if ( w->interactionTable == NULL || ( w->interactionTableWidth >= entities && w->interactionTableHeight >= lights ) ) {
		return;
	}
	const int oldW = w->interactionTableWidth, oldH = w->interactionTableHeight;
	idInteraction **oldTable = w->interactionTable;
	const int newW = Max( entities, oldW ), newH = Max( lights, oldH );
	w->interactionTable = (idInteraction **)R_ClearedStaticAlloc( newW * newH * (int)sizeof( *w->interactionTable ) );
	for ( int l = 0; l < oldH; l++ ) {
		for ( int e = 0; e < oldW; e++ ) {
			w->interactionTable[l * newW + e] = oldTable[l * oldW + e];
		}
	}
	w->interactionTableWidth = newW;
	w->interactionTableHeight = newH;
	R_StaticFree( oldTable );
	common->Printf( "[idb] interaction table %d x %d\n", newW, newH );
}
#endif

int idbBridge::FindObject( unsigned int oid ) const
{
	for ( int i = 0; i < m_objects.Num(); i++ ) {
		if ( m_objects[i].oid == oid ) {
			return i;
		}
	}
	return -1;
}

int idbBridge::FindLight( unsigned int lid ) const
{
	for ( int i = 0; i < m_lights.Num(); i++ ) {
		if ( m_lights[i].lid == lid ) {
			return i;
		}
	}
	return -1;
}

void idbBridge::FreeObject( idbObject &o )
{
	if ( o.handle >= 0 && m_world ) {
		m_world->FreeEntityDef( o.handle );
	}
	o.handle = -1;
	if ( o.model ) {
		renderModelManager->FreeModel( o.model );
#ifdef IDB_BFG
		m_staticDirty = true;
#endif
	}
	o.model = NULL;
}

static void idb_entity_xform( const idb_json &j, renderEntity_t &re )
{
	idb_vec3( j, "origin", re.origin );
	idb_axis( j, "axis", re.axis );
}

void idbBridge::CmdObjectPut( int id, const idb_json &j, const unsigned char *data, unsigned int size )
{
	unsigned int oid = (unsigned int)j.num( "oid" );
	if ( !data || !size ) {
		ReplyError( id, "object.put: no mesh" );
		return;
	}
	idStr error;
	idRenderModel *model = BuildModel( oid, data, size, error );
	if ( !model ) {
		ReplyError( id, error.c_str() );
		return;
	}
	int i = FindObject( oid );
	if ( i < 0 ) {
		idbObject o;
		memset( &o, 0, sizeof( o ) );
		o.oid = oid;
		o.handle = -1;
		i = m_objects.Append( o );
	} else {
		FreeObject( m_objects[i] );
	}
	idbObject &o = m_objects[i];
	o.model = model;
#ifdef IDB_BFG
	// static buffers are made for the whole scene at once before the next frame (RefreshStatic): the engine maps
	// the static buffer with GL_MAP_INVALIDATE_RANGE_BIT over its whole size, so what an earlier mapping wrote may be
	// gone after the next one (level loading writes everything in one go). Until then the mesh is per-frame.
	o.dynamicVerts = 0;
	o.tris = 0;
	for ( int s = 0; s < model->NumSurfaces(); s++ ) {
		const srfTriangles_t *tri = model->Surface( s )->geometry;
		if ( tri ) {
			o.dynamicVerts += tri->numVerts;
			o.tris += tri->numIndexes / 3;
		}
	}
	m_staticDirty = true;
#endif
	memset( &o.re, 0, sizeof( o.re ) );
	o.re.hModel = model;
	o.re.axis.Identity();
	idb_entity_xform( j, o.re );
	o.re.bounds = model->Bounds();
	o.re.shaderParms[SHADERPARM_RED] = 1.0f;
	o.re.shaderParms[SHADERPARM_GREEN] = 1.0f;
	o.re.shaderParms[SHADERPARM_BLUE] = 1.0f;
	o.re.shaderParms[SHADERPARM_ALPHA] = 1.0f;
	o.re.noShadow = j.num( "shadow", 1 ) == 0;
	o.re.entityNum = 0x10000 + i;
	o.handle = m_world->AddEntityDef( &o.re );
	ReplyOk( id );
}

void idbBridge::CmdObjectXform( int id, const idb_json &j )
{
	int i = FindObject( (unsigned int)j.num( "oid" ) );
	if ( i < 0 ) {
		ReplyError( id, "object.xform: unknown oid" );
		return;
	}
	idbObject &o = m_objects[i];
	idb_entity_xform( j, o.re );
	m_world->UpdateEntityDef( o.handle, &o.re );
	ReplyOk( id );
}

void idbBridge::CmdObjectRemove( int id, unsigned int oid )
{
	int i = FindObject( oid );
	if ( i >= 0 ) {
		FreeObject( m_objects[i] );
		m_objects.RemoveIndex( i );
	}
	ReplyOk( id );
}

// ---------------------------------------------------------------------------------------------
// Lights

void idbBridge::CmdLightPut( int id, const idb_json &j )
{
	unsigned int lid = (unsigned int)j.num( "lid" );
	renderLight_t rl;
	memset( &rl, 0, sizeof( rl ) );
	rl.axis.Identity();
	idb_vec3( j, "origin", rl.origin );
	idb_axis( j, "axis", rl.axis );

	idVec3 color( 1, 1, 1 );
	idb_vec3( j, "color", color );
	rl.shaderParms[SHADERPARM_RED] = color.x;
	rl.shaderParms[SHADERPARM_GREEN] = color.y;
	rl.shaderParms[SHADERPARM_BLUE] = color.z;
	rl.shaderParms[SHADERPARM_TIMESCALE] = 1.0f;
	rl.noShadows = j.num( "shadows", 1 ) == 0;
	rl.noSpecular = j.num( "specular", 1 ) == 0;

	const char *type = j.str( "type", "point" );
	if ( !idStr::Icmp( type, "spot" ) ) {
		// projected light: frustum from origin along target, right/up = half extents at the target
		rl.pointLight = false;
		idb_vec3( j, "target", rl.target );
		idb_vec3( j, "right", rl.right );
		idb_vec3( j, "up", rl.up );
		rl.start.Zero();
		rl.end = rl.target;
	} else {
		rl.pointLight = true;
		rl.lightRadius.Set( 300, 300, 300 );
		idb_vec3( j, "radius", rl.lightRadius );
		idb_vec3( j, "center", rl.lightCenter );
		if ( !idStr::Icmp( type, "sun" ) ) {
			// parallel light: lightCenter is the direction to the light, the box covers the scene
			rl.parallel = true;
			rl.shader = declManager->FindMaterial( "lights/idb_sun" );
		}
	}
	const char *texture = j.str( "texture" );
	if ( texture[0] ) {
		rl.shader = declManager->FindMaterial( texture, false );
	}

	if ( cvarSystem->GetCVarBool( "idb_trace" ) || m_lights.Num() < 8 ) {
		common->Printf( "[idb] light %u %s origin (%.0f %.0f %.0f) color (%.2f %.2f %.2f)%s%s%s\n", lid, type,
						rl.origin.x, rl.origin.y, rl.origin.z, color.x, color.y, color.z,
						rl.parallel ? " parallel" : "", rl.noShadows ? " noshadows" : "", rl.noSpecular ? " nospecular" : "" );
	}
	int i = FindLight( lid );
	if ( i < 0 ) {
		idbLight l;
		l.lid = lid;
		l.rl = rl;
		l.handle = m_world->AddLightDef( &rl );
		m_lights.Append( l );
	} else {
		m_lights[i].rl = rl;
		m_world->UpdateLightDef( m_lights[i].handle, &rl );
	}
	ReplyOk( id );
}

void idbBridge::CmdLightRemove( int id, unsigned int lid )
{
	int i = FindLight( lid );
	if ( i >= 0 ) {
		m_world->FreeLightDef( m_lights[i].handle );
		m_lights.RemoveIndex( i );
	}
	ReplyOk( id );
}

// World colour of the Blender scene: one ambient light (lights/idb_ambient) over the given box
void idbBridge::CmdAmbient( int id, const idb_json &j )
{
	idVec3 color( 0, 0, 0 );
	idb_vec3( j, "color", color );
	if ( color.x <= 0.0f && color.y <= 0.0f && color.z <= 0.0f ) {
		if ( m_ambient >= 0 ) {
			m_world->FreeLightDef( m_ambient );
			m_ambient = -1;
		}
		ReplyOk( id );
		return;
	}
	renderLight_t &rl = m_ambientParms;
	memset( &rl, 0, sizeof( rl ) );
	rl.axis.Identity();
	rl.pointLight = true;
	rl.noShadows = true;
	rl.noSpecular = true;
	rl.origin.Zero();
	rl.lightRadius.Set( 65536, 65536, 65536 );
	idb_vec3( j, "origin", rl.origin );
	idb_vec3( j, "radius", rl.lightRadius );
	idb_vec3( j, "center", rl.lightCenter );
	const char *texture = j.str( "texture" );
	rl.shader = declManager->FindMaterial( texture[0] ? texture : "lights/idb_ambient" );		// e.g. lights/ambientLight
	rl.shaderParms[SHADERPARM_RED] = color.x;
	rl.shaderParms[SHADERPARM_GREEN] = color.y;
	rl.shaderParms[SHADERPARM_BLUE] = color.z;
	rl.shaderParms[SHADERPARM_TIMESCALE] = 1.0f;
	if ( m_ambient < 0 ) {
		m_ambient = m_world->AddLightDef( &rl );
	} else {
		m_world->UpdateLightDef( m_ambient, &rl );
	}
	ReplyOk( id );
}

// ---------------------------------------------------------------------------------------------
// Maps

// Map entities, as idGameEdit::ParseSpawnArgsToRenderLight / ParseSpawnArgsToRenderEntity read them
// (game/Light.cpp, game/Entity.cpp). Only what a renderer shows without game logic: lights and static models.
static bool idb_parse_light( const idDict &args, renderLight_t &rl )
{
	memset( &rl, 0, sizeof( rl ) );
	if ( !args.GetVector( "light_origin", "", rl.origin ) ) {
		args.GetVector( "origin", "", rl.origin );
	}
	bool gotTarget = args.GetVector( "light_target", "", rl.target );
	bool gotUp = args.GetVector( "light_up", "", rl.up );
	bool gotRight = args.GetVector( "light_right", "", rl.right );
	args.GetVector( "light_start", "0 0 0", rl.start );
	if ( !args.GetVector( "light_end", "", rl.end ) ) {
		rl.end = rl.target;
	}
	if ( ( gotTarget || gotUp || gotRight ) != ( gotTarget && gotUp && gotRight ) ) {
		return false;
	}
	if ( !gotTarget ) {
		rl.pointLight = true;
		args.GetVector( "light_center", "0 0 0", rl.lightCenter );
		if ( !args.GetVector( "light_radius", "300 300 300", rl.lightRadius ) ) {
			float radius;
			args.GetFloat( "light", "300", radius );
			rl.lightRadius[0] = rl.lightRadius[1] = rl.lightRadius[2] = radius;
		}
	}
	idMat3 mat;
	if ( !args.GetMatrix( "light_rotation", "1 0 0 0 1 0 0 0 1", mat ) ) {
		if ( !args.GetMatrix( "rotation", "1 0 0 0 1 0 0 0 1", mat ) ) {
			idAngles angles( 0.0f, idMath::AngleNormalize360( args.GetFloat( "angle", "0" ) ), 0.0f );
			mat = angles.ToMat3();
		}
	}
	mat[0].FixDegenerateNormal();
	mat[1].FixDegenerateNormal();
	mat[2].FixDegenerateNormal();
	rl.axis = mat;

	idVec3 color;
	args.GetVector( "_color", "1 1 1", color );
	rl.shaderParms[SHADERPARM_RED] = color[0];
	rl.shaderParms[SHADERPARM_GREEN] = color[1];
	rl.shaderParms[SHADERPARM_BLUE] = color[2];
	args.GetFloat( "shaderParm3", "1", rl.shaderParms[SHADERPARM_TIMESCALE] );
	args.GetFloat( "shaderParm4", "0", rl.shaderParms[SHADERPARM_TIMEOFFSET] );
	args.GetFloat( "shaderParm5", "0", rl.shaderParms[5] );
	args.GetFloat( "shaderParm6", "0", rl.shaderParms[6] );
	args.GetFloat( "shaderParm7", "0", rl.shaderParms[SHADERPARM_MODE] );
	args.GetBool( "noshadows", "0", rl.noShadows );
	args.GetBool( "nospecular", "0", rl.noSpecular );
	args.GetBool( "parallel", "0", rl.parallel );
	const char *texture;
	args.GetString( "texture", "lights/squarelight1", &texture );
	rl.shader = declManager->FindMaterial( texture, false );
	return true;
}

static bool idb_parse_entity( const idDict &args, renderEntity_t &re )
{
	memset( &re, 0, sizeof( re ) );
	const char *model = args.GetString( "model" );
	if ( !model[0] ) {
		return false;
	}
	// md5 characters need joints from the game's animation code (model defs are not files: CheckModel finds none);
	// static meshes, particles and the inline models of the .proc do not
	idStr ext;
	idStr( model ).ExtractFileExtension( ext );
	if ( !ext.Icmp( "md5mesh" ) ) {
		return false;
	}
	re.hModel = renderModelManager->CheckModel( model );
	if ( !re.hModel || re.hModel->IsDefaultModel() ) {
		re.hModel = NULL;
		return false;
	}
	re.bounds = re.hModel->Bounds( &re );
	const char *skin = args.GetString( "skin" );
	if ( skin[0] ) {
		re.customSkin = declManager->FindSkin( skin );
	}
	const char *shader = args.GetString( "shader" );
	if ( shader[0] ) {
		re.customShader = declManager->FindMaterial( shader );
	}
	args.GetVector( "origin", "0 0 0", re.origin );
	if ( !args.GetMatrix( "rotation", "1 0 0 0 1 0 0 0 1", re.axis ) ) {
		float angle = args.GetFloat( "angle" );
		if ( angle != 0.0f ) {
			re.axis = idAngles( 0.0f, angle, 0.0f ).ToMat3();
		} else {
			re.axis.Identity();
		}
	}
	idVec3 color;
	args.GetVector( "_color", "1 1 1", color );
	re.shaderParms[SHADERPARM_RED] = color[0];
	re.shaderParms[SHADERPARM_GREEN] = color[1];
	re.shaderParms[SHADERPARM_BLUE] = color[2];
	re.shaderParms[3] = args.GetFloat( "shaderParm3", "1" );
	for ( int i = 4; i < 12; i++ ) {
		re.shaderParms[i] = args.GetFloat( va( "shaderParm%d", i ), "0" );
	}
	re.noDynamicInteractions = args.GetBool( "noDynamicInteractions" );
	re.noShadow = args.GetBool( "noshadows" );
	re.noSelfShadow = args.GetBool( "noselfshadows" );
	return true;
}

void idbBridge::ClearMapEntities()
{
	if ( !m_world ) {
		return;
	}
	for ( int i = 0; i < m_mapEntities.Num(); i++ ) {
		m_world->FreeEntityDef( m_mapEntities[i] );
	}
	for ( int i = 0; i < m_mapLights.Num(); i++ ) {
		m_world->FreeLightDef( m_mapLights[i] );
	}
	m_mapEntities.Clear();
	m_mapLights.Clear();
}

void idbBridge::ClearScene()
{
	for ( int i = 0; i < m_objects.Num(); i++ ) {
		FreeObject( m_objects[i] );
	}
	m_objects.Clear();
	if ( m_world ) {
		for ( int i = 0; i < m_lights.Num(); i++ ) {
			m_world->FreeLightDef( m_lights[i].handle );
		}
		if ( m_ambient >= 0 ) {
			m_world->FreeLightDef( m_ambient );
		}
	}
	m_lights.Clear();
	m_ambient = -1;
}

void idbBridge::LoadMap( const char *name )
{
	m_mapError.Clear();
	idStr map = name;
	map.BackSlashesToSlashes();
	map.StripFileExtension();
	if ( map.Icmpn( "maps/", 5 ) == 0 ) {
		map = map.Right( map.Length() - 5 );
	}
	// entity defs keep pointers to the world: drop ours, keep the Blender objects (re-added below)
	ClearMapEntities();
	for ( int i = 0; i < m_objects.Num(); i++ ) {
		if ( m_objects[i].handle >= 0 ) {
			m_world->FreeEntityDef( m_objects[i].handle );
			m_objects[i].handle = -1;
		}
	}
	for ( int i = 0; i < m_lights.Num(); i++ ) {
		m_world->FreeLightDef( m_lights[i].handle );
		m_lights[i].handle = -1;
	}
	if ( m_ambient >= 0 ) {
		m_world->FreeLightDef( m_ambient );
		m_ambient = -1;
	}

	m_mapReady = false;
	m_start.Zero();
	m_startYaw = 0.0f;
	m_mapBounds.Clear();
	unsigned int t0 = idb_ms();
	bool ok = true;
	if ( map.Length() ) {
		idStr full = "maps/" + map;
		ok = m_world->InitFromMap( full.c_str() );
		if ( !ok ) {
			m_mapError = va( "map %s: no .proc (run dmap?)", map.c_str() );
			m_world->InitFromMap( NULL );
			map.Clear();
		}
	} else {
		m_world->InitFromMap( NULL );
	}

	if ( map.Length() ) {
		// world bounds: the area models of the .proc
		for ( int a = 0; a < m_world->NumAreas(); a++ ) {
			idRenderModel *area = renderModelManager->CheckModel( va( "_area%d", a ) );
			if ( area ) {
				m_mapBounds.AddBounds( area->Bounds() );
			}
		}
		idMapFile mapFile;
		if ( mapFile.Parse( va( "maps/%s.map", map.c_str() ) ) ) {
			for ( int e = 0; e < mapFile.GetNumEntities(); e++ ) {
				const idDict &args = mapFile.GetEntity( e )->epairs;
				const char *cls = args.GetString( "classname" );
				if ( !idStr::Icmp( cls, "worldspawn" ) ) {
					continue;
				}
				if ( !idStr::Icmp( cls, "info_player_start" ) ) {
					args.GetVector( "origin", "0 0 0", m_start );
					m_startYaw = args.GetFloat( "angle" );
					continue;
				}
				if ( !idStr::Icmp( cls, "light" ) ) {
					renderLight_t rl;
					if ( idb_parse_light( args, rl ) ) {
						m_mapLights.Append( m_world->AddLightDef( &rl ) );
					}
					continue;
				}
				if ( !idStr::Icmpn( cls, "trigger_", 8 ) || !idStr::Icmpn( cls, "info_", 5 ) || !idStr::Icmpn( cls, "path_", 5 ) ||
					 !idStr::Icmpn( cls, "monster_", 8 ) || !idStr::Icmpn( cls, "ai_", 3 ) || !idStr::Icmpn( cls, "func_clip", 9 ) ) {
					continue;
				}
				renderEntity_t re;
				if ( idb_parse_entity( args, re ) ) {
					re.entityNum = m_mapEntities.Num() + 1;
					m_mapEntities.Append( m_world->AddEntityDef( &re ) );
				}
			}
		}
	}

	// interaction table for the map's lights and models, as the game does after a map load (see Start)
	m_world->GenerateAllInteractions();
#ifdef IDB_BFG
	idb_presize_interactions( m_world, cvarSystem->GetCVarInteger( "idb_interactionEntities" ), 256 );
#endif

	// Blender objects and lights back into the (new) world
	for ( int i = 0; i < m_objects.Num(); i++ ) {
		m_objects[i].handle = m_world->AddEntityDef( &m_objects[i].re );
	}
	for ( int i = 0; i < m_lights.Num(); i++ ) {
		m_lights[i].handle = m_world->AddLightDef( &m_lights[i].rl );
	}
	if ( m_ambientParms.shader ) {
		m_ambient = m_world->AddLightDef( &m_ambientParms );
	}

	m_map = map;
	m_mapReady = true;
	common->Printf( "[idb] map '%s': %d lights, %d models, %u ms\n", map.c_str(), m_mapLights.Num(), m_mapEntities.Num(), idb_ms() - t0 );
}

// ---------------------------------------------------------------------------------------------
// Frame

// The window is the largest frame the engine can render (crops are cut from it): grow it with a video restart.
bool idbBridge::EnsureWindowSize( int w, int h )
{
#ifdef IDB_BFG
	int W = renderSystem->GetWidth(), H = renderSystem->GetHeight();
#else
	int W = renderSystem->GetScreenWidth(), H = renderSystem->GetScreenHeight();
#endif
	if ( w <= W && h <= H ) {
		return true;
	}
	int nw = Max( W, ( w + 63 ) & ~63 ), nh = Max( H, ( h + 63 ) & ~63 );
	common->Printf( "[idb] window %dx%d -> %dx%d (vid_restart)\n", W, H, nw, nh );
#ifdef IDB_BFG
	cvarSystem->SetCVarInteger( "r_windowWidth", nw );
	cvarSystem->SetCVarInteger( "r_windowHeight", nh );
#else
	cvarSystem->SetCVarInteger( "r_mode", -1 );
	cvarSystem->SetCVarInteger( "r_customWidth", nw );
	cvarSystem->SetCVarInteger( "r_customHeight", nh );
#endif
	cmdSystem->BufferCommandText( CMD_EXEC_NOW, "vid_restart\n" );
	m_hwnd = NULL;
	HideWindow();
#ifdef IDB_BFG
	W = renderSystem->GetWidth(); H = renderSystem->GetHeight();
#else
	W = renderSystem->GetScreenWidth(); H = renderSystem->GetScreenHeight();
#endif
	return w <= W && h <= H;
}

bool idbBridge::RenderTo( int w, int h )
{
	int need = w * h * 4;
	if ( need > m_pixelsSize ) {
		m_pixels = (byte *)realloc( m_pixels, need );
		m_pixelsSize = need;
	}
	int time = m_timeFrozen ? m_timeMs : (int)( idb_ms() - m_t0 );
	renderView_t view = m_view;

#ifdef IDB_BFG
	// R_ReadTiledPixels: discard the current command list, render the view, execute it, read the back buffer.
	// BFG RenderScene crops to the window size times the resolution scale itself (an outer crop is ignored), so the
	// frame size is set through the engine's own forced resolution fractions; the view lands in the top-left corner.
	int W = renderSystem->GetWidth(), H = renderSystem->GetHeight();
	view.time[0] = view.time[1] = time;
	view.vieworg_weapon = view.vieworg;
	idStr fx = cvarSystem->GetCVarString( "rs_forceFractionX" ), fy = cvarSystem->GetCVarString( "rs_forceFractionY" );
	cvarSystem->SetCVarFloat( "rs_forceFractionX", Min( 1.0f, ( w + 0.25f ) / W ) );
	cvarSystem->SetCVarFloat( "rs_forceFractionY", Min( 1.0f, ( h + 0.25f ) / H ) );
	renderSystem->SwapCommandBuffers( NULL, NULL, NULL, NULL );
	m_world->RenderScene( &view );
	const emptyCommand_t *cmd = renderSystem->SwapCommandBuffers( NULL, NULL, NULL, NULL );
	cvarSystem->SetCVarString( "rs_forceFractionX", fx.c_str() );
	cvarSystem->SetCVarString( "rs_forceFractionY", fy.c_str() );
	// BFG never clears the colour buffer (a game level covers the screen; Doom 3 has r_clear 2, BFG only the cvar):
	// where the Blender scene has no geometry the window would keep its last picture, e.g. the main menu
	glDisable( GL_SCISSOR_TEST );
	glClearColor( 0.0f, 0.0f, 0.0f, 1.0f );
	glClear( GL_COLOR_BUFFER_BIT );
	glEnable( GL_SCISSOR_TEST );
	renderSystem->RenderCommandBuffers( cmd );
	glReadBuffer( GL_BACK );
	glPixelStorei( GL_PACK_ALIGNMENT, 1 );
	glReadPixels( 0, H - h, w, h, GL_RGBA, GL_UNSIGNED_BYTE, m_pixels );		// the crop is the top-left of the window
#else
	// a frame of its own, cropped to w x h in the bottom-left corner of the window (forceDimensions: pixels)
	int W = renderSystem->GetScreenWidth(), H = renderSystem->GetScreenHeight();
	view.x = 0;
	view.y = 0;
	view.width = SCREEN_WIDTH;
	view.height = SCREEN_HEIGHT;
	view.time = time;
	bool back = cvarSystem->GetCVarInteger( "idb_readback" ) == 1;
	renderSystem->BeginFrame( W, H );
	renderSystem->CropRenderSize( w, h, false, true );
	m_world->RenderScene( &view );
	if ( back ) {
		// CaptureRenderToFile issues the commands now and leaves the image in the back buffer (it also writes a TGA)
		renderSystem->CaptureRenderToFile( "idb/last_frame.tga", true );
		glReadBuffer( GL_BACK );
		glPixelStorei( GL_PACK_ALIGNMENT, 1 );
		glReadPixels( 0, 0, w, h, GL_RGBA, GL_UNSIGNED_BYTE, m_pixels );
	}
	renderSystem->UnCrop();
	renderSystem->EndFrame( NULL, NULL );
	if ( !back ) {
		// as R_ReadTiledPixels (screenshot): after the swap the image is in the front buffer
		glReadBuffer( GL_FRONT );
		glPixelStorei( GL_PACK_ALIGNMENT, 1 );
		glReadPixels( 0, 0, w, h, GL_RGBA, GL_UNSIGNED_BYTE, m_pixels );
	}
	(void)H;
#endif
	if ( m_frames < 3 ) {
		common->Printf( "[idb] frame %u: %dx%d rendered\n", m_frames, w, h );
	}
	m_frames++;
	m_lastW = w;
	m_lastH = h;
	return true;
}

// The game's gamma: R_SetColorMappings feeds the hardware ramp, which glReadPixels does not see.
void idbBridge::BuildGammaTable( float table[256], bool gamma ) const
{
	float b = cvarSystem->GetCVarFloat( "r_brightness" );
	float g = cvarSystem->GetCVarFloat( "r_gamma" );
	for ( int i = 0; i < 256; i++ ) {
		if ( !gamma || ( b == 1.0f && g == 1.0f ) ) {
			table[i] = i / 255.0f;
			continue;
		}
#ifdef IDB_BFG
		float j = i * b;
#else
		float j = (float)Min( (int)( i * b ), 255 );
#endif
		float v = (float)pow( j / 255.0f, 1.0f / g );
		table[i] = idMath::ClampFloat( 0.0f, 1.0f, v );
	}
}

void idbBridge::Publish( int w, int h, bool gamma, bool linear, float ms, unsigned int &buf )
{
	float table[256];
	BuildGammaTable( table, gamma );
	if ( linear ) {
		for ( int i = 0; i < 256; i++ ) {
			table[i] = idb_srgb_to_linear( table[i] );
		}
	}
	float *dst = m_shm.begin( (unsigned int)w, (unsigned int)h );
	if ( !dst ) {
		buf = 0;
		return;
	}
	const byte *src = m_pixels;
	int n = w * h;
	for ( int i = 0; i < n; i++, src += 4, dst += 4 ) {		// rows bottom-up, as glReadPixels returns them
		dst[0] = table[src[0]];
		dst[1] = table[src[1]];
		dst[2] = table[src[2]];
		dst[3] = 1.0f;
	}
	buf = m_shm.end( ms );
}

void idbBridge::CmdFrame( int id, const idb_json &j )
{
	int w = idMath::ClampInt( 16, 8192, (int)j.num( "w", 640 ) );
	int h = idMath::ClampInt( 16, 8192, (int)j.num( "h", 360 ) );
	int settle = idMath::ClampInt( 1, 600, (int)j.num( "settle", 1 ) );
	bool gamma = j.num( "gamma", 1 ) != 0;
	bool linear = j.num( "linear", 0 ) != 0;

	if ( !renderSystem->IsOpenGLRunning() ) {
		ReplyError( id, "renderer is not running" );
		return;
	}
	if ( !EnsureWindowSize( w, h ) ) {
#ifdef IDB_BFG
		w = Min( w, renderSystem->GetWidth() );
		h = Min( h, renderSystem->GetHeight() );
#else
		w = Min( w, renderSystem->GetScreenWidth() );
		h = Min( h, renderSystem->GetScreenHeight() );
#endif
	}
#ifdef IDB_BFG
	{
		// per frame a non-static vertex costs its idDrawVert and two idShadowVerts; keep a quarter for lights,
		// shadow volumes and the GUI
		RefreshStatic();
		const int dynamicVerts = DynamicVerts();
		const int indexBytes = FrameIndexBytes();
		if ( indexBytes > IDB_INDEX_MAX ) {
			ReplyError( id, va( "scene too large for BFG: ~%d KB of light and shadow indexes per frame, the frame cache "
								"holds %d KB", indexBytes >> 10, IDB_INDEX_MAX >> 10 ) );
			return;
		}
		if ( dynamicVerts > IDB_DYNAMIC_MAX ) {
			ReplyError( id, va( "scene too large for BFG: %d vertices outside the static buffers (frame cache %d MB), "
								"static buffers %d of %d KB used", dynamicVerts, VERTCACHE_VERTEX_MEMORY_PER_FRAME >> 20,
								vertexCache.staticData.vertexMemUsed.GetValue() >> 10, STATIC_VERTEX_MEMORY >> 10 ) );
			return;
		}
	}
#endif
	unsigned int t0 = idb_ms();
	for ( int i = 0; i < settle; i++ ) {
		RenderTo( w, h );
	}
	float ms = (float)( idb_ms() - t0 ) / settle;
	unsigned int buf = 0;
	Publish( w, h, gamma, linear, ms, buf );

	idb_json_writer wr;
	wr.i( "id", id ).b( "ok", true ).s( "shm", m_shm.name() ).i( "buf", (int)buf ).i( "w", w ).i( "h", h )
	  .i( "seq", (int)m_shm.seq() ).n( "ms", ms ).i( "frame", (int)m_frames );
	Reply( wr );
}

// ---------------------------------------------------------------------------------------------
// Console command: one pump per frame, re-queued behind `wait` (the command buffer then stops for this frame).
// Started from the command line: +idb_pump.

static void idb_pump_frame( const idCmdArgs &args )
{
	if ( g_idb == NULL ) {
		if ( !renderSystem->IsOpenGLRunning() ) {
			cmdSystem->BufferCommandText( CMD_EXEC_APPEND, "wait\nidb_pump\n" );
			return;
		}
		g_idb = new idbBridge;
	}
	g_idb->Pump();
	cmdSystem->BufferCommandText( CMD_EXEC_APPEND, "wait\nidb_pump\n" );
}

// freeScene: false when the process is going down (Doom 3: idGame::Shutdown runs after the renderer has been shut
// down — freeing render world, models and entity defs then reads freed memory; crash on quit, idb_crash.txt 02.12)
static void idb_shutdown( bool freeScene = true )
{
	if ( g_idb == NULL ) {
		return;
	}
	if ( freeScene ) {
		delete g_idb;
	} else {
		g_idb->StopServer();		// the object itself is left to the process exit
	}
	g_idb = NULL;
}

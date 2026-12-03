// IDB bridge for the Doom 3 BFG exhibit.
//
// BFG links its game (d3xp) statically into Doom3BFG.exe, so there is no game DLL to replace. The build adds this
// one file to a copy of the executable project (doomexe_idb.vcxproj, made by build.ps1): the engine, the renderer and
// the game stay as released, the bridge is a console command registered through the engine's own CONSOLE_COMMAND
// list and started from the command line with +idb_pump (hosts/common/idb_bridge.cpp).
//
// The host runs with com_smp 0: the pump renders between frames on the main thread, and the game thread must not be
// building a frame at the same time.

#include <winsock2.h>
#include "idlib/precompiled.h"
#pragma hdrstop

#define IDB_BFG
#include "../common/idb_bridge.cpp"

idCVar idb_port( "idb_port", "47101", CVAR_SYSTEM | CVAR_INTEGER, "IDB bridge: TCP port on 127.0.0.1" );
idCVar idb_show( "idb_show", "0", CVAR_SYSTEM | CVAR_BOOL, "IDB bridge: keep the engine window on the desktop" );
idCVar idb_interactionEntities( "idb_interactionEntities", "8192", CVAR_SYSTEM | CVAR_INTEGER, "IDB bridge: entity columns of the interaction table made at world start (0 = the engine's own, regrown by one)" );
idCVar idb_staticOrder( "idb_staticOrder", "0", CVAR_SYSTEM | CVAR_INTEGER, "IDB bridge: 1 = static buffers filled last object first (diagnostics)" );

CONSOLE_COMMAND_SHIP( idb_pump, "IDB bridge: serve Blender (runs every frame once started)", NULL ) {
	if ( cvarSystem->GetCVarBool( "com_smp" ) ) {
		// the game thread would be building a frame while the bridge renders its own
		cvarSystem->SetCVarBool( "com_smp", false );
	}
	idb_pump_frame( args );
}

CONSOLE_COMMAND_SHIP( idb_stop, "IDB bridge: close the connection and free the scene", NULL ) {
	idb_shutdown();
}

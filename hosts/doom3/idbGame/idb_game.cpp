// gamex86.dll of the Doom 3 exhibit: replaces the game module (as xrBridgeGame replaces xrGame.dll in blender-xray).
//
// DOOM3.exe loads gamex86.dll from its own folder first (idFileSystemLocal::FindDLL). This one runs no game:
// idGame is a set of empty answers, the work is done by the console command idb_pump (hosts/common/idb_bridge.cpp)
// started from the command line with +idb_pump. The engine and its renderer are the GPL release, unchanged.
//
// Built against the public headers of museum/doom3/neo with _D3SDK (no game, no tools headers) and linked with the
// tree's own idLib.lib, like the original Game project.

#include <winsock2.h>
#include "idlib/precompiled.h"
#pragma hdrstop

#include "../../common/idb_bridge.cpp"

// ---------------------------------------------------------------------------------------------
// interfaces from the engine (gameImport_t)

idSys *						sys = NULL;
idCommon *					common = NULL;
idCmdSystem *				cmdSystem = NULL;
idCVarSystem *				cvarSystem = NULL;
idFileSystem *				fileSystem = NULL;
idNetworkSystem *			networkSystem = NULL;
idRenderSystem *			renderSystem = NULL;
idSoundSystem *				soundSystem = NULL;
idRenderModelManager *		renderModelManager = NULL;
idUserInterfaceManager *	uiManager = NULL;
idDeclManager *				declManager = NULL;
idAASFileManager *			AASFileManager = NULL;
idCollisionModelManager *	collisionModelManager = NULL;
idCVar *					idCVar::staticVars = NULL;

idCVar idb_port( "idb_port", "47101", CVAR_SYSTEM | CVAR_INTEGER, "IDB bridge: TCP port on 127.0.0.1" );
idCVar idb_show( "idb_show", "0", CVAR_SYSTEM | CVAR_BOOL, "IDB bridge: keep the engine window on the desktop" );
idCVar idb_readback( "idb_readback", "0", CVAR_SYSTEM | CVAR_INTEGER, "IDB bridge: 0 = front buffer after the swap (as screenshot), 1 = back buffer via CaptureRenderToFile" );

// ---------------------------------------------------------------------------------------------

class idbGame : public idGame {
public:
	virtual void				Init( void );
	virtual void				Shutdown( void );
	virtual void				SetLocalClient( int clientNum ) {}
	virtual const idDict *		SetUserInfo( int clientNum, const idDict &userInfo, bool isClient, bool canModify ) { return NULL; }
	virtual const idDict *		GetUserInfo( int clientNum ) { return NULL; }
	virtual void				ThrottleUserInfo( void ) {}
	virtual void				SetServerInfo( const idDict &serverInfo ) {}
	virtual const idDict &		GetPersistentPlayerInfo( int clientNum ) { return persistent; }
	virtual void				SetPersistentPlayerInfo( int clientNum, const idDict &playerInfo ) {}
	virtual void				InitFromNewMap( const char *mapName, idRenderWorld *renderWorld, idSoundWorld *soundWorld, bool isServer, bool isClient, int randseed ) {}
	virtual bool				InitFromSaveGame( const char *mapName, idRenderWorld *renderWorld, idSoundWorld *soundWorld, idFile *saveGameFile ) { return false; }
	virtual void				SaveGame( idFile *saveGameFile ) {}
	virtual void				MapShutdown( void ) {}
	virtual void				CacheDictionaryMedia( const idDict *dict ) {}
	virtual void				SpawnPlayer( int clientNum ) {}
	virtual gameReturn_t		RunFrame( const usercmd_t *clientCmds ) { gameReturn_t r; memset( &r, 0, sizeof( r ) ); return r; }
	virtual bool				Draw( int clientNum ) { return false; }
	virtual escReply_t			HandleESC( idUserInterface **gui ) { return ESC_MAIN; }
	virtual idUserInterface *	StartMenu() { return NULL; }
	virtual const char *		HandleGuiCommands( const char *menuCommand ) { return NULL; }
	virtual void				HandleMainMenuCommands( const char *menuCommand, idUserInterface *gui ) {}
	virtual allowReply_t		ServerAllowClient( int numClients, const char *IP, const char *guid, const char *password, char reason[MAX_STRING_CHARS] ) { reason[0] = 0; return ALLOW_NO; }
	virtual void				ServerClientConnect( int clientNum, const char *guid ) {}
	virtual void				ServerClientBegin( int clientNum ) {}
	virtual void				ServerClientDisconnect( int clientNum ) {}
	virtual void				ServerWriteInitialReliableMessages( int clientNum ) {}
	virtual void				ServerWriteSnapshot( int clientNum, int sequence, idBitMsg &msg, byte *clientInPVS, int numPVSClients ) {}
	virtual bool				ServerApplySnapshot( int clientNum, int sequence ) { return false; }
	virtual void				ServerProcessReliableMessage( int clientNum, const idBitMsg &msg ) {}
	virtual void				ClientReadSnapshot( int clientNum, int sequence, const int gameFrame, const int gameTime, const int dupeUsercmds, const int aheadOfServer, const idBitMsg &msg ) {}
	virtual bool				ClientApplySnapshot( int clientNum, int sequence ) { return false; }
	virtual void				ClientProcessReliableMessage( int clientNum, const idBitMsg &msg ) {}
	virtual gameReturn_t		ClientPrediction( int clientNum, const usercmd_t *clientCmds, bool lastPredictFrame ) { gameReturn_t r; memset( &r, 0, sizeof( r ) ); return r; }
	virtual void				SelectTimeGroup( int timeGroup ) {}
	virtual int					GetTimeGroupTime( int timeGroup ) { return 0; }
	virtual void				GetBestGameType( const char* map, const char* gametype, char buf[ MAX_STRING_CHARS ] ) { idStr::Copynz( buf, gametype, MAX_STRING_CHARS ); }
	virtual void				GetClientStats( int clientNum, char *data, const int len ) { if ( len > 0 ) data[0] = 0; }
	virtual void				SwitchTeam( int clientNum, int team ) {}
	virtual bool				DownloadRequest( const char *IP, const char *guid, const char *paks, char urls[ MAX_STRING_CHARS ] ) { return false; }
	virtual void				GetMapLoadingGUI( char gui[ MAX_STRING_CHARS ] ) { gui[0] = 0; }
private:
	idDict						persistent;
};

void idbGame::Init( void ) {
	// as idGameLocal::Init in a game DLL
	idLib::Init();
	idCVar::RegisterStaticVars();
	idSIMD::InitProcessor( "game", cvarSystem->GetCVarBool( "com_forceGenericSIMD" ) );

	common->Printf( "--------- Initializing IDB bridge (%s) ----------\n", IDB_ENGINE );
	cmdSystem->AddCommand( "idb_pump", idb_pump_frame, CMD_FL_SYSTEM, "IDB bridge: serve Blender (runs every frame once started)" );
}

void idbGame::Shutdown( void ) {
	idb_shutdown( false );
	cmdSystem->RemoveCommand( "idb_pump" );
	idLib::ShutDown();
}

// ---------------------------------------------------------------------------------------------
// idGameEdit: the engine calls the spawn-args parsers from renderDef GUI windows; the rest belongs to the editors.

void idGameEdit::ParseSpawnArgsToRenderLight( const idDict *args, renderLight_t *renderLight ) {
	if ( !idb_parse_light( *args, *renderLight ) ) {
		memset( renderLight, 0, sizeof( *renderLight ) );
		renderLight->pointLight = true;
		renderLight->lightRadius.Set( 300, 300, 300 );
		renderLight->axis.Identity();
	}
}
void idGameEdit::ParseSpawnArgsToRenderEntity( const idDict *args, renderEntity_t *renderEntity ) {
	if ( !idb_parse_entity( *args, *renderEntity ) ) {
		renderEntity->axis.Identity();
		renderEntity->hModel = renderModelManager->DefaultModel();
		renderEntity->bounds = renderEntity->hModel->Bounds();
	}
}
void idGameEdit::ParseSpawnArgsToRefSound( const idDict *args, refSound_t *refSound ) { memset( refSound, 0, sizeof( *refSound ) ); }
idRenderModel *		idGameEdit::ANIM_GetModelFromEntityDef( const char *classname ) { return NULL; }
const idVec3 &		idGameEdit::ANIM_GetModelOffsetFromEntityDef( const char *classname ) { return vec3_origin; }
idRenderModel *		idGameEdit::ANIM_GetModelFromEntityDef( const idDict *args ) { return NULL; }
idRenderModel *		idGameEdit::ANIM_GetModelFromName( const char *modelName ) { return NULL; }
const idMD5Anim *	idGameEdit::ANIM_GetAnimFromEntityDef( const char *classname, const char *animname ) { return NULL; }
int					idGameEdit::ANIM_GetNumAnimsFromEntityDef( const idDict *args ) { return 0; }
const char *		idGameEdit::ANIM_GetAnimNameFromEntityDef( const idDict *args, int animNum ) { return ""; }
const idMD5Anim *	idGameEdit::ANIM_GetAnim( const char *fileName ) { return NULL; }
int					idGameEdit::ANIM_GetLength( const idMD5Anim *anim ) { return 0; }
int					idGameEdit::ANIM_GetNumFrames( const idMD5Anim *anim ) { return 0; }
void				idGameEdit::ANIM_CreateAnimFrame( const idRenderModel *model, const idMD5Anim *anim, int numJoints, idJointMat *frame, int time, const idVec3 &offset, bool remove_origin_offset ) {}
idRenderModel *		idGameEdit::ANIM_CreateMeshForAnim( idRenderModel *model, const char *classname, const char *animname, int frame, bool remove_origin_offset ) { return NULL; }
bool				idGameEdit::AF_SpawnEntity( const char *fileName ) { return false; }
void				idGameEdit::AF_UpdateEntities( const char *fileName ) {}
void				idGameEdit::AF_UndoChanges( void ) {}
idRenderModel *		idGameEdit::AF_CreateMesh( const idDict &args, idVec3 &meshOrigin, idMat3 &meshAxis, bool &poseIsSet ) { poseIsSet = false; return NULL; }
void				idGameEdit::ClearEntitySelection( void ) {}
int					idGameEdit::GetSelectedEntities( idEntity *list[], int max ) { return 0; }
void				idGameEdit::AddSelectedEntity( idEntity *ent ) {}
void				idGameEdit::TriggerSelected() {}
const idDict *		idGameEdit::FindEntityDefDict( const char *name, bool makeDefault ) const { return NULL; }
void				idGameEdit::SpawnEntityDef( const idDict &args, idEntity **ent ) { if ( ent ) *ent = NULL; }
idEntity *			idGameEdit::FindEntity( const char *name ) const { return NULL; }
const char *		idGameEdit::GetUniqueEntityName( const char *classname ) const { return classname; }
void				idGameEdit::EntityGetOrigin( idEntity *ent, idVec3 &org ) const { org.Zero(); }
void				idGameEdit::EntityGetAxis( idEntity *ent, idMat3 &axis ) const { axis.Identity(); }
void				idGameEdit::EntitySetOrigin( idEntity *ent, const idVec3 &org ) {}
void				idGameEdit::EntitySetAxis( idEntity *ent, const idMat3 &axis ) {}
void				idGameEdit::EntityTranslate( idEntity *ent, const idVec3 &org ) {}
const idDict *		idGameEdit::EntityGetSpawnArgs( idEntity *ent ) const { return NULL; }
void				idGameEdit::EntityUpdateChangeableSpawnArgs( idEntity *ent, const idDict *dict ) {}
void				idGameEdit::EntityChangeSpawnArgs( idEntity *ent, const idDict *newArgs ) {}
void				idGameEdit::EntityUpdateVisuals( idEntity *ent ) {}
void				idGameEdit::EntitySetModel( idEntity *ent, const char *val ) {}
void				idGameEdit::EntityStopSound( idEntity *ent ) {}
void				idGameEdit::EntityDelete( idEntity *ent ) {}
void				idGameEdit::EntitySetColor( idEntity *ent, const idVec3 color ) {}
bool				idGameEdit::PlayerIsValid() const { return false; }
void				idGameEdit::PlayerGetOrigin( idVec3 &org ) const { org.Zero(); }
void				idGameEdit::PlayerGetAxis( idMat3 &axis ) const { axis.Identity(); }
void				idGameEdit::PlayerGetViewAngles( idAngles &angles ) const { angles.Zero(); }
void				idGameEdit::PlayerGetEyePosition( idVec3 &org ) const { org.Zero(); }
const idDict *		idGameEdit::MapGetEntityDict( const char *name ) const { return NULL; }
void				idGameEdit::MapSave( const char *path ) const {}
void				idGameEdit::MapSetEntityKeyVal( const char *name, const char *key, const char *val ) const {}
void				idGameEdit::MapCopyDictToEntity( const char *name, const idDict *dict ) const {}
int					idGameEdit::MapGetUniqueMatchingKeyVals( const char *key, const char *list[], const int max ) const { return 0; }
void				idGameEdit::MapAddEntity( const idDict *dict ) const {}
int					idGameEdit::MapGetEntitiesMatchingClassWithString( const char *classname, const char *match, const char *list[], const int max ) const { return 0; }
void				idGameEdit::MapRemoveEntity( const char *name ) const {}
void				idGameEdit::MapEntityTranslate( const char *name, const idVec3 &v ) const {}

// ---------------------------------------------------------------------------------------------

static idbGame			gameLocal;
static idGameEdit		gameEditLocal;
idGame *				game = &gameLocal;
idGameEdit *			gameEdit = &gameEditLocal;
static gameExport_t		gameExport;

extern "C" gameExport_t *GetGameAPI( gameImport_t *import ) {
	if ( import->version == GAME_API_VERSION ) {
		sys							= import->sys;
		common						= import->common;
		cmdSystem					= import->cmdSystem;
		cvarSystem					= import->cvarSystem;
		fileSystem					= import->fileSystem;
		networkSystem				= import->networkSystem;
		renderSystem				= import->renderSystem;
		soundSystem					= import->soundSystem;
		renderModelManager			= import->renderModelManager;
		uiManager					= import->uiManager;
		declManager					= import->declManager;
		AASFileManager				= import->AASFileManager;
		collisionModelManager		= import->collisionModelManager;
	}

	idLib::sys					= sys;
	idLib::common				= common;
	idLib::cvarSystem			= cvarSystem;
	idLib::fileSystem			= fileSystem;

	gameExport.version = GAME_API_VERSION;
	gameExport.game = game;
	gameExport.gameEdit = gameEdit;
	return &gameExport;
}

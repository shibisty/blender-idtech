<#
.SYNOPSIS
  Сборка хостов музея idTech одной командой на Visual Studio 2022+: Doom 3 (GPL), Doom 3 BFG Edition (GPL), Quake (WinQuake, GPL),
  Quake 2, Quake III Arena, Return to Castle Wolfenstein (одиночная), Wolfenstein: Enemy Territory (GPL).

.DESCRIPTION
  1. Проверяет git и Visual Studio 2022 (или новее) с C++ для Win32 (набор v143, без него — самый новый: VS2026 — v145).
     Doom 3: нужен компонент MFC (DOOM3.exe собирается с редакторами, Release линкует nafxcw.lib).
     BFG: нужен DirectX SDK (June 2010) — XAudio2 2.7 и X3DAudio: -DxSdk, переменная DXSDK_DIR или копия SDK
     в соседнем blender-xray (museum\soc-1.0\Sources\Externals\DXSDK_Jun2010, x86).
  2. Исходники — подмодули git (коммиты закреплены в этом репозитории):
       museum\doom3       — id-Software/DOOM-3     @ a9c49da (релиз GPL 22.11.2011)
       museum\doom3-bfg   — id-Software/DOOM-3-BFG @ 1caba19 (релиз GPL 26.11.2012 + правка заголовков 2015)
       museum\quake       — id-Software/Quake      @ bf4ac42 (WinQuake: программный рендер)
       museum\quake2      — id-Software/Quake-2 (3.21, рендер ref_gl)
       museum\quake3      — id-Software/Quake-III-Arena (код 1.32, рендер OpenGL)
       museum\rtcw        — id-Software/RTCW-SP     (одиночная игра 1.41, рендер OpenGL)
       museum\et          — id-Software/Enemy-Territory (2.60b, рендер OpenGL)
     Если есть локальные клоны (-Sources, по умолчанию C:\OSPanel6\home\references\idtech\DOOM-3, \DOOM-3-BFG, \Quake), подмодули
     берутся из них, без сети. Каждый запуск: submodule update + сброс правок (reset --hard, clean).
  3. Накладывает правки сборки (hosts\<экспонат>\patches) — только то, без чего дерево не собирается на VS2022+.
  4. Doom 3: решение neo\doom.sln (DoomDLL: DOOM3.exe, idLib, curl, TypeInfo) + мост hosts\doom3\idbGame
     (gamex86.dll вместо игры). BFG: копия проекта exe (neo\doomexe_idb.vcxproj) с мостом hosts\doom3-bfg\idb_bfg.cpp,
     игра d3xp остаётся в exe как есть. Quake: свой проект hosts\quake\quake_idb.vcxproj (файлы движка из museum\quake\WinQuake,
     платформа — sys_idb.c и vid_idb.c моста вместо sys_win.c и vid_win.c). idTech 3: свои проекты hosts\quake3\quake3_idb.vcxproj,
     hosts\rtcw\rtcw_idb.vcxproj, hosts\et\et_idb.vcxproj (файлы движка и рендера по спискам vcproj id, мост — hosts\quake3\idb_q3_glue.c
     через подмену имён при компиляции win_main.c и win_glimp.c); у ET — qcommon\dl_main_stubs.c вместо libcurl. Quake 2:
     hosts\quake2\quake2_idb.vcxproj (файлы quake2.dsp + мост hosts\quake2\idb_q2_glue.c, подмена имён в sys_win.c и vid_dll.c)
     и hosts\quake2\ref_gl_idb.vcxproj (ref_gl.dll по ref_gl.dsp, без правок).
  5. Раскладывает runtime\<экспонат>: bin\, home\ (fs_savepath хоста), game_path.txt (fs_basepath — каталог игры).
     Данные игры не копируются: движок читает pk4/resources прямо из установленной игры.

.EXAMPLE
  build.bat -Doom3Game "C:\Games\Doom 3"
  build.bat -Exhibit doom3-bfg -BfgGame "C:\Program Files (x86)\Steam\steamapps\common\DOOM 3 BFG Edition"
  build.bat -Exhibit quake -QuakeGame "C:\Program Files (x86)\Steam\steamapps\common\Quake"
  build.bat -NoFetch -Rebuild
#>
[CmdletBinding()]
param(
    [ValidateSet('all', 'doom3', 'doom3-bfg', 'quake', 'quake2', 'quake3', 'rtcw', 'et')] [string[]] $Exhibit = @('all'),
    # каталог игры Doom 3 (base\pak000.pk4, патч 1.3.1); запоминается в runtime\doom3\game_path.txt
    [string] $Doom3Game = '',
    # каталог Doom 3 BFG Edition (base\*.resources); запоминается в runtime\doom3-bfg\game_path.txt
    [string] $BfgGame = '',
    # каталог Quake (id1\pak0.pak, хватит shareware); запоминается в runtime\quake\game_path.txt
    [string] $QuakeGame = '',
    # каталоги игр Quake 2 и idTech 3 (baseq2\pak0.pak, baseq3\pak0.pk3, Main\pak0.pk3, etmain\pak0.pk3);
    # запоминаются в runtime\<экспонат>\game_path.txt
    [string] $Q2Game = '',
    [string] $Q3Game = '',
    [string] $RtcwGame = '',
    [string] $EtGame = '',
    # каталог с локальными клонами id-Software (DOOM-3, DOOM-3-BFG)
    [string] $Sources = 'C:\OSPanel6\home\references\idtech',
    # DirectX SDK (June 2010): папка с Include\XAudio2.h и Lib (x86); пусто — DXSDK_DIR или соседний blender-xray
    [string] $DxSdk = '',
    [switch] $NoFetch,
    [switch] $Rebuild
)

$ErrorActionPreference = 'Stop'
$Root    = Split-Path -Parent $MyInvocation.MyCommand.Path
$Museum  = Join-Path $Root 'museum'
$Config  = 'Release'
$BuildD3  = ($Exhibit -contains 'all') -or ($Exhibit -contains 'doom3')
$BuildBfg = ($Exhibit -contains 'all') -or ($Exhibit -contains 'doom3-bfg')
$BuildQ1  = ($Exhibit -contains 'all') -or ($Exhibit -contains 'quake')
# Quake 2 и idTech 3: экспонат, каталог исходников (подмодуль), его подкаталог с кодом, локальный клон, каталог игры и её маркер,
# библиотеки рендера рядом с exe (Quake 2: ref_gl.dll)
$Q3List = @(
    @{ name = 'quake2'; title = 'Quake 2';         local = 'Quake-2';         code = '.';    game = $Q2Game;   dir = 'baseq2'; marker = 'pak0.pak'; dlls = @('ref_gl') },
    @{ name = 'quake3'; title = 'Quake III Arena'; local = 'Quake-III-Arena'; code = 'code'; game = $Q3Game;   dir = 'baseq3'; marker = 'pak0.pk3' },
    @{ name = 'rtcw';   title = 'RTCW (SP)';       local = 'RTCW-SP';         code = 'src';  game = $RtcwGame; dir = 'Main';   marker = 'pak0.pk3' },
    @{ name = 'et';     title = 'Enemy Territory'; local = 'Enemy-Territory'; code = 'src';  game = $EtGame;   dir = 'etmain'; marker = 'pak0.pk3' }
) | Where-Object { ($Exhibit -contains 'all') -or ($Exhibit -contains $_.name) }

function Step($text) { Write-Host ''; Write-Host "== $text" -ForegroundColor Cyan }
function Ok($text)   { Write-Host "   $text" -ForegroundColor Green }
function Info($text) { Write-Host "   $text" }
function Warn($text) { Write-Host "   $text" -ForegroundColor Yellow }
function Fail($text) { Write-Host ''; Write-Host "ОШИБКА: $text" -ForegroundColor Red; exit 1 }

function Run($exe, [string[]] $argv) {
    # PowerShell 5.1: stderr утилит при Stop превращается в исключение — здесь важен только код возврата
    $ErrorActionPreference = 'Continue'
    & $exe @argv 2>&1 | ForEach-Object { if ($_ -is [System.Management.Automation.ErrorRecord]) { $_.Exception.Message } else { $_ } } | Out-Host
    return $LASTEXITCODE
}

function Reset-Submodule($dir) {
    if ((Run 'git' @('-C', $dir, 'reset', '-q', '--hard')) -ne 0) { Fail "git reset в $dir" }
    Run 'git' @('-C', $dir, 'clean', '-q', '-f', '-d', '-e', 'build/') | Out-Null
    Ok "$(Split-Path $dir -Leaf): $(git -C $dir log -1 --format='%h %ad %s' --date=short)"
}

function Apply-Patches($tree, $patchDir) {
    if (-not (Test-Path $patchDir)) { return }
    foreach ($p in Get-ChildItem $patchDir -Filter '*.patch' | Sort-Object Name) {
        if ((Run 'git' @('-C', $tree, 'apply', '--ignore-whitespace', '--whitespace=nowarn', $p.FullName)) -ne 0) {
            Fail "не применилась правка $($p.Name)"
        }
        Ok "правка: $($p.Name)"
    }
}

function Stop-Hosts($binDir) {
    # хост, запущенный аддоном Blender, держит exe/dll в runtime\<экспонат>\bin — закрываем его перед копированием
    $full = [IO.Path]::GetFullPath($binDir).TrimEnd('\') + '\'
    $procs = Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith($full, [StringComparison]::OrdinalIgnoreCase) }
    foreach ($p in $procs) {
        Warn "закрываю запущенный хост: $($p.Path) (pid $($p.Id)); в Blender он перезапустится сам"
        Stop-Process -Id $p.Id -Force
        $p.WaitForExit(10000) | Out-Null
    }
}

function Game-Path($runtime, [string] $given, [string] $marker, [string] $what) {
    $file = Join-Path $runtime 'game_path.txt'
    if (-not $given -and (Test-Path $file)) { $given = (Get-Content $file -Raw).Trim() }
    if (-not $given) { Warn "каталог игры не задан ($what) — укажи его (запомнится) или в настройках аддона"; return '' }
    if (-not (Get-ChildItem (Join-Path $given 'base') -Filter $marker -ErrorAction SilentlyContinue)) {
        Fail "в $given\base нет $marker — нужен каталог игры $what"
    }
    Set-Content -Path $file -Value $given -Encoding UTF8
    Ok "игра: $given"
    return $given
}

# ------------------------------------------------------------------------------------------------
Step 'Проверка окружения'

if (-not (Get-Command git -ErrorAction SilentlyContinue)) { Fail 'нет git в PATH (https://git-scm.com)' }
Ok "git: $((git --version) -join ' ')"
if (-not (Test-Path (Join-Path $Root '.git'))) { Fail "$Root — не репозиторий git: нужен git clone (подмодули), а не архив" }
# «dubious ownership»: доверяем своему репозиторию, подмодулям и локальным клонам — только для git в этом скрипте
$safe = @($Root, (Join-Path $Museum 'doom3'), (Join-Path $Museum 'doom3-bfg'), (Join-Path $Museum 'quake'),
          (Join-Path $Sources 'DOOM-3'), (Join-Path $Sources 'DOOM-3-BFG'), (Join-Path $Sources 'Quake')) +
        @($Q3List | ForEach-Object { (Join-Path $Museum $_.name); (Join-Path $Sources $_.local) }) |
    ForEach-Object { $_ -replace '\\', '/' }
$env:GIT_CONFIG_COUNT = "$($safe.Count + 1)"
for ($i = 0; $i -lt $safe.Count; $i++) {
    Set-Item "env:GIT_CONFIG_KEY_$i" 'safe.directory'
    Set-Item "env:GIT_CONFIG_VALUE_$i" $safe[$i]
}
# подмодули из локальных клонов: git 2.38.1+ по умолчанию не клонирует по пути файловой системы
Set-Item "env:GIT_CONFIG_KEY_$($safe.Count)" 'protocol.file.allow'
Set-Item "env:GIT_CONFIG_VALUE_$($safe.Count)" 'always'

$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
if (-not (Test-Path $vswhere)) { Fail 'не найден vswhere.exe — установи Visual Studio 2022 с «Разработка классических приложений на C++»' }
$vsPath = & $vswhere -latest -products * -version '[17.0,' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (-not $vsPath) { Fail 'нет Visual Studio 2022+ с компонентом C++ (MSVC x86/x64)' }
$msbuild = & $vswhere -latest -products * -version '[17.0,' -requires Microsoft.Component.MSBuild -find 'MSBuild\**\Bin\MSBuild.exe' | Select-Object -First 1
if (-not $msbuild) { Fail "нет MSBuild в $vsPath" }
Ok "$(& $vswhere -latest -products * -version '[17.0,' -property displayName) : $vsPath"
$toolsets = Get-ChildItem -Path (Join-Path $vsPath 'MSBuild\Microsoft\VC') -Recurse -Directory -ErrorAction SilentlyContinue |
    Where-Object { $_.FullName -match '\\Platforms\\Win32\\PlatformToolsets\\v(\d{3})$' -and [int]$matches[1] -ge 143 } |
    ForEach-Object { $_.Name } | Sort-Object -Unique
if (-not $toolsets) { Fail 'нет набора инструментов MSVC для Win32 (v143 или новее)' }
if ($toolsets -contains 'v143') { $Toolset = 'v143' } else { $Toolset = ($toolsets | Sort-Object { [int]$_.Substring(1) } | Select-Object -Last 1) }
Ok "набор инструментов: $Toolset (Win32); проекты id (VS2010, без PlatformToolset) собираются им же"

# Чего-то не хватает для экспоната: если его просили явно — ошибка, если собираем всё — пропустить с предупреждением
$All = $Exhibit -contains 'all'
function Missing($name, $text) {
    if (-not $All) { Fail $text }
    Warn "$text"
    Warn "-> $name пропускается, собираются остальные экспонаты"
}

if ($BuildD3) {
    # MFC ищется у той версии MSVC, которой будет идти сборка (у каждой версии свой atlmfc)
    $verFile = Join-Path $vsPath "VC\Auxiliary\Build\Microsoft.VCToolsVersion.$Toolset.default.txt"
    if (-not (Test-Path $verFile)) { $verFile = Join-Path $vsPath 'VC\Auxiliary\Build\Microsoft.VCToolsVersion.default.txt' }
    $msvcVer = if (Test-Path $verFile) { (Get-Content $verFile -Raw).Trim() } else { '' }
    Info "MFC: проверка для MSVC $msvcVer ($Toolset)"
    foreach ($d in Get-ChildItem (Join-Path $vsPath 'VC\Tools\MSVC') -Directory -ErrorAction SilentlyContinue) {
        $l = Join-Path $d.FullName 'atlmfc\lib\x86'
        $have = @('nafxcw.lib', 'uafxcw.lib', 'mfc140.lib', 'mfc140u.lib') | Where-Object { Test-Path (Join-Path $l $_) }
        $mark = if ($d.Name -eq $msvcVer) { '*' } else { ' ' }
        Info ("  $mark MSVC {0,-14} atlmfc\lib\x86: {1}" -f $d.Name, $(if ($have) { $have -join ', ' } else { 'нет' }))
    }
    $mbcs = Join-Path $vsPath "VC\Tools\MSVC\$msvcVer\atlmfc\lib\x86\nafxcw.lib"
    $setup = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\setup.exe'
    $howto = ("нужна многобайтовая (MBCS) статическая MFC для x86: $mbcs. " +
              "Компонент установщика: Microsoft.VisualStudio.Component.VC.ATLMFC («C++ MFC для последних средств сборки» — " +
              "именно последних, той же версии MSVC, что отмечена *), поставить из командной строки: " +
              "`"$setup`" modify --installPath `"$vsPath`" --add Microsoft.VisualStudio.Component.VC.ATLMFC --passive")
    if (Test-Path $mbcs) {
        Ok "MFC (MBCS): $(Split-Path $mbcs)"
    } else {
        $BuildD3 = $false
        Missing 'Doom 3' "Doom 3: $howto"
    }
}
if ($BuildBfg) {
    $dx = $null
    foreach ($c in @($DxSdk, $env:DXSDK_DIR, (Join-Path (Split-Path $Root) 'blender-xray\museum\soc-1.0\Sources\Externals\DXSDK_Jun2010'))) {
        if ($c -and (Test-Path (Join-Path $c 'Include\xaudio2.h'))) { $dx = (Resolve-Path $c).Path.TrimEnd('\'); break }
    }
    if ($dx) {
        # установленный SDK: Lib\x86; копия в дереве X-Ray: Lib (только x86)
        $DxLib = Join-Path $dx 'Lib\x86'
        if (-not (Test-Path (Join-Path $DxLib 'X3DAudio.lib'))) { $DxLib = Join-Path $dx 'Lib' }
        if (-not (Test-Path (Join-Path $DxLib 'X3DAudio.lib'))) { Fail "в $dx нет Lib\x86\X3DAudio.lib и Lib\X3DAudio.lib" }
        Ok "DirectX SDK: $dx (библиотеки: $DxLib)"
    } else {
        $BuildBfg = $false
        Missing 'Doom 3 BFG' ('Doom 3 BFG: нет DirectX SDK (June 2010) — XAudio2 2.7 и X3DAudio из него (переменная DXSDK_DIR). ' +
                              'Установщик DXSDK_Jun10.exe от Microsoft; ошибку S1023 при установке (Visual C++ 2010 Redistributable) можно пропустить.')
    }
}
if (-not $BuildD3 -and -not $BuildBfg -and -not $BuildQ1 -and -not $Q3List) { Fail 'нечего собирать: ни одному экспонату не хватает окружения (см. выше)' }

# ------------------------------------------------------------------------------------------------
Step 'Исходники'

$subs = @()
if ($BuildD3)  { $subs += @{ path = 'museum/doom3';     local = (Join-Path $Sources 'DOOM-3') } }
if ($BuildBfg) { $subs += @{ path = 'museum/doom3-bfg'; local = (Join-Path $Sources 'DOOM-3-BFG') } }
if ($BuildQ1)  { $subs += @{ path = 'museum/quake';     local = (Join-Path $Sources 'Quake') } }
foreach ($g in $Q3List) { $subs += @{ path = "museum/$($g.name)"; local = (Join-Path $Sources $g.local) } }
foreach ($s in $subs) {
    # локальный клон вместо GitHub — только в .git/config этого клона, .gitmodules не меняется
    if (Test-Path (Join-Path $s.local '.git')) {
        Run 'git' @('-C', $Root, 'config', "submodule.$($s.path).url", $s.local) | Out-Null
        Info "$($s.path) <- $($s.local)"
    }
}
$a = @('-C', $Root, 'submodule', 'update', '--init', '--checkout', '--force')
if ($NoFetch) { $a += '--no-fetch' }
if ((Run 'git' ($a + @('--') + ($subs | ForEach-Object { $_.path }))) -ne 0) { Fail 'git submodule update не удался' }

$common = @('/p:Configuration=Release', '/p:Platform=Win32', "/p:PlatformToolset=$Toolset", '/m', '/nologo', '/v:minimal')
if ($Rebuild) { $target = 'Rebuild' } else { $target = 'Build' }

# ================================================================================================
if ($BuildD3) {
    $Tree    = Join-Path $Museum 'doom3'
    $Neo     = Join-Path $Tree 'neo'
    $Runtime = Join-Path $Root 'runtime\doom3'
    $Host3   = Join-Path $Root 'hosts\doom3'
    $Out     = Join-Path $Tree 'build\Win32\Release'

    Step 'Doom 3: правки'
    Reset-Submodule $Tree
    Apply-Patches $Tree (Join-Path $Host3 'patches')

    Step 'Doom 3: сборка'
    New-Item -ItemType Directory -Force $Out | Out-Null
    $compatLib = Join-Path $Out 'idb_compat'
    $log0 = Join-Path $Out 'build_idb_compat.log'
    if ((Run $msbuild (@((Join-Path $Host3 'compat\dxerr\DxErr.vcxproj'), "/t:$target", "/p:IdbOut=$compatLib") + $common + @("/flp:LogFile=$log0;Verbosity=normal"))) -ne 0) {
        Fail "не собралась пустая DxErr.lib. Пришли $log0"
    }
    $override = Join-Path $Host3 'compat\idb.override.props'
    $log1 = Join-Path $Out 'build_engine.log'
    Info "DOOM3.exe (DoomDLL, idLib, curl, TypeInfo), лог: $log1"
    $t = 'exes\DoomDLL'; if ($Rebuild) { $t = 'exes\DoomDLL:Rebuild' }   # DoomDLL лежит в папке решения exes
    if ((Run $msbuild (@((Join-Path $Neo 'doom.sln'), "/t:$t", "/p:ForceImportAfterCppTargets=$override", "/p:IdbCompatLib=$compatLib") + $common + @("/flp:LogFile=$log1;Verbosity=normal"))) -ne 0) {
        Fail "сборка Doom 3 не удалась. Пришли $log1"
    }
    $log2 = Join-Path $Out 'build_bridge.log'
    Info "мост gamex86.dll, лог: $log2"
    $bridgeOut = Join-Path $Out 'idb'
    if ((Run $msbuild (@((Join-Path $Host3 'idbGame\idbGame.vcxproj'), "/t:$target", "/p:IdbNeo=$Neo", "/p:IdbOut=$bridgeOut") + $common + @("/flp:LogFile=$log2;Verbosity=normal"))) -ne 0) {
        Fail "сборка моста не удалась. Пришли $log2"
    }
    foreach ($f in @("$Out\DOOM3.exe", "$bridgeOut\gamex86.dll")) { if (-not (Test-Path $f)) { Fail "после сборки нет $f" } }
    Ok 'DOOM3.exe, gamex86.dll (мост)'

    Step 'Doom 3: runtime'
    $bin = Join-Path $Runtime 'bin'
    New-Item -ItemType Directory -Force $bin, (Join-Path $Runtime 'home\base') | Out-Null
    Stop-Hosts $bin
    Copy-Item "$Out\DOOM3.exe" $bin -Force
    Get-ChildItem $bridgeOut -File -Filter 'gamex86.*' | Where-Object { $_.Extension -in '.dll', '.pdb' } | Copy-Item -Destination $bin -Force
    $oal = Join-Path $Neo 'openal\lib\OpenAL32.dll'
    if (Test-Path $oal) { Copy-Item $oal $bin -Force }
    $d3game = Game-Path $Runtime $Doom3Game 'pak00*.pk4' 'Doom 3'
    Ok "runtime: $Runtime"
}

# ================================================================================================
if ($BuildBfg) {
    $Tree    = Join-Path $Museum 'doom3-bfg'
    $Neo     = Join-Path $Tree 'neo'
    $Runtime = Join-Path $Root 'runtime\doom3-bfg'
    $HostB   = Join-Path $Root 'hosts\doom3-bfg'
    $Out     = Join-Path $Tree 'build\Win32\Release'

    Step 'Doom 3 BFG: правки и проект с мостом'
    Reset-Submodule $Tree
    Apply-Patches $Tree (Join-Path $HostB 'patches')
    # копия проекта exe: своё имя (свои промежуточные файлы и Doom3BFG_idb.exe) + один файл моста; игра d3xp — как была
    $src = Join-Path $Neo 'doomexe.vcxproj'
    $dst = Join-Path $Neo 'doomexe_idb.vcxproj'
    $x = [IO.File]::ReadAllText($src)
    $x = $x.Replace('<ProjectName>Doom3BFG</ProjectName>', '<ProjectName>Doom3BFG_idb</ProjectName>')
    $item = "    <ClCompile Include=`"$HostB\idb_bfg.cpp`">`r`n      <PrecompiledHeader>NotUsing</PrecompiledHeader>`r`n    </ClCompile>`r`n"
    $i = $x.IndexOf('    <ClCompile Include="aas\AASFile.cpp" />')
    if ($i -lt 0 -or $x -notmatch 'Doom3BFG_idb') { Fail "doomexe.vcxproj не похож на ожидаемый (id-Software/DOOM-3-BFG 1caba19)" }
    [IO.File]::WriteAllText($dst, $x.Insert($i, $item))
    Ok "проект: $dst"

    Step 'Doom 3 BFG: сборка'
    New-Item -ItemType Directory -Force $Out | Out-Null
    $override = Join-Path $HostB 'compat\idb.override.props'
    $log1 = Join-Path $Out 'build_engine.log'
    Info "Doom3BFG_idb.exe (idLib, d3xp, external, amplitude, doomclassic), лог: $log1"
    $env:DXSDK_DIR = "$dx\"           # проекты BFG берут $(DXSDK_DIR)\Include и \Lib\x86
    if ((Run $msbuild (@($dst, "/t:$target", "/p:SolutionDir=$Neo\", "/p:ForceImportAfterCppTargets=$override", "/p:IdbDxLib=$DxLib") + $common + @("/flp:LogFile=$log1;Verbosity=normal"))) -ne 0) {
        Fail "сборка Doom 3 BFG не удалась. Пришли $log1"
    }
    $exe = Join-Path $Out 'Doom3BFG_idb.exe'
    if (-not (Test-Path $exe)) { Fail "после сборки нет $exe" }
    Ok 'Doom3BFG_idb.exe (движок BFG + мост)'

    Step 'Doom 3 BFG: runtime'
    $bin = Join-Path $Runtime 'bin'
    New-Item -ItemType Directory -Force $bin, (Join-Path $Runtime 'home\base') | Out-Null
    Stop-Hosts $bin
    Copy-Item $exe (Join-Path $bin 'Doom3BFG.exe') -Force
    $pdb = Join-Path $Out 'Doom3BFG_idb.pdb'
    if (Test-Path $pdb) { Copy-Item $pdb (Join-Path $bin 'Doom3BFG.pdb') -Force }
    $bfggame = Game-Path $Runtime $BfgGame '*.resources' 'Doom 3 BFG Edition'
    Ok "runtime: $Runtime"
}

# ================================================================================================
if ($BuildQ1) {
    $Tree    = Join-Path $Museum 'quake'
    $Runtime = Join-Path $Root 'runtime\quake'
    $HostQ   = Join-Path $Root 'hosts\quake'
    $Out     = Join-Path $Tree 'build\Win32\Release'

    Step 'Quake: правки'
    Reset-Submodule $Tree
    Apply-Patches $Tree (Join-Path $HostQ 'patches')

    Step 'Quake: сборка'
    New-Item -ItemType Directory -Force $Out | Out-Null
    $log1 = Join-Path $Out 'build_quake.log'
    Info "quake_idb.exe (WinQuake Win32, программный рендер 1996 года + мост), лог: $log1"
    if ((Run $msbuild (@((Join-Path $HostQ 'quake_idb.vcxproj'), "/t:$target", "/p:IdbSrc=$(Join-Path $Tree 'WinQuake')", "/p:IdbOut=$Out") + $common + @("/flp:LogFile=$log1;Verbosity=normal"))) -ne 0) {
        Fail "сборка Quake не удалась. Пришли $log1"
    }
    $exe = Join-Path $Out 'quake_idb.exe'
    if (-not (Test-Path $exe)) { Fail "после сборки нет $exe" }
    Ok 'quake_idb.exe'

    Step 'Quake: runtime'
    $bin = Join-Path $Runtime 'bin'
    New-Item -ItemType Directory -Force $bin, (Join-Path $Runtime 'home\id1\maps') | Out-Null
    try {
        Copy-Item $exe $bin -Force -ErrorAction Stop
    } catch {
        Fail ("хост Quake ещё запущен (runtime\quake\bin\quake_idb.exe занят): нажми Stop в панели idTech " +
              "(Render > idTech) или закрой Blender и запусти сборку снова")
    }
    $pdb = Join-Path $Out 'quake_idb.pdb'
    if (Test-Path $pdb) { Copy-Item $pdb $bin -Force }
    Remove-Item (Join-Path $Out 'intermediate') -Recurse -Force -ErrorAction SilentlyContinue
    # сборщик карт всей сцены (idb_qbsp.exe) был у хоста x64 с правками 0002/0003 — рендер вернулся к оригиналу
    Remove-Item (Join-Path $bin 'idb_qbsp.exe') -ErrorAction SilentlyContinue
    # каталог игры: id1\pak0.pak (палитра, gfx.wad; хватит shareware — карту сцены мост грузит сам)
    $file = Join-Path $Runtime 'game_path.txt'
    $qg = $QuakeGame
    if (-not $qg -and (Test-Path $file)) { $qg = (Get-Content $file -Raw).Trim() }
    if (-not $qg) {
        Warn 'каталог Quake не задан (-QuakeGame) — укажи его (запомнится) или в настройках аддона'
    } elseif (-not (Test-Path (Join-Path $qg 'id1\pak0.pak'))) {
        Fail "в $qg\id1 нет pak0.pak — нужен каталог игры Quake"
    } else {
        Set-Content -Path $file -Value $qg -Encoding UTF8
        Ok "игра: $qg"
    }
    Ok "runtime: $Runtime"
}

# ================================================================================================
foreach ($g in $Q3List) {
    $Tree    = Join-Path $Museum $g.name
    $Runtime = Join-Path $Root "runtime\$($g.name)"
    $Out     = Join-Path $Tree 'build\Win32\Release'
    $proj    = Join-Path $Root "hosts\$($g.name)\$($g.name)_idb.vcxproj"

    Step "$($g.title): сборка"
    Reset-Submodule $Tree
    New-Item -ItemType Directory -Force $Out | Out-Null
    $log = Join-Path $Out "build_$($g.name).log"
    Info "$($g.name)_idb.exe (движок и рендер OpenGL Win32 + мост), лог: $log"
    if ((Run $msbuild (@($proj, "/t:$target", "/p:IdbSrc=$(Join-Path $Tree $g.code)", "/p:IdbOut=$Out") + $common + @("/flp:LogFile=$log;Verbosity=normal"))) -ne 0) {
        Fail "сборка $($g.title) не удалась. Пришли $log"
    }
    $exe = Join-Path $Out "$($g.name)_idb.exe"
    if (-not (Test-Path $exe)) { Fail "после сборки нет $exe" }
    Ok "$($g.name)_idb.exe"

    Step "$($g.title): runtime"
    $bin = Join-Path $Runtime 'bin'
    New-Item -ItemType Directory -Force $bin | Out-Null
    try {
        Copy-Item $exe $bin -Force -ErrorAction Stop
    } catch {
        Fail ("хост $($g.title) ещё запущен (runtime\$($g.name)\bin занят): нажми Stop в панели idTech " +
              "(Render > idTech) или закрой Blender и запусти сборку снова")
    }
    $pdb = Join-Path $Out "$($g.name)_idb.pdb"
    if (Test-Path $pdb) { Copy-Item $pdb $bin -Force }
    foreach ($d in @($g.dlls)) {
        if (-not $d) { continue }
        $dll = Join-Path $Out "$d.dll"
        if (-not (Test-Path $dll)) { Fail "после сборки нет $dll" }
        Copy-Item $dll $bin -Force
        if (Test-Path (Join-Path $Out "$d.pdb")) { Copy-Item (Join-Path $Out "$d.pdb") $bin -Force }
        Ok "$d.dll"
    }
    # промежуточные файлы сборки (obj) не нужны: место на диске
    Remove-Item (Join-Path $Out 'intermediate') -Recurse -Force -ErrorAction SilentlyContinue
    $file = Join-Path $Runtime 'game_path.txt'
    $gg = $g.game
    if (-not $gg -and (Test-Path $file)) { $gg = (Get-Content $file -Raw).Trim() }
    if (-not $gg) {
        Warn "каталог игры $($g.title) не задан — укажи его (запомнится) или в настройках аддона"
    } elseif (-not (Test-Path (Join-Path $gg "$($g.dir)\$($g.marker)"))) {
        Fail "в $gg\$($g.dir) нет $($g.marker) — нужен каталог игры $($g.title)"
    } else {
        Set-Content -Path $file -Value $gg -Encoding UTF8
        Ok "игра: $gg"
    }
    Ok "runtime: $Runtime"
}

# аддон Blender — zip для Edit > Preferences > Get Extensions > Install from Disk
$addonZip = Join-Path $Root 'runtime\idtech_bridge.zip'
New-Item -ItemType Directory -Force (Split-Path $addonZip) | Out-Null
if (Test-Path $addonZip) { Remove-Item $addonZip }
# в пакет — путь к runtime: аддон находит хосты сам, пока в настройках пути не заданы (prefs.runtime_root)
$rootTxt = Join-Path $Root 'addon\idtech_bridge\runtime_root.txt'
Set-Content -Path $rootTxt -Value (Join-Path $Root 'runtime') -Encoding UTF8
Compress-Archive -Path (Join-Path $Root 'addon\idtech_bridge\*') -DestinationPath $addonZip
Ok "аддон: $addonZip"

Step 'Итог'
if (-not $BuildD3 -and ($Exhibit -contains 'all' -or $Exhibit -contains 'doom3')) { Warn 'Doom 3:  НЕ СОБРАН (см. начало вывода: окружение)' }
if (-not $BuildBfg -and ($Exhibit -contains 'all' -or $Exhibit -contains 'doom3-bfg')) { Warn 'BFG:     НЕ СОБРАН (см. начало вывода: окружение)' }
if ($BuildD3)  { Info "Doom 3:  $(Join-Path $Root 'runtime\doom3\bin\DOOM3.exe')" }
if ($BuildBfg) { Info "BFG:     $(Join-Path $Root 'runtime\doom3-bfg\bin\Doom3BFG.exe')" }
if ($BuildQ1)  { Info "Quake:   $(Join-Path $Root 'runtime\quake\bin\quake_idb.exe')" }
foreach ($g in $Q3List) { Info ("{0,-8} {1}" -f "$($g.name):", (Join-Path $Root "runtime\$($g.name)\bin\$($g.name)_idb.exe")) }
Info 'Blender: установи runtime\idtech_bridge.zip, в настройках аддона «Хост Doom 3» = путь выше, движок рендера — idTech (museum).'

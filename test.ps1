<#
.SYNOPSIS
  Тесты аддона idtech_bridge: модульные и в Blender (тот же tests\run.py).

.EXAMPLE
  test.bat                        # Blender ищется сам (Program Files\Blender Foundation, PATH)
  test.bat -Blender "D:\Blender 5.1\blender.exe"
  test.bat -Python python         # без Blender: только модульные (нужен numpy)
#>
param(
    [string]$Blender = $env:BLENDER,
    [string]$Python = ''
)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Run = Join-Path $Root 'tests\run.py'

function Find-Blender {
    $c = @()
    foreach ($base in @($env:ProgramFiles, ${env:ProgramFiles(x86)})) {
        if ($base -and (Test-Path (Join-Path $base 'Blender Foundation'))) {
            $c += Get-ChildItem (Join-Path $base 'Blender Foundation') -Directory |
                  ForEach-Object { Join-Path $_.FullName 'blender.exe' } | Where-Object { Test-Path $_ }
        }
    }
    $cmd = Get-Command blender -ErrorAction SilentlyContinue
    if ($cmd) { $c += $cmd.Source }
    # самый новый по версии файла
    $c | Sort-Object { [version]((Get-Item $_).VersionInfo.FileVersion -replace '[^\d.].*$', '') } -Descending |
        Select-Object -First 1
}

if ($Python) {
    Write-Host "== модульные тесты ($Python)" -ForegroundColor Cyan
    & $Python $Run -v
    exit $LASTEXITCODE
}

if (-not $Blender) { $Blender = Find-Blender }
if (-not $Blender -or -not (Test-Path $Blender)) {
    Write-Host 'Blender не найден: укажи -Blender "путь\blender.exe" или переменную BLENDER' -ForegroundColor Red
    exit 2
}
Write-Host "== тесты в Blender: $Blender" -ForegroundColor Cyan
& $Blender -b --factory-startup --python-exit-code 1 --python $Run -- -v
$code = $LASTEXITCODE
if ($code -eq 0) { Write-Host '== все тесты прошли' -ForegroundColor Green }
else { Write-Host "== тесты не прошли (код $code)" -ForegroundColor Red }
exit $code

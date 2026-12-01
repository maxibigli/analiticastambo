# Compila y corre las pruebas de main/vigia_logica.c con el compilador de Microsoft (Build Tools). No toca la placa.
$proyecto = Split-Path $PSScriptRoot -Parent
$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$vs = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (-not $vs) { Write-Error 'No encontré el compilador de Microsoft (Visual Studio Build Tools).'; exit 1 }
$salida = Join-Path $env:TEMP 'pantalla_lactia_pruebas'
New-Item -ItemType Directory -Force $salida | Out-Null
# Un .cmd temporal evita los problemas de comillas al pasarle rutas con espacios a cmd.exe.
$guion = Join-Path $salida 'compilar_y_probar_vigia.cmd'
@"
@echo off
call "$vs\VC\Auxiliary\Build\vcvars64.bat" >nul
if errorlevel 1 exit /b 1
cl /nologo /utf-8 /W4 /WX /D_CRT_SECURE_NO_WARNINGS /Fo"$salida\\" /Fe"$salida\test_vigia.exe" "$proyecto\pruebas\test_vigia_logica.c" "$proyecto\main\vigia_logica.c"
if errorlevel 1 exit /b 1
chcp 65001 >nul
"$salida\test_vigia.exe"
"@ | Set-Content -Path $guion -Encoding Default
cmd /c $guion
exit $LASTEXITCODE

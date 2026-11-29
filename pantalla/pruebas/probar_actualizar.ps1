# Compila y corre las pruebas de main/actualizar_logica.c con el compilador de Microsoft (Build Tools). No toca la placa.
$proyecto = Split-Path $PSScriptRoot -Parent

# La tabla de particiones: todo debajo de los 16 MB (más arriba la placa no puede «mapear» la flash y ESP-SR, que mapea
# la partición model entera, se cuelga al arrancar) y dos lugares para el programa.
function Convert-Tamano([string]$t) {
    if ($t -match '^(\d+)M$') { return [long]$Matches[1] * 1MB }
    if ($t -match '^(\d+)K$') { return [long]$Matches[1] * 1KB }
    return [Convert]::ToInt64($t, 16)
}
$fin = 0L; $apps = 0; $malas = @()
foreach ($linea in Get-Content (Join-Path $proyecto 'partitions.csv')) {
    if ($linea -match '^\s*(#|$)') { continue }
    $c = $linea.Split(',') | ForEach-Object { $_.Trim() }
    $paso = if ($c[1] -eq 'app') { 0x10000 } else { 0x1000 }
    $inicio = if ($c[3]) { Convert-Tamano $c[3] } else { [long]([Math]::Ceiling($fin / $paso) * $paso) }
    if ($inicio -lt $fin) { $malas += "$($c[0]) se superpone" }
    $fin = $inicio + (Convert-Tamano $c[4])
    if ($fin -gt 16MB) { $malas += "$($c[0]) termina en 0x$('{0:X}' -f $fin), pasados los 16 MB" }
    if ($c[1] -eq 'app' -and $c[2] -like 'ota_*') { $apps++ }
}
if ($apps -lt 2) { $malas += 'faltan los dos lugares para el programa (ota_0 y ota_1)' }
if ($malas) { "partitions.csv: FALLA`n   " + ($malas -join "`n   "); exit 1 }
'partitions.csv: bien (todo debajo de los 16 MB, dos lugares para el programa)'

$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$vs = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (-not $vs) { Write-Error 'No encontré el compilador de Microsoft (Visual Studio Build Tools).'; exit 1 }
$salida = Join-Path $env:TEMP 'pantalla_lactia_pruebas'
New-Item -ItemType Directory -Force $salida | Out-Null
# Un .cmd temporal evita los problemas de comillas al pasarle rutas con espacios a cmd.exe.
$guion = Join-Path $salida 'compilar_y_probar_actualizar.cmd'
@"
@echo off
call "$vs\VC\Auxiliary\Build\vcvars64.bat" >nul
if errorlevel 1 exit /b 1
cl /nologo /utf-8 /W4 /WX /D_CRT_SECURE_NO_WARNINGS /Fo"$salida\\" /Fe"$salida\test_actualizar.exe" "$proyecto\pruebas\test_actualizar_logica.c" "$proyecto\main\actualizar_logica.c"
if errorlevel 1 exit /b 1
chcp 65001 >nul
"$salida\test_actualizar.exe"
"@ | Set-Content -Path $guion -Encoding Default
cmd /c $guion
exit $LASTEXITCODE

@echo off
REM ===========================================================
REM  Prueba de solo lectura: busca en DelPro las vacas medidas
REM  con el VPR. Arrastrar encima el archivo .xml del VPR.
REM
REM  Si no reconoce el tambo, muestra la lista; entonces:
REM    probar_cruce_vpr.bat "C:\ruta\archivo.xml" id_del_tambo
REM ===========================================================
cd /d "%~dp0"
call "%~dp0buscar_python.bat"
"%PY%" probar_cruce_vpr.py %*
echo.
pause

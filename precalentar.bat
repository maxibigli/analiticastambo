@echo off
REM ===========================================================
REM  LactIA - precalentar los caches de las secciones pesadas
REM
REM  La primera carga de Tasa de Prenez tarda ~75 segundos y se
REM  la come el primero que entra. Esto la deja lista de antes.
REM
REM  Uso:
REM    precalentar.bat          una pasada y termina
REM    precalentar.bat --loop   una pasada cada 25 minutos
REM
REM  Para que corra solo, ver PRECALENTAR.md.
REM ===========================================================
cd /d "%~dp0"

call "%~dp0buscar_python.bat"

if not defined DELPRO_PORT set DELPRO_PORT=5310

"%PY%" precalentar.py %*

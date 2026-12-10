@echo off
REM ===========================================================
REM  Deja en PY la ruta del Python 3.14 con el que corre LactIA.
REM  Lo usan los demas .bat con "call" (por eso no hay setlocal:
REM  la variable le tiene que quedar al que llama).
REM
REM  Se busca por RUTA y no con "python" a secas: "python" abre
REM  el que Windows tenga por defecto, y eso cambia al instalarse
REM  una version mas nueva sin que nadie toque nada. Ademas cada
REM  version tiene sus propias librerias.
REM
REM  Si no hay ningun 3.14 usa "python" y avisa: es preferible a
REM  dejar el servidor sin arrancar.
REM ===========================================================
set "PY="
REM El administrador de Python (Microsoft Store o python.org): el de SERVER-DELPRO
if exist "%LOCALAPPDATA%\Python\pythoncore-3.14-64\python.exe" set "PY=%LOCALAPPDATA%\Python\pythoncore-3.14-64\python.exe"
REM El instalador clasico: para el usuario, para todos o en C:\
if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python314\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python314\python.exe"
if not defined PY if exist "%ProgramFiles%\Python314\python.exe" set "PY=%ProgramFiles%\Python314\python.exe"
if not defined PY if exist "C:\Python314\python.exe" set "PY=C:\Python314\python.exe"
REM En otra carpeta: preguntarle al lanzador de Windows
if not defined PY for /f "usebackq delims=" %%P in (`py -3.14 -c "import sys; print(sys.executable)" 2^>nul`) do set "PY=%%P"
if defined PY exit /b 0

set "PY=python"
echo.
echo  *** ATENCION: no se encontro Python 3.14. Se usa "python", el que
echo  *** Windows tenga por defecto. Instalar Python 3.14 (ver INSTALL.md).
echo.
exit /b 1

@echo off
rem Installa startweb_check in un virtual environment locale (.venv) su Windows,
rem senza toccare il Python di sistema.
setlocal
set "DIR=%~dp0"
set "VENV=%DIR%.venv"

where py >nul 2>nul
if errorlevel 1 (
    echo ERRORE: launcher "py" non trovato. Installa Python 3.9 o successivo da python.org.
    exit /b 1
)
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)"
if errorlevel 1 (
    echo ERRORE: serve Python 3.9 o successivo.
    exit /b 1
)

if not exist "%VENV%\Scripts\activate.bat" (
    echo Creo il virtual environment in %VENV% ...
    py -3 -m venv "%VENV%"
    if errorlevel 1 exit /b 1
)
echo Installo le dipendenze ...
"%VENV%\Scripts\python.exe" -m pip install --quiet --upgrade pip
"%VENV%\Scripts\python.exe" -m pip install --quiet -r "%DIR%requirements.txt"
if errorlevel 1 exit /b 1
if not exist "%DIR%dati" mkdir "%DIR%dati"
if not exist "%DIR%dati\profilo.yaml" (
    copy "%DIR%profilo.esempio.yaml" "%DIR%dati\profilo.yaml" >nul
    echo Creato dati\profilo.yaml: imposta la tua ipotesi oraria prima di usare rendiconta.
)

echo.
echo Installazione completata. Passo successivo:
echo   "%DIR%run.bat" --salva-credenziali --iddip ^<ID^>
endlocal

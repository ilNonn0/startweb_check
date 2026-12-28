@echo off
rem Esegue startweb_check dentro il suo virtual environment: attiva .venv,
rem lancia lo script con gli argomenti ricevuti, disattiva .venv e restituisce
rem il codice di uscita dello script.
rem Uso:  run.bat help    elenco dei comandi (controlla, rendiconta, registra)
setlocal
set "DIR=%~dp0"
if not exist "%DIR%.venv\Scripts\activate.bat" (
    echo ERRORE: virtual environment non trovato. Esegui prima install.bat 1>&2
    exit /b 2
)
call "%DIR%.venv\Scripts\activate.bat"
python "%DIR%startweb_check.py" %*
set "CODICE=%ERRORLEVEL%"
call "%DIR%.venv\Scripts\deactivate.bat"
endlocal & exit /b %CODICE%

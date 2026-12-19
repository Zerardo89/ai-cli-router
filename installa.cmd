@echo off
setlocal EnableExtensions

set "EXIT_CODE=0"
set "PUSHED=0"
set "PY_CMD="

echo ========================================
echo   Installazione guidata di ai-router
echo ========================================
echo.

py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)" >nul 2>&1
if not errorlevel 1 (
    set "PY_CMD=py -3"
    goto :python_found
)

python -c "import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)" >nul 2>&1
if not errorlevel 1 (
    set "PY_CMD=python"
    goto :python_found
)

echo Errore: serve Python 3.11 o superiore.
echo Scarica Python da: https://www.python.org/downloads/windows/
echo Durante l'installazione spunta "Add python.exe to PATH", poi riavvia installa.cmd.
set "EXIT_CODE=1"
goto :done

:python_found
echo Python trovato: %PY_CMD%
echo.

pushd "%TEMP%" >nul 2>&1
if not errorlevel 1 set "PUSHED=1"

echo Installazione del pacchetto ai-router in corso...
%PY_CMD% -m pip install --disable-pip-version-check "%~dp0."
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" goto :install_failed

echo.
%PY_CMD% -m ai_router.cli setup %*
set "EXIT_CODE=%ERRORLEVEL%"

where ai-router >nul 2>&1
if not errorlevel 1 goto :done

echo.
echo Nota: il comando "ai-router" non risulta nel PATH.
echo Al suo posto puoi usare: %PY_CMD% -m ai_router.cli
echo Esempio: %PY_CMD% -m ai_router.cli setup
goto :done

:install_failed
echo.
echo Errore: installazione di ai-router non riuscita (codice %EXIT_CODE%).
echo Controlla i messaggi sopra e riprova.
goto :done

:done
if "%PUSHED%"=="1" popd
if not defined AI_ROUTER_NO_PAUSE pause
exit /b %EXIT_CODE%

@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
set "PYTHONHOME="
set "PYTHONPATH="
set "PYTHONNOUSERSITE=1"
if exist ".venv\Scripts\python.exe" goto :run
echo Missing Python environment. Run install-windows.ps1 first.
echo See docs\install.md for instructions.
popd
pause
exit /b 1

:run
".venv\Scripts\python.exe" -m arknights_tutor
set "result=%ERRORLEVEL%"
popd
if not "%result%"=="0" (
    echo The tutor stopped unexpectedly. See docs\install.md.
    pause
)
exit /b %result%

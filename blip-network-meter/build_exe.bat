@echo off
rem Builds dist\Blip-vX.Y.Z\Blip.exe: a single onefile, noconsole executable (NFR-12).
rem Version comes from blip.APP_VERSION so it never needs to be typed twice --
rem bump APP_VERSION in blip.py, then just rebuild.
for /f "delims=" %%v in ('python -c "import blip; print(blip.APP_VERSION)"') do set BLIP_VERSION=%%v
if "%BLIP_VERSION%"=="" (
    echo Could not read APP_VERSION from blip.py -- is Python on PATH and the venv active?
    exit /b 1
)
set DIST_DIR=dist\Blip-v%BLIP_VERSION%

rem Quit Blip first if it's running -- PyInstaller can't overwrite a locked .exe.

rem etw.py is imported lazily inside ProcMonitor.start, so name it explicitly
rem rather than relying on PyInstaller spotting the nested import.
rem assets is bundled so the window/taskbar icon (FR-318) is still there once
rem frozen -- onefile extracts it to a temp folder at startup (sys._MEIPASS).
pyinstaller --onefile --noconsole --name Blip --icon assets\blip.ico --distpath "%DIST_DIR%" --hidden-import etw --add-data "assets;assets" blip.py

echo.
echo Built %DIST_DIR%\Blip.exe

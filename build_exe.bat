@echo off
rem Builds dist\Blip.exe: a single onefile, noconsole executable (NFR-12).
pyinstaller --onefile --noconsole --name Blip --icon assets\Blip.ico blip.py

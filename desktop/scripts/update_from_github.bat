@echo off
title Mise a jour Ramuntxo depuis GitHub
cd /d "c:\Users\thier\Desktop\Ramuntxo.IA"
set "PATH=%LOCALAPPDATA%\Programs\RamuntxoTools\mingit\cmd;%PATH%"
echo Synchronisation avec GitHub (thierrymarteau1973-afk/Ramuntxo.IA)...
git pull --ff-only origin main
echo Mise a jour des icones et raccourcis Bureau...
".venv\Scripts\python.exe" "desktop\scripts\generate_icons.py"
powershell -ExecutionPolicy Bypass -File "desktop\scripts\setup_windows.ps1"
echo Termine !
pause

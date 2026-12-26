@echo off
title Serveur local PWA Ramuntxo
echo Demarrage de la PWA Ramuntxo sur http://127.0.0.1:8787
cd /d "%~dp0"
start "" http://127.0.0.1:8787
"%~dp0..\.venv\Scripts\python.exe" -m http.server 8787 --bind 127.0.0.1

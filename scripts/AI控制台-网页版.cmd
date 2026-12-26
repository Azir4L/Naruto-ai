@echo off
cd /d "%~dp0.."
py -u runtime\ui_server.py --port 8772 --open 1

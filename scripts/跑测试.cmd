@echo off
cd /d "%~dp0.."
py tests\run_all.py
echo exit=%ERRORLEVEL%
pause

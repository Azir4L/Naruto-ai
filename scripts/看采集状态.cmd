@echo off
cd /d %~dp0..
py -u scripts\live_status.py
pause

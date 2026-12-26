@echo off
chcp 936 >nul
cd /d "%~dp0.."
if exist ".tmp\hud_geom.json" del /q ".tmp\hud_geom.json"
if exist ".tmp\hud_pos.txt" del /q ".tmp\hud_pos.txt"
echo 面板位置已重置。下次启动会回到默认位置（模拟器画面右侧）。
ping -n 3 127.0.0.1 >nul

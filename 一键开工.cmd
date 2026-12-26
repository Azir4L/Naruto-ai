@echo off
chcp 65001 >nul
cd /d "%~dp0"
py -u scripts\start.py
echo.
echo ===== 复制上面全部内容发给我即可 =====
pause

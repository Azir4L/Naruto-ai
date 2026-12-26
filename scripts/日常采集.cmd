@echo off
chcp 936 >nul
title 火影 AI - 日常对局自动采集器
cd /d "%~dp0.." || goto :fail
set NRT_ADB=D:\leidian\LDPlayer14\adb.exe
set NRT_SERIAL=emulator-5554
set NRT_NO_SCAN=1
set NRT_AUTO_LOCATE=0
set NRT_COOL_S=0
set NRT_COOL_TICK_S=0
set NRT_SCAN_BUDGET_MB=40
set NRT_TAB_TTL=3.0
set NRT_TICK_MB=4000
set NRT_DAY_MB=20000
set PYTHONIOENCODING=gbk:replace
set PYTHONUNBUFFERED=1

echo ============================================================
echo   火影 AI - 日常对局自动采集器（常驻版）
echo.
echo   打开游戏后双击本文件即可，然后就不用管它了。
echo     · 不在对局时：只在后台轻量探测，不读内存、不写文件
echo     · 进入对局：自动开录，10 Hz
echo     · 一局结束：自动存盘，文件名带时间戳
echo     · 你随手打多少局，它就一直攒多少局
echo.
echo   输出目录：.cap\live\
echo   停止采集：双击 scripts\停止采集.cmd（或直接关掉那个最小化的窗口）
echo ============================================================
echo.

tasklist /FI "IMAGENAME eq dnplayer.exe" | find /I "dnplayer.exe" >nul
if errorlevel 1 (
  echo [停] 没找到 dnplayer.exe，模拟器没开。
  echo      先开雷电模拟器，再双击本文件。
  pause
  exit /b 1
)

if not exist ".cap\live" mkdir ".cap\live"

echo 采集器将在最小化窗口里常驻运行。本窗口 3 秒后自动关闭。
echo.
ping -n 4 127.0.0.1 >nul
start "naruto-collect" /min cmd /c "py -u runtime\live_collect.py --hz 10"
echo.
echo 已启动。窗口会缩到任务栏；要停就双击 scripts\停止采集.cmd。
exit /b 0

:fail
echo [失败] 切目录失败
pause
exit /b 1


@echo off
chcp 936 >nul
title 火影 AI - 手动找表（只扫一轮）
cd /d "%~dp0.." || goto :fail
set NRT_ADB=D:\leidian\LDPlayer14\adb.exe
set NRT_SERIAL=emulator-5554
set NRT_SCAN_BUDGET_MB=60
set NRT_MAX_OPENS=16
set PYTHONIOENCODING=gbk:replace
set PYTHONUNBUFFERED=1

echo ============================================================
echo  火影 AI - 手动找表（只扫一轮，跑完就退出）
echo.
echo  什么时候要跑：游戏重启过 / 采集器一直显示"待机"却找不到表。
echo  怎么跑：游戏进到有角色的画面（对局里或训练场），双击本文件一次。
echo  跑完采集器下一轮自证就会用上，不用重启采集器。
echo ============================================================
echo.

tasklist /FI "IMAGENAME eq dnplayer.exe" | find /I "dnplayer.exe" >nul
if errorlevel 1 (
  echo [停] 没找到 dnplayer.exe —— 模拟器没启动。
  pause
  exit /b 1
)

py -u runtime\locate_once.py
echo.
pause
exit /b %ERRORLEVEL%

:fail
echo [失败] 切目录失败
pause
exit /b 1

@echo off
chcp 936 >nul
set PYTHONIOENCODING=gbk:replace
title 火影 AI - 采集一局（脚本自己打，你只需看着）
cd /d "%~dp0.." || goto :fail

echo ============================================================
echo  火影 AI - 采集一局
echo.
echo  开始前请确认：
echo   1. 雷电模拟器已启动，火影忍者手游已进训练场
echo   2. 模拟器窗口不要最小化
echo  然后回车，脚本自己打一局并采集，你什么都不用按。
echo ============================================================
echo.
pause

tasklist /FI "IMAGENAME eq dnplayer.exe" | find /I "dnplayer.exe" >nul
if errorlevel 1 (
  echo.
  echo [停] 没找到 dnplayer.exe —— 雷电模拟器没启动，或进的是别的模拟器。
  echo      先启动模拟器并进训练场，再双击本文件。
  pause
  exit /b 1
)
echo [OK] 模拟器在跑。

py -u runtime\arena.py --check
if errorlevel 1 (
  echo.
  echo [停] 连不上游戏。把上面最后 15 行截图发我。
  pause
  exit /b 1
)
echo [OK] 游戏可操作。

echo.
echo [开始] 采集中，约 3 分钟。窗口别动。
py -u runtime\autoplay.py --run 1 --hz 10 --tag human-demo --episodes 1 --real-cd --enemy-atk
if errorlevel 1 goto :fail

echo.
echo [完成] 采到的文件：
dir /b /o-d .cap\*human-demo*.jsonl 2>nul
echo.
echo 把上面这个文件名发我即可。
pause
exit /b 0

:fail
echo.
echo [出错了] 把上面最后 20 行截图发我。
pause
exit /b 1

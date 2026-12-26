@echo off
chcp 936 >nul
title 火影 AI - 采集人手操作（你自己打）
cd /d "%~dp0.." || goto :fail
set NRT_ADB=D:\leidian\LDPlayer14\adb.exe
set NRT_SERIAL=emulator-5554
set PYTHONIOENCODING=gbk:replace

echo ============================================================
echo  火影 AI - 采集你自己的操作
echo.
echo  这个脚本只"看"不"打"：它读屏幕和内存，记录你按了哪些键、
echo  按了多久，然后把每一个动作配上一帧观测存成训练样本。
echo  它绝不会替你按任何一个键。
echo.
echo  开始前：
echo   1. 雷电模拟器开着，游戏已经进训练场
echo   2. 木桩/人机站在场上（不然读不到敌方坐标）
echo   3. 模拟器窗口保持在前台，别最小化
echo ============================================================
echo.

tasklist /FI "IMAGENAME eq dnplayer.exe" | find /I "dnplayer.exe" >nul
if errorlevel 1 (
  echo [停] 没找到 dnplayer.exe —— 模拟器没启动。
  pause
  exit /b 1
)

set SEGS=5
set MIN=3
set /p SEGS=要打几段（直接回车 = 5 段，每段单独存一个文件）:
if "%SEGS%"=="" set SEGS=5
set /p MIN=每段打几分钟（直接回车 = 3 分钟）:
if "%MIN%"=="" set MIN=3

set /a SECS=%MIN%*60
echo.
echo 计划：%SEGS% 段 x %MIN% 分钟。每段之间会停 15 秒。
echo.
echo 【怎么打】
echo   - 就当平时打决斗场那样打：走位、普攻连、技能、替身、通灵都用上
echo   - 不要只站着打木桩，也不要一直按住方向键绕圈
echo   - 尽量每段换个打法（近身压制 / 拉扯 / 起手连招 / 被压制时反打）
echo   - 按 Ctrl+C 可以随时中止，已采到的部分会保存
echo.
pause

for /l %%i in (1,1,%SEGS%) do (
  echo.
  echo ============================================================
  echo  第 %%i/%SEGS% 段开始，%MIN% 分钟。现在开始打。
  echo ============================================================
  py -u runtime\human_teach.py --seconds %SECS% --hz 10
  if errorlevel 2 (
    echo.
    echo [停] 自检没过（看上面那行 [pre] 的提示）。
    echo      如果是"坐标不可用"或"缓存失效"，先双击 scripts\relocate.cmd。
    pause
    exit /b 1
  )
  if errorlevel 1 (
    echo [警告] 第 %%i 段异常结束，继续下一段。
  )
  if not %%i==%SEGS% (
    echo.
    echo 休息 15 秒 ... 下一段换个打法
    ping -n 16 127.0.0.1 >nul
  )
)

echo.
echo ============================================================
echo  采集完成。新文件：
dir /b /o-d .cap\hteach-*.jsonl 2>nul
echo.
echo  这次采到的行数（每段应该有一百到三百行）：
py -u scripts\human_pool.py --show
echo ============================================================
echo.
echo.
echo 合并进训练清单（旧池 + 人类）...
py -u scripts\human_pool.py
if errorlevel 1 goto :fail

echo.
echo 统计：现有语料里有多少「不是机器站桩」的样本
py -u scripts\human_stats.py

echo.
set RUNIT=n
set /p RUNIT=现在跑一轮训练对照吗？（约 4 分钟，直接回车 = 不跑）(y/N):
if /i "%RUNIT%"=="y" (
  echo.
  echo 用冻结验证集（和基线 0.4884 同一份），所以 Δ 可比。
  py -u scripts\pipeline.py --tag hpool --files .tmp\_human.txt
  echo.
  findstr /C:"平衡准确率" /C:"Δ =" /C:"样本 /" /C:"2σ" reports\VERDICT_hpool.md
)
echo.
echo 把上面这些行（文件名 + 行数，如果跑了训练再加上判决那几行）发给我就行。
pause
exit /b 0

:fail
echo [错误] 切目录失败
pause
exit /b 1

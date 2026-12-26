@echo off
chcp 936 >nul
title 火影 AI - 实战采集（进对局自动建观测，全程不截图）
cd /d "%~dp0.." || goto :fail
set NRT_ADB=D:\leidian\LDPlayer14\adb.exe
set NRT_SERIAL=emulator-5554
set PYTHONIOENCODING=gbk:replace

echo ============================================================
echo   火影 AI - 实战采集（真人对局）
echo.
echo   这个脚本只"看"不"按"：它读内存、记录你操作的键鼠。
echo   一进对局就自动把观测维度建好（实测 3~4 秒），不截图、不等你确认。
echo   同一局的下一回合 / 换对手，链路断了会自动重建。
echo ============================================================
echo.
echo   开始前请确认：
echo    1. 雷电模拟器开着，游戏已经登录，停在任何界面都行
echo    2. 你准备好用小号好友切磋（或排位）打真人对局
echo    3. 模拟器窗口在桌面最前面、不要在最小化
echo    4. 采集中用鼠标点技能、键盘走位，和平时一样打
echo ============================================================
echo.

tasklist /FI "IMAGENAME eq dnplayer.exe" | find /I "dnplayer.exe" >nul
if errorlevel 1 (
  echo [停] 没找到 dnplayer.exe —— 模拟器没开。
  pause
  exit /b 1
)

set MIN=10
set /p MIN=这一把要采几分钟？（直接回车 = 10 分钟）:
if "%MIN%"=="" set MIN=10
set /a SECS=%MIN%*60
echo.
echo 计划采 %MIN% 分钟。现在请去点「开战」/接受好友切磋 ——
echo 程序会在你进对局的一瞬间自动建观测，然后开始记录。
echo 中途换回合不用管，它会自己重建。按 Ctrl+C 可提前结束（已采部分会保存）。
echo.
pause

py -u runtime\human_teach.py --auto-battle --wait-battle 900 --seconds %SECS% --hz 10 --recover 8
if errorlevel 2 (
  echo.
  echo [停] 自检没过（看上面 [pre] 那行提示）。
  echo      如果是"坐标不可用"，先双击 scripts\relocate.cmd。
  pause
  exit /b 1
)
if errorlevel 1 (
  echo [警告] 采集异常结束，已采部分仍在 .cap\hteach-*.jsonl
)

echo.
echo ============================================================
echo  采集结束。最近的文件：
dir /b /o-d .cap\hteach-*.jsonl 2>nul
echo.
echo  每行样本数（应该上百到上千行）：
py -u scripts\human_pool.py --show
echo ============================================================
echo.
echo 合并进训练清单（产出 .tmp\_human.txt）...
py -u scripts\human_pool.py
if errorlevel 1 goto :fail

echo.
echo 统计（看看真打了多少、还是又在站桩）：
py -u scripts\human_stats.py

echo.
set RUNIT=n
set /p RUNIT=现在跑一轮训练看看效果吗？（约 4 分钟，直接回车 = 不跑）(y/N):
if /i "%RUNIT%"=="y" (
  echo.
  echo 用冻结验证集（和基线 0.4884 同一份，可比）。
  py -u scripts\pipeline.py --tag hpool --files .tmp\_human.txt
  echo.
  findstr /C:"平均准确率" /C:"σ =" /C:"噪声 /" /C:"2σ" reports\VERDICT_hpool.md
)
echo.
echo 把上面这些行发我，我来判断下一步。
pause
exit /b 0

:fail
echo [错误] 切目录失败
pause
exit /b 1

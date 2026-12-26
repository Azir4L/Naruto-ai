@echo off
rem ===================================================================
rem  start-guardian.cmd —— 后台常驻启动「游戏守护进程」
rem
rem  它做的事（m23739 用户要求的两件）：
rem    1. 游戏崩溃 → 自动重登并回到训练场
rem    2. 重登后地址全废 → 自动重建血量/奥义点/坐标 三项数据源
rem    3. 顺手看住 nrtact / nrtread / 面板网页三个常驻件
rem
rem  用法：
rem    start-guardian.cmd            后台启动（关掉窗口也不停）
rem    start-guardian.cmd stop       停止
rem    start-guardian.cmd status     看心跳
rem    start-guardian.cmd fg         前台运行（能看到实时日志）
rem ===================================================================
setlocal
cd /d "%~dp0"

set PY=python
where py >nul 2>nul && set PY=py

if /i "%~1"=="stop"   goto :stop
if /i "%~1"=="status" goto :status
if /i "%~1"=="fg"     goto :fg

:start
rem 已经在跑就不再起第二个（会双开重登，很危险）
%PY% -c "import json,sys;d=json.load(open('../models/guardian.json',encoding='utf-8'));import time;print('ALIVE' if time.time()-time.mktime(time.strptime(d['ts'],'%%Y-%%m-%%d %%H:%%M:%%S'))<40 else 'DEAD')" 2>nul | findstr /C:"ALIVE" >nul
if not errorlevel 1 (
    echo [start-guardian] 已经在运行，心跳见 ..\models\guardian.json
    goto :eof
)

echo [start-guardian] 后台启动 …
start "" /b %PY% -u guardian.py
timeout /t 3 /nobreak >nul
%PY% guardian.py --stat
goto :eof

:fg
%PY% -u guardian.py
goto :eof

:status
%PY% guardian.py --stat
echo.
echo --- 最近日志 ---
powershell -NoProfile -Command "if (Test-Path '..\.cap\guardian.log') { Get-Content '..\.cap\guardian.log' -Tail 20 }"
goto :eof

:stop
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"name='python.exe'\" | Where-Object { $_.CommandLine -like '*guardian.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force; 'killed ' + $_.ProcessId }"
goto :eof

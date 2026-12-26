@echo off
chcp 936 >nul
title Naruto AI - Live Panel
cd /d "%~dp0.." || goto :fail
set "NRT_ADB=D:\leidian\LDPlayer14\adb.exe"
set "NRT_SERIAL=emulator-5554"
set "PYTHONIOENCODING=gbk:replace"
set "PYTHONUTF8=1"

echo ============================================================
echo  Naruto AI - Live Panel  (arena view: hitboxes + CDs)
echo ============================================================
echo.

tasklist /FI "IMAGENAME eq dnplayer.exe" 2>nul | find /I "dnplayer.exe" >nul
if errorlevel 1 goto :noemu

"%NRT_ADB%" -s %NRT_SERIAL% shell pidof com.tencent.KiHan > ".tmp\_pid.txt" 2>nul
set "GAMEPID="
set /p GAMEPID=<".tmp\_pid.txt"
if not defined GAMEPID goto :nogame
echo [0/4] game pid = %GAMEPID%
echo.

powershell -NoProfile -Command "try{(New-Object Net.Sockets.TcpClient).Connect('127.0.0.1',8771);exit 0}catch{exit 1}" >nul 2>&1
if not errorlevel 1 goto :already

py -u -c "import os,time,sys;p=r'models\live_hitbox.json';a=time.time()-os.path.getmtime(p) if os.path.exists(p) else 1e9;sys.exit(0 if a<3 else 1)" >nul 2>&1
if not errorlevel 1 goto :hb_ok
"%NRT_ADB%" -s %NRT_SERIAL% forward --list 2>nul | find /I "tcp:9705" >nul
if not errorlevel 1 goto :hb_carve
echo [1/4] start hitbox source hb_live  (channel tcp:9703)
start "hb_live" /min py -u runtime\hb_live.py --hz 12
goto :hb_done
:hb_carve
echo [1/4] start hitbox source hb_live  (carve channel tcp:9705)
start "hb_live" /min py -u runtime\hb_live.py --hz 12 --conn carve
goto :hb_done
:hb_ok
echo [1/4] hitbox source hb_live already running - skip
:hb_done

py -u -c "import os,time,sys;p=r'models\live_orb.json';a=time.time()-os.path.getmtime(p) if os.path.exists(p) else 1e9;sys.exit(0 if a<3 else 1)" >nul 2>&1
if not errorlevel 1 goto :orb_ok
echo [1b/4] start orb source orb_live  (pixel blue-channel, 2 Hz)
start "orb_live" /min py -u runtime\orb_live.py --hz 2
goto :orb_done
:orb_ok
echo [1b/4] orb source orb_live already running - skip
:orb_done

py -u -c "import os,time,sys;p=r'models\live_cd.json';a=time.time()-os.path.getmtime(p) if os.path.exists(p) else 1e9;sys.exit(0 if a<4 else 1)" >nul 2>&1
if not errorlevel 1 goto :cd_ok
echo [2/4] start CD source cd_mem  (frame-clock, 4 Hz, memory)
start "cd_mem" /min py -u runtime\cd_mem.py --hz 4
goto :cd_done
:cd_ok
echo [2/4] CD source already running - skip
:cd_done
ping -n 4 127.0.0.1 >nul

echo [3/4] open http://127.0.0.1:8771/
start "" http://127.0.0.1:8771/
ping -n 2 127.0.0.1 >nul
echo [4/4] monitor.py serving on 8771 ...
echo.
echo  ============================================================
echo   Panel is up. Closing THIS window stops the panel.
echo   The hb_live / cd_live mini windows are reused next time.
echo  ============================================================
echo.
py -u runtime\monitor.py --port 8771
goto :eof

:already
echo [0/4] panel already running - just opening the browser.
start "" http://127.0.0.1:8771/
echo.
echo   To restart: close the "Naruto AI - Live Panel" console first,
echo   then double-click this script again.
ping -n 4 127.0.0.1 >nul
exit /b 0

:noemu
echo [STOP] dnplayer.exe not found - the emulator is not running.
echo        Start LDPlayer, enter the training arena, then run this again.
pause
exit /b 1

:nogame
echo [STOP] game process com.tencent.KiHan not running.
echo        Start the game and enter the training arena first.
pause
exit /b 1

:fail
echo [FAIL] cannot cd to project root
pause
exit /b 1

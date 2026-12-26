@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
echo ================================================
echo  火影录像离线解析（不连游戏、不开模拟器）
echo ================================================
echo.
set SRC=%1
if "%SRC%"=="" set SRC=C:\Temp\recs\_rec
echo 源目录: %SRC%
echo.
if not exist "%SRC%" (
  echo [错误] 找不到源目录。把录像拉到 %SRC%，或用拖拽方式把文件夹拖到本文件上。
  pause
  exit /b 1
)
echo [1/2] 批量解析...
py -u runtime\replay_dump.py --src "%SRC%"
echo.
echo [2/2] 生成单场详情（第一场）...
for /f "usebackq delims=" %%f in (`dir /b /a-d "%SRC%" ^| findstr /r /v "LocalRecordList"`) do (
  py -u runtime\replay_parse.py --file "%SRC%\%%f" --json "%SRC%\..\_one.json"
  goto :done
)
:done
echo.
echo ================================================
echo  完成。产物在 .cap\replay_ds\
echo    index.json      总览（场次/回合/时长/忍者）
echo    matches.jsonl   每场一行
echo ================================================
pause

@echo off
chcp 936 >nul
title 火影 AI - 全技能覆盖录制
cd /d "%~dp0.." || goto :fail
set NRT_ADB=D:\leidian\LDPlayer14\adb.exe
set NRT_SERIAL=emulator-5554
set PYTHONIOENCODING=gbk:replace

echo ============================================================
echo   火影 AI - 全技能覆盖录制（给 obs34 尾 10 位喂真数据）
echo.
echo   为什么要录这一场：
echo     obs34 的尾 10 位是「技能 CD 就绪位」。如果一场里只按了
echo     一技能和二技能，其余 7 位就一直是「就绪」= 常数，
echo     等于这 7 维白占。所以必须录一场「每个技能都放过」的。
echo.
echo   开录之前请你做这三件事：
echo     1. 进一场能自由放技能的对局（人机 / 好友切磋 / 决斗场都行）
echo        ★ 不要用「无尽火力」这类 CD 归零的模式，CD 位会全变 0
echo     2. 对局里把下面 7 个键各按至少 2 次，中间隔 2 秒以上：
echo          普攻 / 一技能 / 二技能 / 奥义 / 秘卷 / 通灵 / 替身
echo     3. 死掉或者对局结束也没关系，脚本会自动重建继续录
echo.
echo   录完脚本会自动跑「技能覆盖率审计」，直接告诉你哪几个槽没按到。
echo ============================================================
echo.

tasklist /FI "IMAGENAME eq dnplayer.exe" | find /I "dnplayer.exe" >nul
if errorlevel 1 (
  echo [停] 没找到 dnplayer.exe，模拟器没开。
  pause
  exit /b 1
)

set SECS=200
set /p SECS=录多少秒？直接回车 = 200 秒：
if "%SECS%"=="" set SECS=200

for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd-HHmmss"') do set TS=%%i
set OUT=.cap\pvpcover-%TS%.jsonl
set PVP_SECS=%SECS%
set PVP_OUT=%OUT%

echo.
echo 输出文件：%OUT%
echo 时长：%SECS% 秒
echo.
echo 现在请切到模拟器，进一场对局（脚本会自己等对局开始，最多等 300 秒）。
echo 准备好就按任意键开始。
pause >nul

echo.
echo ============================================================
echo   开始录制。现在把 7 个技能各按 2 次以上。
echo ============================================================
py -u runtime\pvp_record.py
if errorlevel 1 (
  echo.
  echo [停] 录制失败：300 秒内没等到对局（没拿到 pm）。
  echo      重跑一次，先让对局真正开始再按开始。
  pause
  exit /b 1
)

echo.
echo ============================================================
echo   录制结束，跑技能覆盖率审计
echo ============================================================
py -u runtime\skill_cover.py "%OUT%"

echo.
echo ============================================================
echo   上面「恒死槽」列出来的，就是这场没按到的技能。
echo   如果还有恒死槽：再双击一次本脚本，专按那几个键。
echo   如果全部「✓ 活」：这一场就能拿去做「加维度是否有效」的对照。
echo ============================================================
echo.
echo 产出：%OUT%
pause
exit /b 0

:fail
echo [失败] 切目录失败
pause
exit /b 1


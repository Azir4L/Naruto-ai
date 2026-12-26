@echo off
chcp 936 >nul
set PYTHONIOENCODING=gbk:replace
title 火影 AI - 跑一轮实验（自动，只出一行结论）
cd /d "%~dp0.." || goto :fail

echo ============================================================
echo  火影 AI 训练实验
echo  全自动：建集约 15 秒 + 训练 8 个种子约 60 秒。中途不要关窗口。
echo  结束后只需把最后那几行结论截图发出来。
echo ============================================================
echo.

if not "%~1"=="" (set TAG=%~1) else (set TAG=exp%RANDOM%)

echo [建集 + 训练中...]
py -u scripts\pipeline.py --tag %TAG%
if errorlevel 1 goto :fail

echo.
echo ============================================================
echo  完成。报告：reports\VERDICT_%TAG%.md
echo  把下面这些行截图或复制发我：
echo ============================================================
echo.
findstr /C:"平衡准确率" /C:"判决" /C:"2" /C:"样本" /C:"Δ" "reports\VERDICT_%TAG%.md"
echo.
pause
exit /b 0

:fail
echo.
echo [出错了] 把上面最后 20 行截图发我。
pause
exit /b 1

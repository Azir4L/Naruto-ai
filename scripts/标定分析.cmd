@echo off
chcp 936 >nul
cd /d "%~dp0.."
echo ============================================
echo   火影AI - 标定分析（全部打完后双击这个）
echo ============================================
echo.
py -u scripts\calib_auto.py --top 14
echo.
echo 若显示「没有新录像」，说明录像没存下来：
echo   对局结束的结算界面要点「保存录像」，不是「分享」。
echo.
echo 结果也存了一份在 .tmp\calib_out.txt
pause >nul

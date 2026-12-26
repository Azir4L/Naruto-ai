@echo off
chcp 936 >nul
cd /d "%~dp0.." || goto :fail
echo 正在通知采集器收工...
if not exist ".cap\live" mkdir ".cap\live"
echo stop > ".cap\live\STOP"
ping -n 3 127.0.0.1 >nul
echo.
echo 已发出停止信号。采集器会在下一秒检查到并退出，当前这一局会正常收尾存盘。
echo.
echo 已录文件：
dir /b /o-d ".cap\live\live-*.jsonl" 2>nul
echo.
echo 统计：
if exist ".cap\live\index.jsonl" (
  py -u scripts\live_stat.py
)
pause
exit /b 0

:fail
echo [失败] 切目录失败
pause
exit /b 1


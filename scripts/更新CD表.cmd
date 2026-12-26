@echo off
chcp 936 >nul
title 火影AI - 更新技能CD表
cd /d "%~dp0.."
echo ================================================
echo  游戏更新后重新读取技能CD表
echo ================================================
echo.
echo  前提：雷电模拟器已开、游戏已装。不用进游戏，不用登录。
echo  脚本会自动拉取设备上的 skillgroup.bytes，解析后与旧表逐条比对，
echo  把变化写成 reports\CD_CHANGES_日期.md。
echo.
py -u scripts\cd_refresh.py
echo.
echo  ---
echo  若上面显示 CHANGED 0 / ADDED 0 / REMOVED 0，说明数值没动。
echo  若有变化，报告在 reports\ 目录，文件名以 CD_CHANGES_ 开头。
pause >nul

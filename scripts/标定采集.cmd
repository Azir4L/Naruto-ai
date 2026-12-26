@echo off
chcp 936 >nul
cd /d "%~dp0.."
echo ============================================
echo   火影AI - 按键标定采集（第 1 步）
echo ============================================
echo.
echo  本窗口留后台，不要关。
echo.
echo  1) 切到雷电模拟器，窗口放前台
echo  2) 每开一局之前，按一次 F8（分段标记）
echo  3) 这一局里把下面 7 个键各按 5 次以上，别同时按两个：
echo        W A S D  走位
echo        J      普攻
echo        U      技能1
echo        I      技能2
echo        O      技能3
echo        K      密卷
echo        L      通灵
echo  4) 打完整局 - 结算界面点「保存录像」
echo  5) 重复 2~4，共打 3 局
echo  6) 全部打完按 F9 停止
echo ============================================
echo.
py -u scripts\calib_key.py
echo.
echo 采完按任意键关闭，然后双击「标定分析.cmd」
pause >nul

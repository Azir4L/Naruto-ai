@echo off
chcp 936 >nul
title 火影 AI - 重新定位（游戏重启后必做）
cd /d "%~dp0.." || goto :fail
set NRT_ADB=D:\leidian\LDPlayer14\adb.exe
set NRT_SERIAL=emulator-5554
set PYTHONIOENCODING=gbk:replace

echo ============================================================
echo  火影 AI - 重新定位内存地址
echo.
echo  什么时候要跑这个：
echo   - 游戏重启过 / 掉线重登过（坐标会变成"不可用"）
echo   - collect_human.cmd 报「血量地址缓存失效」或「坐标不可用」
echo.
echo  前提：游戏已经进到训练场，站在木桩前面（有人在场上）
echo  这个脚本会自己让角色走两步再回来，你不要动鼠标键盘。
echo ============================================================
echo.
pause

tasklist /FI "IMAGENAME eq dnplayer.exe" | find /I "dnplayer.exe" >nul
if errorlevel 1 (
  echo [停] 没找到 dnplayer.exe —— 模拟器没启动。
  pause
  exit /b 1
)

echo.
echo [0/5] 检查读内存的权限（不再执行 adb root）...
rem  2026-12-08 改：以前这一步是 "adb root"。实测崩溃栈全在第三方
rem  （libhoudini / libzyte / libtersafe），而 adb root 会重启 adbd、并让
rem  后面几百 MB 的扫描以 root 身份进行，属于能省就省的高风险动作。
rem  设备侧本来就有 su，普通 shell 走 "su 0" 就能读 /proc/PID/maps 与 mem
rem  （实测 maps 424 KB / 8 MB 内存块 0.32 s，跟 root 一样快）。
"%NRT_ADB%" -s %NRT_SERIAL% start-server >nul 2>&1
for /f "delims=" %%i in ('"%NRT_ADB%" -s %NRT_SERIAL% shell id') do echo      adb: %%i
for /f "delims=" %%i in ('"%NRT_ADB%" -s %NRT_SERIAL% exec-out su 0 id') do echo      su : %%i
"%NRT_ADB%" -s %NRT_SERIAL% exec-out su 0 id | find "uid=0" >nul
if errorlevel 1 (
  echo.
  echo [警告] 这台模拟器上 su 不可用，读不到游戏内存。
  echo        坐标定位会报「[sig9] 候选 0 个 / 扫 0 MB」。
  echo        请把这张窗口截图发给我。
  echo.
  pause
  exit /b 1
)

echo.
echo [1/5] 检查是否在训练场 ...
py -u runtime\arena.py --check
if errorlevel 1 (
  echo.
  echo       不在训练场，尝试自己导航过去（约 20 秒）...
  py -u runtime\arena.py --soft
  if errorlevel 1 (
    echo.
    echo [停] 没能进训练场。请手动点进：决斗场 - 练习场 - 自由练习，
    echo      站在木桩前面，然后再双击本文件。
    pause
    exit /b 1
  )
)

echo.
echo [1b/5] 重建读取通道（9701 / 9703 / 9702 三条转发）...
rem  2026-12-08 补：arena.py --check 走的是 healthy() 快路径，**不会**重启
rem  设备侧守护进程。游戏重启后 pid 变了，9703 转发会丢（实测 adb forward
rem  --list 变空），nrt_state.reader() 就返回 None，后面几步会带着
rem  「读不到」一路静默降级。这一步无条件重建，代价 2~3 秒。
py -c "import sys; sys.path.insert(0,'runtime'); import arena as A; p=A.pid(); A.restart_daemons(p) if p else None; print('     守护通道已重建 pid=' + str(p)) if p else print('     读不到游戏 pid，请确认游戏在前台')"
if errorlevel 1 echo      重建通道失败，后面可能会读不到内存

echo.
echo [2/5] 定位血量地址（nrt_state --locate）...
py -u runtime\nrt_state.py --locate
if errorlevel 1 echo      血量定位失败，后面会继续试

echo.
echo [3/5] 定位坐标地址（locate2 --write，约 60~90 秒，角色会自己走两步）...
py -u prog\locate2.py --write
if errorlevel 1 (
  echo.
  echo [停] 坐标定位失败。确认人在训练场里、木桩在场上，然后重试。
  pause
  exit /b 1
)

echo.
echo [4/5] 定位奥义点地址（约 2~3 分钟，别动键盘鼠标）...
rem  2026-12-08 改：扫的范围没变（还是全部匿名段 —— 奥义点字段实测不在
rem  角色所在的 arena 段里，只扫 arena 会剩 0 个候选），换的是**读通道**：
rem  以前用 nrtread（process_vm_readv），2451 MB / 60 秒，实测把游戏扫崩
rem  （SIGSEGV in libhoudini/libzyte，fault 0x4000206a5b80）；现在走
rem  mem_dd 的 toybox dd，2413 MB / 157 秒，游戏全程存活且定位成功。
rem  拿不到候选就自动走视觉兜底（fastshot.orbs_from），采集不受影响。
rem  2026-12-11 reloc32：orb_mem.locate() 现在优先走结构签名（sig32）+ 4->0->4 一次跳变，
rem  实测 656 段 / 2893 MB / 67 s 签名扫 → 6607 命中 → 至一个地址，全程 ~80 s。
rem  前提：当前要能拿到 4 点（否则会先复位/开无尽火力）；无尽火力必须在放奥义时是关的。
py -u runtime\orb_mem.py --locate

echo.
echo [5/5] 自检 ...
py -c "import sys; sys.path.insert(0,'runtime'); import human_teach as H; ok,msg=H.preflight(); print(); print('[结果]', 'OK' if ok else 'FAIL', msg); sys.exit(0 if ok else 1)"
if errorlevel 1 (
  echo.
  echo [注意] 自检没通过。把上面最后 20 行截图发给我。
  pause
  exit /b 1
)

echo.
echo ============================================================
echo  定位完成。现在可以双击 scripts\collect_human.cmd 采集了。
echo ============================================================
pause
exit /b 0

:fail
echo [错误] 切目录失败（路径不对？）
pause
exit /b 1

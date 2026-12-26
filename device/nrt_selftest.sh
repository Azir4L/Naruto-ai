#!/system/bin/sh
# nrt_selftest.sh — 设备侧自检：uinput 虚拟触摸屏是否被 InputReader 接受 + 注入是否改变画面
# 用法： su -c 'sh /data/local/tmp/nrt_selftest.sh'
set -u
D=/data/local/tmp
FIFO=$D/nrt.fifo

echo "== 1) 清理旧进程"
pkill -f nrtact 2>/dev/null
rm -f "$FIFO" "$D/act.log"
mkfifo "$FIFO"

echo "== 2) 启动 nrtact（后台，stdin 接 FIFO）"
( /data/local/tmp/nrtact < "$FIFO" > "$D/act.log" 2>&1 ) &
ACT_PID=$!
# 保持 FIFO 有写端，避免 read 到 EOF 直接退出
exec 3> "$FIFO"
sleep 1.5

echo "== 3) 检查 InputReader 是否枚举到 nrt-virtual-touch"
if getevent -pl 2>/dev/null | grep -q "nrt-virtual-touch"; then
  echo "   OK: nrt-virtual-touch 已注册"
  getevent -pl 2>/dev/null | grep -A9 "nrt-virtual-touch" | head -12
else
  echo "   FAIL: 未找到 nrt-virtual-touch"
fi

echo "== 4) 抓基准帧"
screencap "$D/t0.raw"
md5sum "$D/t0.raw"

echo "== 5) 注入 tap 0（普攻），静置 0.9s 后抓帧"
echo "tap 0" >&3
sleep 0.9
screencap "$D/t1.raw"
md5sum "$D/t1.raw"

echo "== 6) 注入 move 2（向右跑）持续 0.6s"
echo "move 2" >&3
sleep 0.6
echo "move 8" >&3
screencap "$D/t2.raw"
md5sum "$D/t2.raw"

echo "== 7) probe + log"
echo "probe" >&3
sleep 0.3
echo "quit" >&3
exec 3>&-
sleep 0.5
echo "--- act.log:"
cat "$D/act.log"

echo "== 8) 结论"
A=$(md5sum "$D/t0.raw" | cut -d' ' -f1)
B=$(md5sum "$D/t1.raw" | cut -d' ' -f1)
C=$(md5sum "$D/t2.raw" | cut -d' ' -f1)
if [ "$A" != "$B" ]; then echo "   tap  -> 画面已变化 ✓"; else echo "   tap  -> 画面无变化 ✗"; fi
if [ "$B" != "$C" ]; then echo "   move -> 画面已变化 ✓"; else echo "   move -> 画面无变化 ✗"; fi

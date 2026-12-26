#!/system/bin/sh
# nrt_probe.sh — 拉起 nrtact 后立刻用它自己的 fd 检查内核报告的 absinfo
D=/data/local/tmp
FIFO=$D/nrt.fifo
pkill -f nrtact 2>/dev/null
rm -f "$FIFO"
mkfifo "$FIFO"
( /data/local/tmp/nrtact < "$FIFO" > "$D/act.log" 2>&1 ) &
ACT=$!
exec 3> "$FIFO"
sleep 1.5

echo "=== getevent -pl : nrt-virtual-touch ==="
getevent -pl 2>/dev/null | awk '/add device/{dev=$0} /nrt-virtual-touch/{found=1} found{print} /^$/{if(found) exit}'

echo
echo "=== /proc/bus/input/devices ==="
awk '/nrt-virtual-touch/{f=1} f{print} f&&/^$/{exit}' /proc/bus/input/devices

echo
echo "=== dumpsys input : 分类 ==="
dumpsys input 2>/dev/null | grep -B3 -A8 "nrt-virtual-touch" | head -30

echo "probe" >&3
echo "quit" >&3
exec 3>&-
sleep 0.3
echo "=== act.log ==="
cat "$D/act.log"

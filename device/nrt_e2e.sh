#!/system/bin/sh
# nrt_e2e.sh — 端到端验证：注入动作 -> 采集帧流 -> 交 PC 侧比对
#   sh nrt_e2e.sh move      前进 2 秒
#   sh nrt_e2e.sh tap       普攻一次
#   sh nrt_e2e.sh none      空跑（对照）
#   sh nrt_e2e.sh seq       一组动作
set -u
D=/data/local/tmp
FIFO=$D/nrt.fifo
MODE=${1:-none}
SECS=${2:-4}

pkill -f nrtact 2>/dev/null
pkill -f nrtcap 2>/dev/null
rm -f "$FIFO" "$D/cap.bin" "$D/act.log"
mkfifo "$FIFO"

( /data/local/tmp/nrtact < "$FIFO" > "$D/act.log" 2>&1 ) &
exec 3> "$FIFO"
sleep 1.2

( /data/local/tmp/nrtcap --fps 15 --seconds "$SECS" --out "$D/cap.bin" > "$D/cap.log" 2>&1 ) &
CAP=$!

# 让采集先跑 1 秒建立基线，再注入
sleep 1.0
echo "[e2e] inject mode=$MODE"
case "$MODE" in
  move)  echo "move 2" >&3 ;;
  back)  echo "move 6" >&3 ;;
  tap)   echo "tap 0" >&3 ;;
  skill) echo "tap 1" >&3 ;;
  seq)
    echo "move 2" >&3; sleep 0.7
    echo "tap 0" >&3; sleep 0.5
    echo "tap 1" >&3; sleep 0.6
    echo "move 8" >&3 ;;
  none)  ;;
esac

wait $CAP 2>/dev/null
echo "move 8" >&3
sleep 0.3
echo "quit" >&3
exec 3>&-
sleep 0.5

echo "[e2e] cap.log:"; cat "$D/cap.log"
echo "[e2e] act.log:"; cat "$D/act.log"
ls -la "$D/cap.bin"

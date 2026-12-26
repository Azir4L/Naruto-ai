#!/bin/sh
# build.sh — 用 NDK 交叉编译设备侧二进制（在云端 <BUILD_HOST> 上跑）
#
#   sh build.sh            # 同时出 aarch64 与 x86_64
#   sh build.sh aarch64    # 只出 arm64
#
# 产物：bin/<arch>/nrtact  nrtcap  nrtmem  libnrtai.so
set -e

NDK=${NDK:-/opt/android-ndk-dl/android-ndk-r27c}
B=$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin
API=${API:-24}
OUT=${OUT:-$(cd "$(dirname "$0")" && pwd)/bin}

SRC="common/nrt.c"
BINS="nrtact nrtcap nrtmem nrtctl nrtcd nrtmeta nrtpos nrtunity nrtrec nrtclass nrthp nrthunt"

build_one() {
  arch="$1"
  case "$arch" in
    aarch64) trip=aarch64-linux-android ;;
    x86_64)  trip=x86_64-linux-android ;;
    *) echo "unknown arch $arch" >&2; return 1 ;;
  esac
  cc="$B/${trip}${API}-clang"
  [ -x "$cc" ] || { echo "missing $cc" >&2; return 1; }

  mkdir -p "$OUT/$arch"
  for b in $BINS; do
    echo "== $arch $b"
    "$cc" -O2 -static -Wall -Wextra -Wno-unused-parameter \
      -I. -o "$OUT/$arch/$b" "$b.c" $SRC
  done

  if [ -f nrtai.c ]; then
    echo "== $arch libnrtai.so"
    "$cc" -O2 -shared -fPIC -Wall -I. -I"${ORT_INC:-ort/include}" \
      -o "$OUT/$arch/libnrtai.so" nrtai.c $SRC ${ORT_LIB:--lort}
  fi
}

if [ -n "$1" ]; then build_one "$1"; else build_one aarch64; build_one x86_64; fi

echo "--- built:"
find "$OUT" -type f -printf '%p %s bytes\n' 2>/dev/null || ls -laR "$OUT"

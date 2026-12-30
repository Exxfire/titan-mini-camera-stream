#!/usr/bin/env bash
# Titan Mini (RA8P1 / R7KA8P1) 摄像头 USB 推流 demo —— 烧录 + 调试一键脚本
#
# 用法（Git Bash）：
#   bash flash_and_debug.sh --check-only     # 只做环境自检，不烧录
#   bash flash_and_debug.sh                  # 自检 -> 烧录 -> 复位 -> 打印调试指引
#   bash flash_and_debug.sh --gdb            # 烧录后启动 pyocd gdbserver + GDB
#   bash flash_and_debug.sh --viewer COM3    # 烧录后直接启动 PC 端图像显示
#
# 环境变量可覆盖：
#   PYOCD_TARGET  默认 r7ka8p1kf (RA8P1_1M_DualCore)
#   FIRMWARE      默认指向已编译的 rtthread.hex
#   PYOCD         默认 PATH 上的 pyocd

set -u

PYOCD=${PYOCD:-pyocd}
PYOCD_TARGET=${PYOCD_TARGET:-r7ka8p1kf}
SDK=/d/RT-ThreadDev/sdk/sdk-bsp-ra8p1-titan-mini
PROJ="$SDK/project/Titan_Mini_display_camera_mipi_csi"
FIRMWARE=${FIRMWARE:-$PROJ/rtthread.hex}
GDB=${GDB:-/d/RT-ThreadDev/tools/arm-gnu-toolchain-13.3/bin/arm-none-eabi-gdb.exe}
HERE="$(cd "$(dirname "$0")" && pwd)"

ok()   { echo "  [OK]   $*"; }
warn() { echo "  [MISS] $*"; }
die()  { echo "ERROR: $*" >&2; exit 1; }

echo "=== 1. 软件环境自检 ==="
command -v "$PYOCD" >/dev/null 2>&1 && ok "pyocd: $("$PYOCD" --version 2>&1 | head -1)" || die "pyocd 未安装"
"$PYOCD" pack show 2>&1 | grep -q 'Renesas.RA_DFP' && ok "CMSIS pack: $("$PYOCD" pack show 2>&1 | grep Renesas.RA_DFP | tr -s ' ')" || warn "Renesas.RA_DFP 未安装"
"$PYOCD" list --targets 2>&1 | grep -q "$PYOCD_TARGET" && ok "target $PYOCD_TARGET 可用" || warn "target $PYOCD_TARGET 不在列表"
[ -f "$FIRMWARE" ] && ok "固件: $FIRMWARE ($(du -h "$FIRMWARE" | cut -f1))" || die "固件不存在，请先 scons -j8"
[ -x "$GDB" ] && ok "arm-none-eabi-gdb 可用" || warn "GDB 不可用（--gdb 不可用）"

echo "=== 2. 硬件连接自检 ==="
PROBES=$("$PYOCD" list 2>&1)
echo "$PROBES" | head -10
if echo "$PROBES" | grep -qi 'No available debug probes'; then
    warn "没有检测到任何调试探针（CMSIS-DAP / J-Link / DAPLink）"
    echo
    echo "  板子尚未连接到 PC，无法烧录。请按下面接线后再运行本脚本："
    echo "    a) 调试/烧录：板载 SWD 或外接 CMSIS-DAP/J-Link 接 PC"
    echo "    b) USB-DEV 口接 PC（推流用，会出现 VID_045B&PID_5310 的 CDC / COM3）"
    echo "    c) msh 串口：CH340 接 40PIN PIN8-TXD1 / PIN10-RXD1，115200 8N1"
    echo
    echo "  若板上无调试器，另一条路是 Renesas Flash Programmer 走 USB Boot / SCI Boot："
    echo "    安装包在 D:/RT-ThreadDev/installers/Renesas_Flash_Programmer_Package_V31900-doc.zip"
    echo "    （内含 Renesas_Flash_Programmer_Package_V31900.exe，需手动安装并拨 BOOT 拨码）"
    exit 2
fi
ok "检测到调试探针"

if [ "${1:-}" = "--check-only" ]; then
    echo "=== --check-only：自检完成 ==="
    exit 0
fi

echo "=== 3. 烧录 $FIRMWARE ==="
# pyocd flash 是 load 的别名；--format hex 显式指定，避免按扩展名猜错
"$PYOCD" load -t "$PYOCD_TARGET" --format hex "$FIRMWARE" || die "烧录失败，检查拨码/供电/连接"

echo "=== 4. 复位运行 ==="
"$PYOCD" reset -t "$PYOCD_TARGET" 2>&1 | head -10 || true
ok "烧录完成，板子已复位"

echo
echo "=== 5. 运行期调试指引 ==="
echo "  msh 日志:  串口 115200 8N1，输入 cam_stats 看 sent/dropped/seq"
echo "  PC 显示:   python pc_viewer.py --port COMx [--swap]"
echo "  GDB 调试:  bash flash_and_debug.sh --gdb"
echo "  若 camera_init failed：查 OV5640 MIPI 排线 / i2c0"
echo "  若 dropped 猛涨：USB FS 带宽到顶，FSP 切 HS + 拉高 P413"

if [ "${1:-}" = "--viewer" ]; then
    [ -n "${2:-}" ] || die "--viewer 需要 COM 号，如 --viewer COM3"
    echo "=== 6. 启动 PC 端显示 (${2}) ==="
    exec python "$HERE/pc_viewer.py" --port "$2"
fi

if [ "${1:-}" = "--gdb" ]; then
    [ -x "$GDB" ] || die "GDB 不可用"
    echo "=== 6. 启动 pyocd gdbserver (:3333) ==="
    "$PYOCD" gdbserver -t "$PYOCD_TARGET" --port 3333 --persist &
    SRV=$!
    sleep 2
    echo "=== 7. 启动 GDB（断点 camera_init / cam_usb_pump） ==="
    "$GDB" "$PROJ/rtthread.elf" -x "$HERE/debug.gdb"
    kill "$SRV" 2>/dev/null || true
fi

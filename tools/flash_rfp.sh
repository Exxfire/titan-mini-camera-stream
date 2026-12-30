#!/usr/bin/env bash
# Titan Mini (RA8P1) —— 用 Renesas Flash Programmer CLI 走 USB Boot 烧录
#
# 前置（物理操作，必须由人完成）：
#   1. Type-C 数据线接 USB-DEV 口到 PC
#   2. 按住 SW2 / USR / BOOT 键不放
#   3. 点按一下 SW1 / RESET，继续按住 BOOT
#   4. 设备管理器端口里出现「RA USB Boot(CDC) (COMx)」(VID_045B&PID_0261)
#   注意：整个烧录过程中 BOOT 键必须一直按住
#
# 用法（Git Bash）：
#   bash flash_rfp.sh --check   # 只检测 boot COM 口是否出现
#   bash flash_rfp.sh           # 检测 -> rfp-cli 擦除+烧写+校验 -> 提示后续

set -u
RFP="/c/Program Files (x86)/Renesas Electronics/Programming Tools/Renesas Flash Programmer V3.19/rfp-cli.exe"
HEX=${HEX:-/d/RT-ThreadDev/sdk/sdk-bsp-ra8p1-titan-mini/project/Titan_Mini_display_camera_mipi_csi/rtthread.hex}
HERE="$(cd "$(dirname "$0")" && pwd)"

[ -x "$RFP" ] || { echo "ERROR: rfp-cli.exe 未安装"; exit 1; }
[ -f "$HEX" ] || { echo "ERROR: 固件不存在: $HEX"; exit 1; }
echo "rfp-cli: $("$RFP" -version 2>&1 | sed -n '2p')"
echo "firmware: $HEX ($(du -h "$HEX" | cut -f1))"

# 用 pyserial 按 VID/PID 精确找 boot 口，避免误选 COM1 / phantom COM3
PORT=$(python -c "
import serial.tools.list_ports as lp
for p in lp.comports():
    if p.vid == 0x045B and p.pid == 0x0261:
        print(p.device); break
")
echo "=== 检测 RA USB Boot(CDC) (045B:0261) ==="
if [ -z "$PORT" ]; then
    echo "  [MISS] 未检测到 boot 口。当前端口："
    python -c "
import serial.tools.list_ports as lp
for p in lp.comports(): print('   ', p.device, p.description, ('%04X:%04X'%(p.vid,p.pid)) if p.vid else '')
"
    cat <<'EOF'

  请按顺序操作：
    a) Type-C 数据线接 USB-DEV 口（不是 USB-DBG/J6）
    b) 按住 SW2 / USR / BOOT 键不放
    c) 点按一下 SW1 / RESET，BOOT 继续按住
    d) 设备管理器「端口(COM 和 LPT)」出现「RA USB Boot(CDC) (COMx)」
  然后重新运行本脚本。烧录全程不要松开 BOOT 键。
EOF
    exit 2
fi
ok_boot=1
echo "  [OK] $PORT"
[ "${1:-}" = "--check" ] && { echo "--check 完成"; exit 0; }

echo "=== 1. 连接验证 ==="
"$RFP" -device RA -port "$PORT" -list-interfaces 2>&1 | tail -12

echo "=== 2. 擦除 + 烧写 + 校验（-auto） ==="
"$RFP" -device RA -port "$PORT" -auto -file "$HEX" -run 2>&1 | tee "$HERE/rfp_flash.log"
RC=${PIPESTATUS[0]}
echo "rfp-cli exit=$RC"
[ "$RC" -eq 0 ] || { echo "烧录失败，日志见 $HERE/rfp_flash.log"; exit "$RC"; }

cat <<EOF

=== 烧录完成 ===
  1. 松开 BOOT 键，按一下 RESET（或重新上电）回到正常模式
  2. msh 串口（CH340 接 40PIN PIN8-TXD1 / PIN10-RXD1，115200）输入 cam_stats
  3. USB-DEV 应用 CDC 出现后：python "$HERE/pc_viewer.py" --port COM3
EOF

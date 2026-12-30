# GDB 初始化脚本：配合 pyocd gdbserver (:3333) 使用
# 调用：arm-none-eabi-gdb rtthread.elf -x debug.gdb
set confirm off
set pagination off
set print pretty on
target remote :3333
monitor reset halt

# 关键断点：摄像头初始化、USB 发送状态机、帧统计
break camera_init
break cam_usb_pump
break cam_usb_write_complete

# 常用查看命令（在 GDB 里直接输入）：
#   info threads          查看 RT-Thread 线程
#   p g_tx                查看发送状态机（cam_usb_stream.c 的 static 变量，需 -g 编译）
#   p g_stats             查看 sent/dropped/seq
#   x/16xb frame          查看帧首字节
#   monitor reset run     全速运行
continue

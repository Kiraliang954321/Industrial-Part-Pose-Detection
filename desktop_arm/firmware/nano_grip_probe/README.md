> **V2 已取代本版本作为夹爪调试参考。** 原固件 D10 初始目标为896us，V1的1500us不适用。禁止使用V1进行带电测试；历史无负载验证记录保留。见 [V2](../nano_grip_probe_v2/README.md)。

# Nano D10 夹爪无负载调试固件 V1

2026-12-05。仅限单轴开发测试，真实执行器门禁 CLOSED，不授予机器人自动动作权限。

Arduino Nano ATmega328P 兼容目标，COM9，115200 8N1；Arduino CLI 1.6.0 / AVR 1.8.8 / Servo 1.2.2。卖家引脚映射 D10 对应夹爪（长橙线）。其余五路不控制。

## 协议

ASCII 行命令，LF 结尾，可用 CRLF。INFO、STATUS、ARM、PULSE nnnn、STOP。上电 IDLE，D10 低电平且未 attach。ARM 单次有效期 5000ms，过期自动撤销；首次 PULSE 只能 1500us，随后相邻目标最多变化 10us，仅允许 1450..1550us 的 10us 格点，单次约300ms后自动 detach 并拉低引脚。非法命令撤销授权、停止输出。每次点动需重新 ARM。LAST_US 只是本次开机以来的最后请求值，绝非实际角度或反馈。超时依靠正常运行的主循环，不是独立硬件保护。重启后首次中心脉冲可能产生较大位移；脉宽范围不是实测机械限位，不可用于带约束的夹爪首次上电或无人值守。

## 验证

应用区 4036B 写入及校验成功，静态 SRAM 304B。用户按指导拔除舵机信号并断开外部电源，USB 串口测试58项通过；检查内部状态和 attach 标志、授权过期、首次中心限制、步进、范围限制、STOP及自动停止。未使用示波器，不声称测得物理脉宽或严格截止时间，未进行实体运动或电源测量。原始32KiB双份Flash备份哈希保持不变，烧录后回读末尾2048B与原备份一致；EEPROM、熔丝和恢复操作未验证。

编译命令（仓库根目录，不烧录）：
    & 'E:\ArduinoNano\Tools\cli-1.6.0\arduino-cli.exe' --config-file 'E:\ArduinoNano\arduino-cli.yaml' compile --fqbn arduino:avr:nano:cpu=atmega328 --warnings all desktop_arm/firmware/nano_grip_probe

无负载验证脚本 verify_disconnected.ps1 会实际向 D10 输出测试脉冲，仅在舵机信号线已拔出、外部电源已断开时使用，不应带载执行。
原始测试日志和 Flash 回读存于 E:/ArduinoNano/Backup/nano-grip-probe-20261205。源码留在仓库，不提交原始固件备份。

## 下一步

断开USB和外部电源，固定并支撑机械臂。确认夹爪舵盘/连杆位置并解除机械约束；不要强掰舵机轴或拆舵机壳。核实5V适配器和端子极性、共地及电源线序后，才能由现场操作员授权第一次单轴空载测试。无真实运动许可、机械范围或其他舵机供电能力证据。

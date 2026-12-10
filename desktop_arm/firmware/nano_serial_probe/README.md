# Nano serial bring-up — 2026-12-05

本程序仅用于 Arduino Nano 兼容板与主机的 USB 串口通信验证，不控制舵机，不允许机械臂动作。真实执行器门禁保持 CLOSED。

## 已验证环境

- Windows：CH340 USB VID:PID 1A86:7523，当前 COM9，签名驱动 3.9.2024.9。
- Arduino CLI 1.6.0，独立工具目录 E:/ArduinoNano；AVR core 1.8.8。
- STK500v1 115200 握手成功，签名 1E950F；兼容目标 ATmega328P，不能据此保证原厂硅片。
- FQBN arduino:avr:nano:cpu=atmega328（无需 Old Bootloader）。
- 串口 115200、8N1，换插口后须重新核实 COM 号。

## 已验证的通信协议

ASCII，以 LF 结束，允许 CRLF。INFO 返回 OK NANO_SERIAL_PROBE V1 NO_MOTION。PING 后带一个小写十六进制 nonce，原样返回 PONG 与 nonce。未知命令、非法 nonce、超长输入返回 ERR；不会输出舵机信号。

## 备份与测试

原 Flash 在 E:/ArduinoNano/Backup/nano-com9-20261205 两次只读获取，共 32768 字节，SHA256 一致：b29935502fa77061c98eb2b66d56fe09e303709cd521d82b33a630fd87a064f0。另保存前 30720 字节应用区。原固件二进制留在本地备份目录，不提交仓库。串口备份不是 ISP 完整备份；未验证 EEPROM、熔丝或实际恢复流程。

经用户同意，完成无动作应用烧录（AVRDUDE -D，仅应用 flash 写入和校验），2010 字节写入并校验成功；回读 32768 字节，末尾 2048 字节与原备份一致。20/20 随机 nonce 往返成功，均值 7.09ms，最大 14.48ms；非法、超长、未知命令拒绝测试及解析恢复均通过。详细报告位于本地备份目录。耗时是 Windows 主机端串口往返，不是舵机响应延迟。

编译（从仓库根目录执行；编译本身不写单片机）：

    & 'E:\ArduinoNano\Tools\cli-1.6.0\arduino-cli.exe' --config-file 'E:\ArduinoNano\arduino-cli.yaml' compile --fqbn arduino:avr:nano:cpu=atmega328 desktop_arm/firmware/nano_serial_probe

下一步需确认舵机型号、额定电压、独立电源及共地、卖家提供的各信号线对应关系，卸下舵盘/连杆后再单轴标定安全范围。禁止直接扫角或使用未经实测的脉宽。当前探针不是六路舵机控制固件。

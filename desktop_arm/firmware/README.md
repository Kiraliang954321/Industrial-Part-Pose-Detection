# 单片机固件目录（`desktop_arm/firmware/`）

本目录存放实际 Arduino Nano 固件、历史调试版本与 host mock 测试。当前使用 V3；旧 ESP32-C3 MicroPython 设计仅为历史参考，不是现用板卡。

| 目录 | 用途 |
| --- | --- |
| nano_arm_control_v3/ | 当前 V3 协议、受限控制、host C++ 模拟及测试 |
| nano_arm_hold/ | 历史保持姿态固件及测试 |
| nano_arm_manual/ | 历史手动控制固件及测试 |
| nano_grip_probe/、nano_grip_probe_v2/、nano_grip_probe_v3/、nano_grip_probe_v4/ | 分阶段夹爪调试、点动、轴自由测试与模拟；不作为日常自动运行入口 |
| nano_serial_probe/ | 独立串口连接探针 |

当前构建、安装、连接及安全约束见 [offline](../offline/README.md) 与 [V3 commissioning](../commissioning_v3/README.md)。不要将历史固件随意烧录到当前设备。

## 安全与标定约束

- 硬件选型、接线（含 `SN74AHCT125N` 电平缓冲、独立 5 V / 4 A 电源与双刀断电开关）、端口点动与 MicroPython 控制模板见 [printed_arm_demo_v1.md](../../docs/design-docs/printed_arm_demo_v1.md)。
- **禁止直接抄用离线探针中的软件测试脉宽**：上电测试前必须卸下连杆/舵盘，先用单轴点动实测每一轴的安全中位、行程端点与轻量夹持位置，再填入固件配置。
- 固件侧返回的 `PARKED` 仅代表动作脚本走完，最终零件正反面与在位状态一律以上位机在机械臂退离后重新采集的新鲜图像为准。

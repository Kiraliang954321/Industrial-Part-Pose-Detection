# 单片机固件目录（`desktop_arm/firmware/`）

本目录预留用于存放烧录到桌面机械臂控制板（例如 Waveshare ESP32-C3-Zero-M，MicroPython）的固件与标定后的舵机控制脚本（如 `arm_demo.py`）。

## 安全与标定约束

- 硬件选型、接线（含 `SN74AHCT125N` 电平缓冲、独立 5 V / 4 A 电源与双刀断电开关）、端口点动与 MicroPython 控制模板见 [printed_arm_demo_v1.md](../../docs/design-docs/printed_arm_demo_v1.md)。
- **禁止直接抄用离线探针中的软件测试脉宽**：上电测试前必须卸下连杆/舵盘，先用单轴点动实测每一轴的安全中位、行程端点与轻量夹持位置，再填入固件配置。
- 固件侧返回的 `PARKED` 仅代表动作脚本走完，最终零件正反面与在位状态一律以上位机在机械臂退离后重新采集的新鲜图像为准。

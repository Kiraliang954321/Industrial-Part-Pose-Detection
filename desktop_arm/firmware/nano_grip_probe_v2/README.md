> **V3 已取代 V2 作为下一次现场点动工具。** 2026-12-05 用户观察 V2 896us单次测试使夹爪完全闭合，无明显卡顿、持续嗡鸣或齿轮异响，外部5V随后断开。不应重复闭合指令；参见 [V3](../nano_grip_probe_v3/README.md)。

# Nano D10 夹爪调试固件 V2

2026-12-05；仅用于现场单轴调试，真实执行器门禁 CLOSED。V1 的 1500us 参考值和 1450..1550us 范围不适用于原机械臂配置，禁止用于带电测试。

## 参数来源与约束

依据本地只读分析 E:/ArduinoNano/Analysis/factory-grip-20261205/factory-joint-parameters.json，原始 Flash SHA256 b29935502fa77061c98eb2b66d56fe09e303709cd521d82b33a630fd87a064f0。原 D10 GRIP 映射 700..1290us、初始逻辑角60°=>896us、自检目标749..1044us。原固件字符串标 SG90，实物标签 MG90S。未证明实际舵机/装配的安全行程或当前位置。

本版本仅采用 896us 参考初始目标，开发试验限制 866..926us（以896为中心10us网格），并非物理限位。首次输出可能造成任意较大角度变化；解除夹爪机械约束、固定机构、确认5V供电和共地之前，不能带电测试。仅 D10，无自动启动。115200 8N1，ASCII LF/CRLF。

INFO / STATUS / ARM / PULSE nnn（也接受四位数字，如0896）/ STOP。ARM 单次有效5秒；首次脉宽必须896，后续相邻请求最多差10us，约300ms后自动detach并拉低D10。任何非法请求停止输出并撤销授权。LAST_US 仅为请求记录，并非实际位置。超时依赖主循环；非硬件保护。无硬件位置反馈、限位检测或电流监测。保持操作员在现场，紧急情况直接断舵机电源。

## 验证边界

tests/verify_host.cpp 直接包含实际 sketch，使用模拟 Arduino/Servo 接口及可控时间，检查状态、范围、首次参考、步长、超时（包括计时器回绕）、STOP、错误处理和首次 attach 前脉宽写入顺序。该测试不测实际电气波形。

烧录及板端测试只在外部舵机电源断开时进行。未明确重新核实信号与供电断开前，不发送合法 PULSE 指令。上电后先检查 INFO/STATUS/STOP。本程序不自动复位夹爪姿态。

## 2026-12-05 实际构建与板端验证

宿主 g++ C++17 编译（-Wall -Wextra -Werror）通过，直接包含 sketch 的150项模拟断言通过。Arduino CLI 1.6.0、AVR 1.8.8、Servo 1.2.2 编译成功，4074B Flash、304B SRAM。应用区烧录后校验4074B通过。HEX SHA256：3e1206633a3f0935928619e3ee6d8a9cbe9a16ddc89f9aa3072870ead0a05b4b。
COM9 实际串口检查12项通过，包含 INFO/STATUS/ARM/STOP、授权过期、非法命令撤销。没有发送 PULSE。全 Flash 32KiB 回读，末尾2048字节与原备份一致；EEPROM及熔丝未验证。
原始报告和回读位于 E:/ArduinoNano/Backup/nano-grip-probe-v2-20261205；构建产物位于 E:/ArduinoNano/Build/nano-grip-probe-v2-20261205。当前V2为待机，无机械运动证据。真实门禁 CLOSED。

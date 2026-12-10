# 桌面机械臂离线工位验收报告

2026-12-07 · Windows 11 / Python 3.11.9 · 工作分支 `main`，起点 `443545e`。本报告交付软件实现及离线证据，**实体自动运动门禁 CLOSED**。

双击 [Windows 启动入口](../start_offline.cmd)，进入「自动运行」并运行「反面纠正」。命令行复现、环境与模型准备见[运行指南](README.md)。首次连接实体设备时使用[现场指南](commissioning.md)。

## REV-001 运动互斥整改（2026-12-07）

初版通过 103 项测试后，独立验收发现手动肩关节斜坡可以被自动任务接管。原始调试记录保存在 [review-f7da7487](../../runs/arm-station/review-f7da7487/)。后文初版测试及审查记录保留，本节记录整改后的证据。

| 完全相同的任务提交条件 | 修复前本机复现 | 修复后本机复验 |
|---|---:|---:|
| 肩关节 STATUS | MOV=1，POS=1191 µs，GOAL=1066 µs | MOV=1，POS=1191 µs，GOAL=1066 µs |
| 提交 normal 自动任务 | 接受，最终错误 PASS | 同步拒绝，未创建任务，自动 GO 为 0 |
| 最低采样模型 TCP 高度 | −46.944896 mm | 62.867882 mm |
| 低于 61 mm 的采样数 | 20 | 0 |

修复后拒绝接管，测试随即用 HALT 停止原有手动指令；表中右列覆盖到该 HALT 为止。人工点动仍使用关节脉宽窗口。即使人工指令已经停稳，低于工位高度下限的姿态也无法启动自动任务或动作序列。[拒绝原因及统计](../../runs/arm-station/rev-001-385e6076/manual-overlap-summary.json) · [全部 STATUS 与高度](../../runs/arm-station/rev-001-385e6076/manual-overlap-status.json)

修复将动作所有权放在共享 V3 控制器上。自动任务在接受前、动作序列在规划前取得独占权，并读取实际固件的 MOV、ARM、MASK、POS、GOAL 及配置。规划以稳定快照为起点；发送 ARM 前复核快照，渐变期间每个 20 ms 固件步核验发送值、目标、活动轴和模型 TCP 高度。视觉留件和最终放行也核对控制器状态。通道可用时，异常触发 HALT 并读取停止状态；回执未知时保留 UNKNOWN 锁。STOP/HALT 可在规划期间生效，旧请求不能接替新序列。Web 按相同状态禁用不适用的操作。

另在已经开始的自动动作中，以同源固件命令注入越界，将 TCP 降至 −46.944896 mm。结果为 `HOLD / UNKNOWN`，仅第一项抓取动作被记为 UNKNOWN；检测后无后续 GO，未放行。分别使用 ONNX 单独重跑正常、纠正无效和 GO 回执丢失场景，结果依次为 PASS、HOLD、UNKNOWN。正常与纠正无效各记录了 582 次 STATUS，均无低于下限的采样。[正常](../../runs/arm-station/rev-001-385e6076/normal-summary.json) · [纠正无效](../../runs/arm-station/rev-001-385e6076/stuck-summary.json) · [通信超时](../../runs/arm-station/rev-001-385e6076/timeout-summary.json)

新增的 17 项回归使用同源 C++ 模拟器，覆盖手动斜坡和遗留授权、自动期间手动写入、启动与停止交错、起点漂移、运行时越界、终检及错件拒绝期间漂移、暂停跨后台周期与稳定姿态正常交接。既有浏览器测试增加了自动运行期间控件禁用及 STOP 可用的断言。独立复核还验证了 STOP 后立即运行新序列时，旧规划发出的旧目标 ARM 数为 0。[所有权回归源码](../../tests/test_arm_station_ownership.py) · [整改后逐项测试输出](../../runs/arm-station/rev-001-385e6076/pytest.txt)

整改后使用同一套相关回归命令，实际输出为 `120 passed in 78.12s`，包含原 103 项和新增 17 项。Ruff、Python 编译和前端语法／格式检查通过。此结论限于同源固件模拟器、临时 FK 模型及 Windows 离线软件；实体自动运动门禁保持 CLOSED。

## 本次交付和证据

| 阶段 | 已实现与实测 | 尚待确认 |
|---|---|---|
| P0 底层控制 | 跨平台 SDK 复用 V3 的 INFO、STATUS、PING、ARM/GO、LIMIT、SPEED、RANGE、WIDEN、RELEASE、HALT、STOP。Windows 和 WSL x86_64 运行同源 C++ 模拟器；串口适配器用内存端点测读写、断帧及显式启用条件。失步时关闭会话，GO 只发一次。 | 真实串口、PWM 波形与舵机反馈。普通三线舵机没有实角读回。 |
| P1 运动控制 | 配置与姿态持久化、单轴受限斜坡、多关节编排、序列暂停/恢复/中止、参数化 FK、受限 IK 和旋转缩放的三维视图。默认闭环从取放位 Z≈62.868 mm 前往固定检测位 Z≈95.111 mm。 | 几何、关节方向、脉宽-角度斜率、腕部 180° 滚转可达性、连杆干涉与负载。模型包含 5 个空间关节和 1 个独立夹爪。 |
| P2 独立视觉 | 统一像素读数；支持图片、视频、保留源水印的既有 FFV1 实验段和相机回调适配。闭环复用轴承参考图库和几何拒绝；另接 A1 轴承/齿轮候选及螺丝有向轴诊断。6 份历史权重与清单哈希均匹配。 | 合成同心轴承只给正反面，轴向滚转角不可观测。真实标定、实物类别覆盖、真实分数阈值和泛化率待检验。 |
| P3 模拟闭环 | 从任务 ID 到 V3 模拟动作、新图复检、终态锁存。SQLite 预占任务／动作 ID；超时、中断或重启均保留未知动作记录。11 个业务场景按预期通过。 | 工件夹持和翻面由离散运动学模型描述。TCP 高度检查已实现，全臂碰撞、夹持力、滑移和物理到位均无现场证据。 |
| P4 控制台 | 8 个中文页面在同一 loopback Python 服务内运行。无头 Edge 测了导航、单轴启用/停止、三维键盘旋转、图片推理、保存序列、运行任务、日志和 390 px 视口。另从实际 CMD 启动入口跑通 HTTP → 浏览器 → 复检。 | 现场触控、真实摄像头和实体调试不在本次浏览器验证内。 |
| P5 部署准备 | Windows 一键入口，ARM64 离线 wheelhouse 脚本与清单，模型身份/环境检查，轴承 embedding 的 PT → ONNX 转换及 CPU 一致性，既有 A1 ONNX/RKNN 归档校验与暂存，V3 AVR 重构建、安装器只读前置检查、原厂恢复与标定指南。 | 新轴承 embedding 的 RKNN 转换和 NPU 一致性、ARM64 整套安装、板端性能、实际烧录／恢复和实机标定均待完成。 |

选轴承作为闭环零件，是因为当前检出已有同工位像素判面、拒绝规则、三帧证据、水印及动作后复检实现。工位通过 `bearing_replay` 的同一帧契约、检查窗口、源新鲜度与匹配回执规则扩展。A1 与螺丝结果在控制台内可单独诊断。没有重新训练模型。项目源码、模型入口、状态存储、页面和测试均使用本项目路径。

## 可复核的运行结果

使用本项目 venv 和本地 ONNX 依赖目录运行下列命令。测试期间未访问实体串口、摄像头或泰山派。

```powershell
$env:PYTHONPATH='src;data/fastener-export-deps'
$env:OMP_NUM_THREADS='2'
$tests=(Get-ChildItem tests/test_arm_station_*.py).FullName
.\.venv\Scripts\python.exe -m pytest -v --tb=short @tests tests/test_bearing_replay.py tests/test_edge_runtime.py
```

```text
collected 103 items
103 passed in 73.78s (0:01:13)
PASS 1473 V3 firmware assertions (mock Servo/GPIO)
PASS installer prerequisites; no device access
PASS CMD launcher -> HTTP -> Edge -> fresh_front_after_place
```

103 项包含 28 项本轮新增测试和 75 项相关既有回归。完整逐项输出位于 [pytest 日志](../../runs/arm-station/pytest-0ff448dd.txt)。无头浏览器通过 CMD 使用临时独立数据目录和动态 loopback 端口启动。该验收实例已关闭。[初始总览截图](../../runs/arm-station/console-check-31a39a3e/overview.png) · [完成页截图](../../runs/arm-station/console-check-31a39a3e/cycle.png)

离线演示 `demo-55a72258462b` 从实际 ONNX 像素推理得到初检 back、持件复核 back、放置复检 front。四个动作均取得 `SIM_COMPLETED` 回执，最终 `PASS / fresh_front_after_place`，`physical_completed=false`。[完整任务 JSON](../../runs/arm-station/demo-01dba723.json)

| 输入或注入故障 | 自动流程结果 |
|---|---|
| 正常反面／正常正面 | PASS，分别 4 / 3 个模拟动作，正面跳过翻转 |
| 错件、遮挡、跨帧判面分歧、工件越界、初始帧过期 | HOLD，0 个动作 |
| GO 到达模拟器，返回 ACK 丢失 | UNKNOWN，1 个动作被预占，0 个已确认完成；同一任务不重发，新任务保持锁定 |
| 抓取模型报告失败 | HOLD，1 个动作，原因 `simulated_grasp_failed` |
| 放置后的源帧编号/时间过旧 | HOLD，4 个模拟动作，复检拒绝旧包 |
| 翻面命令完成，重新采集仍为背面 | HOLD，4 个模拟动作，原因 `wrong_face_after_place` |

另覆盖授权过期、心跳卸力、异常后重建会话、跨重启 ID 去重和载荷冲突、最终复检期间停止、进程中断后的未知锁、姿态/序列持久化、原图/视频/归档水印。Ruff、Python 源码编译、两个浏览器模块的 Node 语法检查、前端格式检查与 ARM64 shell 脚本语法检查通过。Linux 主机检查实际编译并运行 V3 C++ 子进程，初始 mask=0，模拟参考值命令后 mask=1。

## 固件、转换与材料边界

| 本机材料 | 本次实际结果 |
|---|---|
| V3 AVR 普通 HEX | Flash 6116 / 30720 B；SRAM 506 / 2048 B。SHA256 `8ed519a21852befd55924b950df1ee9277f64b87fa95854f9f42fe154eb5e461`，与安装器固定值一致。[本次 HEX](../../runs/arm-station/avr-a4bf3675/nano_arm_control_v3.ino.hex) |
| 轴承闭环 embedding | 源 PT `6f51c78197aacda4a33be77294065a9001675fb893f56227a179731b53dbd2b0`；新 ONNX `15cc658d4080e2417ffcc1a448559a5c5ddebeca23a23de17019fbec3b676b65`。6 张合成图，6/6 面别和拒绝码一致，归一化向量最大绝对差 `6.556510925292969e-7`。[转换清单](../../runs/arm-station/models/bearing-onnx.json) |
| A1 六类候选模型 | 本项目既有 ONNX `2a58c9d4f3adf5df7f9966706e227c63ca1e6c128995d3b7468d863394258219`，FP16 RKNN `4b85a432b0c347d53cd084096876f4ede8d65c863c4adc16ef07ac3b8216e1c3`。2 张开发 Val 经本次 PT 与 CPU ONNX 检查均为同类，bearing_front 约 0.995568，gear_front 约 0.994756。 |
| 新 embedding 的 RKNN | 已实现 RK3566 FP16 转换和 RKNNLite 推理适配。本次执行转换返回 `ModuleNotFoundError: No module named 'rknn'`。现有 toolkit wheel 面向 Linux x86_64 CPython 3.11，本地 WSL 是 Python 3.12，Windows venv 无 RKNN Toolkit2。当前可移植的首轮闭环使用已验证的 ONNX。 |
| 历史材料 | 初始检查核对 H1/H2、A1、A2、A3、A4/A5、M3/M4 选定权重的文件与哈希，并检查相关数据与 runs 目录在场。本轮覆盖公开材料和冻结源码的完整性校验；历史完整训练归档未逐文件复跑。 |

## 独立审查与已处理问题

独立审查者对工程质量和 P0–P5 的需求符合性分别复核。早期版本在取料平面执行滚转；修正为抬升、固定检测、翻面、下降放置及退让，并对 V3 单轴斜坡的中间脉宽检查 TCP 高度。审查者逐 1 µs 复算默认轨迹，四段最低 Z 分别为 62.868 / 62.868 / 95.111 / 62.868 mm，取放面为 63 mm。上述数值来自临时模型。

复核期间还修复了跨会话遗留授权、最终复检期间停止仍可能返回 PASS、未知任务期间推进模拟时钟、正常断开前的释放确认、模型切换与推理并发、上传新输入后沿用旧结果，以及重建会话时保留原 UNKNOWN 原因的问题。独立审查者实跑了 SDK、运动、视觉、闭环与浏览器测试，也用项目已有 ONNX 依赖复核了 3 项部署测试。

**独立复核结论：通过本轮 Windows 离线软件验收。** 审查者核对了原始测试日志、源码清单、模型与 HEX 哈希，并用隔离任务库独立重跑 ONNX 和同源 C++ 模拟器，取得 back → back → front、四个模拟完成回执及 `physical_completed=false`。板端与实体设备仍须单独验收。

## Git 与文件清单

本轮修改已跟踪的 `desktop_arm/README.md`，新增 2 行入口。另有下列 **34 个新增文件**，尚未暂存。工作区原有 `pyproject.toml` 为 +5 / −1，既有未跟踪 V3、旧调试台、边缘视觉及粗姿态代码仍由原工作区持有。本轮没有提交、推送或改动冻结阶段的源码和公开证据。复现本次运行需保留既有 V3 固件目录和本地模型材料。

| 位置 | 本轮新增文件 |
|---|---|
| `desktop_arm/` | `start_offline.cmd` |
| `src/yolo_conveyor/arm_station/` | `__init__.py`、`transport.py`、`sdk.py`、`motion.py`、`vision.py`、`portable.py`、`scene.py`、`journal.py`、`workflow.py`、`demo.py`、`service.py`、`web.py` |
| `desktop_arm/offline/` | `README.md`、`acceptance.md`、`commissioning.md`、`station.json`、`build_firmware.ps1`、`check_env.py`、`export_model.py`、`inspect_media.py`、`prepare_arm64.sh`、`requirements-arm64.txt`、`requirements-windows.txt` |
| `desktop_arm/offline/web/` | `index.html`、`style.css`、`arm.js`、`app.js` |
| `tests/` | `test_arm_station_sdk.py`、`test_arm_station_motion.py`、`test_arm_station_vision.py`、`test_arm_station_flow.py`、`test_arm_station_web.py`、`test_arm_station_deploy.py` |

本机日志、模型转换产物、HEX、截图、SQLite 和 C++ 可执行文件在 Git 忽略的 `runs/arm-station/` 下。异机验收时需单独移交所需模型与清单或执行相应生成步骤。平台、驱动、摄像头、机械供电和实际抓取能力均以现场验收记录为准。

### 冻结交付完整性

启动前和独立复核结束时运行 `python scripts/verify_handoff.py`，均返回 `status=verified`、`published_files=41`、`frozen_protocols=9`、`unique_frozen_sources=160`。

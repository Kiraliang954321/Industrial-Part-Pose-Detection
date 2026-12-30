# Industrial-Part-Pose-Detection

**FlexPose-YOLO：低成本工业零件姿态检测与视觉引导机械臂研究 / 课程项目。**

项目使用 RGB 摄像头、YOLO 与传统计算机视觉识别工业零件，结合机器人运动学、姿态纠正、复检和装配验证。当前（2026-12-10）采用两条独立开发路线，实物硬件不限制虚拟流水线的开发进度。

## 当前开发路线

虚拟路线从 [MAC-V3 运行指南与验证](docs/handoff/robot-workcells/mac-v3-run.md) 进入。MAC-V1、MAC-V2 保留独立入口。

MAC-V3 在两个固定种子的四件复杂场景中，每种策略均完成 8/8。当前串行、首版并行、优化并行吞吐量依次为 0.925、1.373、1.587 件/模拟分钟。优化后三臂同时持不同件运动的占比由 2.88% 提至 4.98%。见[扩展实验与截图](docs/handoff/robot-workcells/mac-v3-extended.md)。

以下为 **MAC-V2 历史基线**。在当前 MuJoCo 代理场景下，正常单件完成 24/24，稳定侧立轴承完成 8/8。三个八件批次的串行与并发各完成 24/24，有效吞吐提升 72.95%，单件周期中位数从 73.03 增至 96.95 模拟秒。见[分组结果与证据摘要](docs/handoff/robot-workcells/mac-v2-results.json)。真实设备门禁仍为 CLOSED。

| 路线 | 当前能力 / 下一步 | 开发入口 |
| --- | --- | --- |
| 实体单机械臂 | Arduino Nano V3、受监督 Web 操作、离线闭环已实现；下一步实际标定、自动抓取、纠正、卸货 | [桌面机械臂](desktop_arm/README.md) · [实体指南](docs/handoff/robot-workcells/physical-single-arm.md) |
| 单件交接 MAC-V4 | R1 与 R2 台面中转、空中交接和按面向选路，另测观测偏差、交接前双目复核、R2 轴承套轴、齿轮双销装配与 R3 持轴座联合装配 | [仿真与配对实验](docs/handoff/robot-workcells/mac-v4.md) |
| 虚拟三机械臂 MAC-V3 | 连续倾角、带光学标记的 6D、逐层取料、三臂校正、双销定位、齿轮传动、精密力控、过盈压装、螺纹旋合 | [演示与配对验证](docs/handoff/robot-workcells/mac-v3-run.md) |
| 虚拟三机械臂 MAC-V2 | 固定多视角 RGB 从随机散件中选择法兰轴承和两种锥齿轮。三个 Panda 在同一物理时钟下并发上料、姿态纠正、圆轴预装与分类卸料 | [原生窗口、录像与验收](docs/handoff/robot-workcells/mac-v2-run.md) |
| 虚拟三机械臂 MAC-V1 | 三台 Panda 共用一个 MuJoCo 世界，完成法兰轴承 RGB 上料、正反面纠正、缓冲交接、套轴与卸料 | [MAC-V1 启动与验证](docs/handoff/robot-workcells/mac-v1.md) · [工位布局](docs/handoff/robot-workcells/workcell-layout.svg) |
| 边缘视觉 | 泰山派 RK3566 摄像头/RKNN/Web 运行时、历史实拍螺丝类开发与冲突拒绝；当前真实零件分类和标定仍需验证 | [边缘视觉入口](docs/edge-runtime/README.md) |
| 历史仿真研究 | M4/L1/H1/H2/A1–A5；最后 A5 代理键/销配合。保留完整冻结证据供复用 | [历史交付](docs/handoff/README.md) · [离线视频预览](docs/previews/index.html) |

两个机器人路线独立维护入口、配置、依赖、测试和结果；没有自动故障切换，也不强制统一后端。虚拟三臂不是现有实体小臂的数字孪生。实际硬件、现场标定和正式真实数据门禁仍为 **CLOSED**。

## 目录索引

| 路径 | 职责 |
| --- | --- |
| [desktop_arm/](desktop_arm/README.md) | 实体机械臂工作区：Arduino 固件、历史调试控制台、当前离线/受监督 Web 工位、部署与标定 |
| [src/yolo_conveyor/](src/yolo_conveyor/README.md) | Python 实现：视觉、数据工具、实体控制、边缘运行时、独立历史仿真模块 |
| [scripts/](scripts/README.md) | CLI 入口：采集、标注、训练、验证、仿真运行与冻结校验 |
| [tests/](tests/README.md) | 自动化测试：基础视觉、数据、机械臂、边缘 Web、粗姿态 |
| [docs/](docs/README.md) | 项目方案、架构决策、开发指南、研究证据、课程交付与预览 |
| [docs/handoff/robot-workcells/](docs/handoff/robot-workcells/README.md) | 当前实体/虚拟路线权威交接、SVG 图示和验收要求 |
| [docs/handoff/](docs/handoff/README.md) | 历史冻结仿真成果与哈希清单；保留原路径 |
| [docs/history/](docs/history/README.md) | 整理前 README、Agent 历史阶段上下文 |
| `data/` | 本机数据、原始视频拆帧、训练集、机器人资产和依赖；不进入 Git |
| `weights/`、根目录 `*.pt` | 本机模型权重；不进入 Git |
| `runs/` | 本地运行日志、训练结果、录像、测试产物；不进入 Git |
| `.venv/` | Python 本地虚拟环境，不进入 Git |

### 源码模块快速定位

| 模块（位于 `src/yolo_conveyor/`） | 用途 |
| --- | --- |
| `arm_station/` | V3 串口 SDK、动作互斥、FK/IK、视觉闭环、Web 控制 |
| `edge_runtime/` | 摄像头、推理、检测状态、设备指标与监控 Web |
| `bearing_replay/` | 纯软件轴承视频回放工位 |
| `coarse_pose/` | 单夹具平面姿态纠正 MVP，不是三臂系统 |
| `capture/`、`annotation/`、`datasets/` | 图像采集、OBB 标注/QA、数据集划分与审计 |
| `synthetic/`、根模块 | 合成数据、单帧 OBB、标签、几何与决策基础 |
| `simulation/`、`orientation/`、`line/`、`held/`、`held_recheck/` | 历史螺丝视觉与仿真闭环（冻结） |
| `annular/`、`datum_pose/`、`pose_cell/`、`active_pose/`、`keyed_cell/` | 历史轴承/齿轮 A1–A5（冻结） |
| `multi_arm_cell/`、`v2/`、`v3/`、`v4/` | MAC-V1 至 V4 独立入口，共用 Panda 资产、运动学与经验证的控制组件 |

完整逐目录、逐模块定位及运行入口见各级索引。任何新源码目录应同步更新本页和 [AGENTS.md](AGENTS.md)。

## 快速开始

Windows，建议 Python 3.11。已存在且可用的虚拟环境无需重复安装。

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[test,inference,simulation,edge-web]"
.\.venv\Scripts\python.exe scripts/verify_handoff.py
.\.venv\Scripts\python.exe -m pytest -q
```

- 实体控制台：双击 [desktop_arm/start_console.cmd](desktop_arm/start_console.cmd)，只在现场受监督条件下操作；先读 [安全与连接](desktop_arm/offline/supervised-web.md)。
- 离线控制台：双击 [desktop_arm/start_offline.cmd](desktop_arm/start_offline.cmd)。不需要实体串口；具体权重和环境见 [离线运行](desktop_arm/offline/README.md)。
- 在已有仿真环境中运行 `python scripts/run_multi_arm_cell_v3.py --scenario complex --count 4 --parallel --seed 9301 --viewer`，按 Space 启动。环境和自动化验证见 [V3 指南](docs/handoff/robot-workcells/mac-v3-run.md)。
- V2 回归可运行 `python scripts/run_multi_arm_cell_v2.py --scenario complex --count 8 --parallel --seed 8301 --viewer`。
- [MAC-V1 基线](docs/handoff/robot-workcells/mac-v1.md)仍可通过 `python scripts/run_multi_arm_cell.py --mode vision --faces front,back,front --viewer` 单独启动。
- 虚拟历史成果：打开 [docs/previews/index.html](docs/previews/index.html)，重跑前按 [历史交付](docs/handoff/README.md) 准备 Panda 资产与对应模型。
- 泰山派：按 [边缘运行文档](docs/edge-runtime/README.md) 核对板端环境、模型及摄像头；不能假设旧地址或旧 profile 仍有效。
- 采集/标注：先运行 `python scripts/capture_phone.py --help`、`python scripts/annotate_obb.py --help`，按 [数据契约](docs/data/project_dataset_v1.md) 执行。

## 历史证据和研究边界

历史 A5 在代理仿真正常工况 34/36 完整成功，故意错位 12/12 停止并退回；不代表实体设备可靠性。项目完整阶段结果、分母、适用条件和材料见 [历史交付](docs/handoff/README.md) 与 [整理前研究总览](docs/history/research-overview-20261210.md)。粗姿态 MVP 独立于该冻结批次，见 [粗姿态交付](docs/handoff/coarse-pose-mvp/README.md)。

旧 V4.1 研究方案、正式真实数据协议、GT 与评价原则继续有效，详见 [项目文档索引](docs/README.md)。严禁把仿真真值、软件烟测或硬件指令 ACK 当作真实视觉/物理成功。正式真实数据、生产级精度、吞吐和安全性仍未验收。

## 协作与版本控制

先读 [AGENTS.md](AGENTS.md)、[CONTRIBUTING.md](CONTRIBUTING.md) 和相应路线指南。从核实过的提交基线使用独立分支/工作树，避免同时编辑其他负责人的模块。受九份冻结协议约束的 160 个历史源码及 41 个公开产物不得随意移动或改写。每次提交前检查 diff、测试、`python scripts/verify_handoff.py`。

原始数据、模型、日志、密钥、环境和压缩包留本机。公开材料只提交经审查的轻量证据；本地未跟踪数据不要为了目录整洁删除。禁止未授权的实体自动运动及正式门禁放行。

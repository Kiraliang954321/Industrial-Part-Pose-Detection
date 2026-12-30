# Project Instructions — Industrial-Part-Pose-Detection

## Communication / Workflow
- 默认中文沟通，代码、变量、命令、路径保持英文；结论优先，指出风险和不确定性。
- 开始前读本文件、[README.md](README.md) 和对应路线指南；按需读架构与相关代码，不无目的加载历史资料。
- 明确需求后优先可运行的最小实现；复杂架构变更先确认设计和实施范围。不得为整理而做无关重构。
- 默认不启动 ACP 或其他 Agent 替用户执行开发任务，除非用户明确要求。
- 工作区目前使用两条独立机器人开发路线（2026-12-10 用户确认）；不要将历史 A5 或旧瓶盖阶段当成当前唯一主线。

## 当前任务路由与目录索引

期末实训论文、答辩或相关资料整理（包括新会话、上下文压缩后续写）在有本地稿件时先读 `docs/thesis/README.md`，只按本次章节查 `docs/thesis/evidence.md` 和原始材料。论文及私人记录只留本机。公开实验见 [MAC-V3](docs/handoff/robot-workcells/mac-v3-extended.md) 和 [MAC-V4](docs/handoff/robot-workcells/mac-v4.md)。用户确认方向、纠正事实、选定稿件或完成章节后，及时更新交接页的当前状态和下一步；只读任务除外。保留决策来源，不把建议写成定论。论文以虚拟机械臂为主，不改变工程的双路线维护规则。

虚拟路线优先阅读 [MAC-V3 运行与验证](docs/handoff/robot-workcells/mac-v3-run.md)。虚拟路线保留 V1 独立入口。开发 V2 前先读 [V2 实施与验收](docs/handoff/robot-workcells/mac-v2.md)和[运行记录](docs/handoff/robot-workcells/mac-v2-run.md)，不触及实体与冻结历史。

| 任务 | 主目录 / 入口 | 必读文档 |
| --- | --- | --- |
| 实体单臂自动抓取、正反纠正、卸货 | `desktop_arm/`、`src/yolo_conveyor/arm_station/`、`tests/test_arm_station_*.py` | [实体指南](docs/handoff/robot-workcells/physical-single-arm.md)、[实体工作区](desktop_arm/README.md)、[离线验收](desktop_arm/offline/acceptance.md) |
| 虚拟单件交接 MAC-V4 | `src/yolo_conveyor/multi_arm_cell/v4/`、`scripts/{run,validate}_multi_arm_cell_v4.py`、`scripts/run_multi_arm_cell_v4_{direct,gears,cooperative,timing}.py`、`scripts/validate_multi_arm_cell_v4_optics.py`、`tests/test_multi_arm_v4_*.py` | [配对实验与范围](docs/handoff/robot-workcells/mac-v4.md)，含观测扰动、R2 轴承套轴和齿轮双销装配。联合装配时 R3 悬空持轴座，其余单件试验 R3 待机。保留 V3 整线 |
| 虚拟三臂协作 MAC-V3 | `src/yolo_conveyor/multi_arm_cell/v3/`、`scripts/{run,validate}_multi_arm_cell_v3.py`、`tests/test_multi_arm_v3_*.py` | [运行、约束和证据](docs/handoff/robot-workcells/mac-v3-run.md) |
| 虚拟三臂协作 MAC-V2 | `src/yolo_conveyor/multi_arm_cell/v2/`、`scripts/{run,validate,replay,plot}_multi_arm_cell_v2.py`、`tests/test_multi_arm_v2_*.py` | [启动与验证](docs/handoff/robot-workcells/mac-v2-run.md)、[原始需求](docs/handoff/robot-workcells/mac-v2.md) |
| 虚拟三臂协作 MAC-V1 | `src/yolo_conveyor/multi_arm_cell/`、`scripts/run_multi_arm_cell.py`、`tests/test_multi_arm_*.py` | [启动与验证](docs/handoff/robot-workcells/mac-v1.md)、[原始虚拟指南](docs/handoff/robot-workcells/virtual-three-arm.md) |
| 边缘相机/泰山派视觉 | `src/yolo_conveyor/edge_runtime/`、`scripts/*fastener*.py`、`tests/test_edge_*.py` | [边缘视觉](docs/edge-runtime/README.md) |
| 纯软件回放/粗姿态参考 | `bearing_replay/`、`coarse_pose/`（位于 Python 包内），`scripts/run_bearing_replay.py`、`scripts/run_coarse_pose.py` | [回放设计](docs/design-docs/bearing_replay.md)、[粗姿态 MVP](docs/handoff/coarse-pose-mvp/README.md) |
| 采集/标注/训练/审计 | `capture/`、`annotation/`、`datasets/`、`synthetic/`、`scripts/`、本地 `data/` | [数据契约与索引](docs/README.md)、[脚本索引](scripts/README.md) |
| 历史 M4/L1/H1/H2/A1–A5 | `simulation/`、`orientation/`、`line/`、`held/`、`held_recheck/`、`annular/`、`datum_pose/`、`pose_cell/`、`active_pose/`、`keyed_cell/`（Python 包内） | [历史交付](docs/handoff/README.md)、[历史阶段上下文](docs/history/agent-context-20261210.md) |

根目录用途：`src/` 为实现，`scripts/` 为 CLI/实验入口，`tests/` 为回归，`desktop_arm/` 为实体设备与 Web 工位，`docs/` 为协议/设计/证据/交接，`data/` 为本地数据与资产，`weights/` 为本地模型，`runs/` 为本地实验输出，`.venv/` 为本地环境。详细子目录索引：[源码](src/yolo_conveyor/README.md)、[脚本](scripts/README.md)、[测试](tests/README.md)、[文档](docs/README.md)。

新任务禁止把代码散落根目录；新功能优先所属模块、对应测试及文档。不得强制实体与虚拟共用运行时。新增目录/入口时更新本索引及相应目录 README。

## 当前边界与证据规则
- MAC-V3 沿用 V2 的时钟、真值隔离、轨迹与许可边界。无标记齿轮按齿距取模，绝对方向需多视角光学基准。托架及堆叠仅初始化可写自由关节。保持力控、啮合、压装、旋合等工装的实际接触和独立评分。修改共享组件须回归旧入口。配对验证先冻结源码和用例，写入新的 `runs/multi-arm-cell-v3/` 子目录。见[扩展结果](docs/handoff/robot-workcells/mac-v3-extended.md)。
- MAC-V2 在独立子包中复用 V1 机器人。仅初始化时可写场景内零件的自由关节，控制使用固定 RGB、标定、公开配方、编码器及接触反馈。仿真真值仅用于独立评分，禁止进入目标选择与动作规划。所有机械臂共用单一 `mj_step` 调用点。保留串行配对和全部拒绝、停止、未处理记录。验证前冻结用例与源码，输出写入 `runs/multi-arm-cell-v2/`。
- 实体：V3 固件、受监督 Web、离线模拟已经存在；实际几何、PWM/角度、相机标定、夹持和自动运动门禁未验收，仍 CLOSED。保留独占控制权、HALT/STOP、未知回执锁存、轨迹检查和动作后新鲜图像复检。普通三线舵机的指令位置不是实角反馈。
- 虚拟：MAC-V1 独立模块，MuJoCo 三 Panda、R1 上料、I 固定 RGB、R2 正反纠正、B 缓冲交接、R3 有间隙套轴和卸料。开发包络为单种法兰轴承代理、平放正反两面、最多三件同世界连续运行。独立几何评价与机械参考均不得向视觉控制回流。布局、阈值和实际分母见 MAC-V1 验证记录。
- 历史：A5 等已冻结；先运行 `python scripts/verify_handoff.py`，核对对应权重/资产。9 份历史协议、160 个独立源码和 41 个公开产物保留原路径和精确字节；新实验使用独立协议和结果目录，不修改冻结历史。完整指标及限制见历史交付和历史 Agent 上下文。
- 正式真实研究仍以 [V4.1 方案与协议](docs/README.md) 为基线。Phase 1 = Experiment Protocol FROZEN + Dataset V1 Gate OPEN；当前真实门禁 CLOSED，不得以代理仿真/开发集/预训练推理/软件烟测替代。对象范围为轴承、锥齿轮或螺丝；历史瓶盖不再默认扩展。
- GT 为 CONFORMING / NONCONFORMING / INDETERMINATE；UNCERTAIN 为系统决策。Wrong Accept = NONCONFORMING → PASS。不可观测自由度不强行输出；面类、OBB 无向轴及 3D 姿态不可混同。真值只进入独立评分，不回流视觉/规划。
- 数据按独立 Session 分 Train/Val/Calibration/Test/Final Holdout；禁止连续录像随机逐帧跨 split；只在 Train/Val/Calibration 调参。测试回流后旧 Test 不再为无偏终验。报告 x/n、Wilson 95% CI、覆盖率、条件误差、P95、Validated Event Throughput 及工况，不能宣称未测指标。

## Development / Verification
- 遵守 [ARCHITECTURE.md](ARCHITECTURE.md) 的当前导航及历史边界；维持模块职责，增加对应测试。新增行为需要运行真实相关测试；未验证不宣称完成。
- 根目录优先用现有 `.venv`，仿真建议 Python 3.11。通用：`python -m pytest -q`；定向命令见 [tests/README.md](tests/README.md)。不连接设备、不烧录、不发送运动命令进行普通软件测试。
- 保持 UTF-8/LF（.gitattributes），检查 Git diff、相关测试、lint/typecheck（可用时）及历史校验。输出 `runs/<module>/<run_id>/`；禁止覆盖原始证据或忽略失败。
- 本地原始数据/模型/环境/压缩包/私密配置不提交；轻量公开证据先审查。维护目录索引，不提交无关产物。

## Git / Safety
- 并行协作者使用独立分支或工作树；先确认基线及现有未提交内容，不覆盖他人工作。
- 未经用户明确要求不执行 commit、push、rebase、reset --hard 或修改 Git 历史；提交前展示变更摘要。
- 删除文件/目录、修改 .env、密钥证书、CI/CD、生产配置或破坏性数据库迁移前征求用户确认。
- 实体运动须现场明确授权，低速、清空扫掠范围、独立停止/断电手段；断电可能下垂或掉件。严禁无人值守或绕开门禁。仿真成功不授权真实运动。

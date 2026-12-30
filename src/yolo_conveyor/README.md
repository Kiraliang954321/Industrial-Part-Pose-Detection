# Python 源码目录索引

包名保持 `yolo_conveyor`，当前不更名以避免脚本、依赖和冻结记录失效。

| 子包 / 文件组 | 职责 / 状态 |
| --- | --- |
| arm_station/ | 当前实体工作区：SDK、transport 串口/模拟器，bench/bench_motion/bench_settings 受监督控制，motion/calibration/scene 运动学与标定，workflow/service/vision 自动任务与视觉，journal 持久化、web/demo/portable 入口与部署 |
| edge_runtime/ | 当前边缘视觉：a1/camera/live 推理采集，monitor/device_stats 状态与设备资源，web/dashboard.html 监控 |
| bearing_replay/ | 纯软件轴承视频回放：contracts、station、vision、simulator、viewer/render、demo 与 fixtures；无真实机械运动 |
| coarse_pose/ | 独立固定夹具 RGB 平面方向纠正：vision、control、station；不是机器人抓取或三臂 |
| capture/ | 图像采集、质量、去重、session 与 CLI |
| annotation/ | OBB 标注 GUI、sidecar 契约、存储、QA 与候选复核 |
| datasets/ | 项目数据集四路组装、MVTec 螺丝与有向轴数据 |
| synthetic/ | 历史合成数据生成 |
| simulation/ | 历史 MuJoCo/Panda 场景、物理抓取、资产和评估（冻结路径） |
| orientation/ | 历史螺丝有向轴视觉与训练（冻结路径） |
| line/ | 历史 L1 分度单工位事件门控（冻结路径） |
| held/ | H1 夹持后双 RGB 检查及预插入（冻结路径） |
| held_recheck/ | H2 插入前孔口复检与短时许可（冻结路径） |
| annular/ | A1 轴承/锥齿轮判面与套轴（冻结路径） |
| datum_pose/ | A2 轴向和绕轴角估计（冻结路径） |
| pose_cell/ | A3 大倾角/翻转摆正（冻结路径） |
| active_pose/ | A4 主动观察、困难样本和补训（冻结路径） |
| keyed_cell/ | A5 键槽/销配合、腕部保护、退回（冻结路径） |
| 根模块 cli/config/types/decision/geometry/label_contract/ultralytics_adapter | 单帧 OBB 入口、配置、类型、标签语义、几何、门控与 Ultralytics 接口 |
| 根模块 photo_intake/photo_obb_proposals/real_photo_training/synthetic_bundle/synthetic_training/synthetic_video | 历史实拍摄入、标注提议、开发训练和合成演示 |
| multi_arm_cell/ | 独立虚拟三机械臂 MAC-V1，含同世界场景、Panda 物理动作、固定 RGB、缓冲许可、调度、记录与独立评价。见 [启动与验证](../../docs/handoff/robot-workcells/mac-v1.md) |
| [multi_arm_cell/v4/](multi_arm_cell/v4/) | 独立单件双臂交接、观测扰动、交接前双目复核、R2 轴承套轴、固定及 R3 持轴座的齿轮双销装配、受阻撤退与等时等待对照。见 [V4 指南](../../docs/handoff/robot-workcells/mac-v4.md) |
| [multi_arm_cell/v3/](multi_arm_cell/v3/) | 固定 RGB 连续姿态、光学基准 6D、逐层复检、双销、啮合、力控、压装与螺纹副，含三臂调度、界面及离线评分。见 [V3 指南](../../docs/handoff/robot-workcells/mac-v3-run.md) |
| [multi_arm_cell/v2/](multi_arm_cell/v2/) | MAC-V2 三配方混合散件。scene、perception、inspection 负责场景与观测，pipeline、scheduler、traffic、clock 推进三臂，evaluation、audit、report 独立评分，viewer、dashboard、timeline 展示结果。见 [V2 启动与验证](../../docs/handoff/robot-workcells/mac-v2-run.md) |

历史冻结约束以协议和 `python scripts/verify_handoff.py` 为准，不得移动旧路径。新开发只使用相应模块；纯算法复用应保持输入契约和独立真值边界。

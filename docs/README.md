# 项目文档索引

虚拟路线见 [MAC-V3 演示与实验](handoff/robot-workcells/mac-v3-run.md)。V2 记录见 [运行指南](handoff/robot-workcells/mac-v2-run.md)和[原始要求](handoff/robot-workcells/mac-v2.md)。

先按当前任务选目录，不按文档数量判断优先级。以下为 2026-12-10 整理后的入口；历史文件仍保持原路径。

| 目录 | 内容与入口 |
| --- | --- |
| [handoff/robot-workcells/](handoff/robot-workcells/README.md) | 当前两条路线：实体自动取放、虚拟三臂协作、交接图及验收 |
| [MAC-V1 启动与验证](handoff/robot-workcells/mac-v1.md) | 三 Panda 工位、RGB 判面、物理套轴、连续批次与实际验证 |
| [MAC-V4 单件实验](handoff/robot-workcells/mac-v4.md) | 正交夹持、面向选路、观测偏差、交接前双目复核、接件臂独立套轴、齿轮双销装配与持轴座时序对照 |
| [MAC-V3 启动与验证](handoff/robot-workcells/mac-v3-run.md) | [多视角 6D、堆叠、力控装配与调度配对证据](handoff/robot-workcells/mac-v3-extended.md) |
| [MAC-V2 启动与验证](handoff/robot-workcells/mac-v2-run.md) | 随机混合件、翻转与侧立恢复、并发调度、物理套轴、验收统计和录像 |
| [edge-runtime/](edge-runtime/README.md) | 泰山派/RKNN 实时视觉、Web、实拍训练和验证证据 |
| [handoff/](handoff/README.md) | 历史仿真成果、环境、权重清单、冻结证据、复现方法 |
| [handoff/coarse-pose-mvp/](handoff/coarse-pose-mvp/README.md) | 独立粗姿态转向 MVP，RGB 闭环证据 |
| [previews/](previews/README.md) | 9 个历史演示视频、图片、离线 HTML、许可；冻结清单引用 |
| [design-docs/](design-docs/) | 技术设计：二维基线、螺丝朝向、夹持装配、桌面机械臂、轴承回放；evidence 为对应可行性证据 |
| [exec-plans/active/](exec-plans/active/) | 历史开发计划/实验记录（目录名 active 不等于当前任务）；保留 M4、L1、H1/H2、A1–A5 等记录 |
| [exec-plans/completed/](exec-plans/completed/) | 历史阶段收尾及交付记录 |
| [decisions/](decisions/) | ADR-0001 二维 OBB、ADR-0002 工业件与仿真、ADR-0003 夹持后检测与装配 |
| [product-specs/](product-specs/project_scope.md) | 研究范围及正式验收边界 |
| [new-plans/](new-plans/) | V4.1 原始研究方案及正式实验协议，不是当前两臂路线的工程计划 |
| [data/](data/) | 数据契约、标注/采集/划分/QA、9 份冻结仿真协议与目标配方 |
| [deliverables/](deliverables/) | 课程报告和项目介绍 Word 文档 |
| [references/](references/README.md) | 参考文献、来源元数据；下载全文 PDF 默认本地 |
| [history/](history/README.md) | 根文档整理前的历史上下文，不作为当前任务指令 |

## 实验和真实数据规则
- [V4.1 项目方案](new-plans/面向柔性流水线的低成本工业零件姿态检测系统_项目方案_V4.1_优化版.md)
- [EXPERIMENT_PROTOCOL_V1](new-plans/EXPERIMENT_PROTOCOL_V1.md)
- [标签契约](data/LABEL_CONTRACT_V2.md)、[采集](data/PHONE_CAPTURE_V1.md)、[OBB 标注](data/obb_annotation_v1.md)、[Dataset V1](data/project_dataset_v1.md)、[能力矩阵](data/DATASET_CAPABILITY_MATRIX.md)
- [Phase 1 执行计划](exec-plans/active/phase1_execution_plan.md)、[工业件朝向与 3D 历史计划](exec-plans/active/industrial_orientation_3d_execution_plan.md)

历史阶段的详细指标和分母以原始记录为准。当前真实正式数据及无人值守自动运动门禁 CLOSED，新增设计文档不改变门禁。

## 本地工作材料（非 Git 交付）
仓库根目录 `data/` 存原始/标注/合成/训练数据、`robot-assets/`、导出依赖等；`runs/` 存运行证据和日志；`weights/` 及根 `*.pt` 存模型。本地现有 `Vedio.zip` 是用户素材包，未移动。目录可能因检出环境而缺失，使用前检查。不要把大文件/私密配置纳入 Git。正式可公开的历史证据在 handoff/previews；新运行成果先归入 runs，再择轻量审查过的证据发布。

# 双路线机械臂实施交接
日期：2026-12-10｜需求已明确：实体单臂和虚拟三臂分开开发。本文为开发输入，不是完成报告；不改变既有冻结协议及真实门禁 CLOSED。

## 分工与入口

单件交接、调姿、观测扰动、交接前双目复核、R2 轴承套轴、齿轮双销装配、双臂联合装配与等时等待的配对研究见 [MAC-V4](mac-v4.md)。整线指标与单件独持指标分开报告。

虚拟三臂当前入口为 [MAC-V3 启动与验证](mac-v3-run.md)。历史对照见 [MAC-V2](mac-v2-run.md)、[原始需求](mac-v2.md)和 [MAC-V1](mac-v1.md)。下图为早期概念布局。

| 路线 | 负责人建议 | 目标 | 交付入口 |
| --- | --- | --- | --- |
| 实体单臂 | kun | 固定相机、桌面随机取件、识别确认、姿态纠正、正确卸货 | [实体实施指南](physical-single-arm.md) |
| 虚拟三臂 | 同伴及其 Agent | 多视角 6D、逐层取件、复检纠正、并发交接、定向和力控装配 | [MAC-V3](mac-v3-run.md) · [扩展报告](mac-v3-extended.md) · [MAC-V2](mac-v2-run.md) · [MAC-V1](mac-v1.md) |
| 虚拟 Agent 启动 | 同伴 | 直接按任务和验收矩阵开发 | [Agent 开工指令](agent-start.md) |

![虚拟三臂布局](workcell-layout.svg)

两者没有共同运行时、没有自动故障切换、没有强制统一机器人接口。可读取已有算法、资产和证据，但分别维护配置、依赖、启动入口、测试与运行记录。实体不能执行的动作不阻塞仿真开发；仿真结果不能充作实体证据。

## PR #4 交接基线
- 根 AGENTS.md 和 [历史交付入口](../README.md) 是上游约束；python scripts/verify_handoff.py 当前输出 verified，41 公开文件、9 冻结协议、160 独立源码。
- 实体现有 src/yolo_conveyor/arm_station/、desktop_arm/、tests/test_arm_station_*.py。离线验收见 [acceptance](../../../desktop_arm/offline/acceptance.md)，普通舵机无真实角度反馈，离线动作不是实体运动。
- 仿真现有 src/yolo_conveyor/{simulation,held,annular,datum_pose,pose_cell,active_pose,keyed_cell}/，历史使用 MuJoCo 3.17.0、Panda、RGB 复检及键/销配合。优先复用，勿重写历史冻结源码。
- 该轮交接时存在实体和边缘视觉的本地修改。协作者从明确基线使用独立分支或工作树，保存各自负责范围。
- MAC-V1 新实现位于 `src/yolo_conveyor/multi_arm_cell/`，入口为 `scripts/run_multi_arm_cell.py`，定向测试为 `tests/test_multi_arm_*.py`，本地证据写入 `runs/multi-arm-cell/`。
- 原始虚拟指南保留概念布局及验收矩阵。布局实测、交互入口和三臂演示记录见 [MAC-V1 启动与验证](mac-v1.md)。

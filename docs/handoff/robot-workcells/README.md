# 双路线机械臂实施交接
日期：2026-12-10｜需求已明确：实体单臂和虚拟三臂分开开发。本文为开发输入，不是完成报告；不改变既有冻结协议及真实门禁 CLOSED。

## 分工与入口
| 路线 | 负责人建议 | 目标 | 交付入口 |
| --- | --- | --- | --- |
| 实体单臂 | kun | 固定相机、桌面随机取件、识别确认、姿态纠正、正确卸货 | [实体实施指南](physical-single-arm.md) |
| 虚拟三臂 | 同伴及其 Agent | 连续上料、独立识别、调整姿态、交接、实际模拟使用/预装配 | [虚拟实施指南](virtual-three-arm.md) |
| 虚拟 Agent 启动 | 同伴 | 直接按任务和验收矩阵开发 | [Agent 开工指令](agent-start.md) |

![虚拟三臂布局](workcell-layout.svg)

两者没有共同运行时、没有自动故障切换、没有强制统一机器人接口。可读取已有算法、资产和证据，但分别维护配置、依赖、启动入口、测试与运行记录。实体不能执行的动作不阻塞仿真开发；仿真结果不能充作实体证据。

## 仓库现状（已检查本机 main）
- 根 AGENTS.md 和 [历史交付入口](../README.md) 是上游约束；python scripts/verify_handoff.py 当前输出 verified，41 公开文件、9 冻结协议、160 独立源码。
- 实体现有 src/yolo_conveyor/arm_station/、desktop_arm/、tests/test_arm_station_*.py。离线验收见 [acceptance](../../../desktop_arm/offline/acceptance.md)，普通舵机无真实角度反馈，离线动作不是实体运动。
- 仿真现有 src/yolo_conveyor/{simulation,held,annular,datum_pose,pose_cell,active_pose,keyed_cell}/，历史使用 MuJoCo 3.17.0、Panda、RGB 复检及键/销配合。优先复用，勿重写历史冻结源码。
- 当前工作区含实体和边缘视觉未提交修改。协作者必须从明确基线开独立分支或工作树；不要从共享工作目录删除或覆盖已有修改。仅提交自己负责范围，未经授权不 push。
- 新虚拟模块建议 src/yolo_conveyor/multi_arm_cell/，新 tests/test_multi_arm_*.py，入口 scripts/run_multi_arm_cell.py，运行记录 runs/multi-arm-cell/；新资产放 data/multi-arm-cell/，可复现的轻量资产与生成脚本按仓库规则提交。实际名称可由 Agent 在核对命名冲突后微调。
- 本次只交付文档；尚未验证布局可达性、仿真训练权重可用性或任何新三臂动作。

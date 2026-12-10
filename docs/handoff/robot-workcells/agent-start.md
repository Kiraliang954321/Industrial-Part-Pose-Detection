# 给同伴 Agent 的开工指令（可整段复制）
你负责 Industrial-Part-Pose-Detection 仓库中独立的虚拟三机械臂柔性工位 MAC-V1。不要改实体机械臂控制、边缘视觉部署或历史冻结代码；不要等待实体设备，不要建设统一双后端。

先读根 AGENTS.md、docs/handoff/README.md、docs/handoff/robot-workcells/README.md 和 virtual-three-arm.md，执行 python scripts/verify_handoff.py，核对现有 src/yolo_conveyor/simulation、pose_cell、active_pose、keyed_cell 及 Panda 资产脚本。保留历史协议和已有工作区修改。在独立开发分支/工作树中使用新模块 multi_arm_cell；分支基线及依赖必须先记录，禁止擅自覆盖、重置、提交他人工作或推送。

直接开发 V0→V1→V2 的最小可运行版本：MuJoCo 同一场景三个 Panda，R1 从取货区抓零件放到固定视觉识别位 I，R2 取件并纠正姿态，经缓冲工装 B 交给 R3，R3 将零件实际对孔套轴预定位。初始采用单种法兰轴承代理、正反两种姿态、单槽交接、串行安全动作。位置按示意图和 IK 实测调整，禁止把概念坐标当可达证据。先跑真值参考验证机械链，再接实际虚拟 RGB；最终视觉模式不允许读取物体真值作为推理或计划输入。必须使用物理夹持、重力和碰撞；真值参考、辅助绑定、录制动画都不能冒充正式闭环。不得只做前端 3D 展示。应用必须体现几何配合而非仅搬运。

完成首个运行后继续 V3–V6：正反纠正、实际套轴、固定相机复检、有限恢复、共享区所有权、连续批次、可操作 viewer 和可复现测试；若存在阻塞，记录证据、交付当前可运行部分，不要扩大范围。默认不做手对手交接、压装、齿轮啮合、Web 三维美化或新模型训练，除非基础链路完成且必要。

验收依据 virtual-three-arm.md 第12节。每个阶段执行真实运行与测试，记录实际命令/退出码、日志和录像路径。报告明确区分 reference、vision、assisted grasp 与物理验收；不要宣称未经验证的指标。最后提交给 kun：实现目录、启动方式、测试结果、未完成事项、风险、完整 demo 录像及 git diff 摘要。不要自动提交/推送，等待项目负责人决定。遇到新需求先确保首个端到端任务可执行。

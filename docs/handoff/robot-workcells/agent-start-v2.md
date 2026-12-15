# MAC-V2 Agent 开工指令

上游 https://github.com/Kiraliang954321/Industrial-Part-Pose-Detection 。先确认当前 main 包含 MAC-V1 commit 6db16b8，并取得本次 mac-v2.md 指南（如果尚未合并，请由负责人提供文件，不要假定远端已有）。已有仓库先检查 git status、git remote -v；确认干净且无历史冲突后 git switch main，再 git pull --ff-only https://github.com/Kiraliang954321/Industrial-Part-Pose-Detection.git main；从已核实的最新 main 创建独立分支 feat/multi-arm-cell-v2（已有则核实而非覆盖）。新仓库使用 git clone 上述 URL。禁止 reset --hard、覆盖同伴修改或自行合并。

阅读根 AGENTS.md / README.md、docs/handoff/robot-workcells/mac-v1.md、[mac-v2.md](mac-v2.md)，运行 python scripts/verify_handoff.py。复用现有 MuJoCo/Panda、真实夹持、RGB 视觉、逆运动学与装配逻辑。保留 V1 默认入口和测试；禁止修改实体路线和冻结历史。

直接按 MAC-V2 指南 S1–S4 实现：随机多零件混合检测（法兰轴承与锥齿轮，建议增加第二尺寸）、真实侧立/倾斜恢复、按配方物理装配、R1/R2/R3 分别处理不同 job 的实际并发、共享工位锁/一次性许可/背压、局部故障隔离、连续 8 件级运行与串行对照。用固定单物理时钟和可恢复 action tick 调度，不并行调用 mj_step；所有图像/姿态决策只基于 RGB、标定、配方及允许的反馈，GT 只在独立 evaluator。先串行打通复杂混合，再并发；不要用空爪预定位冒充三臂并发、不要瞬移零件或硬编码真实供料点。

按 P01–P10 真实运行并报告完整分母、成功率、遮挡/误识/拒绝、姿态/装配误差、并发甘特图、吞吐、异常和原始证据。使用原生 Viewer 并提供可复现启动命令、整段运行视频和精简证据；保留未完成项目，不虚报通过。最后更新目录索引、跑 V1/V2 定向测试与冻结校验，提交摘要供负责人审核。真实设备门禁 CLOSED。

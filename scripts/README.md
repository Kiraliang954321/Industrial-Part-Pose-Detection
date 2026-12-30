# 命令行与实验脚本索引

在仓库根目录使用已安装的虚拟环境运行。先用 --help 核对参数。所有运行输出写入独立 runs/ 子目录；历史冻结脚本不得改写或移动。

| 工作流 | 脚本 |
| --- | --- |
| 基础环境/冻结校验 | check_env.py、verify_handoff.py |
| 手机/摄像头采集 | capture_phone.py、import_photo_intake.py |
| 标注、提议、QA | annotate_obb.py、propose_photo_obb.py、qa_annotations.py |
| 数据集组装/审计 | build_project_dataset.py、audit_dataset.py、prepare_mvtec_screws.py |
| 历史瓶盖实拍/合成 | generate_synthetic_caps.py、train_synthetic_caps.py、train_real_caps.py、predict_real_caps.py |
| 当前边缘螺丝类开发 | fastener_dev_v1.py、check_fastener_dev_v1.py、fastener_real_v2.py、train_fastener_real_v2.py、check_fastener_real_v2.py |
| 纯软件回放/粗姿态 | run_bearing_replay.py、run_coarse_pose.py |
| Panda 固定资产 | prepare_panda_assets.py |
| 螺丝 M0–M4 | generate_screw_orientation.py、train_screw_orientation.py、predict_screw_orientation.py、compare_screw_orientation.py、evaluate_screw_orientation.py、freeze_screw_closed_loop.py、run_screw_closed_loop.py |
| L1 分度工位 | freeze_indexed_line.py、run_indexed_line.py |
| H1 夹持检测 | generate_held_inspection.py、train_held_inspection.py、freeze_held_inspection.py、run_held_inspection.py |
| H2 复检 | develop_held_recheck.py、freeze_held_recheck.py、run_held_recheck.py |
| A1 轴承/齿轮 | generate_annular.py、train_annular.py、freeze_annular.py、run_annular.py |
| A2 连续姿态 | generate_datum_pose.py、crop_datum_pose.py、train_datum_pose.py、validate_datum_pose.py、freeze_datum_pose.py、run_datum_pose.py |
| A3 自动摆正 | generate_pose_cell.py、prepare_pose_cell_centers.py、train_pose_cell.py、validate_pose_cell.py、freeze_pose_cell.py、run_pose_cell.py |
| A4 主动观察 | generate_active_pose.py、diagnose_active_pose.py、train_active_pose.py、validate_active_pose.py、freeze_active_pose.py、run_active_pose.py |
| A5 键/销预插入 | reference_keyed_cell.py、freeze_keyed_cell.py、run_keyed_cell.py |
| MAC-V1 三 Panda 协作 | run_multi_arm_cell.py（`--mode vision` / `reference`，`--headless` / `--viewer`） |
| MAC-V4 单件交接 | [run_multi_arm_cell_v4.py](run_multi_arm_cell_v4.py) 执行 A/B/C 交接配对，[validate_multi_arm_cell_v4.py](validate_multi_arm_cell_v4.py) 注入供料观测误差，[run_multi_arm_cell_v4_direct.py](run_multi_arm_cell_v4_direct.py) 验证接件臂套轴，[validate_multi_arm_cell_v4_optics.py](validate_multi_arm_cell_v4_optics.py) 配对检验交接前双目复核，[run_multi_arm_cell_v4_gears.py](run_multi_arm_cell_v4_gears.py) 验证 R2 齿轮分度与双销装配，[run_multi_arm_cell_v4_cooperative.py](run_multi_arm_cell_v4_cooperative.py) 比较固定和 R3 悬空持轴座，[run_multi_arm_cell_v4_timing.py](run_multi_arm_cell_v4_timing.py) 比较等时等待和 R3 提前接近。见[运行指南](../docs/handoff/robot-workcells/mac-v4.md) |
| MAC-V3 三维姿态与装配 | [run_multi_arm_cell_v3.py](run_multi_arm_cell_v3.py) 支持 `--scenario incline --datum`、`--scenario stack`、`--process` 工装、`--viewer`、`--record`、`--stills`。[validate_multi_arm_cell_v3.py](validate_multi_arm_cell_v3.py) 冻结并执行配对试验，见[运行指南](../docs/handoff/robot-workcells/mac-v3-run.md) |
| MAC-V2 混合散件与三臂并发 | [run_multi_arm_cell_v2.py](run_multi_arm_cell_v2.py) 支持 `--viewer`、`--record`、`--parallel` 和 `--serial`。[validate_multi_arm_cell_v2.py](validate_multi_arm_cell_v2.py) 按 `freeze`、`run`、`report` 验证，[说明](../docs/handoff/robot-workcells/mac-v2-run.md) |
| MAC-V2 离线图表 | [plot_multi_arm_cell_v2.py](plot_multi_arm_cell_v2.py) 只读已完成的验收记录，输出串并行对照、腕部传感曲线及实际识别帧 |
| MAC-V2 光学复算 | [replay_multi_arm_cell_v2.py](replay_multi_arm_cell_v2.py) 从归档 RGB、相机标定和 R3 的 TCP 采样重建检测，不创建仿真世界 |

实体 Web/固件与 ARM64 部署入口位于 [desktop_arm/](../desktop_arm/README.md)，不在本目录。历史完整命令及参数见 [handoff](../docs/handoff/README.md)。冻结命令仅用于明确的新实验协议，不对既有协议重新冻结以掩盖修改。

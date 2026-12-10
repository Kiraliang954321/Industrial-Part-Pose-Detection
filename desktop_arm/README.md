# 桌面机械臂课程工作区（`desktop_arm/`）

本目录是课程项目**桌面机械臂纠正物件正反面**的专属开发与演示入口。  
Windows 日常操作使用[统一 Web 控制台](start_console.cmd)，打开[设备连接](http://127.0.0.1:8787/#devices)。COM9 已通过 V3 非运动协议检查，受监督的手动、标定、姿态和序列功能已接入；带电运动和机构标定待现场验收，实体视觉无人值守运动保持 `CLOSED`。[连接指南、旧控制台迁移清单及验证记录](offline/supervised-web.md)

Windows 可双击[启动离线工位](start_offline.cmd)，在独立控制台运行 V3 同源模拟器、轴承像素判面、受限抓取／翻面动作和放置后复检。[运行与部署说明](offline/README.md)包含 CLI、模型和 ARM64 入口；[离线验收报告](offline/acceptance.md)记录测试输出、审查结果和实机待确认项。

## 目录结构

| 路径 | 用途 |
| --- | --- |
| [run_replay.py](run_replay.py) | 课程快捷入口，薄封装调用纯软件轴承视频回放工位 `yolo_conveyor.bearing_replay.demo.main` |
| [adapters/](adapters/README.md) | 预留硬件适配层：用于接入真实相机 `FrameSource` 与机械臂控制器 `ArmAdapter` |
| [firmware/](firmware/README.md) | 预留单片机端固件目录（如经实机标定后的 ESP32-C3 MicroPython `arm_demo.py`） |
| [configs/](configs/README.md) | 预留零件配方与工位标定参数目录 |

## 当前无硬件阶段可直接运行的命令

1. **运行纯软件轴承翻面回放演示（生成可离线打开的 `index.html` 证据页）**：

```powershell
.\.venv\Scripts\python.exe desktop_arm/run_replay.py --out runs/bearing-replay/demo-001
```

（`--out` 必须为尚不存在的新目录；如需仅测单分支，可追加 `--case front|flip|stuck|stale|timeout`。）

2. **运行回放与工位状态机定向测试**：

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_bearing_replay.py
```

3. **提前准备真实零件的俯拍数据与数据集（无需等待机械臂完工）**：

```powershell
.\.venv\Scripts\python.exe scripts/capture_phone.py --help
.\.venv\Scripts\python.exe scripts/annotate_obb.py --help
.\.venv\Scripts\python.exe scripts/qa_annotations.py --help
.\.venv\Scripts\python.exe scripts/build_project_dataset.py --help
```

## 关键接口与设计文档

- 硬件中立端口契约：[contracts.py](../src/yolo_conveyor/bearing_replay/contracts.py)
- 工位状态机实现：[station.py](../src/yolo_conveyor/bearing_replay/station.py)
- 200 元桌面机械臂搭建指南：[printed_arm_demo_v1.md](../docs/design-docs/printed_arm_demo_v1.md)
- 纯软件轴承视频回放说明：[bearing_replay.md](../docs/design-docs/bearing_replay.md)
- 离线设计可行性探针：[printed_arm_feasibility_probe.md](../docs/design-docs/printed_arm_feasibility_probe.md)
- 课程文档交付目录：[deliverables/](../docs/deliverables/)
- 历史 MuJoCo 仿真离线预览页（只读参考）：[docs/previews/index.html](../docs/previews/index.html)

> [!IMPORTANT]
> 请勿移动或修改受 9 份冻结协议校验的 160 个历史仿真源码文件（`simulation/`、`orientation/`、`line/`、`held/`、`held_recheck/`、`annular/`、`datum_pose/`、`pose_cell/`、`active_pose/`、`keyed_cell/` 及对应 `scripts/`）。新增开发工作请放在本目录或独立新模块，并可用 `py -3 scripts/verify_handoff.py` 校验历史完整性。

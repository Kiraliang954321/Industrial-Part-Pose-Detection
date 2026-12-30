# 测试目录索引

Python 回归统一在 tests/，从根目录运行。建议使用现有 .venv，安装 test 及相关 simulation/edge-web/inference extras。部分实体离线测试需要 C++ 编译器、ONNX 和本地模型/媒体；缺失时明确报告，不伪造通过。

| 文件组 | 覆盖 |
| --- | --- |
| test_adapter.py、test_geometry.py、test_decision.py、test_label_contract.py | 单帧视觉适配、几何、门控和标签 |
| test_capture_*.py | 采集 CLI、session、质量、重复检测 |
| test_annotation_*.py | 标注契约、UI、存储、QA、CLI |
| test_dataset_audit.py、test_project_dataset.py、test_mvtec_screws.py | 组装、审计与数据泄漏 |
| test_bearing_replay.py | 轴承回放状态机和新鲜图像 |
| test_arm_station_sdk.py、test_arm_station_motion.py、test_arm_station_ownership.py | V3 模拟器、运动约束及控制所有权 |
| test_arm_station_bench*.py、test_arm_station_flow.py、test_arm_station_vision.py、test_arm_station_web.py、test_arm_station_deploy.py | 受监督/离线工位、视觉与 Web、部署 |
| test_edge_runtime.py、test_edge_monitor.py、test_edge_device_stats.py、test_edge_web.py | 边缘采集/推理/监控与 Web |
| test_coarse_pose.py | 固定夹具粗姿态闭环 |
| test_multi_arm_*.py | 独立三臂物理、视觉、交接、异常与连续任务 |
| test_multi_arm_v4_timing.py | 核对固定工装等待时长、空手动作重叠、抓取顺序和错位撤退 |
| test_multi_arm_v4_cooperative.py | 核验自由轴座、轴端观测拒绝、R3 持轴时的装入与受阻撤退及结果保存 |
| test_multi_arm_v4_gears.py | 核验两种工装的半齿距扰动范围、空中交接及分度后的实际落座和带件撤退 |
| test_multi_arm_v4_optics.py | 交接区图像缺失、面向冲突禁止松手、位置纠偏及误翻转保护 |
| test_multi_arm_v4_research.py | 供料扰动与原观测隔离、配对分组、接件臂直接装配与轴偏置撤退 |
| test_multi_arm_v4_handover.py | 单件选路、配对、终点评分、空中接件翻转与接收信号失效时禁止松手 |
| test_multi_arm_v3_*.py | 多视角 RGB 回放、斜面推正、齿相配合与半齿距受阻、提前预约、配对验证和统计分母 |
| test_multi_arm_v2_*.py | MAC-V2 混合 RGB、侧立恢复与真实套轴、共享区域和交叉轨迹、单步与停止、故障及证据核验 |

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pytest -q -k arm_station
.\.venv\Scripts\python.exe -m pytest -q -k "edge_runtime or edge_monitor or edge_device_stats or edge_web"
.\.venv\Scripts\python.exe scripts/verify_handoff.py
```

固件 host mock 测试在 desktop_arm/firmware/各版本/tests/，按对应调试文档运行。自动化测试不允许触发实体烧录或运动。冻结仿真实验的独立评价入口在 scripts/，证据与复现方法在 docs/handoff/；普通 pytest 不替代其评价。

## MAC-V1 至 MAC-V4 定向验证

单件交接使用 `python -m pytest -q tests/test_multi_arm_v4_handover.py tests/test_multi_arm_v4_research.py tests/test_multi_arm_v4_optics.py tests/test_multi_arm_v4_gears.py tests/test_multi_arm_v4_cooperative.py tests/test_multi_arm_v4_timing.py`。配对研究见 [MAC-V4](../docs/handoff/robot-workcells/mac-v4.md)。

MAC-V1 测试位于 `tests/test_multi_arm_*.py`，物理和 RGB 用例使用已校验的 Panda 资产和 MuJoCo。安装步骤见 [MAC-V1 启动与验证](../docs/handoff/robot-workcells/mac-v1.md)。

```powershell
python -m pytest -q -k multi_arm
```

可直接指定三臂文件避免收集其他路线。下列命令分别运行全部版本、仅 V3、仅 V2 和仅 V1。

```powershell
python -m pytest -q (Get-ChildItem tests/test_multi_arm_*.py).FullName
python -m pytest -q (Get-ChildItem tests/test_multi_arm_v3_*.py).FullName
python -m pytest -q (Get-ChildItem tests/test_multi_arm_v2_*.py).FullName
python -m pytest -q (Get-ChildItem tests/test_multi_arm_*.py -Exclude '*_v2_*','*_v3_*').FullName
```

`test_multi_arm_v3_advanced_pose.py` 对保存于内存的图像作脱离仿真的回放。`test_multi_arm_v3_assembly.py` 和 `test_multi_arm_v3_joining.py` 检查从动轮空载、实体牙接触、导程和回退、微米配合、压装、视觉缺失停机。

V3 用 `python scripts/validate_multi_arm_cell_v3.py` 执行[独立验证](../docs/handoff/robot-workcells/mac-v3-run.md)。八件连续批次与串并行对照由 [MAC-V2 验收入口](../docs/handoff/robot-workcells/mac-v2-run.md) 独立执行，普通单元测试不计入批次样本。

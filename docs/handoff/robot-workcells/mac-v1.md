# MAC-V1 三 Panda 物理工位

MAC-V1 使用一个 MuJoCo 物理世界处理法兰轴承几何代理。R1 用固定 RGB 定位上料，R2 在 I 根据法兰面判断是否翻转，R3 接收 B 复检合格的零件，在 D 对孔套轴，实际释放后再抓取并卸料。真实设备门禁保持 `CLOSED`。

## 安装与启动

从仓库根目录运行。项目仿真依赖为 Python 3.11、MuJoCo 3.17.0、NumPy 1.26.4 和 OpenCV 4.11.0.86。Windows 可用以下命令准备独立环境。已经有对应依赖和校验过的 Panda 资产时，可以直接使用。

```powershell
uv python install 3.11
uv venv --python 3.11 data/multi-arm-cell/.venv
$mac = 'data/multi-arm-cell/.venv/Scripts/python.exe'
uv pip install --python $mac -e '.[simulation,test]'
& $mac scripts/verify_handoff.py
& $mac scripts/prepare_panda_assets.py --output data/robot-assets/panda-a662de6
```

资产脚本只接受新目录。场景启动时会审计 Panda 固定提交 `a662de603224c47123b0783821c58ad4402ad3e3`、文件哈希和资产清单。RGB 运行使用本项目公开的代理几何和固定相机，需要可用的 OpenGL 渲染环境和 MuJoCo；无需另行取得历史视觉权重。

启动原生三维窗口后按 **Space** 开始。

```powershell
$mac = 'data/multi-arm-cell/.venv/Scripts/python.exe'
$env:OPENBLAS_NUM_THREADS = '1'
& $mac scripts/run_multi_arm_cell.py --mode vision --faces front,back,front --seed 42 --viewer
```

| 操作 | 按键 |
| --- | --- |
| 开始或暂停 | Space |
| 暂停时推进一个物理步 | N |
| 停止并保留当前工件和记录 | X |
| 暂停或结果页重复同一种子 | R |
| 调速 | `[` 和 `]` |
| 结果页推进下一 episode 或结束 | Enter |

窗口显示各臂最近动作、当前零件所有权、缓冲位状态和最新 RGB 证据。可用鼠标自由观察场景。初始显示速度由 `--speed` 控制，种子由 `--seed` 控制。镜像显示使用物理状态的快照，暂停时物理时间保持固定。

无窗口运行并保存整段录像。

```powershell
& $mac scripts/run_multi_arm_cell.py --mode vision --faces front,back,front --seed 42 --headless --record --output runs/multi-arm-cell/demo-local-42
```

`--faces` 接受一到三个工件，按上料位顺序填写 `front`、`back` 或 `side`。一条命令中的同一个 episode 连续处理这些工件。设置 `--episodes N` 按 `seed, seed+1, ...` 创建独立 episode。`--serial` 关闭 R1 提前进站。录像默认整体 3 倍播放，可用 `--video-speed` 调整。省略 `--output` 时使用带时间戳的新目录，已有输出目录会被拒绝。

机械参考和受阻复现实例。

```powershell
& $mac scripts/run_multi_arm_cell.py --mode reference --faces front --seed 42 --headless
& $mac scripts/run_multi_arm_cell.py --mode vision --faces front --seed 42 --shaft-offset-mm 6 --headless
```

`reference` 只用于定位机械问题，使用独立真值适配器供给姿态。`vision` 路径接收 RGB 和相机标定，机械结果由单独的物理评价器记录。退出码 0 表示请求的批次全部完成并通过独立物理评分，退出码 2 表示发生留件、未确认完成或运行错误。故障注入使用 `--blank I`、`--blank B` 或 `--shaft-offset-mm`，输出归档时保留相应条件。

## 物理、视觉与调度

- 单一物理时钟以 1 ms 推进。三臂复用已固定来源的 Panda 模型、原有 IK 和关节位置执行器。每臂分别映射关节、夹爪、TCP、腕部力和力矩。轴承使用凸扇区构造真孔，质量 13 g，孔径 8 mm，法兰外径 25 mm。D 使用半径 2.6 mm 的碰撞轴及独立支撑面。
- 抓取由双指摩擦维持，每次抬升验证两块夹垫的受力及实际编码器开度。反面件在 R2 的侧夹中绕水平轴翻转 180°，在 B 放稳后重新拍照。装配先在 B 上方核对持件，再在 D 进给前用两个固定视角复测。进给基于腕部力和力矩停止，受阻时夹持后沿接近路径退回。
- 视觉以 RGB 环形轮廓和孔口定位，用工具标定把像素变换到世界坐标。I、B、D 根据侧面投影匹配法兰轮廓。持件位置用两视角三角化。正常报告的方向适用平放包络下的有向法向，绕轴角没有可靠几何基准。匹配分数是轮廓相似度。每次观测收集三次不同时间的帧，首轮不确定时复拍一次。
- I 和 B 使用独占租约与一次性许可。许可绑定 job、槽、epoch 和帧序列。发送臂退出且零件获支撑后接收臂才能认领，接收臂夹持且退出后释放槽位。检测失败、丢件或未知状态转 HOLD。D 通过轴内可见、支撑和独立几何验证后，由 R3 二次抓取到独立成品位。
- 三件批次在初始化时放入三个相互分离的供料位置。连续任务实际卸空 D。R3 应用期间，空爪 R1 可沿已经预检的路径去下一件的观测准备姿态，两个扫掠范围分别受限并在运行时检查。共享工位和有件交接按顺序执行。

## 输出与复核

| 路径 | 内容 |
| --- | --- |
| `config.json` | 模式、种子、版本、资产与实现哈希、相机内外参和故障条件 |
| `episode-NNN/events.jsonl` | 每件状态、动作、所有权、取图帧号、许可、腕部样本与留件原因 |
| `episode-NNN/rgb/` | 实际固定相机图像，按事件帧号与视角命名 |
| `episode-NNN/workcell.mp4` | 可选的未剪辑物理运行录像，带最近一轮 RGB 证据 |
| `evaluator.json` | 每件独立评价、是否真实装配/卸料、位姿误差、耗时 |
| `summary.json` | 完整分母、分面成功率及 Wilson 95% 区间、覆盖、P50/P95 与模拟节拍 |

全局留件时，后续排定件保留在分母，状态记为 `SKIPPED_HOLD`。姿态误差只统计取得有效位姿的工位。连续批次统计包含卸料、回程和停顿，模拟节拍与机器实际运行耗时分别记录。

PowerShell 定向验证。

```powershell
& $mac scripts/verify_handoff.py
& $mac -m pytest -q (Get-ChildItem tests/test_multi_arm_*.py).FullName
git diff --check
git status --short --branch
```

完整仓库收集式选择 `-k multi_arm` 会先导入其他测试文件，另需安装 `edge-web` 和 `playwright`。MAC-V1 的文件级选择仅需要仿真及测试依赖。

本机 `-k multi_arm` 实测 19 通过，377 未选中。收集既有 Starlette TestClient 时有一条依赖弃用提示。Ruff、变更范围编译、历史完整性校验及新旧文件空白字符检查通过。

## 2026-12-10 开发评价

开发分支 `feat/multi-arm-cell` 基于 PR #4 的合并提交 `f60d62a`。运行环境为 Windows、Python 3.11.15、MuJoCo 3.17.0、OpenCV 4.11.0.86、NumPy 1.26.4。固定 Panda 资产下载并校验了 70 个文件。历史校验覆盖 41 个公开产物、9 份冻结协议和 160 个独立源码。

| 正常视觉工况 | 实际套轴并卸料 | Wilson 95% 区间 | 种子 |
| --- | ---: | --- | --- |
| 正面 | 10/10 | 72.2%–100% | 7610–7619 |
| 反面 | 10/10 | 72.2%–100% | 7620–7629 |
| 合计 | **20/20** | 83.9%–100% | 20 个独立 episode |

六个检测工位各取得 20/20 个有效位置结果。I、B、D 和两处持件检查的判面共 100/100。有效中心误差 P50/P95 为 0.116/0.611 mm，平放包络下的法向误差 P95 为 0.241°。装配后的孔轴径向误差 P95 为 0.260 mm。每件的端到端物理时间含卸料与回程，P50/P95 为 81.71/87.55 s。

单世界连续演示使用种子 42，顺序为正、反、正。239.89 s 模拟时间内完成 3/3，观测节拍为 0.750 件/模拟分钟。中间工件翻转一次，记录两次 R1 与 R3 同时运动，六张交接许可均只消费一次。原始导出与 H.264 播放版均为 960 帧，80 s，整段统一 3 倍播放。

| 验收项 | 开发证据 |
| --- | --- |
| T01、T02 随机正面和反面 | 各 10/10 物理完成，反面经过 R2 翻转和 B 新帧确认 |
| T03 侧立、遮挡 | 3/3 侧立留在 A，单独的孔口遮挡 RGB 回归拒绝 |
| T04 视觉质量不足 | I 黑屏 3/3 留在 I，未发放取件许可 |
| T05 空抓、持件丢失 | 物理空抓测试拒绝抬升，横向短脉冲使工件脱爪后停止且未交接 |
| T06、T09 共享区占用、重复请求 | 租约测试覆盖忙槽、错误接收方、未完整退出与 epoch 变化，运行中的两次并行限于分隔工作区 |
| T07 不合格或过期的交接 | B 黑屏 3/3 留在 B，许可回归覆盖过期、同帧重放和重复消费 |
| T08 工装偏移 | 碰撞轴偏移 6 mm 后，3/3 触发腕部反馈并带件退回，物理成功 0/3 |
| T10 无重置连续任务 | 正、反、正 3/3；D 每件实际卸清 |
| T11 界面与停止 | Windows 原生窗口实际运行，固定 RGB 叠加，启动、暂停、单步、调速、停止、重置经烟测，两个完整视觉 episode 装配后均正常退出 |
| T12 视觉与真值分离 | RGB 黑屏回归禁止调用参考适配器，完整视觉批次按图像取得位姿 |
| T13 无辅助物理夹持 | 三条模型等式仅同步各臂双指；正常批次均进行真实夹持、套轴、释放与卸料评价 |
| T14 键槽/销 | 扩展配方待实现 |

本地运行材料都在 `runs/multi-arm-cell/` 下。

| 目录 | 内容 |
| --- | --- |
| `mac-v1-demo-42/` | 三件连续运行、原始录像、H.264 录像和真实 RGB |
| `mac-v1-eval-front-7610/`、`mac-v1-eval-back-7620/` | 正面、反面各 10 次的独立记录和完整结果 |
| `mac-v1-fault-side/`、`mac-v1-fault-black-i/`、`mac-v1-fault-black-b/`、`mac-v1-fault-spindle/` | 四个故障条件各三次，均保留各自的失败帧或腕部事件 |
| `mac-v1-reference-42/` | 独立机械参考，结果另列 |
| `mac-v1-native-final-42/`、`mac-v1-native-final-43/` | 原生窗口完整闭环各 1/1，两次进程均正常退出 |

轮廓阈值适用于当前几何代理和照明。正常批次属于仿真开发评价，真实零件、外观域偏移、大倾角恢复、长时供料、完整三臂同时带件，以及齿轮和键销扩展仍待验收。一次强制向下施加 24 N、持续约 40 ms 的调试故障出现桌面穿透并触发运动中止，该工况单独记录。当前掉件回归使用横向短脉冲，观察点是脱离夹爪并停止传递。真实设备门禁继续保持 `CLOSED`。

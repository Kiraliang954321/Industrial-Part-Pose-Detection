# MAC-V3 三臂定向装配

[扩展验证与截图](mac-v3-extended.md) · [首版基线](mac-v3-report.md) · [源码](../../../src/yolo_conveyor/multi_arm_cell/v3/) · [V2 基线](mac-v2-run.md)

三个 Panda 共用一个 MuJoCo 世界。四件演示含侧立小齿轮、背面轴承、正面大齿轮、背面小齿轮和一个会遮挡斜视图的未知邻件。四件工作单不包括未知件，原始扫描和独立评分保留该物体。全程仅仿真，实体门禁 **CLOSED**。

## 启动演示

在仓库根目录打开 PowerShell。现有环境使用 Python 3.11、MuJoCo 3.17.0、NumPy 1.26.4、OpenCV 4.11、GLFW，录像另需 imageio-ffmpeg。使用已校验的 `data/robot-assets/panda-a662de6`。新机器的资产准备见 [V2 环境说明](mac-v2-run.md#新机器准备)。无窗口模式同样需要可用的 OpenGL 上下文。

```powershell
$mac = '.\.venv\Scripts\python.exe'
$env:OPENBLAS_NUM_THREADS = '1'
& $mac scripts/run_multi_arm_cell_v3.py --scenario complex --count 4 --parallel --seed 9301 --viewer
```

按 **Space** 开始或暂停。初始视角从左到右为 R3、R2、R1。建议先看右侧 A 区的识别框，再看中下方 R2 推正侧立齿轮，最后看左下方 R3 插入。顶部显示最近一次视觉决策、模拟时钟和当前有效臂数。虚线连接各臂和负责的工位，表示任务范围，安全判断另由连杆轨迹和实时接触完成。蓝色相机图标标出 A、I 顶视位置。下方九格显示工位和交叉区占用。

| 操作 | 按键 |
| --- | --- |
| 单物理步、停止 | 暂停时 N、运行时 X |
| 设置下次种子、重建场景 | 暂停或结束时左右方向键、R |
| 调整显示速度上限 | [ 和 ] |
| 旋转、平移、缩放、复位 | 左拖、右拖、滚轮、0 |
| 退出 | Esc |

`CHECK` 表示实时画面相对上次识别已变化。姿态栏的 tilt 是主轴与竖直线的锐角，面朝向另列。fit 是轮廓拟合质量，未经概率校准。SEATED 为控制器复检确认的落座数，BLOCKED 为受阻数。最终有效件数取独立评分。遇 HOLD 保留现场，禁止从未知状态续动，重建会写入新子目录。

## 单项运行和自动验收

下面命令沿用上面的 PowerShell 变量。一次运行默认写入独立的 `runs/multi-arm-cell-v3/<场景>-<种子>-<UTC时间>/`。指定 `--output` 时须使用新目录。

```powershell
# 无窗口运行并保存关键截图
& $mac scripts/run_multi_arm_cell_v3.py --scenario complex --seed 9301 --parallel --stills
# 单个有斜面支撑的小齿轮
& $mac scripts/run_multi_arm_cell_v3.py --scenario single --recipe gear --face tilt10 --seed 9321 --stills
# 故意把定位销旋转半个齿距，预期 REJECTED，单场返回码为 2
& $mac scripts/run_multi_arm_cell_v3.py --scenario single --recipe gear --fault wrong-phase --seed 9331
# 录制完整过程，6 倍只影响录像采样和播放
& $mac scripts/run_multi_arm_cell_v3.py --scenario complex --seed 9301 --parallel --stills --record --video-speed 6
# 随机方位、绕轴角和位置，四点光学基准确定绝对方向
& $mac scripts/run_multi_arm_cell_v3.py --scenario incline --recipe gear_l --datum --angle-deg 82.8 --seed 8319 --viewer
# 双列三层混叠，取走上层后重新识别
& $mac scripts/run_multi_arm_cell_v3.py --scenario stack --count 6 --seed 8416 --viewer
# 检验从动轮实际转动和传动比
& $mac scripts/run_multi_arm_cell_v3.py --scenario single --recipe gear_l --process mesh --seed 42 --viewer
# D1 的四种工装。只运行所需的一行，力控示例会给出入座信号
& $mac scripts/run_multi_arm_cell_v3.py --scenario single --recipe bearing --process force --seed 42 --viewer
& $mac scripts/run_multi_arm_cell_v3.py --scenario single --recipe bearing --process precision --clearance-um 10 --seed 42 --viewer
& $mac scripts/run_multi_arm_cell_v3.py --scenario single --recipe bearing --process press --seed 42 --viewer
& $mac scripts/run_multi_arm_cell_v3.py --scenario single --recipe bearing --process thread --seed 42 --viewer
# 定向回归及成组验证
& $mac -m pytest -q (Get-ChildItem tests/test_multi_arm_v3_*.py).FullName
& $mac scripts/validate_multi_arm_cell_v3.py --workers 3
```

- `mixed` 使用 V2 混合平放场景。批次支持 1 至 8 件，V3 的完整串并行验证规模为每批 4 件。用 `--serial` 运行同一批次的串行策略。
- `single` 支持 `bearing`、`gear`、`gear_l` 和 `front`、`back`、`side`。齿轮可选 `tilt6`、`tilt10`。可用 `--shaft-offset-mm 7` 注入偏心，或用 `--fault occluded`、`wrong-recipe`、`drop` 等分别注入异常。
- `incline` 在实体托架上生成自由落稳的齿轮。普通模式输入连续 0°～90°，方向由顶视和侧视轮廓估计。标记模式 `--datum` 输入 0°～180°，超过 90° 代表反面倾斜。倾斜轴方位、绕轴角和三维中心随种子变化。额外的固定视角根据正反面四色印记和标定拟合三维位置和完整旋转。标记不可见的反例用 `--scenario single --datum --fault missing-code`。相机原图保存在 `rgb/`。
- `stack` 接受 2～6 件无标记工件。每列最多三件，下层为轴承。检测到邻列移动、层数异常、标识复用会中止。
- `--baseline` 可复现首版 V3 并行策略。默认策略先根据 RGB 观测安排校正顺序，在交接途中完成符合条件的齿相校正，在 B 增拍三帧复核，缩短空腕行程和静置时间。三臂有效重叠要求三臂同时持有三个不同任务的不同零件并执行有效动作。
- 验证脚本冻结计划、源码和资产摘要后执行全部登记场景。workers 控制独立世界的进程数，每个世界只有一个物理步进点。用 `--report-only --output <原验证目录>` 复核同版本记录，源码或计划不符会拒绝复算。单场只在计划件均通过独立评分时返回 0，成组验证另检查各异常的预期处置。
- `config.json` 记录相机、参数、版本和哈希。`events.jsonl`、`rgb/`、`activity.csv` 保留动作、图像和 20 ms 采样。`evaluator.json`、`summary.json` 记录真值与结果。`timeline.png` 为批次时序。停机保存 `hold_state.npy`。成组验证另有 `plan.json`、`plan.sha256`、`manifest.json`、`validation.json`。

## 标准工装与无标记模式的控制和评价边界

1. **R1 供料。** A 区固定俯视和多个斜视 RGB 配合相机标定、几何配方及轮廓匹配。先确认连续三帧、邻距和可达轨迹，抓取后核对目标移除和邻件身份。齿轮轴线在俯视框附近搜索两个符号及三种倾角。倾斜件由实体斜面接触支撑，经 1.5 模拟秒自由稳定。R1 按视觉轴线调腕，将工件交到 I 台。
2. **R2 校正。** I 区复检后，用闭合指尖在腕力保护下推正，最多两次，每次重新取像。背面件在 C 台换抓、翻转、落台复检。齿相偏离超过 1.5° 时最多两次重新定向。轴承没有绝对偏航角。齿轮只报告一个齿距内的可见相位，侧立时不输出齿相。
3. **R3 装配。** B 区仅放行配方一致、正面、齿相误差不超过 3° 的工件。持件双目在 B 和装配入口复核面向与偏移，变化超过 2.5 mm 停止。D1 为轴承圆轴，D2/D3 用与 18/22 齿周期相同的端面凸台和对置定位销。慢进给自目标上方 9 mm 开始，速度 0.8 mm/s。腕力或销接触触发带件撤退至 Q3。释放撤离后再次视觉复检，再取出分类卸料，工位可复用。
4. **并发。** I、B 各一个槽，交接许可绑定任务、轨迹身份、配方、时效与帧号。R3 消费 B 许可后，R2 可提前复检。R2 直送时 R1 可先在 A 抓下一件。后续进入 I、B 前仍需空槽和交叉区所有权。前序未退出时在安全位置保持夹持监控，限时 4 秒。R2 正面分度时保留 X12 到 C 复检。R3 撤离后在局部让开相机，卸货后就近待机。仍检查扫掠体、14 mm 规划余量和每步接触。
5. **独立评分。** 仅初始化写零件自由关节。控制使用相机、标定、公开几何、机器人编码器和接触反馈。评分单独读取稳定后真值、夹持身份、支撑、静止、释放、轴线、径向间隙、插深及销搭接。有效完成还要求配方与目标一致、B 交接正确、释放和复检均配合、分类卸料成功且无重复计件。

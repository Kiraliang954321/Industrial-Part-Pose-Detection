# 虚拟三机械臂柔性流水线：详细实施指南
日期：2026-12-10｜任务代号 MAC-V1（Multi-Arm Cell）｜新独立仿真路线
本指南定义需求、工程实现和验收。尚未运行或冻结；数字为启动参数或开发目标，而非实验结论。

## 1. 要做的东西
一个可启动的 3D 物理仿真工位，三个真实模拟动力学的机械臂在同一世界内连续协作：
- R1 上料臂：从散放取货区定位并抓取零件，放至固定识别工位，撤离。
- 固定视觉识别工位 I：独立相机观测零件，输出类别、面向、轴向/角度（可观测时）、置信度和证据；不是根据模型名称直接发标签。
- R2 姿态纠正臂：读取识别结果，重新抓取、调整、复检，交给 R3；错误和未知件不能进入装配。
- R3 应用臂：接收合格零件并完成有实际几何约束的使用动作。首版选择轴承套轴/锥齿轮套轴的有间隙预定位（沿用历史 A1–A5）；不是简单搬运到另一个托盘。可先只做一种带可辨识正反面的法兰轴承，再扩展锥齿轮和键槽/销配合。压装、拧紧、传动啮合与装配后功能不在 V1；真实门禁不变。

![布局示意](workcell-layout.svg)

### 必做与非目标
必做：三臂可见、独立关节控制、同一物理世界、碰撞/重力/摩擦、随机上料、固定相机识别、R2 纠正、可验证 R2→R3 交接、R3 物理预定位、异常拒绝、日志、可重复运行。
非目标：复制实体小臂、接入 Arduino、泰山派部署、微服务、ROS2、强化学习、精确工业数字孪生、完整产线 PLC、逼真材质或直接空中交接。UI 不得替代功能测试。

## 2. 技术决策与可复用成果
使用本仓库已经验证的 MuJoCo 3.17.0、Python 3.11、NumPy 1.26.4、OpenCV 4.11.0.86；先采用 MuJoCo 原生 viewer / headless renderer，浏览器三维 Three.js 为可选增强。此前对话中的 PyBullet 是调研建议；现有 MuJoCo 实现能显著降低重复开发。只有现有资产无法使用且记录证据时才评估替代引擎。
- 读 AGENTS.md、docs/handoff/README.md，执行 python scripts/verify_handoff.py，保留旧协议/源码。src/yolo_conveyor/keyed_cell/{scene,control,guard,inspection,runtime}.py 是最近预插入保护参考；pose_cell/ 与 active_pose/ 是大倾角/翻转/复检参考；simulation/、annular/、held/ 是 Panda 场景/抓取/多视角参考。检查实际函数而非假设接口。
- scripts/prepare_panda_assets.py 下载已固定的 Panda 资产，约 34 MB；先核对 data/robot-assets/ 是否已有，必要时另存到不存在的目录，记录许可、源提交及 SHA256。历史源码、协议不能修改；通过 import 复用纯算法，或在新模块提取适配代码并标明来源。
- 在项目 Python 环境用 pip install -e ".[simulation,test]"（先核对现有环境、不要覆盖同伴环境）；GPU 只用于必要模型训练，基础物理应支持 CPU。权重缺失就按 runtime-environment.json 核对，先完成独立真值参考，不以其替代视觉。
- 官方入口：https://mujoco.readthedocs.io/en/stable/ 、https://github.com/google-deepmind/mujoco_menagerie （仅作开发参考；版本以本项目 pin 与资产来源为准）。

## 3. 工位与场景
全局右手系 W，X 沿产线从左到右，Y 指向工位后方，Z 向上；内部 SI（m, rad, s），四元数明确 wxyz（MuJoCo）并归一化。每个机器人有 base_i、TCP_i；相机外参 T_W_C，零件 T_W_P，目标 T_W_fixture。界面可显示 mm/deg。禁止混用实体 PWM。
建议三台 Panda 七轴 + 双指平行夹爪，所有机器人位于一个 MJCF 场景、同一 mjModel/mjData；每个机器人和夹具/相机以唯一前缀命名，避免 mesh/joint/site/actuator 名冲突。可用复制并重命名或经验证的 MJCF 组合；显式建立每臂关节、执行器、夹爪、TCP 的索引映射，不假设固定 qpos 切片。桌面 z=0.80m，机器人基座安装面 z=0.80m；下表以工作台平面为 XY 参考。

| 物体 | 初始 XY (m) | 备注 |
| --- | --- | --- |
| R1 base | (-0.66,-0.40) | 上料 / I |
| R2 base | (0,-0.40) | I / 纠正 / B |
| R3 base | (0.66,-0.40) | B / 装配 |
| A 取货 | (-0.99,0.07) | 单件随机平放区域，初始半宽 0.10 |
| I 识别缓冲位 | (-0.33,0.05) | R1/R2 共享，固定相机观察 |
| C 纠正支撑 | (0,0.11) | R2 独占，支持稳定重抓 |
| B 交接缓冲位 | (0.33,0.05) | R2/R3 共享，复拍 |
| D 应用工装 | (0.99,0.07) | R3 独占，带实体轴/键 |
| Q 隔离/失败位 | 由可达性扫描确定 | 不允许失败件进入 D |

建议桌面约 2.6×1.4 m；上述坐标不是已验证的碰撞/可达布局。先采样所有关键点的 IK、接近/撤离姿态、夹持物扫掠和邻臂停泊姿态，再调整布局。R1/R3 均需验证共享位与本地位，R2 验证两共享位与翻转空间。若某些位置不可达，优先调整基座和工装而非放宽限位。安全高度由最高障碍、负载外形和 IK 确定，不能复用实体 61mm。场景相机有 overview（只展示）及 A、I、B、D 固定 RGB；I 可加第二斜视角解决遮挡或正反不可辨；B/D 复检相机不由机械臂移动。统一记录分辨率、内外参、坐标轴、时间戳和标定版本。固定相机的取图允许调整初始位置，但试验中冻结。

### 零件与物理
- 首版使用历史法兰轴承或其公开注明的几何代理、实际法兰朝向可识别；配方指定面、外径、厚度、孔径、目标轴及允许误差。几何代理不能冒充真实 CAD。锥齿轮第二种配方；无键的轴对称件不要求不可观测的绕轴角。
- 真实碰撞几何、质量、惯量、摩擦、夹爪行程、接触参数。可采用经验证的凸分解/环形分段碰撞几何，不能用实心圆柱堵死轴承孔。记录视觉 mesh 与 collision mesh 差别。不得用每帧改物体 qpos 的方法假装夹持或装配。
- 默认物理夹持：双指接触、摩擦、夹紧力与物体受力、重力。若开发参考采用 weld/attach 约束，必须明确标记 assisted_grasp=true，仅在接触/相对位姿验证后建立并在释放时解除；不能计入最终无辅助物理验收。可使用显式工装支持，但不得隐藏无物理依据的绑定。
- 单一固定仿真步长（例如 0.002s，实际需稳定性测试），控制循环如 50–100Hz，感知/渲染如 10–30Hz；日志记录 sim_time 与 wall_time，暂停冻结仿真时钟，禁止超时误判。初期稳定优先，实时 FPS 不作为物理真实性依据。

## 4. 工程结构（建议）
```text
src/yolo_conveyor/multi_arm_cell/
  config.py          # 场景、配方、阈值、版本
  scene.py           # 三臂 MJCF、工装、物理对象、索引
  robot.py           # 各臂关节/夹爪控制、实际反馈
  motion.py          # IK、轨迹、完整碰撞及扫掠检查
  perception.py      # RGB → detection/pose；可选现有模型适配
  calibration.py     # 内外参、像素射线与工作平面
  ownership.py       # job/part/cell 独占、交接令牌
  coordinator.py     # 确定性调度与共享区互斥
  feeder.py          # R1
  orienter.py        # R2
  assembler.py       # R3
  verification.py    # 接触、视觉、装配独立判据
  recording.py       # JSONL / metrics / 视频
  cli.py             # 可重复 headless / viewer
scripts/run_multi_arm_cell.py
tests/test_multi_arm_*.py
docs/handoff/robot-workcells/  # 本指南及后续结果
runs/multi-arm-cell/<run_id>/ # 每次独立归档
```
Python 进程内模块即可；一条仿真线程唯一写 mjData，控制器输出命令，由主循环统一提交 step。视觉异步只读取有版本的帧/快照，避免线程竞争。禁止每个机器人建立独立仿真世界再拼画面。每个机器人不同任务可并行，但由协调器统一预约共享区和检查轨迹。

## 5. 感知契约
固定摄像头在 R1 放件撤离、零件静止后出具 I 检测。用 YOLO/现有姿态模块或经过验证的传统 CV（例如非对称法兰轮廓与椭圆）实现。检测结果仅从 RGB、已知相机参数、公开零件配方及合法状态获得。视觉模式不得访问物体 body id → qpos、分割真值、深度真值或模拟标签作为预测。物体 GT 只供独立 evaluator 和显式 reference 模式。对同一零件使用 3 帧以上稳定证据（初始建议），检查时间新鲜度、遮挡、方向一致性及配方。UNCERTAIN 保留，不强猜。
```json
{
  "job_id": "job-001",
  "part_token": "p-001",
  "frame_ids": [123, 124, 125],
  "capture_sim_time_s": 10.24,
  "zone": "I",
  "class_id": "flanged_bearing",
  "pose_world": {"xyz_m": [-0.33, 0.05, 0.81], "quat_wxyz": [1,0,0,0]},
  "orientation": "BACK",
  "observable": ["face", "axis"],
  "confidence": 0.92,
  "decision": "CORRECT",
  "calibration_version": "v1-dev",
  "recipe_version": "bearing-v1-dev"
}
```
示例值不是阈值。不可观测的四元数分量用 null/明确 mask，不以示例强制满 6D；BACK/FRONT 由配方定义。检测类别冲突时禁止调用错误抓取/装配配方。R1 在 A 只需粗定位；I 负责正式质量门控，B 负责纠正结果确认，D 负责最终装配结果确认。固定工装不是已知零件实际位姿的代替品。

## 6. R1 上料
A_SCANNING → A_TARGET_LOCKED → PRE_GRASP → GRASP → LIFT_VERIFY → I_RESERVE → TRANSFER → PLACE_I → RETREAT → I_READY。
- 选择未处理、可达、与邻件隔离的目标；没有可夹目标则等待/停机，不随机盲抓。碰撞与轨迹预检通过才运动。
- 使用关节空间/笛卡尔受限 IK 与安全航点，控制实际关节，检查到位误差、超时及接触。抬升后通过双指接触及持件证据确认；失败限次重试（默认2次）。
- I 先预约空槽且 R2 不在共享区；释放后用实际静止/支撑接触和新 RGB 确认零件位于 I，R1 撤离共享区才提交 READY。
- 不能在 I 被占用时重复投料。第一版可要求 A 每次只出现一个零件，后续同场景加入多个非堆叠件。

## 7. R2 纠正与交接
WAIT_I → INSPECT → CLAIM_I → PICK_I → VERIFY_GRASP → PLAN_CORRECTION → CORRECT → RECHECK → RESERVE_B → PLACE_B → RETREAT → B_READY。
- FRONT 已符合配方：不翻面，仍要抓取和 B 复拍。BACK：根据抓取时零件相对 TCP 的位姿计算目标 TCP（T_W_TCP_target = T_W_P_target × inverse(T_TCP_P)）。优先实际持件翻转，须检查夹爪运动轴、IK、物体夹持和完整轨迹；如果不可行使用 C 支撑位重抓。SIDE/UNKNOWN：可选择主动观察/中间稳定姿态（借鉴 A3/A4），不能直接放行。
- C 支撑应由实物几何或设计好的 V 形/槽形托架实现，重抓前先放稳/退开/复拍；不得在空中瞬移零件。两次纠正失败后隔离或 HOLD。
- 纠正后必须得到新图的实际面/轴确认。R2 将零件放入 B（共享缓冲夹具）并撤离；B 的新图重新绑定 job、part_token、recipe，只有正确姿态和空闲可达时生成短时交接许可。
- V1 以**缓冲夹具交接**实现“R2 交给 R3”，没有手对手同时抓取。后续可增加直接交接模式：双臂联合规划、接触确认、接收臂夹紧且持件稳定后交出臂才释放；禁止两臂独立抢占同一零件和硬约束拉扯。

## 8. R3 实际使用（有间隙预装配）
WAIT_B → VALIDATE_PERMIT → CLAIM_B → PICK_B → VERIFY_HELD → PLAN_ALIGN → ALIGN → INSERT_GUARDED → VERIFY_ASSEMBLY → RELEASE → RETREAT → COMPLETE。
- 消费 B 的一次性许可，检查新鲜帧、配方、姿态、槽位和 ownership；接手后重新检查夹持及相对位姿，滑移或过期使许可失效。不得重复消费。
- D 工装包含真实碰撞轴、底座；带键/销配方可在基础套轴通过后扩展。沿工装轴对齐孔口，先预定位再分段下降。使用历史 A5 的接触反馈保护思路；实际插入深度、径向误差、轴向夹角及允许接触力/力矩必须由独立测试标定并写入配方。不得盲用历史 4.2mm 上限。
- 遇受阻、过力、错位立即停止下降，保持夹持并沿已验证路径撤退；不得增加力或跳过碰撞强行插入。若带件退回不可行则 HOLD，记录实际状态。
- 最终 PASS 同时需要视觉证据、实际工装几何配合判据（独立 evaluator）、释放后稳定和无危险接触。运行时使用视觉/合法力反馈判定；evaluator 的 GT 不得回流到控制器。记录独立 physical_success，防止 UI 自报 PASS。
- 不允许把 D 中仅接近轴顶、物体穿模、未释放、瞬移位置作为装配成功。装配工装占用后由场景明确的卸料步骤/工装索引推进；V1 可每个 episode 完成后显式重置，连续批处理版须实际清出 D，不能删除仍在使用中的物体。

## 9. 调度、缓冲、令牌和并发
![交接状态](handoff-flow.svg)

每件零件由协调器分配逻辑 token；它是产线 job 身份，不是视觉跟踪能力证明。初期 A/I/B/D 单槽容量1。每个共享区有唯一 holder 和 lease epoch；I 仅 R1/R2，B 仅 R2/R3。取/放/撤离过程都占用区域，不能仅因夹爪已放开就释放区域；直到全部连杆和持件扫掠退出共享区域才释放。初期全局串行运行先保证正确性，然后允许 R1 上料下一件、R2 纠正前一件、R3 装配更早一件在互不冲突的空间并发。邻臂停泊位也要校验。
- 所有物体唯一所有权：A/ R1 / I / R2 / B / R3 / D / Q / UNKNOWN；转移须由接收证据与释放证据共同完成，过渡状态单独表示，不把双指接触直接当拥有。禁止同一 job 重复计数。
- 预约规则：先确认下游容量再出发；阻塞时退到安全等待位，不占有上游共享锁等待下游；需要多个区时按全局顺序申请，失败释放本轮预约。禁止死锁、饥饿、双重所有权。对超时 lease 不自动发给下一臂，必须确认上一臂已退出；未知则停机。
- I EMPTY → RESERVED_R1 → PLACING → READY_INSPECTION → RESERVED_R2 → PICKING → EMPTY（R2 已退出）；B 同理。传递事件携带 job_id、slot、epoch、frame_id、timestamp、permit_id，重放/旧 epoch 拒绝。
- 故障等级：可恢复（低置信度且机械臂已安全停稳、有限复拍）；件级隔离（纠正失败或装配受阻）；全局 HOLD/ESTOP（臂间碰撞风险、状态未知、控制超限）。停止所有运动命令；对夹持中的件保持受控，若必要安全放置需独立规划；恢复必须明确确认所有权和状态。Reset 只有在非运行状态并清场后执行。

```mermaid
sequenceDiagram
 participant F as R1 上料
 participant I as I 固定识别
 participant O as R2 纠正
 participant B as B 缓冲/复检
 participant U as R3 应用
 F->>I: 预约、放件、撤离
 I->>O: READY + 新帧检测
 O->>I: 独占取件、退出
 O->>O: 翻面/重抓、确认
 O->>B: 预约、放件、撤离
 B->>U: 合格证据 + 一次性许可
 U->>B: 独占取件、退出
 U->>U: 对孔/受保护预插入
 U->>U: 释放、撤离、独立验收
```

## 10. 交互、可视化与可复现入口
先交付原生 3D viewer，后再做 Web（可选）。界面至少有三臂和工装完整场景、轨迹/目标 TCP 可选显示、固定相机真实渲染画面及 bbox/方向、每臂状态、槽位占用、当前 job、成功/失败计数、暂停/单步/停止/重置、速度倍率与种子。暂停保持可控状态；速度倍率改变显示/仿真推进而不是跳过物理 step。不得使用静态图片、CSS 动画或事先录好视频冒充交互仿真。可选 Web 使用 FastAPI/WebSocket + Three.js 映射实际 MuJoCo body transform，不以浏览器另算物理；headless 不依赖 Web。
建议最终 CLI（需真正实现并在 README 校对）：
```powershell
python scripts/run_multi_arm_cell.py --mode reference --seed 42 --episodes 3 --headless --output runs/multi-arm-cell/ref-42
python scripts/run_multi_arm_cell.py --mode vision --seed 42 --episodes 3 --viewer --output runs/multi-arm-cell/vision-42
python -m pytest -q tests/test_multi_arm_*.py
```
Windows PowerShell 若 pytest 通配符未展开，改用 python -m pytest -q -k multi_arm。输出路径默认拒绝覆盖。viewer/renderer 不可用时保留 headless 物理并报告图形阻塞；最终视觉模式需要真实 RGB 渲染成功。
每次输出 config.json、events.jsonl、summary.json、独立 evaluator.json、版本/资产哈希、可选视频与失败帧；记录 seed、仿真时间、wall time、阶段耗时、q/目标、接触、pose/置信度、job/token、动作前后帧 ID、slot epoch、失败原因、assisted_grasp、evaluation_mode。区分 reference / vision / offline mock / physical，禁止混合计算成功率。

## 11. 实施顺序（每项交付可运行代码）
| 阶段 | 任务 | 门槛 |
| --- | --- | --- |
| V0 | 复现已有 MuJoCo/Panda 资产，检查环境和冻结证据 | viewer/headless step，资产许可/哈希，独立运行入口 |
| V1 | 同一世界三臂、桌面、A/I/C/B/D、工件与相机 | 三臂各自 IK/关节控制，所有关键位与进退路径可达，零碰撞布局 |
| V2 | 单件串行物理抓取与缓冲交接 | R1→I→R2→B→R3，接触/释放/所有权有效，无瞬移 |
| V3 | R2 正反面纠正，R3 有间隙套轴应用 | 随机正/反面；无辅助夹持，实际配合与受阻撤回 |
| V4 | 真实虚拟 RGB 感知接入并复拍 | A 定位、I 判面、B/D 复检，无 GT 泄漏 |
| V5 | 多件连续任务、共享区互斥、有限恢复 | 至少 3 件不中途重置；先串行后安全流水并发 |
| V6 | 可操作 viewer、可复现实验及交接报告 | 一键启动、录像、完整分母与失败日志 |
不要等 Web 美化或扩展零件后再跑首个完整 demo。V2 可用 reference 先独立排除视觉误差；V4 后再宣称视觉闭环。每一阶段至少一个 smoke test 和失败测试。V0/V1 布局不通过就调整场景，不继续堆逻辑。

## 12. 验收矩阵与证据要求
| ID | 场景 | 预期 |
| --- | --- | --- |
| T01 | 正面轴承随机 XY | R1上料、R2跳过翻面、R3真实套轴成功 |
| T02 | 反面轴承随机 XY | R2实际翻面，B新帧合格，R3使用 |
| T03 | 侧立/倾斜或遮挡 | 在声明包络内纠正，否则保守 HOLD，不盲抓 |
| T04 | 两类外观相似或低置信度 | 不选错误配方，隔离/复检 |
| T05 | 夹爪闭合但空抓或中途掉件 | 无成功交接，安全停/重试 |
| T06 | I 或 B 被占、重复事件 | 上游等待；不重复放/抓；许可单次消费 |
| T07 | B 新帧错误、过期或转运滑移 | R3拒绝使用 |
| T08 | 工装偏移/故意阻挡 | 停止下压、带件退回或 HOLD，绝不记 PASS |
| T09 | 邻臂同时请求同一共享区 | 只授权一臂；完整扫掠退出才释放 |
| T10 | 连续三件、含正反面 | 不重置世界完成批次；无重复/漏件，D 实际卸空 |
| T11 | 停止/暂停/重启或旧许可重放 | 无意外动作，恢复需明确确认 |
| T12 | 仿真真值/视觉隔离 | 禁用 GT adapter 仍可视觉运行，错误帧不能被 GT 补齐 |
| T13 | 无辅助夹持与物理接触 | 无 weld/teleport 的成功率单列；校验意外臂间接触、穿透 |
| T14 | 键槽/销错位（扩展） | 正确匹配通过，错误配合受阻安全撤回 |

开发门槛（建议、未冻结）：至少 20 个独立随机正常视觉 episode（正/反各10），>=18/20 完整物理成功；故障矩阵每类至少3次，wrong_accept、危险臂间接触、重复消耗均为0（仅指观察样本）；单独报告纠正成功、视觉覆盖率、条件角度误差、各阶段 P50/P95、episode 吞吐、掉件数和安全拒绝。不要只报告已接受任务的成功率。先确定工件配方、容差、seed 分组及测试矩阵，开发数据与冻结 holdout 分离；正式结果报告 x/n、Wilson 95% CI、失败逐例归因，不能调完测试后把该测试当最终无偏评价。单件串行测试不代表连续产线吞吐；V5 记录完整回程、阻塞、卸料和节拍。
最终交付至少包含：代码、安装与启动文档、测试命令和结果、完整日志、连续不剪辑演示录像、图示与配方、已知限制。冻结历史校验继续通过。所有真实硬件与真实生产安全结论仍不在本次范围。

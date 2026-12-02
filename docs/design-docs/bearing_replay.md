# 轴承视频回放工位（纯软件）

**入口已统一：生成合成视频 → 实际解码 → 图像判面 → mock 翻面 → 退让后新帧复检 → 离线证据页。**
没有实物录像、真实机械臂输出、串口、训练、联网服务或 UI 服务器。仅演示轴承正反面，不测平面角，也不扩展 PCB / 齿轮。实体门禁保持 CLOSED。

本实现依据[已批准的可行性探针](printed_arm_feasibility_probe.md)的轴承绘图器、冻结 YOLO embedding 参考检索方法和三帧判据；不修改探针、[机械臂原指南](printed_arm_demo_v1.md)或既有冻结模块。这些是预设设计案例，不是独立实拍评价或工业成功率。

## 1. 从仓库根目录运行

使用已有 `.venv` 与根目录已有 `yolo26n-obb.pt`，不需要安装、下载或训练。已有环境需含 OpenCV（FFV1 编解码）、NumPy、PyTorch、Ultralytics；测试另需 pytest。缺依赖、缺权重或权重哈希不符会停止，不尝试下载替代品。

```powershell
.\.venv\Scripts\python.exe scripts/run_bearing_replay.py --out runs/bearing-replay/demo-001
Start-Process runs/bearing-replay/demo-001/index.html
```

`--out` **必须是尚不存在的新目录**，连已存在的空目录也拒绝，不提供覆盖选项。可自行换 `demo-002`，或用时间戳：

```powershell
$out = 'runs/bearing-replay/demo-' + (Get-Date -Format 'yyyyMMdd-HHmmss-ffff')
.\.venv\Scripts\python.exe scripts/run_bearing_replay.py --out $out
Start-Process "$out/index.html"
```

只跑一例，便于逐项核查（输出同样不能已存在）：

```powershell
.\.venv\Scripts\python.exe scripts/run_bearing_replay.py --case stale --out runs/bearing-replay/stale-001
```

`--case` 支持 `front | flip | stuck | stale | timeout | all`，默认 `all`。默认 CPU，已有 CUDA 环境可加 `--device 0`。退出码 `0` 表示本次预设分支与完整独立预期一致，`2` 表示运行/输出路径错误，`3` 表示分支原因或证据不符（即使 PASS/HOLD 和请求数相同）；这不代表真实设备验收通过。失败目录会保留，不自动删除或覆盖。

### 输出看哪里

| 文件 | 内容 |
| --- | --- |
| `index.html` | 可直接双击、从 `file://` 离线打开的中文播放器；选择任一已生成场景，开始/暂停/下一步/重播，逐阶段呈现解码帧、请求、ACK、完成回执或超时、复检/拒绝样本、最终决定；完整报告默认折叠 |
| `report.json` | schema v2：job/event/command ID、状态顺序、逐帧身份/时间/解码索引/YOLO/哈希、最终视图、请求及模拟提交数、完成/未知状态、逐项独立预期检查与失败项 |
| `fixtures.json` | **独立**的场景生成/预期/故障清单、固定种子、标准采集身份与注入后的包身份；不输入识别与决策 |
| `fixtures/*.avi` | 无损 FFV1 合成视频，每段 256×256、10 fps、3 帧。文件使用中性的数字名；AVI 可用支持 FFV1 的本地播放器打开 |
| `evidence/*.png` | 从视频实际解码得到的原始 BGR 像素，无人工标记；HTML 注释单独显示，不污染推理图像 |

### 如何播放（不启动服务器）

1. 双击同一输出目录的 `index.html`，或运行上面的 `Start-Process`；地址可直接是 `file:///.../index.html`。
2. 页顶“选择场景”选任一已生成案例，再点“开始”。首屏只显示播放器，不展开静态日志。选择本身不自动开播；播放不发送动作、不重新推理。
3. “暂停”停在当前阶段，“继续”接着播放；“下一步”暂停并推进一个阶段；“重播”从当前案例第一帧开始。更换场景会停止原播放并等待手动开始。看完一例后仍可选择其他例，不用重新运行 CLI。
4. 每阶段默认展示 **1 秒**；进度条和“播放 N.N 秒 / 阶段 i/n”显示阶段到达。该秒数只是演示节奏，**不是原始执行、采集或推理耗时**。帧另列实际记录的源采集秒数、源编号与视频媒体秒数；回执列完成/退让水印秒数；超时列虚拟截止秒数。ACK 没有独立到达时间，页面不会捏造一个。
5. 三帧初检逐张播放；动作阶段只显示请求/回执文字，**没有伪造的机械臂图像，也不保留初检图冒充动作后图**。stale 的三张原始正面 PNG 仍展示，但每张都标注“被拒绝复检样本 / 不是有效动作后视图”，保留旧源时间，不获得最终视图资格。timeout 仅展示请求、ACK 和超时，不出现复检图或确认翻面。
6. 最后一阶段的 PASS/HOLD、原因、最终视图和动作完成状态与 `report.json` 一致；需要核查时展开下方“阶段目录”或“完整报告 / 逐帧证据”。

播放器使用本页内嵌的原生 JavaScript 和报告派生阶段，不依赖外部框架、浏览器视频编码器、CDN 或网络请求，**不从 file URL fetch JSON**；CSP 禁止网络连接。浏览器需允许本地内联脚本。PNG 与报告链接均为相对路径，复制时携带整个输出目录（含 `evidence/`）。禁用脚本仍可展开静态报告或直接打开 PNG/JSON，但不能使用播放控件。不需要安装或启动服务。若终端中文乱码，可先设置 `$env:PYTHONIOENCODING='utf-8'`；落盘文件始终 UTF-8。

## 2. 五个分支及核查口径

| case | 初检像素 | mock 完成/下一段 | 预期结果 | 请求动作 |
| --- | --- | --- | --- | --- |
| `front` | 三帧正面 | 不动作，不取下一段 | PASS / `front_verified` | 0 |
| `flip` | 三帧反面 | 匹配的完成且停放回执；三帧新正面 | PASS / `fresh_front_after_flip` | 1 |
| `stuck` | 三帧反面 | 同样返回完成，但新图仍为反面 | HOLD / `back_after_flip` | 1 |
| `stale` | 三帧反面 | 同样完成；收到正面像素，却携带旧逻辑源编号/时间 | HOLD / `stale_source_frame` | 1 |
| `timeout` | 三帧反面 | 只知命令已送出，未取得完成/退让证据 | 锁定 HOLD / `motion_timeout`；不重发、不复检 | 1 |

### 请求、模拟提交与完成不能混为一谈

schema v2 的 `result.action_count` / `commands` 是**请求动作数**；`simulation.submission_count` 是 mock 收到的去重后**模拟提交数**，不是已执行运动数。旧 mock 内部属性 `execution_count` 在调用开始、超时之前就递增；报告不再沿用这个易误解的字段名，也不修改核心适配器。

- `front`：0 请求 / 0 模拟提交，`completion_status=NOT_REQUESTED`。
- `flip/stuck/stale`：1 请求 / 1 模拟提交，`completed_parked_count=1`、`completion_status=COMPLETED_PARKED`，仅指有匹配的**模拟**完成/停放/退让回执；不证明视觉上已翻成正面。stuck 仍以新鲜反面图留件。
- `timeout`：**1 请求 / 1 模拟提交 / 0 已确认完成**，`completed_parked_count=0`、`unknown_count=1`、`completion_status=UNKNOWN`。ACK 只表示已接收；真实超时也只能说完成/物理结果未知，不能称“确认执行”或“已翻面”。没有完成回执、没有复检图、`final_view=null`，锁定且不自动重发。

CLI 每行同时打印 `requests`、`simulated_submissions`、`completion` 及中文说明；播放器最终阶段同样区分三者。报告格式变更仅用于新输出，不更新历史 runs。

独立 oracle 只在工位运行结束后评分，`all_expected` 要求每例 `expectation_checks` **全部**满足：精确分支原因、PASS/HOLD、锁存/未知动作锁定、请求数与模拟提交数、ACK 身份、完成且停放/水印或未知且无完成回执、窗口数量/新鲜度/可用性/面别、逐帧源/视频/像素哈希与解码身份、最终视图的阶段/面别/源帧和状态链。`expectation_failures` 给出不符项。旧包正面像素不能满足新鲜复检，stuck/timeout 即使都为 HOLD/1 请求，互换原因仍必须 `all_expected=false`、CLI 退出 `3`。

每个 job 最多一次翻面。所有终态对该 job 锁存；再次调用同一工位 `run(job_id, ...)` 返回原结果，不采集、不重发。`motion_locked=true` 另表示动作结局未知或回执不可信，不能自动恢复。stuck 的 `COMPLETED` **不会覆盖**反面视觉结果。stale 与 timeout 明确分开：前者收到但拒绝旧包，后者根本没有资格采动作后图。

`final_view` 是视图证据，不是机械臂状态：初检正面直接通过时指向 `inspect`；翻面后仅在三帧新鲜且判面一致时指向 `recheck`（stuck 为 back）；旧包、缺帧、回执异常和 timeout 为 `null`。HTML 不把初检截图冒充“动作后”，也不把旧的正面包标成合格 after。

### 真实像素推理，而非按场景给答案

- `render.py` 保留探针的同心台阶、中心孔、两面明暗结构、旋转与噪声。参考种子 50–55、渲染角 −40/0/40°；视频种子 10000–10002 和 10006–10008。参考与用例使用不同种子，但共享绘图器，因此不能视为独立泛化证据。
- `fixtures.py` **先将视频写盘**；`DiskReplaySource.acquire()` 使用 OpenCV `VideoCapture` 解码，`station.py` 只把解码 BGR 数组交给 `FrozenBearingReader.observe(images)`。五例所用视频像素经过实际 YOLO embedding 推理。FFV1 无损，测试核对解码像素哈希与生成像素一致。
- 仅加载根目录权重，SHA256 固定为 `6f51c78197aacda4a33be77294065a9001675fb893f56227a179731b53dbd2b0`。网络 `eval`、参数冻结、`imgsz=256`；不用原生航拍 OBB 类别头冒充轴承检测器。
- 使用探针的六张**轴承**参考（不加载其 PCB 参考），余弦相似度按面取最高值；最高值至少 0.70，领先另一面至少 0.003。独立 RGB 轮廓要求单件、中心偏差 ≤8 px、近圆、有同心孔。三帧必须面别一致、中心稳定。渲染参考角仅用于生成图，不是轴承测角输出。
- `station.py` 不导入场景、预期、故障或 mock 模块。`observe()` 无文件名/元数据参数。标签、预期与 mock 状态不进入识别，独立预期只在完成后加入报告。判据只为此合成设计演示，实拍需另行标定和评价。

### 视频段选择与新鲜度

初检源编号为 0/1/2，采集时间为 0/.1/.2 s；模拟翻面、放回并退让到 .5 s，产生源水印 frame=5、time=.5。**只有 mock 实际执行了当前翻面并走到退让，才开放下一视频段**；timeout 不开放。新段标准编号 6/7/8、时间 .6/.7/.8 s。视频段可预先生成，但工位不能无条件读取“答案段”。stuck 的模拟放回段仍为反面。

每段 AVI 内部解码索引都从 0 开始，媒体时间也重新从 0 开始；这些不是跨段采集编号。两段的源身份与采集时钟在清单里显式声明。采集时间为回放的虚拟单调时间，不是推理返回时间或真实墙钟；mock 超时也按虚拟时间注入，不实际睡眠等待。

复检同时要求：同一 `source_id`、源编号严格大于退让水印、采集时间严格大于水印、三帧内部编号与时间均严格递增。编号与时间任一个旧了都不能通过，不允许源重启后悄悄换身份，也不把旧缓冲包重新编号。

stale 明确给**实际解码的正面图**注入 `[1,2,2]` / `[.1,.2,.2]` 源身份，标准段身份仍在 `fixtures.json`。这只是逻辑包新鲜度故障，不声称这些正面像素此前真实采过，也不声称“静止画面=相机冻结”。硬件冻结却继续伪造递增编号/时间不在此次可检测范围，须采集端健康机制另证。被拒包仍做诊断推理以显示“正面也不能绕过新鲜度门禁”，但从不参与放行。

## 3. 硬件中立适配器边界

权威类型位于 [`contracts.py`](../../src/yolo_conveyor/bearing_replay/contracts.py)，共同工位在 [`station.py`](../../src/yolo_conveyor/bearing_replay/station.py)，仅回放的适配器在 [`simulator.py`](../../src/yolo_conveyor/bearing_replay/simulator.py)。将来接实体设备时复用相同端口，不在视觉分支里加入串口或舵机脉宽：

```python
class ArmAdapter(Protocol):
    def execute(self, command: FlipCommand) -> MotionReceipt: ...

class FrameSource(Protocol):
    def acquire(self, count: int, *, timeout_s: float) -> Sequence[FramePacket]: ...
```

| 类型/要求 | 语义 |
| --- | --- |
| `FlipCommand` | `job_id`、唯一 `command_id`、动作依据 `observed: SourceStamp`、有限 `timeout_s`，动作固定 bearing/flip；无轴承角度 |
| `MotionReceipt` | 同一 job/command；必须 `status="COMPLETED"` 且 `parked=True`，含 `completed_at_s` 和 `retreat: SourceStamp`。`ACK` 只是已接收，不是完成 |
| `SourceStamp` | 采集端会话 `source_id`、源 `frame_number`、源 `captured_at_s`。控制完成时间与该采集时钟必须显式对应，禁止混用独立设备时钟 |
| `FramePacket` | 原始 BGR 与源身份；回放另保留文件哈希、视频内解码索引和媒体时间，不能以解码索引替代跨段源序号 |
| 有限调用 | 同步单调用者即可，不要求异步传输。真实 `execute` 必须在 `command.timeout_s` 内完成所有发送/等待/退让握手或抛 `TimeoutError/OSError`；所有底层 I/O 都需有界，不可无限阻塞。ACK/进度可在适配器内部等待，不能提前当最终结果返回 |
| 完成/退让 | `COMPLETED` 是有限动作、放回和退离观察区域完成，不是仅命令收到或某脚本开始。源水印应由相机与动作协调器在确认退让后、清理动作期缓冲时取得；真实设备不得直接拿主机收到回执的时间伪造采集水印 |
| 水印检查 | 必须属于原采集源；源帧号不小于动作依据，完成时间晚于初检且不晚于水印，水印不超动作期限；只有严格在水印之后的三帧才可复检 |
| 幂等/不重发 | 相同 job/command 重复请求不得再次运动；相同 command 内容冲突、同 job 换 command 再翻应拒绝。timeout 后也不得重发。未知结局、错 ID、非停放回执或缺水印均锁定本事件 |

`MockArm` 实现相同 `execute` 协议，先记录 ACK 再产生最终回执，或注入超时；其去重表连 timeout 也记住。错回执测试让模拟场景真的开放正面新段，然后仅污染回执 ID，证明正确图像不能绕过回执门禁。这里未实现任何实际硬件输出。

本演示去重/锁存限**当前进程内**，无持久化恢复或人工重新布防入口。真实适配器还必须在控制端持久记忆消费的 ID，重启/断连后默认不布防、人工核实未知机构状态；不能新建一个 job 就绕过未查明的运动。接口文档不是实体设备的安全、标定或碰撞验证证据。

## 4. 定向测试

在仓库根目录使用 Windows 上的实际测试文件名（PowerShell 不替 Python 展开通配符）：

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_bearing_replay.py
```

测试加载同一根目录冻结权重，不以预测面别 stub 代替识别，临时目录内生成并解码视频。覆盖：

- 五分支、源视频/解码像素哈希、每窗口三帧实际 YOLO 面别与最终视图；stuck 的成功回执仍须留件。
- 错 job、错 command、ACK-only、未 parked、缺失/错误源/旧水印；正确正面输入不能通过错回执，迟到修正不能解锁。
- 重复源 ID、仅编号过期、仅时间过期、源身份变化、少帧/无帧、初检重复、三帧面别不一致。
- 同 job 重入、同命令重入、冲突 ID、同 job 换命令及 timeout 清除故障后仍不重发；有限超时参数和短期限。
- 空托、多件、偏心、无孔几何；矛盾的场景标签不影响像素结论；确定性视频像素；已有目录不覆盖；五案例真实 CLI 和 PNG/报告哈希一致。
- 独立 oracle 拒绝错误原因、最终面别/阶段、伪新鲜标志、旧源身份/时间、错像素哈希、坏完成/停放回执、虚报提交或完成数；回归特意互换 stuck/timeout 原因，并确认 CLI 退出 `3`。
- 离线页五案例阶段与报告帧一一对应；非图像阶段不残留截图；stale 全部旧包标拒绝，timeout 无复检/完成阶段；原生 JS 控件测试覆盖选择、开始/暂停/继续、逐步、重播与定时播完（若环境已有 Node 则运行，不安装依赖）。

完整烟测用第 1 节五例命令，检查终端五行结果、`report.json` 的 `all_expected`、各事件的 `final_view`，并打开 `index.html` 对照图像。`runs/` 已忽略，产物不改写历史证据。软件回放验证不替代实拍、抓持、碰撞、相机冻结诊断或实体验收。

## 2026-11-05 软件回放验收与知识交接

独立从脚本入口生成五个回放并运行冻结特征识别，共读取 24 张视频帧。正面、翻正分别以 0、1 条指令放行。翻面未生效、旧帧、超时各发一条指令后留件。Edge 从本地文件逐例验证了选场景、播放、暂停、单步、重播和图像加载。本机完整测试 268 项通过，其中回放模块 68 项。现场演示可打开 [本机已验收的播放器](../../runs/bearing-replay/verified-demo-20261105/index.html) 或 [逐件结果](../../runs/bearing-replay/verified-demo-20261105/report.json)。两者均为本地生成物，在新检出目录按第 1 节复现。

Knowledge Harvest 候选材料：固件完成回执只允许开始复检。即使画面为正面，拿到退让前采集的帧也要留件。超时只证明发送过请求，须保留“结果未知”并避免重发。独立检查还覆盖同名文件换像素、源序号递增但采集时间过期、回执工件或命令编号错误。正式知识库条目待 DeepSeek 通过提交通道整理。

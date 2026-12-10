# 桌面机械臂离线工位

实体 Nano 和 V3 台架模拟均已接入[同一 Web 应用](../start_console.cmd)。日常设备操作使用[统一控制台指南](supervised-web.md)和 8787 设备连接页。下文介绍保留的离线视觉工位与部署路径。

在 Windows 双击 [启动离线工位](../start_offline.cmd)。启动程序从当前检出的 V3 草图构建或复用 C++ 模拟器，打开本机 [工位控制台](http://127.0.0.1:8786/)。首次启动需要 PATH 中的 g++ 或 clang++。服务启动时六路输出均已释放。关闭启动窗口或按 Ctrl+C 退出。

在「自动运行」选择「反面纠正」并运行。任务记录能查看初检、抓取、抬升至固定检测位、持件判面、翻转、放置退让和新帧复检。「正面直放」会跳过翻转；「纠正无效」可观察到脉宽已到达，放置后的像素仍为反面，判定 HOLD。「通信超时」注入 GO 回执丢失，结果 UNKNOWN。核对记录后使用「重建模拟会话」释放离线锁，再生成新的任务 ID。原 ID 永久保留结果。

## Windows 命令

在项目根目录运行。命令行演示使用独立的本地任务日志，默认生成新 ID；指定同一 ID 和场景会返回已有结果。

```powershell
.\desktop_arm\start_offline.cmd
$env:PYTHONPATH='src'
$env:OMP_NUM_THREADS='2'
.\.venv\Scripts\python.exe -m yolo_conveyor.arm_station.demo --case normal
.\.venv\Scripts\python.exe desktop_arm/offline/check_env.py --inventory
```

如果默认端口被占用，使用 `desktop_arm\start_offline.cmd --port 8876`。无人值守的本地检查可追加 `--no-open`。Windows 依赖见 [requirements-windows.txt](requirements-windows.txt)。新主机可在 Python 3.11 虚拟环境中通过 `pip install --no-index --find-links <wheelhouse> -r desktop_arm/offline/requirements-windows.txt` 安装已备妥的适配架构 wheel。测试浏览器还需要 Python Playwright 与本地 Edge，或 Playwright Chromium。首次启用 CPU 模型须取得根目录的 `yolo26n-obb.pt`，权重身份由代码核验。

## 控制与视觉

- **机械臂控制**。单独启用模拟轴，首次脉宽取参考值。滑块编辑目标，「应用」开始运动。按住加减键连续微调，松开保持。HALT 停在当前发送值，STOP 清除输出并恢复固件初始窗口。显示值含义依次为 GOAL 最终目标、POS 发送给 Servo 的脉宽请求、真实机械角度未知。三维页按临时几何计算模型角，释放轴显示参考姿态。
- **动作编排**。在机械臂页保存完整六轴草稿，在编排页选预设或当前姿态，逐行修改六个整数、排序、保存、执行、暂停、继续或中止。固件同一时刻只渐变一个轴，每 20 ms 最多改变当前 SPEED 所指定的 1–5 µs。夹爪开度单独记录。
- **视觉检测**。上传静态图或视频（前 24 帧），查看第一帧叠加中心、逐帧类别、方向、分数和原因。默认模型沿用六张轴承参考、环形几何和冻结 embedding，分数为余弦相似度。输入工位要求 256×256、中心附近的单个代理轴承。背面输出翻到正面的目标，绕轴角不可观测。A1 可检查轴承和锥齿轮候选，螺丝 CV 可检查 320×320 固定背景中的有向头尾。两者只提供诊断。在配置页可调整仿真关节脉宽窗口、角度模型、尺寸、固定检测位、平面单应和运行模型。
- **本地状态**。默认状态、任务／动作／请求索引、姿态库和轮换日志在 `runs/arm-station/console/`。同一数据目录只允许一个控制台进程。未知动作锁跨重启保留。模拟会话重建后保留未知记录。Web 服务只监听 loopback。离线工位路由仅操作模拟器；实体模式使用独立授权的串口路由。
- **闭环模型**。离散工件模型在模拟轨迹完成后更新夹持、朝向及放置状态；相机重新渲染像素，判定器只接收图像。每个窗口要求三帧一致、帧源与水印匹配、采集编号和时间递增，虚拟时钟下帧龄至多 1 s。运动回执与视觉判定分别记录。模型的抓取候选位于已知平面，滚转从 −90° 到 +90°；逆解显式限制 XYZ、工具俯仰及滚转。闭环逐轴检查每个插值脉宽的 TCP 高度，下限为取料面减 2 mm 的逆解取整预算。连杆碰撞、夹紧力、滑移和机械反馈均待验证。

可向统一接口输入留存视频，或按归档清单恢复原始采集水印。以下路径替换为已有文件。

```powershell
.\.venv\Scripts\python.exe desktop_arm/offline/inspect_media.py <image.png>
.\.venv\Scripts\python.exe desktop_arm/offline/inspect_media.py <recording.avi> --reader a1_cpu --limit 12
.\.venv\Scripts\python.exe desktop_arm/offline/inspect_media.py <fixtures.json> --archive-case stale --segment 1
```

`CameraInput.publish(SourceStamp, bgr)` 供未来采集线程提交带原始源编号和采集时间的 BGR；`acquire` 使用有界三帧缓冲和超时，保留旧帧水印用于拒绝。当前控制台的文件输入与这条接口均不会打开相机。

## 跨平台 SDK

```python
from yolo_conveyor.arm_station.sdk import Controller

with Controller(timeout=1.5) as arm:  # 默认同源模拟器
    state = arm.status()
    arm.ping()
    arm.move(0, state.ref[0])        # 首次启用只能使用参考值
    arm.move(0, state.ref[0] + 20)   # 内部连续 ARM + GO，每条只发一次
    arm.advance(20)                  # 仅模拟器支持
    print(arm.status().sent_us, arm.status().goal_us)
    arm.halt()
    arm.stop()
```

底层另有 `authorize/go`、`capacity`、`speed`、`calibrate`、`widen` 和 `release`。校准窗口以固件硬边界为上界；全部释放时才能在固件上应用 RANGE。真实串口适配器要求显式端口、机械支撑和断舵机电源确认，连接时核查 V3 READY / INFO / 空闲状态；只供后续有人监督的台架操作。正常关闭本会话持有输出的 SDK 时会单次 STOP 并确认状态。失步、短读、超时或错误 ACK 会废弃连接，禁止重试运动。设备端最后一次 PING 后最多 4 s 才卸力，未知结果必须人工核验。真实串口不能传入自动运动模块。

## 模型与 ARM64 离线部署

默认 Windows 使用本项目 PT。ARM64 的轻量闭环首选 CPU ONNX，只需 NumPy、OpenCV、Pillow 和 ONNX Runtime；模型文件随项目单独交接。A1 的 RKNN 是另一个候选检测模型。以下流程在开发机准备材料后交给板端操作者。

1. 开发机使用 CPU PyTorch、Ultralytics、ONNX 1.17 与 ONNX Runtime 1.22。执行 `python desktop_arm/offline/export_model.py onnx`，导出固定输入 1×3×256×256 的 embedding，校验图结构并比较六张图。默认输出 `runs/arm-station/models/bearing.onnx` 和 `bearing-onnx.json`。已有输出可指定新的 `--out` 目录。本机已备妥的转换依赖位于 `data/fastener-export-deps`，可使用 `$env:PYTHONPATH='src;data/fastener-export-deps'`。
2. 有 A1 独立归档时，运行 `python desktop_arm/offline/check_env.py --stage-a1 <A1归档目录> --portable`，核验已知 SHA256 并导入 `a1.onnx` 与 `a1.rknn`。A1 六类候选检测需要板端匹配的 RKNNLite2 wheel 和驱动。轴承闭环的 RKNN 转换入口为 `python desktop_arm/offline/export_model.py rknn --out <含已核验bearing.onnx和清单的目录>`，需 Linux x86_64 的 RKNN Toolkit2，target=rk3566、FP16、关闭量化。转换后还需要在板端做 embedding、相似度裕量及判面一致性验证。
3. 准备 Python 3.10 或 3.11 的 Linux aarch64 wheelhouse，依赖见 [requirements-arm64.txt](requirements-arm64.txt)。板端需预装同版本的 python3-venv、C++17 编译器及运行库。复制本项目源码、`desktop_arm/offline`、`desktop_arm/firmware/nano_arm_control_v3`、对应模型和清单。保留上述目录在仓库中的相对结构，另存历史及本次 Windows 运行数据。
4. 在板端项目根目录设置 `export WHEELHOUSE=/path/to/arm64-wheels`，执行 `sh desktop_arm/offline/prepare_arm64.sh`。脚本检查架构、从本地 wheelhouse 建项目专用 venv、编译主机模拟器、加载 ONNX 并做像素探针，最后启动本机模拟控制台。板端可直接打开 `http://127.0.0.1:8786/`，或通过已授权的 SSH 本地端口转发查看。A1 NPU 检查从静态参考图开始；USB 摄像头和机械臂均需单独现场联调。

实体接入步骤见[固件与标定指南](commissioning.md)。审查依据、原始输出摘要和文件清单见[离线验收报告](acceptance.md)。

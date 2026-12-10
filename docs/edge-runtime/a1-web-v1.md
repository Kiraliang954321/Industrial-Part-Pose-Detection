# A1 边缘端实时视觉监控 Web V1

泰山派 1M RK3566 上使用已有的 USB 摄像头与 A1 YOLO26n FP16 RKNN 模型。启动 Web 服务后处于待机。操作者在 Windows 浏览器点击「启动检测」，板端才校验模型、初始化 RKNN 并打开摄像头。点击「停止检测」会结束本轮检测并关闭所有客户端的预览。关闭浏览器只会退出预览，其他操作者仍可查看或停止同一轮检测。

## 当前设备的访问方式

服务监听板端的 `127.0.0.1:8765`。在 Windows PowerShell 把 `$board` 设为已核实的 SSH 登录目标。使用已登记的主机公钥文件与专用密钥，执行下列转发命令后打开 [本机监控页](http://127.0.0.1:18765/)。已有隧道时可直接打开页面。DHCP 地址变化时先重新核实板卡身份。

```powershell
$board = 'lckfb@<已核实的板端地址>'
$key = Join-Path $env:USERPROFILE '.ssh\industrial_tspi_ed25519'
$known = Join-Path $env:USERPROFILE '.ssh\industrial_tspi_known_hosts'
$sshOptions = @('-i', $key, '-o', "UserKnownHostsFile=$known", '-o', 'StrictHostKeyChecking=yes', '-o', 'BatchMode=yes')
ssh @sshOptions -o ExitOnForwardFailure=yes -N -T -L 127.0.0.1:18765:127.0.0.1:8765 $board
```

## 安装或恢复服务

前置条件与模型哈希见 [A1 有限帧运行指南](a1-live-v1.md)。保留现有的 `/userdata/industrial/.venv`、模型及 `edge-v1/yolo_conveyor/edge_runtime/` 内的基础模块。新增的服务文件为 `monitor.py`、`device_stats.py`、`web.py` 和 `dashboard.html`。在仓库根目录的 PowerShell 中使用上面的 SSH 参数，拷贝到同一个 Python 包目录。

```powershell
$package = 'src/yolo_conveyor/edge_runtime'
scp @sshOptions "$package/monitor.py" "$package/device_stats.py" "$package/web.py" "$package/dashboard.html" "${board}:/userdata/industrial/edge-v1/yolo_conveyor/edge_runtime/"
```

本次部署把 Web 依赖单独装入 `/userdata/industrial/web-monitor-v1/packages`。板端保留了 ARM64/Python 3.10 wheel，可离线恢复到一个新目录。下列安装命令仅在首次安装或恢复缺失的依赖目录时执行。已有安装直接运行后面的启动命令。

```bash
cd /userdata/industrial
.venv/bin/python -m pip install --no-index --find-links web-monitor-v1/wheels \
  --target web-monitor-v1/packages fastapi==0.136.1 uvicorn==0.46.0
```

另一块同配置板卡如需从 Windows 准备离线包，可在空目录执行以下命令。显式下载 `exceptiongroup` 以满足板端 Python 3.10 的条件依赖。复制得到的 `wheels` 目录到板端 `web-monitor-v1/`，再按上面的安装命令部署。

```powershell
python -m pip download --only-binary=:all: --platform manylinux2014_aarch64 --platform manylinux_2_17_aarch64 --python-version 3.10 --implementation cp --abi cp310 --dest wheels fastapi==0.136.1 uvicorn==0.46.0 exceptiongroup
```

板端手动启动服务。每台相机只运行一个服务实例，保持单一 Uvicorn worker。前台运行时使用 Ctrl+C 结束服务。手动启动没有配置 systemd、登录启动项或摄像头自动运行。

```bash
cd /userdata/industrial
export PYTHONPATH=/userdata/industrial/edge-v1:/userdata/industrial/web-monitor-v1/packages
.venv/bin/python -m yolo_conveyor.edge_runtime.web
```

本次交付运行的是手动启动的后台进程，PID 与服务日志位于板端 `web-monitor-v1/service.pid` 和 `service.log`。板端可用 `ss -ltnp 'sport = :8765'` 查看监听。需要退出这个实例时先在页面停止检测，再核对 PID 和命令行。

```bash
cd /userdata/industrial
pid=$(cat web-monitor-v1/service.pid)
ps -p "$pid" -o pid,args
# 确认 PID 对应本次的 yolo_conveyor.edge_runtime.web 后执行
kill -TERM "$pid"
```

## 指标与故障处理

- 原始采集为 1920×1080 MJPEG，协商 30 FPS。采集与推理间复用 `Camera.latest` 单槽。页面把实际检测 FPS 和摄像头实际交付 FPS 分开，取最近约 5 秒的计数差。预处理、推理、后处理显示最近完成帧的毫秒数。
- 预览宽度上限 800 像素，JPEG 质量 70，编码上限 2 FPS。仅有订阅时编码，所有订阅者共享同一份最新 JPEG。检测框与类别直接绘制在对应的画面上。候选表以约 1 秒间隔独立刷新，显示最近检测帧的原图坐标。页面和服务均不保存现场图像或视频。
- CPU 为整机 CPU 时间差分，RAM 使用 `MemTotal - MemAvailable`，温度优先读取 SoC 热区。设备采样由所有浏览器共享，最多每秒一次；首次 CPU 取样或不可用指标显示「—」。
- 单条视频连接中断会清除画面并重连。5 秒没有完整 JPEG 也会清屏。推理超过 5 秒未发布新结果时，显示结果年龄，清除候选、速率和延迟，仍可停止。相机打不开、读取失败及模型校验失败会显示具体错误。
- 如资源释放未确认，启动按钮会锁定。先排查设备占用、USB 连线和服务日志，退出该服务进程并确认摄像头空闲后再启动。停止检测后可能仍看到一个 RKNN 运行库相关的 DRM 设备描述符，实测情况见报告。
- 检测只输出 A1 六类开发候选。置信阈值 0.20，分类 NMS IoU 0.70。真实门禁为 **CLOSED**；服务没有执行器接口。

本地测试沿用已有 NumPy 和 OpenCV 开发环境，Web 服务与 HTTP 测试依赖可通过项目的可选依赖安装。

```powershell
python -m pip install -e ".[test,edge-web]"
python -m pytest -q tests/test_edge_runtime.py tests/test_edge_monitor.py tests/test_edge_device_stats.py tests/test_edge_web.py
python scripts/verify_handoff.py
```

[板端与 Windows 浏览器实测报告](a1-web-v1-verification.md)

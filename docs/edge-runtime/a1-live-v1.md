# A1 泰山派实时检测开发原型 v1

日期：2026-12-02。适用 RK3566、Ubuntu 22.04 ARM64、Python 3.10、OpenCV 4.11、RKNN Toolkit Lite2/Runtime 2.0.0b0；独立于仿真冻结源码。

## 范围

复用已经验证的 A1 六类检测 FP16 RKNN 模型（SHA256 `4b85a432b0c347d53cd084096876f4ede8d65c863c4adc16ef07ac3b8216e1c3`）。仅产生候选检测，不测空间角度、未标定、不得签发机械臂执行许可，真实门禁 CLOSED。阈值沿用 0.2、分类 NMS IoU 0.7。

USB V4L2 MJPEG 1080p30 → 单槽最新帧 → 640×640 等比例 letterbox → RGB uint8 NHWC → RKNN → NMS → 原图坐标恢复。连续采集线程主动覆盖尚未消费的旧帧，避免应用层队列堆积；跳过帧不是摄像头硬件丢帧。帧龄为 OpenCV read 返回到结果生成，不含传感器曝光、传输及驱动缓存未知耗时。默认有限帧数，不存图像、不运行服务器、不控制硬件执行机构。

## 运行

板端将 `src/yolo_conveyor/edge_runtime/` 部署到 `/userdata/industrial/edge-v1/yolo_conveyor/edge_runtime/`，模型仍用已部署的独立 A1 RKNN 文件。用已有 Python 虚拟环境执行：

```bash
cd /userdata/industrial
PYTHONPATH=/userdata/industrial/edge-v1 .venv/bin/python -m yolo_conveyor.edge_runtime.live --frames 40 --warmup 5
```

`--report` 指定新的 JSON 报告路径；`--print-frames` 输出每帧记录；`--image` 指定已有静态图像，替代相机输入。用户确需保存画面时使用 `--snapshot /userdata/industrial/logs/a1-preview.jpg`，仅保存最终一帧到本机；程序拒绝覆盖现有文件。摄像头换型号时通过 `--camera` 指定稳定设备路径。

本地测试：`python -m pytest tests/test_edge_runtime.py -q`。板端实测需区分模型一致性、实时链路功能与真实工件准确率；最后一项必须另设实物协议与未见样本。

## 2026-12-02 板端开发验收记录

- 本地单元测试 6/6；冻结交接完整性校验保持通过。
- 两张 A1 开发 Val 640×640 图片分别重复推理 3 次，6/6 与原 PyTorch 基准满足同类、IoU≥0.95、置信度绝对差≤0.02；IoU 为 0.997136 和 0.997061。
- 1080p MJPEG、协商 30fps：40 帧测试处理速度 4.019fps，处理延迟中位数 248.621ms、P95 253.826ms；软件帧龄 P95 303.603ms。处理期间相机实际交付约 13.666fps，中间主动跳过 94 帧。
- 保留相机首个故障原因的修复后，20 帧回归 20/20 完成，4.096fps，处理延迟中位数 244.490ms、P95 247.081ms；软件帧龄 P95 305.673ms，相机实际交付约 14.335fps，中间主动跳过 48 帧。
- 相同模式下无推理的另一次短测为 120 次交付 / 12.002s，约 9.998fps；当前光照、曝光及其他环境条件未受控，不能把低于协商帧率归因于推理线程，也不能将历史单独的 30fps 测试视为本次结果。
- 实时两轮均无达到置信阈值的候选；未提供实物类别真值，未评价实际工件识别率。无图像保存、无执行器命令，真实门禁 CLOSED。

板端原始 JSON 统计报告（仅检测数值及时间，不含图像）保存在 [evidence/20261202/](evidence/20261202/)；均经 SHA256 传输校验。测试为有限帧冒烟验证，未验证长时间运行、传感器曝光至输出的完整延迟、实际零件准确率或机械臂联动。

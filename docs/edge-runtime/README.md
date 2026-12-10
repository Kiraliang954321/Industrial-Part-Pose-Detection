# 边缘视觉运行与实验索引

此目录保留泰山派 RK3566 视觉服务、实拍开发模型以及历史 VisionBridge profile 的证据。边缘视觉不是实体机械臂运动授权系统；旧 profile 不一定是当前工位使用的模型。

| 文件 | 用途 |
| --- | --- |
| [a1-live-v1.md](a1-live-v1.md) | A1 模型/RKNN 实时有限帧运行 |
| [a1-web-v1.md](a1-web-v1.md) | Web 监控安装、启动、SSH 转发与停止 |
| [a1-web-v1-verification.md](a1-web-v1-verification.md) | Web 及设备验证 |
| [fastener-development-v1.md](fastener-development-v1.md) | 螺丝类开发数据与模型 |
| [fastener-real-development-v2.md](fastener-real-development-v2.md) | 实拍开发训练、模型与证据 |
| [visionbridge-conflict-v1.md](visionbridge-conflict-v1.md) | 历史跨类冲突拒绝 |
| [visionbridge-real-v2.md](visionbridge-real-v2.md) | 历史实拍 profile |
| [visionbridge-real-v2-heldout.md](visionbridge-real-v2-heldout.md) | 保留批验证与限制 |
| evidence/20261202/ | JSON 原始检测和 Web 验证证据 |

实现：[edge_runtime](../../src/yolo_conveyor/edge_runtime/)（包索引见 [源码目录](../../src/yolo_conveyor/README.md)）；测试见 [tests/](../../tests/README.md)，训练入口见 [scripts/](../../scripts/README.md)。板端操作前核实实际 IP、连接身份、相机与模型 SHA256。未提交的本地最新采集/模型以现场核对为准。

# VisionBridge 实拍检测：跨类别冲突处理 V1

日期：2026-12-04。独立开发 profile，非正式真实实验协议，不授予机械臂运动许可。

## 实现

沿用实拍微调 Real V1 的四类 RKNN FP16 权重（SHA256
89fba241b63a2298aeb86f637e244a23fabd461fd43e468d60f206ae0c470741）。
在原 conf=0.25、分类别 NMS IoU=0.7 后增加跨类 IoU>=0.85 冲突图。
冲突连通区域输出 UNCERTAIN、class_id=null、confidence=null，保留所有原框、
类别、分数、冲突边及链式标记。分差未校准，不自动选赢家；普通结果为
CANDIDATE 而非 PASS。冲突区域数不等于物体真值计数。

## 验证

- Windows 与泰山派各 14 项单元测试通过；13 个部署文件 SHA256 核验通过；
  dashboard JavaScript 语法检查通过。
- 84 张开发图（72 Train、12 Dev-Val），226 个助手近似参考框。板端同次
  RKNN 输出前后比较：247 个原框变为 233 个明确候选与 7 个冲突区域，
  7/84 张图出现冲突。TP 209→204、FP 38→29、FN 17→22；明确候选
  Precision 84.62%→87.55%，Recall 92.48%→90.27%。
  7 个未匹配参考框与 UNCERTAIN 区域空间匹配，不计正确分类。
  Val 子集 48 参考框：TP 43→42、FP 9→8、FN 5→6，1 个冲突区域。
  新规则中位耗时 0.211 ms、P95 0.556 ms。
- 真实摄像头短时运行 10 帧，3 帧 MJPEG；三次状态抽样候选/冲突数
  5/2、4/3、6/1，最后一次检测速度 3.079 FPS。截图确认橙色 Screw/Bolt
  与 Washer/Nut 区域。停止后全部监控 idle，摄像头关闭。
- 既有已评价保留测试批没有参与本次规则调整或验证；不得将开发统计
  当正式测试精度。后续新权重需另行采集独立测试批。

## 交接

本地独立 profile 与详细证据位于：
`E:\TaishanPi\Tools\visionbridge-conflict-v1-20261204`，
见 README.md、development-manifest.json、development-report.json、
test_conflicts.py、live-smoke-report.json、live-preview.jpg、sha256.txt。
板端位于 `/userdata/industrial/models/visionbridge-conflict-v1-20261204`，
候选监控 port 8767；Windows USB 转发 http://127.0.0.1:18767/。
启动须显式指定独立候选采集根
`/userdata/industrial/datasets/visionbridge-real-v1-candidate`。
旧 profile 完整保留，可按 README 回退。原监控 8765/8766 未替换。
原采集 140 张、候选采集 0 张均保持不变。服务未配置开机自启，
ADB 转发可能随设备断开而失效。

后续应采集针对圆头螺丝/六角螺栓、不同视角和光照的少量新开发样本，
解决模型分类本身的混淆。新规则只隔离高度重合冲突，不解决单框错误
或低重合冲突。真实执行门禁始终 CLOSED。

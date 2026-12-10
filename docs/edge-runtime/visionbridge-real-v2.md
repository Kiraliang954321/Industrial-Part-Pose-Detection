# VisionBridge 实拍微调 Real V2（2026-12-04）

本阶段仅为开发验证。真实动作门禁始终 CLOSED。

## 数据及训练

USB 同步 42 张新原图、9 个批次记录共 93 个文件，逐图核对采集元数据及 SHA256。
全部非空批次的原始 split 为 train；在查看模型预测前将最后一个 11 图困难场景批次
作为派生 Dev-Val。排除新 Train 近重复图一张（审查编号 27，相对 26 的 160x90 BGR
MAE 1.623）；没有发现跨新 Train/Val 的 MAE<2.5 候选或完全重复哈希。
启发式不保证无语义泄漏；同一拍摄环境及重复实物仍限制结论。
人工式助手盲审近似框，修正编号13标注框的垂直偏移。训练前冻结 manifest。

30 张新训练图（Bolt17/Screw17/Nut5/Washer9 个参考框），两倍采样，
复用旧开发训练192图（真实72、公开回放120），共252训练条目；
新 Dev-Val 11图60框；旧 Dev-Val 12图48框仅作回归检查。
旧已评价保留测试批未打开、未用于训练、选择或评估。
原始采集记录和数据均未覆盖。

V1 权重初始化，RTX4060，YOLO26n，8轮、640、batch8、AdamW lr0=.0006；
实际训练及前后推理总训练阶段112.7s（日志训练本身约96s）。
best.pt 由新 Dev-Val 的 Ultralytics fitness 选出。
PT SHA256: 217e1eb9081fac8eb55f89d2cea555297b200a4feb922b374c9caaac12919207

## 固定阈值开发对照

conf=.25、classwise NMS=.7、同类一对一贪心 IoU>=.5；
保留原始逐图预测及近似参考框。原统计脚本 IoU 分母漏减交集，
原 comparison.json 的统计及 gate 判定无效；通过独立 rescore 脚本的7项
断言检查，使用同一保存预测与原标签重新计分。未改变模型、数据划分、
训练、checkpoint、阈值或预先设定的 gate。仅 comparison-corrected.json 为
本阶段权威对照。

| 范围 | V1 TP/FP/FN | V2 TP/FP/FN | V1 Precision/Recall | V2 Precision/Recall |
|---|---|---|---|---|
| 新 Dev-Val | 50/20/10 | 56/9/4 | 71.43%/83.33% | 86.15%/93.33% |
| 旧 Dev-Val | 43/9/5 | 47/10/1 | 82.69%/89.58% | 82.46%/97.92% |

新 Dev-Val Bolt 8/11→11/11，Screw 4/8→6/8，Nut 18/19→19/19，
Washer 20/22→20/22。两类重点目标 TP12→17/19。
预先设定的5项开发部署条件均通过；旧开发验证误框增加1个，
不声称各类和各指标全面改善。小样本、同批相关性、助手近似标签及
Dev-Val checkpoint 选择限制结论，不能作为正式独立测试精度。

## RKNN 与真实摄像头

原离线 RKNN Toolkit2 2.0.0b0、ONNX opset12、FP16、RK3566，
输入(1,3,640,640)，输出(1,8,8400)。
RKNN 6,618,752 bytes，SHA256:
7dc958e7c7803742f4dd7e4c0c345b9b0c5a11eac3873b5d6d49339c2441c37b
23张开发参考图（新11、旧12），PT/RKNN 各122个原始检测框，
122/122同类 IoU>=.9，46次推理计数稳定，中位236.285 ms。
此为转换一致性，不是准确率。38个部署文件哈希一致，
Windows/板端冲突处理单测各14项通过，JS语法检查通过。
沿用 Conflict V1，IoU=.85 跨类冲突输出 UNCERTAIN，不强行选类。
8767端口从V1冲突profile切换为V2；原profile及权重仍可回退。
实拍10帧、3张MJPEG预览、最后采样3.112FPS，Screw/Bolt冲突仍有出现。
全部三服务停止检测、idle，摄像头关闭，内核 tainted=0。
原数据140张、新数据42张均保留，未启用机械臂。

## 交接

- 模型实验：E:\AllProjects\VisionBridge-ModelLab\runs\real-capture-v2\20261204-finetune-v2
  （protocol.json、comparison-corrected.json、fit/results.csv、fit/weights/best.pt）。
- 本地部署：E:\TaishanPi\Tools\visionbridge-real-v2-20261204
  （deployment.json、board-report.json、live-smoke-report.json、sha256.txt）。
- 板端：/userdata/industrial/models/visionbridge-real-v2-20261204
  使用原候选采集根 /userdata/industrial/datasets/visionbridge-real-v1-candidate。
  仅一个候选服务占用8767，禁止多个服务同时检测。
- USB访问 http://127.0.0.1:18767/；服务仍为手动启动，未配置开机自启。
  断开USB或ADB重启后可能需重新建立转发。

下一步优先采集新的独立测试批次并人工确认类别与框，不重复在现有验证集
无限调参；真实姿态及机械臂动作门禁仍未通过。

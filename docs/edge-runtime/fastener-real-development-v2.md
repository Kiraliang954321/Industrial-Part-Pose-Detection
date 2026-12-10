# 紧固件公开实拍检测 v2｜2026-12-03

任务 `tsk_6330e4215ff25c10`。三类真实照片重标、训练、独立开发测试和 CPU ONNX 验证已完成。**模型在固定置信度 0.25 下，12 张 test 图片的 20 个目标全部漏检。不要替换 A1 或用它触发实体动作。** 本版能用于相机取帧、预处理和离线推理链路检查；没有板端、实际工位或生产验收证据。真实门禁 CLOSED。

## 来源、重标与划分

- Automated Disassembly，[Fastener Object Detection v1](https://universe.roboflow.com/automated-disassembly/fastener-object-detection)，归档 README 标明 CC BY 4.0、640×640 拉伸、源导出无增强。本项目选取子集并重新标框。原件 `data/public-fasteners/Fastener Object Detection.v1i.yolo26.zip`（122479429 bytes），SHA256 `bcec3fd4174d5dac72a95f972f09f0c6f724624ba2c8003b179c63f3dfc2ee1e`。
- 原 train/valid/test 各 1333/383/185 图。ZIP 有三个同名 data.yaml 条目；未直接将其作为训练配置。原类序为 combo-screw、flat-screw、hex-bolt、hex-screw、phillips-screw、square-screw、undefined。hex-bolt 实例 14/3/2，phillips-screw 44/5/8，undefined 986/253/113；477 条 undefined 为多边形，其余标注为框。910 份空标注不作为负样本。
- 原框/多边形外接框和文件名仅用于寻找候选。目视复核完整画面，以外六角头连杆、可见十字槽、外六角主体及中心孔分别标为 `hex_bolt`、`phillips_screw`、`hex_nut`。不将 hex-screw 整类映射成螺栓，不把 undefined 整类映射成螺母，也不推断盘头。排除歧义、截断或难以完整重标的图片，不用旧模型伪标签。保持整图；例如 265 逐个框两件螺栓，787 标螺钉而不标旁边的墙塞。`scripts/train_fastener_real_v2.py` 的 SPEC 是 200×200 复核视图上的逐实例坐标，训练用原 640×640 图而非缩略图。
- `.rf.` 之前的名称聚合为 952 个源图组，其中 289 个横跨原划分，故不沿用原测试成绩或随机逐图切分。每组选一张，代表来源优先 test、valid、train。新 train/val 对原 test 图片按 64 位 DCT pHash 汉明距离 ≤8 排查，新入选各 split 之间也排查；35 组均保留，没有触发该阈值。相关系列 242/246、528/529、620/623/625 分别同组放置于同一 split。新 test 中原 test/valid/train 代表各 6/3/3 张；没有原 test 图用于训练选参。前缀和感知哈希不能证明不同照片没有拍到同一实物；缺少实物 ID 和 session，不声称跨实物或跨工厂独立。

| 新划分 | 图/目标 | 外六角头螺栓 图/目标 | 十字螺钉 图/目标 | 六角螺母 图/目标 |
|---|---:|---:|---:|---:|
| train | 15/20 | 3/3 | 4/9 | 8/8 |
| val | 8/10 | 1/1 | 2/2 | 5/7 |
| test | 12/20 | 3/4 | 1/1 | 8/15 |

逐图来源、同名副本、原标注类别及外接框、复核类别及依据、逐实例坐标与哈希：`data/fastener-real-v2/frozen-v2/audit.json`，SHA256 `1372054a28bfe1cf52abc8a1a44907ae2eae5da4636c238611d48d2a6884fda6`。全库 35 图、50 件；框宽约 58–595 px、高约 80–627 px，是公开产品照中的像素尺度，不是毫米。缺少真实相机距离、标定、夹爪遮挡、小件远景和已确认的空场负例，无法估计工位误报率。

## 训练与独立结果

Ultralytics 8.4.171、PyTorch 2.11.0+cu128、RTX 4060 Laptop GPU（8188 MiB）。smoke 1 epoch、正式 20 epochs，均从 `weights/yolo26n.pt`（SHA256 `9b09cc8bf347f0fc8a5f7657480587f25db09b34bf33b0652110fb03a8ad4fef`）起步，非从 smoke 或旧 proxy 续训。640、batch 8、workers 0、seed 42、AdamW、lr0 0.001、AMP 关闭、mosaic 0；其余设置见 `runs/fastener-real-v2/formal/args.yaml`。smoke/formal 的 `results.csv` 分别记录至 epoch 1/20，正式末行累计 54.52 秒；评价使用 best.pt。

同一组图和标注，同为 640、非 end-to-end 分支、按类 NMS IoU 0.7。AP 候选置信度下限 0.001；另按固定置信度 0.25、同类一对一匹配 IoU ≥0.5 统计 TP/FP/FN。旧 proxy 的盘头输出仅向上归并为宽泛十字螺钉，两模型均不据此证明能识别特定头型。

| 类别（test 实例） | v2 AP50 / AP50:95 | v2 TP/FP/FN | 旧 proxy AP50 / AP50:95 | 旧 TP/FP/FN |
|---|---:|---:|---:|---:|
| 六角头螺栓（4） | .142 / .061 | 0/0/4 | .124 / .056 | 0/0/4 |
| 十字螺钉（1） | .995 / .796 | 0/0/1 | .100 / .071 | 0/0/1 |
| 六角螺母（15） | .143 / .099 | 0/0/15 | .572 / .227 | 7/3/8 |

v2 宏平均 mAP50 / mAP50:95 为 .427 / .319；十字仅 1 个实例，AP 高不代表能以固定阈值检出。v2 在 0.25 下 **12/12 图无输出**；零误检是因为没有任何预测。旧模型 7 个真阳性全来自同一系列 620/623/625，另有 3 个误检，没有证据证明旧模型可泛化。对比来自本次逐图预测，不是前次 preview 0/3。`runs/fastener-real-v2/test-real/` 和 `test-proxy/` 均有逐图 `report.json` 及 12 张输出叠图（紫框为 GT；例如 `625.jpg` 有 5 个 GT，旧模型给出 6 框、匹配 4 个，新模型无框）。

**失败定位：** PyTorch 在固定阈值就已无框，不是 ONNX 转换丢框；8 张 val 同样无框，低阈值仍有候选。数据少、训练集中螺栓只有 3 个且照片分布窄，是后续应检验的原因，并非已证明的唯一根因。未用 test 选择阈值或继续训练。建议先增加不同实物/拍摄批次的螺栓、十字件和已确认空场，在 train/val 查候选得分与定位，再冻结工作点并用新工位盲测；不要依据本 test 降阈值放行。

## 权重与 ONNX

| 文件 | SHA256 |
|---|---|
| `runs/fastener-real-v2/formal/weights/best.pt` | `7add9a2ede371ee527f5a67ebc7528908aa5d291414b8695ba0c8e1b479c3747` |
| `runs/fastener-real-v2/formal/weights/best.onnx` | `426099e7d1c7a660a143076dfb36e9c696d28d44679529c39e64b3cefb894fb1` |

opset 17，静态 FP32，RGB /255，输入 `[1,3,640,640]`、输出 `[1,7,8400]`（四维框 + 三类分数），不含 NMS。ONNX checker 及 CPU ONNX Runtime 与 PyTorch 导出分支在全部 8 张 val 上通过；框最大绝对误差 0.004181 px、分数 1.303e-7。同一外部按类 NMS 在 0.25 都为空，在 0.001 合计 667 个非空输出逐图按类别、分数、坐标匹配通过；0.001 **仅验证实现一致性**，不是建议工作点。逐图误差见 `runs/fastener-real-v2/parity.json`。未导出 RKNN、未上板、未操作机械臂，不替换现有 A1。

## 离线复现（PowerShell，仓库根目录）

仅在新工作副本操作，预置同哈希 ZIP、通用权重、旧 proxy 权重及本地依赖，不删除现有实验。prepare、train 和 export 需要空目标；若只复验现有模型，直接执行 parity 即可。

```powershell
$py = '.\.venv\Scripts\python.exe'
$env:USERNAME = 'fastener-dev'
$env:YOLO_OFFLINE = 'true'
$env:YOLO_AUTOINSTALL = 'false'
$env:YOLO_CONFIG_DIR = "$PWD/data/fastener-dev-settings"
$env:PYTHONPATH = "$PWD/data/fastener-export-deps"
& $py scripts/fastener_real_v2.py
& $py scripts/train_fastener_real_v2.py prepare
& $py scripts/train_fastener_real_v2.py train
& $py scripts/check_fastener_real_v2.py evaluate
& $py scripts/check_fastener_real_v2.py export
& $py scripts/check_fastener_real_v2.py parity
```

本轮仓库检查：`python scripts/verify_handoff.py` 校验历史交接，不是 v2 检测效果测试；四个 `tests/test_edge_*.py` 共 19 项通过，不能替代板端或工位试验。

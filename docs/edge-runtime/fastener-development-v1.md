# 三类紧固件：独立检测开发模型 v1

交接 `tsk_6330e4215ff25c10`。已完成本机 GPU 短训与静态 ONNX 导出。**此权重适合验证检测和导出流程，不能作为用户实物识别模型部署**：定量成绩全来自同一合成生成器；三张公开真实预览均未得到正确类别检测。真实门禁 CLOSED；未操作机械臂，未替换 A1 部署。

## 真实数据查找与来源决策

| 来源 | 许可与访问 | 取舍 |
| --- | --- | --- |
| [MVTec Screws 官方](https://www.mvtec.com/research-teaching/datasets/mvtec-screws) | CC BY-NC-SA 4.0，非商用、署名、相同方式共享；官方获取需表单。384 图、13 类、4426 个 OBB。 | 本地未找到原包；`scripts/prepare_mvtec_screws.py` 支持转换而非下载。未提交个人资料。[教学类别表](https://instructor.deeplearning.neuromatch.io/projects/ComputerVision/screws.html)中 1–6 是不同 screw，7/9/10/11 是 nut 或 large nut，8 是 bolt，12/13 是 machine screw 或 short machine screw；这些不是盘头型号证据，也不是头尾标注。未训练。 |
| [Automated Disassembly / Fastener Object Detection](https://universe.roboflow.com/automated-disassembly/fastener-object-detection) | 按交接中的原项目核查：1901 张原图、CC BY 4.0；标注包匿名请求返回 403，只取得三张公开缩略图。 | `hex-bolt`、`hex-nut`、`phillips-screw`；若后续合法取得标注，后一类仅可映射 `phillips_screw`，除非逐实例验证头型。无可用训练包哈希。 |
| [RF100VL 副本](https://universe.roboflow.com/roboflow100vl-full/screwdetectclassification-xrrbi-gdsj) | 原始来源、许可未核清。 | 不用副本替代原项目授权。 |
| [quailrobot / fasteners-v1-sample](https://huggingface.co/datasets/quailrobot/fasteners-v1-sample) | 合成，CC BY-NC-SA 4.0；本次下载超时。 | 有 `hex_bolt`、`hex_nut`，无目标十字盘头；未用。 |

其他筛查：`mauricio-zamora-ucr/Industry-Dataset-for-MDL` 许可未确认；Mendeley `cxnj6cp4rb/1` 是结构连接状态而非散件检测。未购买、注册、绕过认证或上传用户图像。没有外部数据进入训练、验证或定量测试。候选数据的许可不自动适用于自产代理图；权重使用和分发还须遵守 Ultralytics 上游许可。

## 数据与划分

`scripts/fastener_dev_v1.py prepare` 从零绘制 384×384 灰度场景：有牙纹的六角头螺栓、有隆起头部及十字槽的盘头代理、六角带孔螺母。每图 1–4 件，每件由像素掩模生成轴对齐框。没有未标注的非目标紧固件，也没有专门的困难负样本。光泽、遮挡、头型变化、背景及摆放方式不代表实际工况；没有使用真实尺寸。检测框既不表示有向轴，也不提供孔中心或 6D。

| split / 场景种子 | 图数 | 0 hex_bolt | 1 phillips_pan_head_screw | 2 hex_nut |
| --- | ---: | ---: | ---: | ---: |
| train / 1000–1159 | 160 | 124 | 134 | 156 |
| val / 2000–2035 | 36 | 28 | 24 | 40 |
| test / 3000–3035 | 36 | 34 | 32 | 36 |

根目录 `data/fastener-development-v1/` 包含 `images/`、`labels/`、`data.yaml` 和逐图 `manifest.json`（domain=`procedural_v1`、group、split、框、图像及标签 SHA256）。场景种子、原图哈希不跨 split 重复，标签哈希核查通过。`audit.jpg` 每个 split 取前三张共九张叠框视觉抽查。test 独立于训练场景，但不独立于绘图模板。公开项目 test 未用于选择阈值。

## 训练与误差

RTX 4060 Laptop 8188 MiB，Python 3.11.9，Ultralytics 8.4.171，Torch 2.11.0+cu128。先以 8% 训练图跑 1 epoch smoke，再从原始 `weights/yolo26n.pt` 独立训练 12 epochs（不是续训 smoke）；640、batch 8、workers 0、AMP 关闭、mosaic 0、seed 714。按 val 选权重，不按 test 选模型、阈值或导出结构。

| 合成评估 | P | R | mAP50 | mAP50:95 | 各类 mAP50:95（0 / 1 / 2） |
| --- | ---: | ---: | ---: | ---: | --- |
| best 验证 | .992 | .994 | .995 | .918 | .907 / .933 / .914 |
| test，既定外部 NMS，end2end=False | .974 | .980 | .994 | .931 | .939 / .919 / .934 |
| test，end2end=True 对照 | .764 | .787 | .899 | .831 | .846 / .804 / .844 |

另在固定工作点 conf=.25、NMS IoU=.7、同类匹配 IoU≥.5 下，合成 test 102 个实例，0 漏检、3 误检（3007：盘头；3020、3027：螺栓）。这不是 AP 扫描的 P/R。日志：`train-retry.log`、`evaluate.log`、`export.log`、`parity.log` 均在数据根目录。

### 真实照片定性反例

图片作者 Automated Disassembly，来自上列原项目；按 CC BY 4.0 标示。仅查看与离线推理，未用于拟合。原始公开预览地址模板 `https://source.roboflow.com/y8eXTd0s0wTy3ffnK2DS00JNFnz2/<id>/thumb.jpg`；本地 `roboflow-previews/<id>.jpg`（相对数据根目录）。均为 200×200，推理参数与上述固定工作点相同，PT CPU、640、end2end=False。

| 预览 ID | 视觉检查及输出 | 下载文件 SHA256 |
| --- | --- | --- |
| `02ptJJTGmupv88YlFRAo` | 可见十字槽，正面不足以定盘头；无检测。 | `3bb900dcb34e169eeb3ff602114628a548c8a7c649eb37c71901c6b2eac3a950` |
| `02PtwDJT7uMYxSqXAQAf` | 可见两处十字螺钉视图及宽头侧面，不能代表整类头型；无检测。 | `62075d23791f492613e5e19c17ce147df8b47c1115ccdc7147813a09cc700e94` |
| `05w5fGXxVVHLMaWrDdsA` | 可见两枚六角带孔螺母；仅报一个十字盘头框，分数 .406。 | `53ea64ab08aee9cbdac3564b04cf5c39f5a9dca5c4a5799786908505006d1d5a` |

未取得上述照片的原始标注包，不能据此计算真实域 AP；没有真实六角螺栓预览覆盖。这些失败已经足以否定从合成高分推断实物可用。

## 产物与边缘端验证

| 文件 | SHA256 |
| --- | --- |
| `weights/yolo26n.pt` | `9b09cc8bf347f0fc8a5f7657480587f25db09b34bf33b0652110fb03a8ad4fef` |
| `runs/fastener-edge/proxy-v1/weights/best.pt` | `d2eadeea47962182f8334e65e365b591e66312436dd4ca93065c57275e18e52e` |
| `runs/fastener-edge/proxy-v1/weights/best.onnx` | `04cb9c357b56b3e5ec453a4073d7768945b5947476351243d22e017c19ec28d3` |
| `data/fastener-development-v1/manifest.json` | `1809b9c2ff6b93c2e5d58fe1439fc493b9422a503d3eb84ad61ce902b4805263` |

参照 `docs/edge-runtime/a1-live-v1.md` 的 640 letterbox 与外部 NMS 结构；新模型不是 A1 的替换件。ONNX FP32、opset 17、静态 `[1,3,640,640] → [1,7,8400]`（4 坐标 + 3 类分数），`end2end=False, nms=False, simplify=False`。默认 CPU 后端对比最大坐标差 .09201 px，未通过预设容差。未放宽容差或重导模型；以 ORT 关闭优化、PT 关闭 MKLDNN、先设置 end2end=False 再 fuse 的参考配置通过 `onnx.checker` 和三张方形 val 输入的原始输出对比。2000/2001/2002 最大坐标差分别 .003571/.003235/.004944 px；最大分数差 5.07e-7/5.96e-7/1.1325e-6。坐标 atol=.01、rtol=1e-5；分数 atol=rtol=1e-5。这不是默认优化、任意输入或板上后处理的一致性证明。

RKNN 未导出，板端未运行；用户实物准确率、真实尺寸、姿态和抓取均未测。历史螺丝 Pose 权重交接哈希 `0a29b8c5660d62cb19b84bf2cc0805e1c3b3ed2fb2e7478dc80813ab2f1e155a`，本轮未评价其头尾能力。

## 复现（仓库根目录，PowerShell）

现有文件只需运行 `parity`。完整复现请在具有相同依赖、预训练权重及脚本的**新工作副本**中执行，保持原数据和 runs 不动。独立导出依赖目录使用 onnx==1.17.0、onnxruntime==1.22.1、flatbuffers==25.12.19、protobuf==7.36.2。

```powershell
$py='.\.venv\Scripts\python.exe'
$env:USERNAME='fastener-dev'; $env:YOLO_OFFLINE='true'; $env:YOLO_AUTOINSTALL='false'
$env:YOLO_CONFIG_DIR="$PWD/data/fastener-dev-settings"; $env:PYTHONPATH="$PWD/data/fastener-export-deps"
# 仅在新的空输出副本：
& $py scripts/fastener_dev_v1.py prepare
& $py scripts/fastener_dev_v1.py train
& $py scripts/check_fastener_dev_v1.py evaluate
& $py scripts/check_fastener_dev_v1.py export
# 现有 ONNX 可单独检查，无需重训或重导：
& $py scripts/check_fastener_dev_v1.py parity
```

下一步应取得许可明确且发行者允许下载的真实原图与标注，用可辨认的真实类别重新训练，并保留独立实拍场景测试。不能把仅见十字槽的样本并入盘头专类。取得这些证据前，不以增大合成训练轮数、下调阈值或转换 RKNN 代替真实域验证。

# 桌面矫正工位的本地可行性验证

此页是一次设计实验，记录输入、判据和可复现的离线检查。硬件、串口与项目运行入口均不参与。主设计见[桌面机械臂指南](printed_arm_demo_v1.md)，本次逐例观测与虚拟动作见[运行记录](evidence/printed_arm_feasibility_20261105.json)。

## 实验怎么区分三件事

1. **本地已有权重能否直接用。** 加载当前仓库根目录的 `yolo26n-obb.pt`，用原生 OBB 检测头处理本地瓶盖 pilot 的正反各三张实拍。无论模型输出多少框，只有现场配方明确定义的工件类别才能进入动作许可。这里的瓶盖只作兼容性负控，未使用正式 Test，也未训练模型。
2. **已加载的神经网络能否参与正向决策。** 使用同一份冻结权重的 `embed` 输出，把每张新图与少量带面别的参考图做余弦相似度比较。参考图仅用于检索，不更新网络参数。实验刻意限定为居中、单件、受控背景的合成顶视图，用轴承的同心台阶、PCB 两面的芯片／焊盘图案区分正反。接口角及可夹边由独立 RGB 几何计算。这是新的设计用读出方法；它与原生检测头、既有 A5 权重和未来实拍模型分别评价。
3. **动作是否真的改变下一帧。** 观测函数只收到 BGR 像素及配方。动作请求驱动一个离散工件和理想腕轴，翻面改变可见面，转向改变工件角度，随后重新生成带独立噪声的图像并再次推理。初始真值只传给场景，最终真值只用于独立评分。虚拟夹爪假设夹取成功，除指定故障外无掉件；没有碰撞、抓持动力学、舵机跟随或相机时延模型。

**本次设计用例的检查口径。** 未建立独立冻结评价协议。 参考角 −40°、0°、40°，每个面各三张。256 × 256 像素图，明暗分割检查物件数和中心，冻结特征的同类最高相似度至少 0.70，且领先另一物料或面别至少 0.003。三张连续、不同帧号的图像要有一致面别；角度以 360° 周期比较，可夹边以 180° 周期比较。测试使用另一组种子。正向事件要求新观测放行且独立真值正确，方向公差 5°。故障事件应留件；另记录已发出的动作，区分动作前拦截与动作后复检。阈值仅用于可复现实验，后续实物须重新校准。

## 本机结果

- **原生模型。** 本机项目环境为 Python 3.10.11、PyTorch 2.6.0+cu124、Ultralytics 8.4.165、OpenCV 5.0.0，运行设备为 RTX 4060 Laptop GPU。六张 pilot 实拍都产生了检测框，类别为棒球场或船；合法工件动作 0/6。仅提高置信度无法补齐缺失的目标类别。
- **正常用例 5/5。** 轴承正面直接通过、反面翻一次；PCB 正确直接通过、偏转时转一次、反面且偏转时先翻再转。最后一种的初检为反面，可夹边约 −26.57°；翻面后的新图给出接口角 −25.09°，随后签发 +25° 转向。末帧读数 +0.87°，独立场景真值约 +1.26°。轴承流程全程未使用平面角。
- **留件用例 9/9。** 空托、多件、偏心、翻面未生效、PCB 左右反置且超行程、初始大角、接口遮挡、复用旧帧、转向未生效均未放行。其中 +78° 用例先触发外观相似度差值不足，未执行到腕角判断；180° 反置用例实际触发腕角限制。单独以 +45° 预夹腕角、+30° 修正验证终点 +75° 会被限位拦截。动作后故障允许先出现一次合法命令，复检禁止盲目重发。
- **控制示例。** 把上述 `bearing_flip` 实际签发的一条翻面请求送入主指南第 5 节的板端函数。用内存 PWM 替代开发板，记录 656 次脉宽写入和 9 段 GPIO 终点，顺序为下降、夹紧、抬升、翻面、下降、松开、抬升、翻面轴归零、退让。转向 GPIO 在动作中没有变化。此处的测试脉宽只为验证指令顺序，禁止抄作现场标定。PCB 动作只经过本实验的理想工位，没有板端实现证据。
- **证据范围。** 所有 14 个用例及分支原因见原始 JSON。合成参考图与验证图共享几何绘制器，PCB 接口特意用高亮矩形表示；背景、尺度、材质和运动简化，三帧也来自同一静态姿态。直接检查的实拍对象是瓶盖。上述分母只用于核对预定义设计案例，不能估计轴承或 PCB 的实物成功率。

## 复跑

在仓库根目录用项目虚拟环境执行。下面命令从本页抽取只读实验，在标准输出生成 JSON；需要留新证据时重定向到新路径。脚本使用本机已有权重与 pilot 图像，禁用训练、媒体落盘和硬件输出。与已保存记录比较时核对权重哈希和运行环境。运行记录中的 `yaw`、`grip` 均为工位坐标系下的角度，单位为度。

```powershell
$env:PYTHONIOENCODING = 'utf-8'
$OutputEncoding = [Text.UTF8Encoding]::new($false)
$probeText = Get-Content -LiteralPath docs/design-docs/printed_arm_feasibility_probe.md -Raw -Encoding UTF8
$probeSource = [regex]::Match($probeText, '(?ms)^```python\r?\n(.*?)^```').Groups[1].Value
$probeSource | .\.venv\Scripts\python.exe -
```

```python
import hashlib
import json
import math
import platform
from pathlib import Path

import cv2
import numpy as np
import torch
import ultralytics
from ultralytics import YOLO

weight = Path("yolo26n-obb.pt")
assert weight.is_file()
digest = hashlib.sha256(weight.read_bytes()).hexdigest()
assert digest == "6f51c78197aacda4a33be77294065a9001675fb893f56227a179731b53dbd2b0"
net = YOLO(str(weight))
device = 0 if torch.cuda.is_available() else "cpu"
settings = dict(device=device, verbose=False, save=False)

# 原生检测与参考图检索分别调用，防止 embed 参数污染原生检测。
pilot = Path("data/captures/20260930T012956746542Z-7575755ab38741b8a8691f41751eb229")
images = [p for face in ("front", "back") for p in sorted((pilot / face).glob("*.jpg"))[:3]]
assert len(images) == 6
native = []
for path, r in zip(images, net.predict([str(p) for p in images], imgsz=640, conf=.25, **settings)):
    names = [r.names[int(k)] for k in r.obb.cls]
    native.append(dict(image=path.as_posix(), sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                       detections=names, permitted=any(n in ("cap_a_front", "cap_a_back") for n in names)))

def wrap(angle):
    return (angle + 180) % 360 - 180

def edge_axis(angle):
    return (angle + 90) % 180 - 90

def draw(part, face, angle, seed, offset=0, fault=""):
    rng = np.random.default_rng(seed)
    image = np.full((256, 256, 3), 224, np.uint8)
    if part == "bearing":
        cv2.circle(image, (128, 128), 39, (82, 85, 88), -1)
        cv2.circle(image, (128, 128), 32, (150, 153, 156) if face == "front" else (87, 90, 93), -1)
        if face == "front":
            cv2.circle(image, (128, 128), 24, (65, 68, 70), 3)
        cv2.circle(image, (128, 128), 12, (224, 224, 224), -1)
    if part == "pcb":
        cv2.rectangle(image, (82, 99), (174, 157), (46, 119, 52), -1)
        if face == "front":
            cv2.rectangle(image, (100, 113), (128, 141), (25, 26, 28), -1)
            if fault != "hidden_port":
                cv2.rectangle(image, (153, 118), (167, 138), (242, 242, 242), -1)
        else:
            for x in range(96, 164, 12):
                for y in (114, 127, 140):
                    cv2.circle(image, (x, y), 3, (175, 184, 185), -1)
    if fault == "two":
        cv2.circle(image, (39, 45), 15, (90, 90, 90), -1)
    transform = cv2.getRotationMatrix2D((128, 128), angle, 1.0)
    transform[:, 2] += (offset, 0)
    image = cv2.warpAffine(image, transform, (256, 256), borderValue=(224, 224, 224))
    return np.clip(image.astype(float) + rng.uniform(-3, 3) + rng.normal(0, 1.2, image.shape),
                   0, 255).astype(np.uint8)

def embeddings(frames):
    vectors = np.stack([e.detach().float().cpu().numpy().ravel()
                        for e in net.embed(frames, imgsz=256, **settings)])
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)

labels = [(p, f) for p in ("bearing", "pcb") for f in ("front", "back")]
refs = [draw(p, f, a, 50 + i * 3 + j) for i, (p, f) in enumerate(labels)
        for j, a in enumerate((-40, 0, 40))]
gallery = embeddings(refs)

def observe(frame, vector, recipe):
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    contours, _ = cv2.findContours((gray < 170).astype("uint8"), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    found = [c for c in contours if cv2.contourArea(c) > 200]
    if len(found) != 1:
        return dict(reason="instance_count")
    rect = cv2.minAreaRect(found[0])
    center = np.asarray(rect[0])
    if max(abs(center - (128, 128))) > 8:
        return dict(reason="outside_pick_zone")
    scores = (gallery @ vector).reshape(4, 3).max(axis=1)
    first, second = np.argsort(scores)[-2:][::-1]
    part, face = labels[first]
    reading = dict(part=part, face=face, similarity=round(float(scores[first]), 5),
                   margin=round(float(scores[first] - scores[second]), 5))
    if part != recipe or scores[first] < .70 or scores[first] - scores[second] < .003:
        return dict(**reading, reason="appearance_uncertain")
    if recipe == "pcb":
        corners = cv2.boxPoints(rect)
        edges = np.roll(corners, -1, axis=0) - corners
        dx, dy = max(edges, key=np.linalg.norm)
        reading["grip"] = round(edge_axis(math.degrees(math.atan2(-dy, dx))), 2)
        if face == "front":
            inside = np.zeros(gray.shape, np.uint8)
            cv2.drawContours(inside, found, 0, 255, -1)
            ys, xs = np.where((inside > 0) & (gray > 232))
            if len(xs) < 80:
                return dict(**reading, reason="port_hidden")
            reading["yaw"] = round(math.degrees(math.atan2(center[1] - ys.mean(),
                                                           xs.mean() - center[0])), 2)
    return dict(**reading, reason="ok")

# 名称、物料、起始面/角、故障注入、预期终态。未知/异常均不可直接放行。
cases = [
    ("bearing_ok", "bearing", "front", 73, "", "PASS"),
    ("bearing_flip", "bearing", "back", -22, "", "PASS"),
    ("bearing_stuck", "bearing", "back", 47, "stuck", "HOLD"),
    ("empty", "bearing", "front", 0, "empty", "HOLD"),
    ("two", "bearing", "back", 0, "two", "HOLD"),
    ("off_center", "bearing", "front", 0, "offset", "HOLD"),
    ("pcb_ok", "pcb", "front", 0, "", "PASS"),
    ("pcb_turn", "pcb", "front", 32, "", "PASS"),
    ("pcb_flip_turn", "pcb", "back", -27, "", "PASS"),
    ("pcb_reversed", "pcb", "front", 180, "", "HOLD"),
    ("pcb_edge_limit", "pcb", "front", 78, "", "HOLD"),
    ("pcb_hidden", "pcb", "front", 0, "hidden_port", "HOLD"),
    ("pcb_stale", "pcb", "front", -34, "stale", "HOLD"),
    ("pcb_turn_stuck", "pcb", "front", 29, "stuck", "HOLD"),
]

def travel_ok(pre, delta):
    return max(abs(pre), abs(pre + delta), abs(delta)) <= 60

def trial(index, case):
    name, recipe, real_face, real_yaw, fault, expected = case
    observations, actions = [], []
    last_id, reason, decision = -1, "limit", "HOLD"
    for step in range(3):
        ids = [index * 100 + step * 3 + i for i in range(3)]
        if fault == "stale" and step:
            ids = [last_id] * 3
        if not (last_id < ids[0] < ids[1] < ids[2]):
            observations.append(dict(ids=ids, reason="stale"))
            reason = "stale"
            break
        last_id = ids[-1]
        frames = [draw("empty" if fault == "empty" else recipe, real_face, real_yaw,
                       10000 + i, 20 if fault == "offset" else 0, fault) for i in ids]
        readings = [observe(frame, v, recipe) for frame, v in zip(frames, embeddings(frames))]
        observations.append(dict(ids=ids, hashes=[hashlib.sha256(f.tobytes()).hexdigest() for f in frames],
                                 readings=readings))
        reason = next((r["reason"] for r in readings if r["reason"] != "ok"), "ok")
        if reason != "ok":
            break
        r = readings[0]
        if any(t["face"] != r["face"] or abs(wrap(t.get("yaw", 0) - r.get("yaw", 0))) > 2
               or abs(edge_axis(t.get("grip", 0) - r.get("grip", 0))) > 2 for t in readings):
            reason = "unstable"
            break
        if r["face"] == "front" and (recipe == "bearing" or abs(wrap(r["yaw"])) <= 5):
            decision, reason = "PASS", "qualified"
            break
        pre = r.get("grip", 0)
        action = "flip" if r["face"] == "back" else "turn"
        delta = round(wrap(-r["yaw"])) if action == "turn" else 0
        if not travel_ok(pre, delta):
            reason = "wrist_limit"
            break
        if any(cmd["action"] == action for cmd in actions) or len(actions) >= 2:
            reason = "failed_recheck"
            break
        actions.append(dict(action=action, pre_j2=pre, final_j2=pre + delta,
                            j3_travel=180 if action == "flip" else 0, delta=delta,
                            stages=["align_above", "lower", "grip", "lift", action, "place", "release", "park"]))
        # 只有走完虚拟取放才更新场景；stuck 用来模拟指令完成而物料未变。
        if fault != "stuck":
            if action == "flip":
                real_face = "front" if real_face == "back" else "back"
                real_yaw = wrap(2 * pre - real_yaw + 1.0)
            else:
                real_yaw = wrap(real_yaw + delta + 1.4)
    truth_ok = fault not in ("empty", "two", "offset") and real_face == "front" and (
        recipe == "bearing" or abs(wrap(real_yaw)) <= 5)
    return dict(case=name, expected=expected, decision=decision, reason=reason, actions=actions,
                observations=observations, final_truth=dict(face=real_face, yaw=real_yaw, pose_ok=truth_ok),
                matches=(decision == expected and (decision != "PASS" or truth_ok)))

rows = [trial(i, case) for i, case in enumerate(cases)]
result = dict(scope="DESIGN_ONLY_IDEAL_KINEMATICS", weight=weight.name, sha256=digest,
              environment=dict(python=platform.python_version(), torch=torch.__version__,
                               ultralytics=ultralytics.__version__, cv2=cv2.__version__, device=str(device),
                               gpu=torch.cuda.get_device_name(0) if device == 0 else None),
              native_names=net.names, native=native, rows=rows,
              correct_cases=sum(r["matches"] for r in rows), total_cases=len(rows))
# 将本次视觉实际签发的轴承翻面动作送至指南中的板端示例，拦截 PWM 写入。
# 示教脉宽只是接口测试夹具；不用于任何实体舵机。
import re
import sys
import time
import types
from itertools import groupby

guide = Path("docs/design-docs/printed_arm_demo_v1.md").read_text(encoding="utf-8")
board_src, = [s for s in re.findall(r"(?ms)^```python\n(.*?)^```", guide)
              if "def cycle(" in s and "from machine import" in s]
trace = []
class MemoryPWM:
    def __init__(self, pin, freq, duty_ns):
        assert freq == 50
        self.pin = pin
        self.duty_ns(duty_ns)

    def duty_ns(self, pulse):
        assert 500000 <= pulse <= 2500000
        trace.append((self.pin, pulse // 1000))

fake_machine = types.ModuleType("machine")
fake_machine.Pin, fake_machine.PWM = int, MemoryPWM
sys.modules["machine"] = fake_machine
time.sleep_ms = lambda delay: None
board = {}
exec(compile(board_src, "<documented board example>", "exec"), board)
board.update(PARK=1900, HIGH=1700, ZERO=1500, FACE0=900, FACE180=2100, OPEN=1050,
             RECIPES={"bearing": (1300, 1470)})
board["start"]()
trace.clear()
event = next(r for r in rows if r["case"] == "bearing_flip")
assert len(event["actions"]) == 1
command = event["actions"][0]
reply = board["cycle"]("bearing", command["action"], command["delta"])
endpoints = [(pin, list(group)[-1][1]) for pin, group in groupby(trace, key=lambda x: x[0])]
assert reply == "PARKED" and endpoints == [
    (3, 1300), (6, 1470), (3, 1700), (5, 2100), (3, 1300),
    (6, 1050), (3, 1700), (5, 900), (3, 1900)]
result["round_pwm_replay"] = dict(source=event["case"], reply=reply, writes=len(trace),
                                  phase_endpoints_pin_us=endpoints, gpio4_changed=False,
                                  scope="software PWM capture, fixture calibration, no device")
result["wrist_bounds_check"] = dict(pre=45, delta=30, end=75, permitted=travel_ok(45, 30))
assert result["wrist_bounds_check"]["permitted"] is False
print(json.dumps(result, indent=2, ensure_ascii=True))
assert len(native) == 6 and not any(row["permitted"] for row in native)
assert sum(row["expected"] == "PASS" for row in rows) == 5 and len(rows) == 14
assert all(row["matches"] for row in rows), "design check failed; see JSON above"
```

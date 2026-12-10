# 粗姿态仿真 MVP

真实运动门禁：**`CLOSED`**。本阶段只验证固定工位的「RGB 确认零件 → 平面转向 → 重拍复检」，不是独立留出评价、真实机械臂验收或工业精度指标。

## 实现与边界

- `vision.py` 使用固定顶视 RGB、空台参考和现有 `TraditionalPredictor` 的轮廓处理。按轮廓区分代理螺丝、圆盘错件和空台；按两端宽度识别头尾，把无向长轴转成模 360° 的有向角。形状或头尾证据不足则不动作。螺丝绕自身长轴的滚转不可观测，不输出该自由度。
- `station.py` 复用 M4 螺丝代理场景。零件由固定夹具持有，夹具的 MuJoCo 铰链通过位置执行器和物理步进转动；不模拟 Panda 抓取，不在调整时直接写入目标物体姿态。
- `control.py` 按 RGB 产生的标签、有向角和配方目标决策，以环绕最短角差生成命令，最多 4 步、每步不超过 45°，每步重新渲染；开发容差为 ±15°。标签不符、角度不确定或预算耗尽则停留。案例声明只用于初始化和事后评分，不进入视觉控制；GT 回放单独计数，本批为 0。
- 仅实现螺丝代理，不细分圆头/六角，不集成 A1 轴承/锥齿方向方案。未在合成图上运行 Real V2 / Conflict V1，不评价其适配性；没有修改或重训模型。无毫米标定、完整 6D、任意抓取、装配或实体控制。

## 离线复跑

在仓库根目录执行。需要解释器能导入 NumPy、OpenCV、MuJoCo 和 `typing_extensions`，测试另需 pytest。本次没有安装或升级依赖。当前机器的 `.venv` 缺部分依赖；以下复用相邻项目和本机缓存，只设置当前 PowerShell 进程的 `PYTHONPATH`。其他机器按实际可用目录替换；如果 `.venv` 已齐备，只需把 `src` 加到 `PYTHONPATH`。

```powershell
$cache = Join-Path $env:LOCALAPPDATA 'uv\cache\archive-v0'
$paths = @(
    (Join-Path $PWD 'src')
    (Join-Path (Split-Path $PWD.Path -Parent) 'VisionBridge-ModelLab\.venv\Lib\site-packages')
    (Join-Path $cache 'p8l3ES7Arh42ncyY3lOsC')
)
$env:PYTHONPATH = $paths -join ';'
.\.venv\Scripts\python.exe scripts\run_coarse_pose.py --target-deg 0 --out runs/coarse-pose/recheck-02
```

`--out` 必须是新目录，已有输出不会被覆盖。`--target-deg` 是主配方角，跨零点和 90° 配方另行设置目标，限额例单独把预算降为 1 步，详见逐例 JSON。若缺 pytest，可在同一会话追加以下已使用的缓存路径：

```powershell
$pytestPaths = @('FwmW2kSyics06titomUpy', 'V6KYbp0CwQCK_7th4JBPJ', 'X5Q0acYW-ZcQYRT9LxmlT', 'u_-tU0LWux8JOl-3Wj_QB', '61UCBlvFcF-UBUQe4nEpS') |
    ForEach-Object { Join-Path $cache $_ }
$env:PYTHONPATH = ($paths + $pytestPaths) -join ';'
.\.venv\Scripts\python.exe -m pytest -q tests/test_coarse_pose.py
.\.venv\Scripts\python.exe scripts\verify_handoff.py
```

## 开发批次结果

17 个确定性案例覆盖容差边界内/上/外、跨零点、反向、90° 配方、错件、空台、两种遮挡和单步限额。[逐例 JSON](cases.json) 包含初检和每次复检结果、命令、仿真步数、终态真值角差及失败原因；[摘要 JSON](summary.json) 保留各指标分母和运行库版本。

| 指标 | 结果 |
| --- | --- |
| 初检标签正确 | 16/17；只看螺丝为 14/15，含一例标签仍为螺丝但无法判向的遮挡 |
| 初检有向角可估 | 螺丝 13/15；无遮挡螺丝 13/13 |
| 决策 | 12 `PASS`（5 未调整、7 调整后通过）、2 `REJECT`、2 `UNCERTAIN`、1 `LIMIT` |
| 终态真值误差 ≤15° | 放行螺丝 12/12，误差 0–15°；全部螺丝 13/15，多出一例角度达标但因遮挡未放行 |
| 动作与图像 | 14 次虚拟调整、4,200 次 `mj_step`、31 张案例 RGB ＋ 1 张空台参考；0 次 GT 回放 |
| 聚焦测试 | 21 通过：17 个接口用例、4 个 MuJoCo 渲染闭环用例 |

错件、空台及两例遮挡均无动作；单步限额例终态差 75.002°，停留不放行。结果不外推到任意位置、真实件、光照变化或实拍。

| 实际渲染案例 | 前／后 | 实测结果 |
| --- | --- | --- |
| 180° 反向 | [前](reverse_before.png) / [后](reverse_after.png) | 4 步；终态误差 0.399° |
| 90° 配方 | [前](alternate_target_before.png) / [后](alternate_target_after.png) | 2 步；终态误差 0.206° |
| 遮挡头部 | [前](occluded_head_tip_before.png) / [后](occluded_head_tip_after.png) | 0 步；头尾证据不足，停留未放行 |
